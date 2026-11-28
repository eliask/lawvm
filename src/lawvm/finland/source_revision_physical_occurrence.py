"""Detached source-revision physical occurrences for the Finland source waist.

This module owns source-plane observations only.  A physical occurrence is a
verified byte span in one source revision together with the parser-owned
construction discriminator and a checked XML/IR shape.  It is deliberately
not a legal address, operation identity, provision identity, or permission to
mutate replay state.

The byte-span extractor uses Expat's byte cursor rather than serialising an
already parsed lxml node.  Serialisation is not a faithful inverse of the
source bytes (namespace prefixes, quoting, and insignificant whitespace may
change), so a serialised-node search would create false anchors.  The lxml
tree remains the semantic parse; this module retains only detached scalars.
"""

from dataclasses import dataclass, field, replace
from enum import Enum, StrEnum
import hashlib
from typing import ClassVar, cast
from collections.abc import Iterable, Mapping
from xml.parsers import expat

from lawvm.core.ir import IRNode
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.promotion_chain_carriers.source_set import SourceWitnessRecord
from lawvm.core.provenance import SourceAnchor
from lawvm.core.text_instruction_scope import canonical_text_hash
from lawvm.finland.johtolause.api import ClauseParserEvidenceTape
from lawvm.finland.johtolause.source_expression_population import (
    SourceExpressionPopulation,
)
from lawvm.finland.source_coordinate_provenance import (
    FinlandSourceCoordinateCoverage,
    FinlandSourceCoordinateObservation,
    FinlandSourceCoordinateStatus,
    FinlandSourceCoordinateTerminalCode,
    _expanded_name,
    build_finland_source_coordinate_provenance,
)
from lawvm.finland.metadata import (
    FINLAND_OPERATIVE_CLAUSE_SELECTION_RULE_ID,
    FinlandOperativeClauseSelection,
)
from lawvm.substrate.source import (
    Availability,
    LogicalKind,
    SourceManifestation,
    SourceRecord,
    SourceRole,
    SourceUnit,
)
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash

class FinlandPhysicalOccurrenceDisposition(StrEnum):
    """Terminal state of one source-plane occurrence observation."""

    VERIFIED = "verified"
    SOURCE_REVISION_UNAVAILABLE = "source_revision_unavailable"
    SOURCE_REVISION_DIGEST_MISMATCH = "source_revision_digest_mismatch"
    SOURCE_MANIFESTATION_MISMATCH = "source_manifestation_mismatch"
    SOURCE_ANCHOR_UNAVAILABLE = "source_anchor_unavailable"
    SOURCE_ANCHOR_AMBIGUOUS = "source_anchor_ambiguous"
    SOURCE_ANCHOR_OUT_OF_RANGE = "source_anchor_out_of_range"
    SOURCE_ANCHOR_QUOTE_MISMATCH = "source_anchor_quote_mismatch"
    SOURCE_OCCURRENCE_DISCRIMINATOR_MISSING = (
        "source_occurrence_discriminator_missing"
    )
    SOURCE_OCCURRENCE_COLLISION = "source_occurrence_collision"
    SOURCE_OCCURRENCE_DUPLICATE_UNEXPLAINED = (
        "source_occurrence_duplicate_unexplained"
    )
    SOURCE_OCCURRENCE_FANOUT_UNACCOUNTED = "source_occurrence_fanout_unaccounted"
    SOURCE_OCCURRENCE_CROSSWALK_MISSING = "source_occurrence_crosswalk_missing"
    SOURCE_OCCURRENCE_NOT_COMPUTED = "source_occurrence_not_computed"
    SOURCE_OCCURRENCE_WITHHELD = "source_occurrence_withheld"
    SOURCE_OCCURRENCE_RESOURCE_LIMIT = "source_occurrence_resource_limit"
    SOURCE_PROFILE_INVALID = "source_profile_invalid"
    SOURCE_FORMULA_PROFILE_MISMATCH = "source_formula_profile_mismatch"
    SOURCE_WITNESS_RESIDUAL = "source_witness_residual"
    SOURCE_WITNESS_TAMPERED = "source_witness_tampered"
    SOURCE_COORDINATE_WITHHELD = "source_coordinate_withheld"
    SOURCE_COORDINATE_TAMPERED = "source_coordinate_tampered"
    NOT_ONE_TO_ONE = "not_one_to_one"
    CONTRADICTION = "contradiction"


class FinlandSourceOccurrenceError(ValueError):
    """Malformed or unverifiable source occurrence input."""


FINLAND_SOURCE_MAX_BYTES = 16 * 1024 * 1024
FINLAND_SOURCE_MAX_NESTING = 512
FINLAND_SOURCE_MAX_SPANS = 4096
FINLAND_SOURCE_MAX_CROSSWALK_NODES = 4096
FINLAND_SOURCE_MAX_CROSSWALK_TARGETS = 4096
FINLAND_SOURCE_DEFAULT_SCOPE_RULE_ID = "fi.source_body_root_or_hcontainer.v1"
FINLAND_SOURCE_FORMULA_EXTRACTION_PROFILE = "fi.source_formula_coordinate.v1"
FINLAND_SOURCE_FORMULA_CONSTRUCTION_FAMILY = "operative_formula_source_expression"
FINLAND_SOURCE_FORMULA_OCCURRENCE_DISCRIMINATOR = (
    "operative-formula-source-expression"
)


def _source_label_key(value: str) -> str:
    """Return the narrow label key used only to synchronize source parsers."""

    return "".join(value.replace("§", "").replace(".", "").split()).lower()


def _require_nonblank(value: str, field_name: str) -> str:
    if type(value) is not str or not value.strip() or value != value.strip():
        raise TypeError(f"{field_name} must be an exact non-blank string")
    return value


def _require_hash(value: str, field_name: str) -> str:
    _require_nonblank(value, field_name)
    if not value.startswith("sha256:") or len(value) != len("sha256:") + 64:
        raise ValueError(f"{field_name} must be a sha256-prefixed digest")
    if any(char not in "0123456789abcdef" for char in value[7:]):
        raise ValueError(f"{field_name} must contain lowercase hexadecimal digest")
    return value


def _validate_path(
    value: tuple[tuple[str, str], ...],
    field_name: str,
    *,
    require_label: bool,
) -> None:
    if type(value) is not tuple:
        raise TypeError(f"{field_name} must be exactly tuple")
    for index, step in enumerate(value):
        if type(step) is not tuple or len(step) != 2:
            raise TypeError(f"{field_name}[{index}] must be a pair")
        _require_nonblank(step[0], f"{field_name}[{index}].kind")
        if type(step[1]) is not str:
            raise TypeError(f"{field_name}[{index}].label must be exactly str")
        if require_label:
            _require_nonblank(step[1], f"{field_name}[{index}].coordinate")


def _json_text(value: object, field_name: str) -> JsonValue:
    """Accept only detached scalar/tuple/map evidence for commitments."""

    if value is None or type(value) in {str, int, bool}:
        return cast(JsonValue, value)
    if type(value) is tuple:
        return [_json_text(item, f"{field_name}[]") for item in value]
    if type(value) is dict:
        output: dict[str, JsonValue] = {}
        for key, item in value.items():
            if type(key) is not str:
                raise TypeError(f"{field_name} keys must be strings")
            output[key] = _json_text(item, f"{field_name}.{key}")
        return output
    raise TypeError(f"{field_name} contains unsupported {type(value).__name__}")


@dataclass(frozen=True, slots=True)
class FinlandSourceStructuralAnchor:
    """Detached coordinate and shape witness for one parsed XML/IR node."""

    node_kind: str
    node_label: str
    structural_hash: str
    address_path: tuple[tuple[str, str], ...]

    def __post_init__(self) -> None:
        _require_nonblank(self.node_kind, "node_kind")
        if type(self.node_label) is not str:
            raise TypeError("node_label must be exactly str")
        _require_hash(self.structural_hash, "structural_hash")
        if type(self.address_path) is not tuple:
            raise TypeError("address_path must be exactly tuple")
        for index, step in enumerate(self.address_path):
            if type(step) is not tuple or len(step) != 2:
                raise TypeError(f"address_path[{index}] must be (kind, label)")
            _require_nonblank(step[0], f"address_path[{index}].kind")
            if type(step[1]) is not str:
                raise TypeError(f"address_path[{index}].label must be str")

    @classmethod
    def from_node(
        cls,
        node: IRNode,
        *,
        address_path: tuple[tuple[str, str], ...],
    ) -> FinlandSourceStructuralAnchor:
        if type(node) is not IRNode:
            raise TypeError("node must be exactly IRNode")
        digest = structural_subtree_hash(node)
        return cls(
            node_kind=str(node.kind),
            node_label=node.label or "",
            structural_hash=digest if digest.startswith("sha256:") else f"sha256:{digest}",
            address_path=tuple(address_path),
        )

    def verify(self, node: IRNode) -> bool:
        if type(node) is not IRNode:
            return False
        digest = structural_subtree_hash(node)
        expected = digest if digest.startswith("sha256:") else f"sha256:{digest}"
        return (
            str(node.kind) == self.node_kind
            and (node.label or "") == self.node_label
            and expected == self.structural_hash
        )


@dataclass(frozen=True, slots=True)
class FinlandSourceCrosswalkObservation:
    """Evidence-only commitment from a source locator to a surviving IR node."""

    source_revision_id: str
    source_xml_path: tuple[tuple[str, str], ...]
    semantic_ir_path: tuple[tuple[str, str], ...]
    semantic_ir_hash: str
    scope_rule_id: str
    observation_root: str = ""

    def __post_init__(self) -> None:
        _require_hash(self.source_revision_id, "source_revision_id")
        _validate_path(self.source_xml_path, "source_xml_path", require_label=True)
        _validate_path(self.semantic_ir_path, "semantic_ir_path", require_label=False)
        _require_hash(self.semantic_ir_hash, "semantic_ir_hash")
        _require_nonblank(self.scope_rule_id, "scope_rule_id")
        expected = self._compute_root()
        if self.observation_root:
            _require_hash(self.observation_root, "observation_root")
            if self.observation_root != expected:
                raise ValueError("observation_root is not reproducible from fields")
        else:
            object.__setattr__(self, "observation_root", expected)

    def _commitment(self) -> dict[str, JsonValue]:
        return {
            "source_revision_id": self.source_revision_id,
            "source_xml_path": [
                [local_name, coordinate]
                for local_name, coordinate in self.source_xml_path
            ],
            "semantic_ir_path": [
                [kind, label]
                for kind, label in self.semantic_ir_path
            ],
            "semantic_ir_hash": self.semantic_ir_hash,
            "scope_rule_id": self.scope_rule_id,
        }

    def _compute_root(self) -> str:
        return leaf_hash("fi.source_crosswalk_observation.v1", self._commitment())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        body = self._commitment()
        body["schema"] = "lawvm.fi.source_crosswalk_observation.v1"
        body["observation_root"] = self.observation_root
        return body


@dataclass(frozen=True, slots=True)
class FinlandSourceRevisionPhysicalOccurrence:
    """One detached source-revision occurrence and its verification terminal."""

    source_coordinate_id: str
    source_revision_id: str
    manifestation_id: str
    source_anchor: SourceAnchor | None
    structural_anchor: FinlandSourceStructuralAnchor | None
    extraction_profile_id: str
    construction_family: str
    occurrence_discriminator: str
    disposition: FinlandPhysicalOccurrenceDisposition
    source_evidence_refs: tuple[str, ...] = ()
    physical_occurrence_id: str = ""
    detail: str = ""
    source_xml_path: tuple[tuple[str, str], ...] = ()
    crosswalk_observation: FinlandSourceCrosswalkObservation | None = None

    def __post_init__(self) -> None:
        _require_nonblank(self.source_coordinate_id, "source_coordinate_id")
        _require_hash(self.source_revision_id, "source_revision_id")
        _require_nonblank(self.manifestation_id, "manifestation_id")
        _require_nonblank(self.extraction_profile_id, "extraction_profile_id")
        _require_nonblank(self.construction_family, "construction_family")
        if type(self.occurrence_discriminator) is not str:
            raise TypeError("occurrence_discriminator must be exactly str")
        if not self.occurrence_discriminator.strip() and self.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED:
            raise ValueError(
                "verified occurrence requires a source-owned discriminator"
            )
        if not isinstance(self.disposition, FinlandPhysicalOccurrenceDisposition):
            raise TypeError("disposition must be FinlandPhysicalOccurrenceDisposition")
        if type(self.source_evidence_refs) is not tuple or any(
            type(ref) is not str or not ref.strip() for ref in self.source_evidence_refs
        ):
            raise TypeError("source_evidence_refs must be a tuple of non-blank strings")
        if self.source_anchor is not None and type(self.source_anchor) is not SourceAnchor:
            raise TypeError("source_anchor must be SourceAnchor or None")
        if self.structural_anchor is not None and type(self.structural_anchor) is not FinlandSourceStructuralAnchor:
            raise TypeError(
                "structural_anchor must be FinlandSourceStructuralAnchor or None"
            )
        if type(self.detail) is not str:
            raise TypeError("detail must be exactly str")
        _validate_path(self.source_xml_path, "source_xml_path", require_label=True)
        if self.crosswalk_observation is not None:
            if type(self.crosswalk_observation) is not FinlandSourceCrosswalkObservation:
                raise TypeError(
                    "crosswalk_observation must be FinlandSourceCrosswalkObservation or None"
                )
            if self.crosswalk_observation.source_revision_id != self.source_revision_id:
                raise ValueError(
                    "crosswalk observation must use the occurrence source revision"
                )
        expected = self._compute_id()
        if self.physical_occurrence_id:
            _require_hash(self.physical_occurrence_id, "physical_occurrence_id")
            if self.physical_occurrence_id != expected:
                raise ValueError("physical_occurrence_id is not reproducible from fields")
        else:
            object.__setattr__(self, "physical_occurrence_id", expected)

    def _commitment(self) -> dict[str, JsonValue]:
        anchor: JsonValue = {}
        if self.source_anchor is not None:
            anchor = self.source_anchor.as_jsonable()
        return {
            "source_coordinate_id": self.source_coordinate_id,
            "source_revision_id": self.source_revision_id,
            "manifestation_id": self.manifestation_id,
            "source_anchor": anchor,
            "extraction_profile_id": self.extraction_profile_id,
            "construction_family": self.construction_family,
            "occurrence_discriminator": self.occurrence_discriminator,
        }

    def _compute_id(self) -> str:
        return leaf_hash("fi.source_revision_physical_occurrence.v1", self._commitment())

    def recompute_physical_occurrence_id(self) -> str:
        """Recompute the intrinsic occurrence identity from its fields."""

        return self._compute_id()

    @property
    def is_verified(self) -> bool:
        return self.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def crosswalk_observation_root(self) -> str:
        """Return the evidence root, never an intrinsic occurrence identity."""

        if self.crosswalk_observation is None:
            return ""
        return self.crosswalk_observation.observation_root

    def _evidence_commitment(self) -> dict[str, JsonValue]:
        structural: JsonValue = {}
        if self.structural_anchor is not None:
            structural = {
                "node_kind": self.structural_anchor.node_kind,
                "node_label": self.structural_anchor.node_label,
                "structural_hash": self.structural_anchor.structural_hash,
                "address_path": [
                    [kind, label]
                    for kind, label in self.structural_anchor.address_path
                ],
            }
        return {
            "physical_occurrence_id": self.physical_occurrence_id,
            "disposition": self.disposition.value,
            # Terminal context is retained evidence.  It must be committed so
            # a changed explanation cannot travel under an old evidence root;
            # it remains outside intrinsic physical identity.
            "detail": self.detail,
            "source_evidence_refs": list(self.source_evidence_refs),
            "source_xml_path": [
                [local_name, coordinate]
                for local_name, coordinate in self.source_xml_path
            ],
            "structural_anchor": structural,
            "crosswalk_observation": (
                self.crosswalk_observation.to_canonical_dict()
                if self.crosswalk_observation is not None
                else None
            ),
        }

    @property
    def evidence_root(self) -> str:
        """Commit crosswalk and terminal evidence without changing identity."""

        return leaf_hash(
            "fi.source_revision_physical_occurrence.evidence.v1",
            self._evidence_commitment(),
        )

    def verify_raw_bytes(self, raw_bytes: bytes) -> bool:
        """Re-derive the exact anchor commitment from the supplied bytes."""

        if type(raw_bytes) is not bytes or self.source_anchor is None:
            return False
        start = self.source_anchor.byte_offset
        end = start + self.source_anchor.byte_len
        if start < 0 or end > len(raw_bytes) or end <= start:
            return False
        actual = "sha256:" + hashlib.sha256(raw_bytes[start:end]).hexdigest()
        return actual == self.source_anchor.quote_hash


@dataclass(frozen=True, slots=True)
class FinlandSourceXmlPhysicalSpan:
    """Detached Expat span and section label before IR correspondence."""

    local_name: str
    label: str
    byte_offset: int
    byte_len: int
    xml_path: tuple[tuple[str, str], ...]

    def __post_init__(self) -> None:
        _require_nonblank(self.local_name, "local_name")
        if type(self.label) is not str:
            raise TypeError("label must be exactly str")
        if type(self.byte_offset) is not int or self.byte_offset < 0:
            raise ValueError("byte_offset must be a non-negative int")
        if type(self.byte_len) is not int or self.byte_len <= 0:
            raise ValueError("byte_len must be a positive int")
        if type(self.xml_path) is not tuple:
            raise TypeError("xml_path must be exactly tuple")


@dataclass(frozen=True, slots=True)
class FinlandSourcePhysicalOccurrenceProfile:
    """Opt-in Finland source profile for one parse-boundary crosswalk.

    The profile is source/evidence configuration, not a replay selector or
    permission to mutate state.  Label/discriminator pairs are tuples rather
    than a mapping so the profile has one canonical, immutable representation.
    """

    source_coordinate_id: str
    manifestation_id: str
    source_artifact_id: str
    extraction_profile_id: str
    construction_family: str
    target_labels: tuple[str, ...]
    occurrence_discriminators: tuple[tuple[str, str], ...]
    scope_rule_id: str = FINLAND_SOURCE_DEFAULT_SCOPE_RULE_ID

    def __post_init__(self) -> None:
        for name in (
            "source_coordinate_id",
            "manifestation_id",
            "source_artifact_id",
            "extraction_profile_id",
            "construction_family",
            "scope_rule_id",
        ):
            _require_nonblank(getattr(self, name), name)
        if type(self.target_labels) is not tuple or not self.target_labels:
            raise TypeError("target_labels must be a non-empty tuple")
        if len(self.target_labels) > FINLAND_SOURCE_MAX_CROSSWALK_TARGETS:
            raise FinlandSourceOccurrenceError(
                "source crosswalk target count exceeds the bounded "
                f"{FINLAND_SOURCE_MAX_CROSSWALK_TARGETS}-target profile"
            )
        if any(type(label) is not str or not label.strip() for label in self.target_labels):
            raise TypeError("target_labels must contain non-blank strings")
        target_keys = tuple(_source_label_key(label) for label in self.target_labels)
        if len(set(target_keys)) != len(target_keys):
            raise ValueError("target_labels must be distinct after source normalization")
        if type(self.occurrence_discriminators) is not tuple:
            raise TypeError("occurrence_discriminators must be exactly tuple")
        if len(self.occurrence_discriminators) > FINLAND_SOURCE_MAX_CROSSWALK_TARGETS:
            raise FinlandSourceOccurrenceError(
                "source crosswalk discriminator count exceeds the bounded "
                f"{FINLAND_SOURCE_MAX_CROSSWALK_TARGETS}-target profile"
            )
        pairs: list[tuple[str, str]] = []
        for index, pair in enumerate(self.occurrence_discriminators):
            if type(pair) is not tuple or len(pair) != 2:
                raise TypeError(
                    f"occurrence_discriminators[{index}] must be (label, discriminator)"
                )
            label, discriminator = pair
            if type(label) is not str or not label.strip():
                raise TypeError(f"occurrence_discriminators[{index}].label is invalid")
            if type(discriminator) is not str or not discriminator.strip():
                raise TypeError(
                    f"occurrence_discriminators[{index}].discriminator is invalid"
                )
            pairs.append((_source_label_key(label), discriminator))
        if tuple(key for key, _ in pairs) != target_keys:
            raise ValueError(
                "occurrence_discriminators must cover target_labels in canonical order"
            )

    @classmethod
    def try_create(
        cls,
        *,
        source_coordinate_id: str,
        manifestation_id: str,
        source_artifact_id: str,
        extraction_profile_id: str,
        construction_family: str,
        target_labels: tuple[str, ...],
        occurrence_discriminators: tuple[tuple[str, str], ...],
        scope_rule_id: str = FINLAND_SOURCE_DEFAULT_SCOPE_RULE_ID,
    ) -> FinlandSourcePhysicalOccurrenceProfileValidation:
        """Classify untrusted profile input without swallowing unrelated errors."""

        try:
            profile = cls(
                source_coordinate_id=source_coordinate_id,
                manifestation_id=manifestation_id,
                source_artifact_id=source_artifact_id,
                extraction_profile_id=extraction_profile_id,
                construction_family=construction_family,
                target_labels=target_labels,
                occurrence_discriminators=occurrence_discriminators,
                scope_rule_id=scope_rule_id,
            )
        except (TypeError, ValueError) as exc:
            return FinlandSourcePhysicalOccurrenceProfileValidation(
                profile=None,
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_PROFILE_INVALID,
                detail=str(exc),
            )
        return FinlandSourcePhysicalOccurrenceProfileValidation(
            profile=profile,
            disposition=FinlandPhysicalOccurrenceDisposition.VERIFIED,
            detail="",
        )

    def discriminator_for(self, label: str) -> str:
        key = _source_label_key(label)
        for configured_label, discriminator in self.occurrence_discriminators:
            if _source_label_key(configured_label) == key:
                return discriminator
        raise FinlandSourceOccurrenceError(
            f"no source occurrence discriminator is configured for label {label!r}"
        )


@dataclass(frozen=True, slots=True)
class FinlandSourcePhysicalOccurrenceProfileValidation:
    """Typed construction result for untrusted profile configuration."""

    profile: FinlandSourcePhysicalOccurrenceProfile | None
    disposition: FinlandPhysicalOccurrenceDisposition
    detail: str

    def __post_init__(self) -> None:
        if self.profile is not None and type(self.profile) is not FinlandSourcePhysicalOccurrenceProfile:
            raise TypeError("profile must be FinlandSourcePhysicalOccurrenceProfile or None")
        if not isinstance(self.disposition, FinlandPhysicalOccurrenceDisposition):
            raise TypeError("disposition must be FinlandPhysicalOccurrenceDisposition")
        if type(self.detail) is not str:
            raise TypeError("detail must be exactly str")
        if self.profile is None and self.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED:
            raise ValueError("a verified profile validation requires a profile")

    @property
    def is_valid(self) -> bool:
        return self.profile is not None and self.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED


@dataclass(frozen=True, slots=True)
class FinlandSourceFormulaOccurrenceProfile:
    """Fixed source-plane profile for one operative formula observation.

    The profile names the source proposition and construction vocabulary. The
    source revision, manifestation, coordinate, and byte span are derived only
    after the acquisition witness and parser-owned coordinate observation have
    been independently checked. This row is evidence-only and never carries a
    member effect, legal target, operation identity, or replay permission.
    """

    source_artifact_id: str

    extraction_profile_id: ClassVar[str] = FINLAND_SOURCE_FORMULA_EXTRACTION_PROFILE
    construction_family: ClassVar[str] = FINLAND_SOURCE_FORMULA_CONSTRUCTION_FAMILY
    occurrence_discriminator: ClassVar[str] = (
        FINLAND_SOURCE_FORMULA_OCCURRENCE_DISCRIMINATOR
    )
    expected_logical_kind: ClassVar[str] = LogicalKind.ACT_XML.value
    expected_source_role: ClassVar[str] = SourceRole.AMENDMENT.value
    expected_artifact_kind: ClassVar[str] = "amendment_xml"
    expected_media_type: ClassVar[str] = "application/xml"
    expected_selection_rule_id: ClassVar[str] = FINLAND_OPERATIVE_CLAUSE_SELECTION_RULE_ID

    def __post_init__(self) -> None:
        _require_nonblank(self.source_artifact_id, "source_artifact_id")


@dataclass(frozen=True, slots=True)
class _FormulaFailure:
    disposition: FinlandPhysicalOccurrenceDisposition
    detail: str

    def __post_init__(self) -> None:
        if not isinstance(self.disposition, FinlandPhysicalOccurrenceDisposition):
            raise TypeError("formula failure disposition is invalid")
        if type(self.detail) is not str or not self.detail.strip():
            raise ValueError("formula failure detail must be non-empty text")


@dataclass(frozen=True, slots=True)
class _FormulaWitnessBinding:
    source_record_id: str
    source_unit_id: str
    manifestation_id: str
    source_revision_id: str
    source_artifact_id: str
    record_leaf_hash: str

    def __post_init__(self) -> None:
        for field_name in (
            "source_record_id",
            "source_unit_id",
            "manifestation_id",
            "source_revision_id",
            "record_leaf_hash",
        ):
            _require_hash(getattr(self, field_name), field_name)
        _require_nonblank(self.source_artifact_id, "source_artifact_id")


@dataclass(frozen=True, slots=True)
class FinlandSourceFormulaOccurrenceAccount:
    """Total account for one requested operative formula source unit.

    A verified account contains one detached physical occurrence. A terminal
    may retain a source-keyed row when the witness metadata is closed, or may
    retain only this account when the metadata itself is not safely bindable.
    Both forms account for the one requested unit; neither form authorizes a
    legal mutation.
    """

    occurrence: FinlandSourceRevisionPhysicalOccurrence | None
    disposition: FinlandPhysicalOccurrenceDisposition
    coverage: FinlandSourceCoordinateCoverage
    source_witness_record_leaf_hash: str | None
    coordinate_observation_root: str | None
    detail: str
    evidence_root: str = field(init=False)

    def __post_init__(self) -> None:
        if self.occurrence is not None and type(self.occurrence) is not FinlandSourceRevisionPhysicalOccurrence:
            raise TypeError("occurrence must be FinlandSourceRevisionPhysicalOccurrence or None")
        if not isinstance(self.disposition, FinlandPhysicalOccurrenceDisposition):
            raise TypeError("disposition must be FinlandPhysicalOccurrenceDisposition")
        if type(self.coverage) is not FinlandSourceCoordinateCoverage:
            raise TypeError("coverage must be FinlandSourceCoordinateCoverage")
        if type(self.detail) is not str or not self.detail.strip() or len(self.detail) > 400:
            raise ValueError("detail must be non-empty text of at most 400 characters")
        for name in ("source_witness_record_leaf_hash", "coordinate_observation_root"):
            value = getattr(self, name)
            if value is not None:
                _require_hash(value, name)
        if self.occurrence is not None and self.occurrence.disposition is not self.disposition:
            raise ValueError("account disposition must match its retained occurrence")
        if self.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED:
            if (
                self.occurrence is None
                or not self.occurrence.is_verified
                or self.occurrence.source_anchor is None
                or self.source_witness_record_leaf_hash is None
                or self.coordinate_observation_root is None
                or self.coverage != FinlandSourceCoordinateCoverage(1, 1, 0)
            ):
                raise ValueError("verified formula account must own its physical occurrence")
        elif self.coverage != FinlandSourceCoordinateCoverage(1, 0, 1):
            raise ValueError("formula terminal account must retain one residual unit")
        object.__setattr__(self, "evidence_root", self._compute_evidence_root())

    def _compute_evidence_root(self) -> str:
        return leaf_hash(
            "fi.source_formula_occurrence_account.v1",
            {
                "occurrence_evidence_root": (
                    self.occurrence.evidence_root if self.occurrence is not None else None
                ),
                "disposition": self.disposition.value,
                "coverage": {
                    "total": self.coverage.total,
                    "owned": self.coverage.owned,
                    "residual": self.coverage.residual,
                    "benign": self.coverage.benign,
                    "violation": self.coverage.violation,
                },
                "source_witness_record_leaf_hash": self.source_witness_record_leaf_hash,
                "coordinate_observation_root": self.coordinate_observation_root,
                "detail": self.detail,
            },
        )

    def recompute_evidence_root(self) -> str:
        """Recompute the account root from current detached evidence."""

        return self._compute_evidence_root()

    @property
    def authorizes_mutation(self) -> bool:
        return False

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.fi.source_formula_occurrence_account.v1",
            "occurrence": (
                {
                    "physical_occurrence_id": self.occurrence.physical_occurrence_id,
                    "evidence": self.occurrence._evidence_commitment(),
                }
                if self.occurrence is not None
                else None
            ),
            "disposition": self.disposition.value,
            "coverage": {
                "total": self.coverage.total,
                "owned": self.coverage.owned,
                "residual": self.coverage.residual,
                "benign": self.coverage.benign,
                "violation": self.coverage.violation,
            },
            "source_witness_record_leaf_hash": self.source_witness_record_leaf_hash,
            "coordinate_observation_root": self.coordinate_observation_root,
            "detail": self.detail,
            "evidence_root": self.evidence_root,
        }


@dataclass(frozen=True, slots=True)
class _CrosswalkNodeObservation:
    """Transient parser observation; never retained in a context or sidecar."""

    label: str
    node: IRNode
    parser_structural_path: tuple[tuple[str, str], ...]
    source_xml_path: tuple[tuple[str, str], ...]


@dataclass(slots=True)
class FinlandSourceCrosswalkSink:
    """Synchronize bounded Expat spans with parser-owned IR nodes.

    Expat and lxml consume the same original bytes during one context
    construction.  The sink retains immutable IR references only until
    ``finalize``; no lxml element or Python object identity enters the output.
    """

    raw_bytes: bytes
    profile: FinlandSourcePhysicalOccurrenceProfile
    spans: tuple[FinlandSourceXmlPhysicalSpan, ...] = field(init=False)
    scan_error: str = field(init=False, default="")
    resource_limit_detail: str = field(init=False, default="")
    _nodes: list[_CrosswalkNodeObservation] = field(default_factory=list, init=False)

    def __post_init__(self) -> None:
        if type(self.raw_bytes) is not bytes:
            raise TypeError("raw_bytes must be exactly bytes")
        if type(self.profile) is not FinlandSourcePhysicalOccurrenceProfile:
            raise TypeError("profile must be FinlandSourcePhysicalOccurrenceProfile")
        try:
            self.spans = extract_xml_physical_spans(
                self.raw_bytes,
                labels=self.profile.target_labels,
            )
        except FinlandSourceOccurrenceError as exc:
            self.spans = ()
            self.scan_error = str(exc)

    def observe_node(
        self,
        *,
        source_local_name: str,
        source_label: str,
        node: IRNode,
        parser_structural_path: tuple[tuple[str, str], ...],
        source_xml_path: tuple[tuple[str, str], ...],
    ) -> None:
        """Record one parser-owned target node before normalization."""

        if source_local_name != "section":
            return
        if _source_label_key(source_label) not in {
            _source_label_key(label) for label in self.profile.target_labels
        }:
            return
        if type(node) is not IRNode:
            raise TypeError("crosswalk node must be exactly IRNode")
        if len(self._nodes) >= FINLAND_SOURCE_MAX_CROSSWALK_NODES:
            self.resource_limit_detail = (
                "source/IR crosswalk exceeds the bounded "
                f"{FINLAND_SOURCE_MAX_CROSSWALK_NODES}-node count"
            )
            return
        self._nodes.append(
            _CrosswalkNodeObservation(
                label=source_label,
                node=node,
                parser_structural_path=tuple(parser_structural_path),
                source_xml_path=tuple(source_xml_path),
            )
        )

    def finalize(self, normalized_ir: IRNode) -> tuple[FinlandSourceRevisionPhysicalOccurrence, ...]:
        """Detach verified rows, retaining typed terminals for every target."""

        if type(normalized_ir) is not IRNode:
            raise TypeError("normalized_ir must be exactly IRNode")
        revision_id = "sha256:" + hashlib.sha256(self.raw_bytes).hexdigest()
        if self.resource_limit_detail:
            return tuple(
                _terminal_occurrence(
                    profile=self.profile,
                    revision_id=revision_id,
                    label=label,
                    disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_RESOURCE_LIMIT,
                    detail=self.resource_limit_detail,
                )
                for label in self.profile.target_labels
            )
        spans_by_label: dict[str, list[FinlandSourceXmlPhysicalSpan]] = {}
        for span in self.spans:
            spans_by_label.setdefault(_source_label_key(span.label), []).append(span)
        nodes_by_label: dict[str, list[_CrosswalkNodeObservation]] = {}
        for node in self._nodes:
            nodes_by_label.setdefault(_source_label_key(node.label), []).append(node)

        rows: list[FinlandSourceRevisionPhysicalOccurrence] = []
        for configured_label in self.profile.target_labels:
            label_key = _source_label_key(configured_label)
            spans = (spans_by_label[label_key] if label_key in spans_by_label else [])
            nodes = (nodes_by_label[label_key] if label_key in nodes_by_label else [])
            if self.scan_error:
                rows.append(
                    _terminal_occurrence(
                        profile=self.profile,
                        revision_id=revision_id,
                        label=configured_label,
                        disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_REVISION_UNAVAILABLE,
                        detail=self.scan_error,
                    )
                )
                continue
            scope_problems = tuple(
                (span, _source_span_scope_detail(span, self.profile))
                for span in spans
            )
            unsupported_scope = tuple(
                (span, detail)
                for span, detail in scope_problems
                if detail is not None
            )
            if unsupported_scope:
                rows.extend(
                    _occurrence_for_span(
                        raw_bytes=self.raw_bytes,
                        profile=self.profile,
                        revision_id=revision_id,
                        label=configured_label,
                        span=span,
                        disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD,
                        detail=detail or "source scope is not proven",
                    )
                    for span, detail in unsupported_scope
                )
                continue
            if len(spans) != 1:
                disposition = (
                    FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE
                    if not spans
                    else FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_AMBIGUOUS
                )
                detail = (
                    "no physical source span matched the requested label"
                    if not spans
                    else "multiple physical source spans matched the requested label"
                )
                rows.extend(
                    _occurrences_for_spans(
                        raw_bytes=self.raw_bytes,
                        profile=self.profile,
                        revision_id=revision_id,
                        label=configured_label,
                        spans=spans,
                        disposition=disposition,
                        detail=detail,
                    )
                )
                if not spans:
                    rows.append(
                        _terminal_occurrence(
                            profile=self.profile,
                            revision_id=revision_id,
                            label=configured_label,
                            disposition=disposition,
                            detail=detail,
                        )
                    )
                continue
            span = spans[0]
            if len(nodes) != 1:
                rows.append(
                    _occurrence_for_span(
                        raw_bytes=self.raw_bytes,
                        profile=self.profile,
                        revision_id=revision_id,
                        label=configured_label,
                        span=span,
                        disposition=(
                            FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_CROSSWALK_MISSING
                            if not nodes
                            else FinlandPhysicalOccurrenceDisposition.NOT_ONE_TO_ONE
                        ),
                        detail=(
                            "no parser-owned IR node matched the source span"
                            if not nodes
                            else "multiple parser-owned IR nodes matched the source span"
                        ),
                    )
                )
                continue
            node = nodes[0].node
            if nodes[0].source_xml_path != span.xml_path:
                rows.append(
                    _occurrence_for_span(
                        raw_bytes=self.raw_bytes,
                        profile=self.profile,
                        revision_id=revision_id,
                        label=configured_label,
                        span=span,
                        disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_CROSSWALK_MISSING,
                        detail="source and semantic parser element coordinates disagree",
                    )
                )
                continue
            paths = _paths_for_object(normalized_ir, node)
            if len(paths) != 1:
                rows.append(
                    _occurrence_for_span(
                        raw_bytes=self.raw_bytes,
                        profile=self.profile,
                        revision_id=revision_id,
                        label=configured_label,
                        span=span,
                        disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_CROSSWALK_MISSING,
                        detail=(
                            "the parser-owned node was rebuilt, moved, or merged during normalization"
                        ),
                    )
                )
                continue
            parser_path = nodes[0].parser_structural_path
            final_path = paths[0]
            if parser_path and final_path[-len(parser_path) :] != parser_path:
                rows.append(
                    _occurrence_for_span(
                        raw_bytes=self.raw_bytes,
                        profile=self.profile,
                        revision_id=revision_id,
                        label=configured_label,
                        span=span,
                        disposition=FinlandPhysicalOccurrenceDisposition.CONTRADICTION,
                        detail="parser and normalized IR structural paths disagree",
                    )
                )
                continue
            rows.append(
                _occurrence_for_span(
                    raw_bytes=self.raw_bytes,
                    profile=self.profile,
                    revision_id=revision_id,
                    label=configured_label,
                    span=span,
                    structural_anchor=FinlandSourceStructuralAnchor.from_node(
                        node,
                        address_path=paths[0],
                    ),
                    disposition=FinlandPhysicalOccurrenceDisposition.VERIFIED,
                    detail="",
                )
            )
        return tuple(rows)


def _paths_for_object(root: IRNode, target: IRNode) -> tuple[tuple[tuple[str, str], ...], ...]:
    paths: list[tuple[tuple[str, str], ...]] = []

    def walk(node: IRNode, path: tuple[tuple[str, str], ...]) -> None:
        current_path = path if str(node.kind) == "body" else path + ((str(node.kind), node.label or ""),)
        if node is target:
            paths.append(current_path)
        for child in node.children:
            walk(child, current_path)

    walk(root, ())
    return tuple(paths)


def _source_span_scope_detail(
    span: FinlandSourceXmlPhysicalSpan,
    profile: FinlandSourcePhysicalOccurrenceProfile,
) -> str | None:
    """Return a typed scope problem for a span outside the bounded body rule."""

    if profile.scope_rule_id != FINLAND_SOURCE_DEFAULT_SCOPE_RULE_ID:
        return f"unsupported source body scope rule {profile.scope_rule_id!r}"
    local_names = tuple(local_name for local_name, _ in span.xml_path)
    try:
        body_index = local_names.index("body")
    except ValueError:
        return "physical section is outside the source body"
    suffix = local_names[body_index + 1 : -1]
    if any(
        local_name in {"appendix", "annex", "schedule", "attachments", "conclusions"}
        for local_name in suffix
    ):
        return "physical section is inside a supplement or attachment compartment"
    if suffix not in {(), ("hcontainer",)}:
        return "physical section is below an unproven generic source wrapper"
    return None


def _occurrence_for_span(
    *,
    raw_bytes: bytes,
    profile: FinlandSourcePhysicalOccurrenceProfile,
    revision_id: str,
    label: str,
    span: FinlandSourceXmlPhysicalSpan,
    disposition: FinlandPhysicalOccurrenceDisposition,
    detail: str,
    structural_anchor: FinlandSourceStructuralAnchor | None = None,
) -> FinlandSourceRevisionPhysicalOccurrence:
    start = span.byte_offset
    end = start + span.byte_len
    source_anchor: SourceAnchor | None = None
    if 0 <= start < end <= len(raw_bytes):
        source_anchor = SourceAnchor(
            source_artifact_id=profile.source_artifact_id,
            byte_offset=start,
            byte_len=span.byte_len,
            quote_hash="sha256:" + hashlib.sha256(raw_bytes[start:end]).hexdigest(),
        )
    occurrence = FinlandSourceRevisionPhysicalOccurrence(
        source_coordinate_id=profile.source_coordinate_id,
        source_revision_id=revision_id,
        manifestation_id=profile.manifestation_id,
        source_anchor=source_anchor,
        structural_anchor=structural_anchor,
        extraction_profile_id=profile.extraction_profile_id,
        construction_family=profile.construction_family,
        occurrence_discriminator=profile.discriminator_for(label),
        disposition=disposition,
        source_xml_path=span.xml_path,
        detail=detail,
    )
    if structural_anchor is None or disposition is not FinlandPhysicalOccurrenceDisposition.VERIFIED:
        return occurrence
    return replace(
        occurrence,
        crosswalk_observation=FinlandSourceCrosswalkObservation(
            source_revision_id=revision_id,
            source_xml_path=span.xml_path,
            semantic_ir_path=structural_anchor.address_path,
            semantic_ir_hash=structural_anchor.structural_hash,
            scope_rule_id=profile.scope_rule_id,
        ),
    )


def _occurrences_for_spans(
    *,
    raw_bytes: bytes,
    profile: FinlandSourcePhysicalOccurrenceProfile,
    revision_id: str,
    label: str,
    spans: Iterable[FinlandSourceXmlPhysicalSpan],
    disposition: FinlandPhysicalOccurrenceDisposition,
    detail: str,
) -> tuple[FinlandSourceRevisionPhysicalOccurrence, ...]:
    return tuple(
        _occurrence_for_span(
            raw_bytes=raw_bytes,
            profile=profile,
            revision_id=revision_id,
            label=label,
            span=span,
            disposition=disposition,
            detail=detail,
        )
        for span in spans
    )


def _terminal_occurrence(
    *,
    profile: FinlandSourcePhysicalOccurrenceProfile,
    revision_id: str,
    label: str,
    disposition: FinlandPhysicalOccurrenceDisposition,
    detail: str,
) -> FinlandSourceRevisionPhysicalOccurrence:
    return FinlandSourceRevisionPhysicalOccurrence(
        source_coordinate_id=profile.source_coordinate_id,
        source_revision_id=revision_id,
        manifestation_id=profile.manifestation_id,
        source_anchor=None,
        structural_anchor=None,
        extraction_profile_id=profile.extraction_profile_id,
        construction_family=profile.construction_family,
        occurrence_discriminator=profile.discriminator_for(label),
        disposition=disposition,
        detail=detail,
    )


def _source_enum_text(value: object, field_name: str) -> str:
    if isinstance(value, Enum):
        value = value.value
    if type(value) is not str or not value:
        raise TypeError(f"{field_name} must be an enum value or non-empty string")
    return value


def _valid_hash_ref(value: object, field_name: str = "evidence_ref") -> str | None:
    if type(value) is not str:
        return None
    try:
        return _require_hash(value, field_name)
    except (TypeError, ValueError):
        return None


def _formula_account(
    *,
    occurrence: FinlandSourceRevisionPhysicalOccurrence | None,
    failure: _FormulaFailure,
    source_witness_record_leaf_hash: str | None,
    coordinate_observation_root: str | None,
) -> FinlandSourceFormulaOccurrenceAccount:
    return FinlandSourceFormulaOccurrenceAccount(
        occurrence=occurrence,
        disposition=failure.disposition,
        coverage=FinlandSourceCoordinateCoverage(1, 0, 1),
        source_witness_record_leaf_hash=source_witness_record_leaf_hash,
        coordinate_observation_root=coordinate_observation_root,
        detail=failure.detail[:400],
    )


def build_finland_source_formula_occurrence_terminal_account(
    *,
    disposition: FinlandPhysicalOccurrenceDisposition,
    detail: str,
    source_witness_record_leaf_hash: str | None = None,
    coordinate_observation_root: str | None = None,
) -> FinlandSourceFormulaOccurrenceAccount:
    """Build one residual account before a physical row can be verified.

    This constructor is intentionally incapable of manufacturing a verified
    occurrence.  It is the typed terminal seam for acquisition/process
    callers that have one requested source unit but no independently checked
    byte span yet.
    """

    if not isinstance(disposition, FinlandPhysicalOccurrenceDisposition):
        raise TypeError("disposition must be FinlandPhysicalOccurrenceDisposition")
    if disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED:
        raise ValueError("a terminal source formula account cannot be verified")
    if type(detail) is not str or not detail.strip():
        raise ValueError("terminal source formula account requires non-empty detail")
    return FinlandSourceFormulaOccurrenceAccount(
        occurrence=None,
        disposition=disposition,
        coverage=FinlandSourceCoordinateCoverage(1, 0, 1),
        source_witness_record_leaf_hash=source_witness_record_leaf_hash,
        coordinate_observation_root=coordinate_observation_root,
        detail=detail[:400],
    )


def _formula_terminal_occurrence(
    *,
    profile: FinlandSourceFormulaOccurrenceProfile,
    binding: _FormulaWitnessBinding,
    disposition: FinlandPhysicalOccurrenceDisposition,
    detail: str,
    source_evidence_refs: tuple[str, ...],
) -> FinlandSourceRevisionPhysicalOccurrence:
    return FinlandSourceRevisionPhysicalOccurrence(
        source_coordinate_id=binding.source_unit_id,
        source_revision_id=binding.source_revision_id,
        manifestation_id=binding.manifestation_id,
        source_anchor=None,
        structural_anchor=None,
        extraction_profile_id=profile.extraction_profile_id,
        construction_family=profile.construction_family,
        occurrence_discriminator=profile.occurrence_discriminator,
        disposition=disposition,
        source_evidence_refs=source_evidence_refs,
        detail=detail[:400],
        source_xml_path=(),
        crosswalk_observation=None,
    )


def _formula_witness_failure(
    *,
    profile: FinlandSourceFormulaOccurrenceProfile,
    source_witness: SourceWitnessRecord,
    raw_bytes: bytes | None,
) -> tuple[_FormulaWitnessBinding | None, _FormulaFailure | None]:
    try:
        recomputed_residuals = source_witness.recompute_residuals()
        recomputed_leaf = source_witness.recompute_leaf_hash()
    except (AttributeError, TypeError, ValueError) as error:
        return None, _FormulaFailure(
            FinlandPhysicalOccurrenceDisposition.SOURCE_WITNESS_TAMPERED,
            f"source witness cannot be recomputed: {type(error).__name__}",
        )
    if (
        recomputed_residuals != source_witness.residuals
        or recomputed_leaf != source_witness.record_leaf_hash
    ):
        return None, _FormulaFailure(
            FinlandPhysicalOccurrenceDisposition.SOURCE_WITNESS_TAMPERED,
            "source witness live fields disagree with its stored evidence",
        )
    if recomputed_residuals:
        return None, _FormulaFailure(
            FinlandPhysicalOccurrenceDisposition.SOURCE_WITNESS_RESIDUAL,
            "source witness carries blocking source-link residuals",
        )

    try:
        record = source_witness.source_record
        unit = source_witness.source_unit
        manifestation = source_witness.manifestation
        if (
            type(record) is not SourceRecord
            or type(unit) is not SourceUnit
            or type(manifestation) is not SourceManifestation
        ):
            raise TypeError("source witness contains an unexpected source carrier")
        source_record_id = record.source_record_id()
        source_unit_id = unit.source_unit_id()
        manifestation_id = manifestation.manifestation_id()
        _require_hash(source_record_id, "source_record_id")
        _require_hash(source_unit_id, "source_unit_id")
        _require_hash(manifestation_id, "manifestation_id")
        _require_hash(manifestation.raw_witness_hash, "raw_witness_hash")
        source_locator = unit.source_locator
        source_artifact_id = source_locator.source_id
        _require_nonblank(source_artifact_id, "source_artifact_id")
        _require_hash(source_locator.quote_hash, "source_locator.quote_hash")
    except (AttributeError, TypeError, ValueError) as error:
        return None, _FormulaFailure(
            FinlandPhysicalOccurrenceDisposition.SOURCE_WITNESS_TAMPERED,
            f"source witness carrier fields are malformed: {type(error).__name__}",
        )

    try:
        logical_kind = _source_enum_text(record.logical_kind, "source_record.logical_kind")
        source_role = _source_enum_text(unit.source_role, "source_unit.source_role")
        availability = _source_enum_text(
            manifestation.availability,
            "source_manifestation.availability",
        )
    except TypeError as error:
        return None, _FormulaFailure(
            FinlandPhysicalOccurrenceDisposition.SOURCE_WITNESS_TAMPERED,
            str(error),
        )
    try:
        source_locator_jurisdiction = source_locator.jurisdiction
    except AttributeError:
        source_locator_jurisdiction = ""
    if (
        record.jurisdiction != "fi"
        or logical_kind != profile.expected_logical_kind
        or record.logical_key != profile.source_artifact_id
        or unit.work_id != profile.source_artifact_id
        or source_role != profile.expected_source_role
        or source_artifact_id != profile.source_artifact_id
        or source_locator_jurisdiction != "fi"
        or source_locator.artifact_kind != profile.expected_artifact_kind
        or unit.source_record_id != source_record_id
        or unit.manifestation_id != manifestation_id
        or manifestation.source_record_id != source_record_id
    ):
        return None, _FormulaFailure(
            FinlandPhysicalOccurrenceDisposition.SOURCE_MANIFESTATION_MISMATCH,
            "source record, unit, manifestation, or artifact binding is not the requested FI source",
        )
    if manifestation.media_type != profile.expected_media_type:
        return None, _FormulaFailure(
            FinlandPhysicalOccurrenceDisposition.SOURCE_MANIFESTATION_MISMATCH,
            "source manifestation media type is not the bounded XML source type",
        )
    if availability != Availability.AVAILABLE_IN_BUNDLE.value:
        return None, _FormulaFailure(
            FinlandPhysicalOccurrenceDisposition.SOURCE_MANIFESTATION_MISMATCH,
            "source manifestation is not available from the retained source bundle",
        )
    if source_locator.byte_span is not None:
        return None, _FormulaFailure(
            FinlandPhysicalOccurrenceDisposition.SOURCE_MANIFESTATION_MISMATCH,
            "source unit locator is not a whole-artifact witness",
        )
    try:
        source_revision_id = manifestation.raw_witness_hash
        binding = _FormulaWitnessBinding(
            source_record_id=source_record_id,
            source_unit_id=source_unit_id,
            manifestation_id=manifestation_id,
            source_revision_id=source_revision_id,
            source_artifact_id=source_artifact_id,
            record_leaf_hash=source_witness.record_leaf_hash,
        )
    except (TypeError, ValueError) as error:
        return None, _FormulaFailure(
            FinlandPhysicalOccurrenceDisposition.SOURCE_WITNESS_TAMPERED,
            f"source witness binding is not hash-closed: {type(error).__name__}",
        )
    if raw_bytes is None:
        return (
            binding,
            _FormulaFailure(
                FinlandPhysicalOccurrenceDisposition.SOURCE_REVISION_UNAVAILABLE,
                "the source manifestation has no corresponding acquired bytes",
            ),
        )
    if type(raw_bytes) is not bytes:
        return binding, _FormulaFailure(
            FinlandPhysicalOccurrenceDisposition.SOURCE_WITNESS_TAMPERED,
            "source revision bytes are not a detached bytes value",
        )
    if len(raw_bytes) > FINLAND_SOURCE_MAX_BYTES:
        return binding, _FormulaFailure(
            FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_RESOURCE_LIMIT,
            f"source bytes exceed the bounded {FINLAND_SOURCE_MAX_BYTES}-byte limit",
        )
    actual_revision_id = "sha256:" + hashlib.sha256(raw_bytes).hexdigest()
    if actual_revision_id != manifestation.raw_witness_hash:
        return binding, _FormulaFailure(
            FinlandPhysicalOccurrenceDisposition.SOURCE_REVISION_DIGEST_MISMATCH,
            "source manifestation digest does not match the supplied source bytes",
        )
    if manifestation.locator.byte_count != len(raw_bytes):
        return binding, _FormulaFailure(
            FinlandPhysicalOccurrenceDisposition.SOURCE_MANIFESTATION_MISMATCH,
            "source manifestation byte count does not match the supplied source bytes",
        )
    try:
        expected_locator_quote_hash = canonical_text_hash(unit.canonical_text)
    except (TypeError, ValueError) as error:
        return binding, _FormulaFailure(
            FinlandPhysicalOccurrenceDisposition.SOURCE_WITNESS_TAMPERED,
            f"source unit canonical text cannot be committed: {type(error).__name__}",
        )
    if source_locator.quote_hash != expected_locator_quote_hash:
        return binding, _FormulaFailure(
            FinlandPhysicalOccurrenceDisposition.SOURCE_MANIFESTATION_MISMATCH,
            "source locator quote does not match the source unit canonical text",
        )
    return binding, None


def _formula_coordinate_failure(
    *,
    profile: FinlandSourceFormulaOccurrenceProfile,
    binding: _FormulaWitnessBinding,
    observation: FinlandSourceCoordinateObservation,
    raw_bytes: bytes | None,
) -> tuple[str | None, str | None, _FormulaFailure | None]:
    """Validate coordinate roots and source bindings without deriving meaning."""

    try:
        outer_root = observation.evidence_root
        if observation.recompute_evidence_root() != outer_root:
            return None, None, _FormulaFailure(
                FinlandPhysicalOccurrenceDisposition.SOURCE_COORDINATE_TAMPERED,
                "coordinate observation root is stale or not reproducible",
            )
        if observation.observation_status is not FinlandSourceCoordinateStatus.VERIFIED:
            withheld_disposition = FinlandPhysicalOccurrenceDisposition.SOURCE_COORDINATE_WITHHELD
            terminal_codes = {terminal.code for terminal in observation.terminals}
            if terminal_codes & {
                FinlandSourceCoordinateTerminalCode.FORMULA_CONTEXT_AMBIGUOUS,
                FinlandSourceCoordinateTerminalCode.NORMALIZATION_AMBIGUOUS,
            }:
                withheld_disposition = FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_COLLISION
            elif FinlandSourceCoordinateTerminalCode.XML_RESOURCE_LIMIT in terminal_codes:
                withheld_disposition = FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_RESOURCE_LIMIT
            elif terminal_codes & {
                FinlandSourceCoordinateTerminalCode.EXPRESSION_SPAN_MISMATCH,
                FinlandSourceCoordinateTerminalCode.MEMBER_SPAN_MISMATCH,
                FinlandSourceCoordinateTerminalCode.SOURCE_SPAN_MISMATCH,
                FinlandSourceCoordinateTerminalCode.NORMALIZATION_NONREVERSIBLE,
            }:
                withheld_disposition = FinlandPhysicalOccurrenceDisposition.CONTRADICTION
            return outer_root, None, _FormulaFailure(
                withheld_disposition,
                "source coordinate observation is withheld",
            )
        provenance = observation.provenance
        if provenance is None or observation.terminals:
            return None, None, _FormulaFailure(
                FinlandPhysicalOccurrenceDisposition.SOURCE_COORDINATE_TAMPERED,
                "verified coordinate observation is not terminal-free",
            )
        if observation.coverage != FinlandSourceCoordinateCoverage(1, 1, 0):
            return None, None, _FormulaFailure(
                FinlandPhysicalOccurrenceDisposition.SOURCE_COORDINATE_TAMPERED,
                "verified coordinate observation has non-closed coverage",
            )
        if provenance.recompute_evidence_root() != provenance.evidence_root:
            return None, None, _FormulaFailure(
                FinlandPhysicalOccurrenceDisposition.SOURCE_COORDINATE_TAMPERED,
                "coordinate provenance root is stale or not reproducible",
            )
        if provenance.authorizes_mutation:
            return None, None, _FormulaFailure(
                FinlandPhysicalOccurrenceDisposition.SOURCE_COORDINATE_TAMPERED,
                "coordinate provenance is marked as mutation-authorizing",
            )
        if (
            provenance.selection_rule_id != profile.expected_selection_rule_id
            or _source_enum_text(provenance.formula_role, "formula_role")
            != "enacting_clause"
            or _source_enum_text(provenance.source_relation, "source_relation")
            != "selected_formula_substitutions_block"
        ):
            return None, None, _FormulaFailure(
                FinlandPhysicalOccurrenceDisposition.SOURCE_COORDINATE_TAMPERED,
                "coordinate provenance does not describe the selected operative formula",
            )
        expected_ids = {
            "source_record_id": binding.source_record_id,
            "source_unit_id": binding.source_unit_id,
            "manifestation_id": binding.manifestation_id,
            "source_revision_id": binding.source_revision_id,
            "source_artifact_id": profile.source_artifact_id,
        }
        for field_name, expected in expected_ids.items():
            if getattr(provenance, field_name) != expected:
                return None, None, _FormulaFailure(
                    FinlandPhysicalOccurrenceDisposition.SOURCE_COORDINATE_TAMPERED,
                    f"coordinate {field_name} does not bind the source witness",
                )
        expression_span = provenance.expression_source_byte_span_contiguous
        if expression_span is None:
            return outer_root, provenance.evidence_root, _FormulaFailure(
                FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE,
                "operative formula coordinates are non-contiguous",
            )
        start, end = expression_span
        if start < 0 or end <= start:
            return None, None, _FormulaFailure(
                FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_OUT_OF_RANGE,
                "operative formula coordinates are not a non-empty interval",
            )
        if raw_bytes is not None and end > len(raw_bytes):
            return None, None, _FormulaFailure(
                FinlandPhysicalOccurrenceDisposition.SOURCE_COORDINATE_TAMPERED,
                "operative formula coordinates exceed the source revision",
            )
        return outer_root, provenance.evidence_root, None
    except (AttributeError, TypeError, ValueError) as error:
        return None, None, _FormulaFailure(
            FinlandPhysicalOccurrenceDisposition.SOURCE_COORDINATE_TAMPERED,
            f"coordinate observation cannot be validated: {type(error).__name__}",
        )


def _formula_coordinate_revalidation_failure(
    *,
    profile: FinlandSourceFormulaOccurrenceProfile,
    source_witness: SourceWitnessRecord,
    raw_bytes: bytes,
    selection: FinlandOperativeClauseSelection,
    parser_evidence: ClauseParserEvidenceTape,
    source_expression_population: SourceExpressionPopulation,
    observation: FinlandSourceCoordinateObservation,
) -> _FormulaFailure | None:
    """Re-run the coordinate producer and reject detached-object re-rooting.

    The coordinate observation is a detached evidence value, not a trust root.
    Recomputing its hash only proves self-consistency of the submitted object;
    the retained producer inputs are the validation authority for this source
    adapter. They are consumed here for equality checking and never retained in
    the physical occurrence.
    """

    try:
        rebuilt = build_finland_source_coordinate_provenance(
            raw_bytes=raw_bytes,
            statute_id=profile.source_artifact_id,
            source_witness=source_witness,
            selection=selection,
            parser_evidence=parser_evidence,
            source_expression_population=source_expression_population,
        )
    except (AttributeError, TypeError, ValueError) as error:
        return _FormulaFailure(
            FinlandPhysicalOccurrenceDisposition.SOURCE_COORDINATE_TAMPERED,
            f"coordinate producer inputs cannot be revalidated: {type(error).__name__}",
        )
    if rebuilt != observation:
        return _FormulaFailure(
            FinlandPhysicalOccurrenceDisposition.SOURCE_COORDINATE_TAMPERED,
            "coordinate observation differs from its producer-owned revalidation",
        )
    return None


def build_finland_source_formula_occurrence(
    *,
    profile: FinlandSourceFormulaOccurrenceProfile,
    source_witness: SourceWitnessRecord,
    coordinate_observation: FinlandSourceCoordinateObservation,
    raw_bytes: bytes | None,
    selection: FinlandOperativeClauseSelection,
    parser_evidence: ClauseParserEvidenceTape,
    source_expression_population: SourceExpressionPopulation,
) -> FinlandSourceFormulaOccurrenceAccount:
    """Build one detached physical row from checked source-plane evidence.

    This is deliberately downstream of acquisition and coordinate production.
    It does not search source text, parse XML, inspect payload crosswalks, or
    infer member effects. If the witness metadata cannot safely supply stable
    source IDs, the result is an account-only terminal rather than a fabricated
    occurrence row.
    """

    if type(profile) is not FinlandSourceFormulaOccurrenceProfile:
        raise TypeError("profile must be FinlandSourceFormulaOccurrenceProfile")
    if type(source_witness) is not SourceWitnessRecord:
        raise TypeError("source_witness must be SourceWitnessRecord")
    if type(coordinate_observation) is not FinlandSourceCoordinateObservation:
        raise TypeError(
            "coordinate_observation must be FinlandSourceCoordinateObservation"
        )
    if type(selection) is not FinlandOperativeClauseSelection:
        raise TypeError("selection must be FinlandOperativeClauseSelection")
    if type(parser_evidence) is not ClauseParserEvidenceTape:
        raise TypeError("parser_evidence must be ClauseParserEvidenceTape")
    if type(source_expression_population) is not SourceExpressionPopulation:
        raise TypeError(
            "source_expression_population must be SourceExpressionPopulation"
        )
    binding, witness_failure = _formula_witness_failure(
        profile=profile,
        source_witness=source_witness,
        raw_bytes=raw_bytes,
    )
    if binding is None:
        if witness_failure is None:
            raise AssertionError("witness validation returned no binding or failure")
        return _formula_account(
            occurrence=None,
            failure=witness_failure,
            source_witness_record_leaf_hash=None,
            coordinate_observation_root=None,
        )
    coordinate_root, provenance_root, coordinate_failure = _formula_coordinate_failure(
        profile=profile,
        binding=binding,
        observation=coordinate_observation,
        raw_bytes=raw_bytes,
    )
    evidence_refs = tuple(
        value
        for value in (binding.record_leaf_hash, coordinate_root, provenance_root)
        if value is not None
    )
    failure = coordinate_failure or witness_failure
    if failure is None and type(raw_bytes) is bytes:
        failure = _formula_coordinate_revalidation_failure(
            profile=profile,
            source_witness=source_witness,
            raw_bytes=raw_bytes,
            selection=selection,
            parser_evidence=parser_evidence,
            source_expression_population=source_expression_population,
            observation=coordinate_observation,
        )
    if failure is not None:
        occurrence = _formula_terminal_occurrence(
            profile=profile,
            binding=binding,
            disposition=failure.disposition,
            detail=failure.detail,
            source_evidence_refs=evidence_refs,
        )
        return _formula_account(
            occurrence=occurrence,
            failure=failure,
            source_witness_record_leaf_hash=binding.record_leaf_hash,
            coordinate_observation_root=coordinate_root,
        )
    if type(raw_bytes) is not bytes:
        raise AssertionError("invariant violated: type(raw_bytes) is bytes")
    if coordinate_observation.provenance is None:
        raise AssertionError("invariant violated: coordinate_observation.provenance is not None")
    expression_span = coordinate_observation.provenance.expression_source_byte_span_contiguous
    if expression_span is None:
        raise AssertionError("invariant violated: expression_span is not None")
    start, end = expression_span
    if end > len(raw_bytes):
        failure = _FormulaFailure(
            FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_OUT_OF_RANGE,
            "operative formula coordinates exceed the source revision",
        )
        occurrence = _formula_terminal_occurrence(
            profile=profile,
            binding=binding,
            disposition=failure.disposition,
            detail=failure.detail,
            source_evidence_refs=evidence_refs,
        )
        return _formula_account(
            occurrence=occurrence,
            failure=failure,
            source_witness_record_leaf_hash=binding.record_leaf_hash,
            coordinate_observation_root=coordinate_root,
        )
    anchor = SourceAnchor(
        source_artifact_id=profile.source_artifact_id,
        byte_offset=start,
        byte_len=end - start,
        quote_hash="sha256:" + hashlib.sha256(raw_bytes[start:end]).hexdigest(),
    )
    occurrence = FinlandSourceRevisionPhysicalOccurrence(
        source_coordinate_id=binding.source_unit_id,
        source_revision_id=binding.source_revision_id,
        manifestation_id=binding.manifestation_id,
        source_anchor=anchor,
        structural_anchor=None,
        extraction_profile_id=profile.extraction_profile_id,
        construction_family=profile.construction_family,
        occurrence_discriminator=profile.occurrence_discriminator,
        disposition=FinlandPhysicalOccurrenceDisposition.VERIFIED,
        source_evidence_refs=evidence_refs,
        source_xml_path=(),
        crosswalk_observation=None,
    )
    verified = verify_physical_occurrence(occurrence, raw_bytes=raw_bytes)
    if verified is not FinlandPhysicalOccurrenceDisposition.VERIFIED:
        failure = _FormulaFailure(
            verified,
            "physical occurrence failed independent source-byte verification",
        )
        terminal = _formula_terminal_occurrence(
            profile=profile,
            binding=binding,
            disposition=failure.disposition,
            detail=failure.detail,
            source_evidence_refs=evidence_refs,
        )
        return _formula_account(
            occurrence=terminal,
            failure=failure,
            source_witness_record_leaf_hash=binding.record_leaf_hash,
            coordinate_observation_root=coordinate_root,
        )
    return FinlandSourceFormulaOccurrenceAccount(
        occurrence=occurrence,
        disposition=FinlandPhysicalOccurrenceDisposition.VERIFIED,
        coverage=FinlandSourceCoordinateCoverage(1, 1, 0),
        source_witness_record_leaf_hash=binding.record_leaf_hash,
        coordinate_observation_root=coordinate_root,
        detail="source formula physical occurrence verified",
    )

def _local_name(name: str) -> str:
    return name.rsplit("}", 1)[-1].split(":", 1)[-1]


@dataclass(slots=True)
class _PhysicalSpanFrame:
    """Mutable Expat frame retained only during one bounded scan."""

    local_name: str
    byte_offset: int
    xml_path: tuple[tuple[str, str], ...]
    label_parts: list[str] = field(default_factory=list)
    child_counts: dict[str, int] = field(default_factory=dict)


def extract_xml_physical_spans(
    raw_bytes: bytes,
    *,
    local_name: str = "section",
    labels: Iterable[str] | None = None,
    xml_paths: frozenset[tuple[tuple[str, str], ...]] | None = None,
) -> tuple[FinlandSourceXmlPhysicalSpan, ...]:
    """Extract exact byte spans with a hardened Expat byte cursor.

    Explicit paths select namespace-expanded sibling coordinates in place of
    the local-name and label profile.
    The parser rejects DTD/entity declarations and external entity callbacks.
    A malformed or entity-bearing source therefore fails closed before any
    source-plane anchor is emitted.
    """

    if type(raw_bytes) is not bytes:
        raise TypeError("raw_bytes must be exactly bytes")
    if len(raw_bytes) > FINLAND_SOURCE_MAX_BYTES:
        raise FinlandSourceOccurrenceError(
            f"source XML exceeds the bounded {FINLAND_SOURCE_MAX_BYTES}-byte input"
        )
    wanted = None if labels is None else frozenset(labels)
    if wanted is not None and any(type(label) is not str for label in wanted):
        raise TypeError("labels must contain strings")
    wanted_keys = None if wanted is None else frozenset(_source_label_key(label) for label in wanted)
    parser = expat.ParserCreate(namespace_separator="}")
    stack: list[_PhysicalSpanFrame] = []
    spans: list[FinlandSourceXmlPhysicalSpan] = []
    local_target = _local_name(local_name)

    def reject(*_args: object) -> None:
        raise FinlandSourceOccurrenceError(
            "source XML contains a DTD/entity declaration; physical span extraction is withheld"
        )

    parser.StartDoctypeDeclHandler = reject
    parser.EntityDeclHandler = reject
    parser.ExternalEntityRefHandler = lambda *_args: False

    def start(name: str, _attrs: dict[str, str]) -> None:
        if len(stack) >= FINLAND_SOURCE_MAX_NESTING:
            raise FinlandSourceOccurrenceError(
                f"source XML nesting exceeds {FINLAND_SOURCE_MAX_NESTING}"
            )
        local = _local_name(name)
        coordinate_name = _expanded_name(name) if xml_paths is not None else local
        if stack:
            parent = stack[-1]
            coordinate = parent.child_counts.get(coordinate_name, 0)
            parent.child_counts[coordinate_name] = coordinate + 1
            path = parent.xml_path + ((coordinate_name, str(coordinate)),)
        else:
            path = ((coordinate_name, "0"),)
        record = _PhysicalSpanFrame(
            local_name=local,
            byte_offset=parser.CurrentByteIndex,
            xml_path=path,
        )
        stack.append(record)

    def end(name: str) -> None:
        local = _local_name(name)
        if not stack:
            raise FinlandSourceOccurrenceError("source XML end event has empty stack")
        record = stack.pop()
        if record.local_name != local:
            raise FinlandSourceOccurrenceError("source XML tag stack is inconsistent")
        if (record.xml_path not in xml_paths if xml_paths is not None else local != local_target):
            return
        start_offset = record.byte_offset
        end_offset = parser.CurrentByteIndex
        # Expat reports the byte cursor at the ``<`` of the closing tag.  The
        # physical occurrence includes that tag, so advance to the matching
        # ``>`` in the exact bytes rather than hashing a truncated node.
        closing_end = raw_bytes.find(b">", end_offset)
        if closing_end < 0:
            raise FinlandSourceOccurrenceError(
                "source XML closing tag has no byte-complete terminator"
            )
        end_offset = closing_end + 1
        if end_offset <= start_offset:
            raise FinlandSourceOccurrenceError("source XML span is empty")
        label = "".join(record.label_parts).strip()
        if wanted_keys is not None and _source_label_key(label) not in wanted_keys:
            return
        spans.append(
            FinlandSourceXmlPhysicalSpan(
                local_name=local,
                label=label,
                byte_offset=start_offset,
                byte_len=end_offset - start_offset,
                xml_path=record.xml_path,
            )
        )
        if len(spans) > FINLAND_SOURCE_MAX_SPANS:
            raise FinlandSourceOccurrenceError(
                f"source XML span count exceeds {FINLAND_SOURCE_MAX_SPANS}"
            )

    def chars(data: str) -> None:
        if not stack:
            return
        local = stack[-1].local_name
        # A section's direct num text is the only source label we use.  We
        # retain the text as evidence; it is never an identity fallback.
        if local == "num" and len(stack) >= 2:
            parent = stack[-2]
            parent.label_parts.append(data)

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = chars
    try:
        parser.Parse(raw_bytes, True)
    except FinlandSourceOccurrenceError:
        raise
    except expat.ExpatError as exc:
        raise FinlandSourceOccurrenceError(
            f"source XML cannot be span-parsed: {exc}"
        ) from exc
    return tuple(sorted(spans, key=lambda span: span.byte_offset))


def build_physical_occurrence(
    *,
    raw_bytes: bytes,
    source_coordinate_id: str,
    source_revision_id: str,
    manifestation_id: str,
    source_artifact_id: str,
    span: FinlandSourceXmlPhysicalSpan,
    structural_anchor: FinlandSourceStructuralAnchor | None,
    extraction_profile_id: str,
    construction_family: str,
    occurrence_discriminator: str,
    source_evidence_refs: tuple[str, ...] = (),
) -> FinlandSourceRevisionPhysicalOccurrence:
    """Construct one verified sidecar row from an Expat span."""

    if type(raw_bytes) is not bytes:
        raise TypeError("raw_bytes must be exactly bytes")
    start = span.byte_offset
    end = start + span.byte_len
    if start < 0 or end > len(raw_bytes) or end <= start:
        return FinlandSourceRevisionPhysicalOccurrence(
            source_coordinate_id=source_coordinate_id,
            source_revision_id=source_revision_id,
            manifestation_id=manifestation_id,
            source_anchor=None,
            structural_anchor=structural_anchor,
            extraction_profile_id=extraction_profile_id,
            construction_family=construction_family,
            occurrence_discriminator=occurrence_discriminator,
            disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_OUT_OF_RANGE,
            source_evidence_refs=source_evidence_refs,
            detail="Expat span is outside the supplied source bytes",
            source_xml_path=span.xml_path,
        )
    anchor = SourceAnchor(
        source_artifact_id=source_artifact_id,
        byte_offset=start,
        byte_len=span.byte_len,
        quote_hash="sha256:" + hashlib.sha256(raw_bytes[start:end]).hexdigest(),
    )
    disposition = FinlandPhysicalOccurrenceDisposition.VERIFIED
    if not occurrence_discriminator.strip():
        disposition = FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_DISCRIMINATOR_MISSING
    occurrence = FinlandSourceRevisionPhysicalOccurrence(
        source_coordinate_id=source_coordinate_id,
        source_revision_id=source_revision_id,
        manifestation_id=manifestation_id,
        source_anchor=anchor,
        structural_anchor=structural_anchor,
        extraction_profile_id=extraction_profile_id,
        construction_family=construction_family,
        occurrence_discriminator=occurrence_discriminator,
        disposition=disposition,
        source_evidence_refs=source_evidence_refs,
        source_xml_path=span.xml_path,
    )
    if structural_anchor is None or disposition is not FinlandPhysicalOccurrenceDisposition.VERIFIED:
        return occurrence
    return replace(
        occurrence,
        crosswalk_observation=FinlandSourceCrosswalkObservation(
            source_revision_id=source_revision_id,
            source_xml_path=span.xml_path,
            semantic_ir_path=structural_anchor.address_path,
            semantic_ir_hash=structural_anchor.structural_hash,
            scope_rule_id=FINLAND_SOURCE_DEFAULT_SCOPE_RULE_ID,
        ),
    )


def build_source_revision_occurrences_from_ir(
    *,
    raw_bytes: bytes,
    source_coordinate_id: str,
    source_revision_id: str,
    manifestation_id: str,
    source_artifact_id: str,
    ir_bindings: Mapping[int, tuple[IRNode, tuple[tuple[str, str], ...]]],
    extraction_profile_id: str,
    construction_family: str,
    occurrence_discriminators: Mapping[int, str],
    labels: Iterable[str] | None = None,
) -> tuple[FinlandSourceRevisionPhysicalOccurrence, ...]:
    """Build detached rows after an explicit XML-span→IR crosswalk.

    The mapping is intentionally supplied by the parser/elaboration owner:
    path and traversal position are coordinates used to verify a row, never a
    fallback identity.  A missing mapping produces a retained crosswalk
    terminal instead of silently selecting a same-label node.
    """

    spans = extract_xml_physical_spans(raw_bytes, labels=labels)
    rows: list[FinlandSourceRevisionPhysicalOccurrence] = []
    for span in spans:
        binding = ir_bindings.get(span.byte_offset)
        discriminator = occurrence_discriminators.get(span.byte_offset, "")
        structural_anchor = None
        if binding is not None:
            node, path = binding
            structural_anchor = FinlandSourceStructuralAnchor.from_node(
                node,
                address_path=path,
            )
        row = build_physical_occurrence(
            raw_bytes=raw_bytes,
            source_coordinate_id=source_coordinate_id,
            source_revision_id=source_revision_id,
            manifestation_id=manifestation_id,
            source_artifact_id=source_artifact_id,
            span=span,
            structural_anchor=structural_anchor,
            extraction_profile_id=extraction_profile_id,
            construction_family=construction_family,
            occurrence_discriminator=discriminator,
        )
        if binding is None:
            row = FinlandSourceRevisionPhysicalOccurrence(
                source_coordinate_id=row.source_coordinate_id,
                source_revision_id=row.source_revision_id,
                manifestation_id=row.manifestation_id,
                source_anchor=row.source_anchor,
                structural_anchor=None,
                extraction_profile_id=row.extraction_profile_id,
                construction_family=row.construction_family,
                occurrence_discriminator=row.occurrence_discriminator,
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_CROSSWALK_MISSING,
                source_evidence_refs=row.source_evidence_refs,
                detail="XML span has no explicit parser-owned IR crosswalk",
                source_xml_path=row.source_xml_path,
            )
        rows.append(row)
    return tuple(rows)


def _verify_crosswalk_observation(
    occurrence: FinlandSourceRevisionPhysicalOccurrence,
    *,
    raw_bytes: bytes,
) -> FinlandPhysicalOccurrenceDisposition | None:
    observation = occurrence.crosswalk_observation
    if observation is not None:
        if observation.observation_root != observation._compute_root():
            return FinlandPhysicalOccurrenceDisposition.CONTRADICTION
        if observation.source_revision_id != occurrence.source_revision_id:
            return FinlandPhysicalOccurrenceDisposition.CONTRADICTION
        if observation.source_xml_path != occurrence.source_xml_path:
            return FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_CROSSWALK_MISSING
        if occurrence.structural_anchor is None:
            return FinlandPhysicalOccurrenceDisposition.CONTRADICTION
        if (
            observation.semantic_ir_path != occurrence.structural_anchor.address_path
            or observation.semantic_ir_hash != occurrence.structural_anchor.structural_hash
        ):
            return FinlandPhysicalOccurrenceDisposition.CONTRADICTION
    if not occurrence.source_xml_path:
        return None
    if occurrence.source_anchor is None:
        return FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE
    try:
        spans = extract_xml_physical_spans(raw_bytes)
    except FinlandSourceOccurrenceError:
        return FinlandPhysicalOccurrenceDisposition.SOURCE_REVISION_UNAVAILABLE
    matches = tuple(
        span
        for span in spans
        if span.byte_offset == occurrence.source_anchor.byte_offset
        and span.byte_len == occurrence.source_anchor.byte_len
    )
    if len(matches) != 1 or matches[0].xml_path != occurrence.source_xml_path:
        return FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_CROSSWALK_MISSING
    return None


def verify_physical_occurrence(
    occurrence: FinlandSourceRevisionPhysicalOccurrence,
    *,
    raw_bytes: bytes,
    node: IRNode | None = None,
) -> FinlandPhysicalOccurrenceDisposition:
    """Return a typed verification terminal without promoting authority."""

    if type(occurrence) is not FinlandSourceRevisionPhysicalOccurrence:
        raise TypeError("occurrence must be FinlandSourceRevisionPhysicalOccurrence")
    if type(raw_bytes) is not bytes:
        raise TypeError("raw_bytes must be exactly bytes")
    if occurrence.physical_occurrence_id != occurrence._compute_id():
        return FinlandPhysicalOccurrenceDisposition.CONTRADICTION
    if len(raw_bytes) > FINLAND_SOURCE_MAX_BYTES:
        return FinlandPhysicalOccurrenceDisposition.SOURCE_REVISION_UNAVAILABLE
    actual_revision = "sha256:" + hashlib.sha256(raw_bytes).hexdigest()
    if actual_revision != occurrence.source_revision_id:
        return FinlandPhysicalOccurrenceDisposition.SOURCE_REVISION_DIGEST_MISMATCH
    if not occurrence.verify_raw_bytes(raw_bytes):
        if occurrence.source_anchor is None:
            return FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE
        start = occurrence.source_anchor.byte_offset
        end = start + occurrence.source_anchor.byte_len
        if start < 0 or end > len(raw_bytes):
            return FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_OUT_OF_RANGE
        return FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_QUOTE_MISMATCH
    crosswalk_result = _verify_crosswalk_observation(occurrence, raw_bytes=raw_bytes)
    if crosswalk_result is not None:
        return crosswalk_result
    if occurrence.structural_anchor is not None:
        if node is None or not occurrence.structural_anchor.verify(node):
            return FinlandPhysicalOccurrenceDisposition.CONTRADICTION
    return occurrence.disposition
