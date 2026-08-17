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

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
import hashlib
from typing import Iterable, Mapping, cast
from xml.parsers import expat

from lawvm.core.ir import IRNode
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.provenance import SourceAnchor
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
    NOT_ONE_TO_ONE = "not_one_to_one"
    CONTRADICTION = "contradiction"


class FinlandSourceOccurrenceError(ValueError):
    """Malformed or unverifiable source occurrence input."""


FINLAND_SOURCE_MAX_BYTES = 16 * 1024 * 1024
FINLAND_SOURCE_MAX_NESTING = 512
FINLAND_SOURCE_MAX_SPANS = 4096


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
    ) -> "FinlandSourceStructuralAnchor":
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
            "source_coordinate_id": self.source_coordinate_id,
            "source_revision_id": self.source_revision_id,
            "manifestation_id": self.manifestation_id,
            "source_anchor": anchor,
            "structural_anchor": structural,
            "extraction_profile_id": self.extraction_profile_id,
            "construction_family": self.construction_family,
            "occurrence_discriminator": self.occurrence_discriminator,
            "disposition": self.disposition.value,
            "source_evidence_refs": list(self.source_evidence_refs),
        }

    def _compute_id(self) -> str:
        return leaf_hash("fi.source_revision_physical_occurrence.v1", self._commitment())

    @property
    def is_verified(self) -> bool:
        return self.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED

    @property
    def authorizes_mutation(self) -> bool:
        return False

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


def _local_name(name: str) -> str:
    return name.rsplit("}", 1)[-1].split(":", 1)[-1]


def extract_xml_physical_spans(
    raw_bytes: bytes,
    *,
    local_name: str = "section",
    labels: Iterable[str] | None = None,
) -> tuple[FinlandSourceXmlPhysicalSpan, ...]:
    """Extract exact byte spans with a hardened Expat byte cursor.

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
    parser = expat.ParserCreate(namespace_separator="}")
    stack: list[dict[str, object]] = []
    spans: list[FinlandSourceXmlPhysicalSpan] = []
    path_stack: list[tuple[str, str]] = []
    local_target = _local_name(local_name)

    def reject(*_args: object) -> None:
        raise FinlandSourceOccurrenceError(
            "source XML contains a DTD/entity declaration; physical span extraction is withheld"
        )

    parser.StartDoctypeDeclHandler = reject
    parser.EntityDeclHandler = reject
    parser.ExternalEntityRefHandler = lambda *_args: False

    def start(name: str, _attrs: Mapping[str, str]) -> None:
        if len(stack) >= FINLAND_SOURCE_MAX_NESTING:
            raise FinlandSourceOccurrenceError(
                f"source XML nesting exceeds {FINLAND_SOURCE_MAX_NESTING}"
            )
        local = _local_name(name)
        record: dict[str, object] = {
            "local": local,
            "start": parser.CurrentByteIndex,
            "label_parts": [],
            "num_depth": 0,
            "path": tuple(path_stack),
        }
        stack.append(record)
        if local == local_target:
            path_stack.append((local, ""))
        elif path_stack:
            path_stack.append((local, ""))

    def end(name: str) -> None:
        local = _local_name(name)
        if not stack:
            raise FinlandSourceOccurrenceError("source XML end event has empty stack")
        record = stack.pop()
        if record["local"] != local:
            raise FinlandSourceOccurrenceError("source XML tag stack is inconsistent")
        if path_stack:
            path_stack.pop()
        if local != local_target:
            return
        start_offset = record["start"]
        if type(start_offset) is not int:
            raise FinlandSourceOccurrenceError("source XML start offset is unavailable")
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
        labels_seen = record["label_parts"]
        label = (
            "".join(cast(list[str], labels_seen)).strip()
            if isinstance(labels_seen, list)
            else ""
        )
        if wanted is not None and label not in wanted:
            return
        spans.append(
            FinlandSourceXmlPhysicalSpan(
                local_name=local,
                label=label,
                byte_offset=start_offset,
                byte_len=end_offset - start_offset,
                xml_path=cast(tuple[tuple[str, str], ...], record["path"]),
            )
        )
        if len(spans) > FINLAND_SOURCE_MAX_SPANS:
            raise FinlandSourceOccurrenceError(
                f"source XML span count exceeds {FINLAND_SOURCE_MAX_SPANS}"
            )

    def chars(data: str) -> None:
        if not stack:
            return
        local = stack[-1]["local"]
        # A section's direct num text is the only source label we use.  We
        # retain the text as evidence; it is never an identity fallback.
        if local == "num" and len(stack) >= 2:
            parent = stack[-2]
            parts = parent["label_parts"]
            if isinstance(parts, list):
                cast(list[str], parts).append(data)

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
    return FinlandSourceRevisionPhysicalOccurrence(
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
            )
        rows.append(row)
    return tuple(rows)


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
    if occurrence.structural_anchor is not None:
        if node is None or not occurrence.structural_anchor.verify(node):
            return FinlandPhysicalOccurrenceDisposition.CONTRADICTION
    return occurrence.disposition
