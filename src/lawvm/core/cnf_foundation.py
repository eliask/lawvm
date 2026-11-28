"""A conservative, read-only Canonical Normative Form foundation.

This module is deliberately an adapter/account seam, not another legal IR.  A
frontend or the selected-state owner supplies a flat population of typed
state rows.  :func:`project_selected_state` only commits those rows into a
profile-indexed projection and a total disposition account.  It never selects
sources, parses prose, mutates replay state, or grants authority.

The existing CTSF implementation is carried only as predecessor/shadow
evidence.  This foundation does not import or re-run CTSF normalizers.  The
first profile has one conservative transformation family: encoding-level NFC
and line-ending normalization.  Unknown kinds, facets, attributes,
extensions, identities, relationships, and directives block by default.

Every input row receives exactly one primary disposition:

``retained`` | ``normalized`` | ``structurally_collapsed`` |
``explicitly_elided`` | ``blocked``.

The account is a projection/evidence object.  In particular, a non-empty
``cnf_root`` is not a replay permit, source-selection result, or legal-authority
claim.  The independent checker below consumes only typed carriers and the
primitive canonical-JSON/root functions; it never calls the producer.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from enum import StrEnum
import unicodedata
from typing import ClassVar, Final, TypeGuard

from lawvm.substrate.canonical_json import JsonValue
from collections.abc import Iterable, Mapping, Sequence

from lawvm.core.population_admission import require_unique_element
from lawvm.substrate.canonical_json import canonical_json_bytes
from lawvm.substrate.roots import leaf_hash

# A single constructive entrypoint marker is guarded by
# ``tests/test_cnf_foundation.py``.  A future consumer must extend this seam or
# add a named observation lane, never create a rival canonicalizer.
CNF_CONSTRUCTIVE_ENTRYPOINT: Final[bool] = True

CNF_SCHEMA: Final[str] = "lawvm.cnf.foundation.v0"
CNF_PREDECESSOR: Final[str] = "ctsf.shadow_only.v0"
CNF_AUTHORITY: Final[str] = "projection_only"
CNF_ONE_SIDED_SCHEMA: Final[str] = "lawvm.cnf.one_sided_diagnostic.v1"
CNF_ONE_SIDED_RULE_ID: Final[str] = "cnf.one_sided.snapshot_diagnostic.v1"
CNF_ENTITY_CONTINUITY_NOT_COMPUTED: Final[str] = "not_computed"

_DOMAIN_CONTEXT = "cnf.foundation.context.v0"
_DOMAIN_PROFILE = "cnf.foundation.profile.v0"
_DOMAIN_INPUT_UNIT = "cnf.foundation.input_unit.v0"
_DOMAIN_INPUT_POPULATION = "cnf.foundation.input_population.v0"
_DOMAIN_OUTPUT_UNIT = "cnf.foundation.output_unit.v0"
_DOMAIN_OUTPUT_POPULATION = "cnf.foundation.output_population.v0"
_DOMAIN_WITNESS = "cnf.foundation.witness.v0"
_DOMAIN_RESIDUAL = "cnf.foundation.residual.v0"
_DOMAIN_COVERAGE = "cnf.foundation.coverage.v0"
_DOMAIN_ACCOUNT = "cnf.foundation.account.v0"
_DOMAIN_CNF = "cnf.foundation.projection.v0"
_DOMAIN_CHECK = "cnf.foundation.check.v0"
_DOMAIN_SELECTED_STATE = "cnf.foundation.selected_state.v0"
_DOMAIN_PREDECESSOR = "cnf.foundation.predecessor.v0"

_RULE_TEXT_ENCODING = "cnf.foundation.text_encoding.v0"
_RULE_STRUCTURAL_COLLAPSE = "cnf.foundation.structural_collapse.v0"
_RULE_EXPLICIT_ELISION = "cnf.foundation.explicit_elision.v0"


class CNFError(ValueError):
    """Base error for malformed foundation carriers."""


class CNFStatus(StrEnum):
    COMPLETE = "complete"
    BLOCKED = "blocked"


class CNFOneSidedDiagnosticStatus(StrEnum):
    """Outcome of one independent snapshot diagnostic."""

    COMPLETE = "complete"
    BLOCKED = "blocked"
    MISMATCH = "mismatch"


class CNFOneSidedDiagnosticError(CNFError):
    """Malformed one-sided diagnostic input."""


class CNFDisposition(StrEnum):
    RETAINED = "retained"
    NORMALIZED = "normalized"
    STRUCTURALLY_COLLAPSED = "structurally_collapsed"
    EXPLICITLY_ELIDED = "explicitly_elided"
    BLOCKED = "blocked"


CNF_OCCUPANCY_VALUES: Final[frozenset[str]] = frozenset(
    {"live", "repealed", "empty_shell", "reserved", "never_enacted"}
)


class CNFResidualCode(StrEnum):
    CONTEXT_MISMATCH = "CNF.CONTEXT_MISMATCH"
    PROFILE_MISMATCH = "CNF.PROFILE_MISMATCH"
    MISSING_INTRINSIC_IDENTITY = "CNF.MISSING_INTRINSIC_IDENTITY"
    DUPLICATE_INTRINSIC_IDENTITY = "CNF.DUPLICATE_INTRINSIC_IDENTITY"
    INVALID_IDENTITY_BASIS = "CNF.INVALID_IDENTITY_BASIS"
    UNKNOWN_NODE_KIND = "CNF.UNKNOWN_NODE_KIND"
    UNKNOWN_FACET = "CNF.UNKNOWN_FACET"
    DUPLICATE_FACET = "CNF.DUPLICATE_FACET"
    UNKNOWN_ATTRIBUTE = "CNF.UNKNOWN_ATTRIBUTE"
    DUPLICATE_ATTRIBUTE = "CNF.DUPLICATE_ATTRIBUTE"
    UNKNOWN_EXTENSION = "CNF.UNKNOWN_EXTENSION"
    UNKNOWN_OCCUPANCY = "CNF.UNKNOWN_OCCUPANCY"
    MISSING_PARENT = "CNF.MISSING_PARENT"
    PARENT_NOT_PROJECTED = "CNF.PARENT_NOT_PROJECTED"
    DUPLICATE_ORDER_KEY = "CNF.DUPLICATE_ORDER_KEY"
    STRUCTURAL_CYCLE = "CNF.STRUCTURAL_CYCLE"
    UNKNOWN_DISPOSITION = "CNF.UNKNOWN_DISPOSITION"
    DISPOSITION_VOCABULARY = "CNF.DISPOSITION_VOCABULARY"
    STATUS_VOCABULARY = "CNF.STATUS_VOCABULARY"
    DISPOSITION_IDENTITY_MISMATCH = "CNF.DISPOSITION_IDENTITY_MISMATCH"
    DISPOSITION_STATUS_MISMATCH = "CNF.DISPOSITION_STATUS_MISMATCH"
    DISPOSITION_RULE_MISMATCH = "CNF.DISPOSITION_RULE_MISMATCH"
    DISPOSITION_WITNESS_MISMATCH = "CNF.DISPOSITION_WITNESS_MISMATCH"
    RESIDUAL_IDENTITY_MISMATCH = "CNF.RESIDUAL_IDENTITY_MISMATCH"
    DISPOSITION_OUTPUT_MISMATCH = "CNF.DISPOSITION_OUTPUT_MISMATCH"
    PARENT_REFERENCE_MISMATCH = "CNF.PARENT_REFERENCE_MISMATCH"
    PAYLOAD_REDERIVATION_MISMATCH = "CNF.PAYLOAD_REDERIVATION_MISMATCH"
    OUTPUT_ORDER_MISMATCH = "CNF.OUTPUT_ORDER_MISMATCH"
    DISPOSITION_CONFLICT = "CNF.DISPOSITION_CONFLICT"
    PROFILE_RULE_NOT_ADMITTED = "CNF.PROFILE_RULE_NOT_ADMITTED"
    DIRECTIVE_HAS_CONTENT = "CNF.DIRECTIVE_HAS_CONTENT"
    DIRECTIVE_HAS_CHILDREN = "CNF.DIRECTIVE_HAS_CHILDREN"
    EXPLICIT_BLOCK = "CNF.EXPLICIT_BLOCK"
    ACCOUNT_POPULATION_MISMATCH = "CNF.ACCOUNT_POPULATION_MISMATCH"
    DISPOSITION_WITNESS_REFERENCE_MISMATCH = (
        "CNF.DISPOSITION_WITNESS_REFERENCE_MISMATCH"
    )
    DISPOSITION_RESIDUAL_REFERENCE_MISMATCH = (
        "CNF.DISPOSITION_RESIDUAL_REFERENCE_MISMATCH"
    )
    WITNESS_OWNERSHIP_MISMATCH = "CNF.WITNESS_OWNERSHIP_MISMATCH"
    RESIDUAL_OWNERSHIP_MISMATCH = "CNF.RESIDUAL_OWNERSHIP_MISMATCH"
    OUTPUT_OWNERSHIP_MISMATCH = "CNF.OUTPUT_OWNERSHIP_MISMATCH"
    DUPLICATE_WITNESS = "CNF.DUPLICATE_WITNESS"
    DUPLICATE_RESIDUAL = "CNF.DUPLICATE_RESIDUAL"
    ACCOUNT_ROOT_MISMATCH = "CNF.ACCOUNT_ROOT_MISMATCH"
    BLOCKED_WITH_ROOT = "CNF.BLOCKED_WITH_ROOT"
    COMPLETE_WITH_RESIDUAL = "CNF.COMPLETE_WITH_RESIDUAL"
    COMPLETE_WITH_BLOCKED_DISPOSITION = "CNF.COMPLETE_WITH_BLOCKED_DISPOSITION"
    AUTHORITY_NOT_PROJECTION_ONLY = "CNF.AUTHORITY_NOT_PROJECTION_ONLY"


class CNFCheckStatus(StrEnum):
    VALID = "valid"
    VALID_BLOCKED = "valid_blocked"
    INVALID = "invalid"


def _string(value: JsonValue, field_name: str, *, allow_empty: bool = False) -> str:
    if type(value) is not str:
        raise CNFError(f"{field_name} must be an exact string")
    if not allow_empty and not value:
        raise CNFError(f"{field_name} must be non-empty")
    if "\x00" in value:
        raise CNFError(f"{field_name} must not contain NUL")
    return value


def _closed_value(
    value: JsonValue,
    enum_type: type[StrEnum],
    field_name: str,
) -> str:
    """Accept only a registered enum value at an emitted semantic waist."""

    if isinstance(value, enum_type):
        return value.value
    allowed = tuple(item.value for item in enum_type)
    if type(value) is str and value in allowed:
        return value
    raise CNFError(
        f"{field_name} must be one of the registered values: {', '.join(allowed)}"
    )


def _token(value: JsonValue, field_name: str) -> str:
    result = _string(value, field_name)
    if any(character.isspace() for character in result):
        raise CNFError(f"{field_name} must not contain whitespace")
    return result


def _hash(value: JsonValue, field_name: str) -> str:
    result = _token(value, field_name)
    if not result.startswith("sha256:") or len(result) != 71:
        raise CNFError(f"{field_name} must be a sha256: hash")
    try:
        int(result[7:], 16)
    except ValueError as exc:
        raise CNFError(f"{field_name} has a non-hex sha256 digest") from exc
    return result


def _json(value: JsonValue, field_name: str) -> JsonValue:
    """Validate and detach a value through the substrate JSON profile."""

    try:
        canonical_json_bytes(value)
    except (TypeError, ValueError) as exc:
        raise CNFError(f"{field_name} is not canonical JSON: {exc}") from exc
    # JSON round-tripping is intentionally avoided here.  The substrate has
    # already validated the complete value and the input carriers are frozen.
    return value


def _is_json_mapping(
    values: Mapping[str, JsonValue] | Sequence["CNFAttribute"] | None,
) -> TypeGuard[Mapping[str, JsonValue]]:
    return isinstance(values, Mapping)


def _tuple_attributes(
    values: Mapping[str, JsonValue] | Sequence["CNFAttribute"] | None,
) -> tuple["CNFAttribute", ...]:
    if values is None:
        return ()
    if _is_json_mapping(values):
        mapping = values
        if any(type(name) is not str for name in mapping):
            raise CNFError("attribute mapping keys must be exact strings")
        # Attribute mappings are an unordered convenience input.  Sort their
        # keys before materializing the typed sequence so insertion order can
        # never alter a facet/unit identity or any nested CNF root.
        return tuple(
            CNFAttribute(name=name, value=mapping[name])
            for name in sorted(mapping)
        )
    attributes: list[CNFAttribute] = []
    for value in values:
        if type(value) is not CNFAttribute:
            raise CNFError("attributes must contain exact CNFAttribute carriers")
        attributes.append(value)
    return tuple(attributes)


def _tuple_facets(values: Sequence["CNFFacet"] | None) -> tuple["CNFFacet", ...]:
    result = tuple(values or ())
    if any(type(value) is not CNFFacet for value in result):
        raise CNFError("facets must contain exact CNFFacet carriers")
    return result


def _tuple_extensions(
    values: Sequence["CNFExtension"] | None,
) -> tuple["CNFExtension", ...]:
    result = tuple(values or ())
    if any(type(value) is not CNFExtension for value in result):
        raise CNFError("extensions must contain exact CNFExtension carriers")
    return result


@dataclass(frozen=True, slots=True, match_args=False)
class CNFIntrinsicIdentity:
    """An owner-supplied, versioned identity; an address is not an identity."""

    entity_id: str
    incarnation_id: str
    identity_basis: str = "owner_intrinsic"

    def __post_init__(self) -> None:
        object.__setattr__(self, "entity_id", _token(self.entity_id, "identity.entity_id"))
        object.__setattr__(self, "incarnation_id", _token(self.incarnation_id, "identity.incarnation_id"))
        basis = _token(self.identity_basis, "identity.identity_basis")
        if basis not in {"owner_intrinsic", "lineage_intrinsic"}:
            raise CNFError(
                "identity.identity_basis must be owner_intrinsic or lineage_intrinsic; "
                "positional, label-only, and synthetic identities are not admissible"
            )
        object.__setattr__(self, "identity_basis", basis)

    @property
    def key(self) -> str:
        return f"{self.entity_id}@{self.incarnation_id}"

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "entity_id": self.entity_id,
            "incarnation_id": self.incarnation_id,
            "identity_basis": self.identity_basis,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CNFAttribute:
    name: str
    value: JsonValue

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", _token(self.name, "attribute.name"))
        object.__setattr__(self, "value", _json(self.value, f"attribute {self.name!r}"))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {"name": self.name, "value": self.value}


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CNFFacet:
    kind: str
    text_payload: str = ""
    attributes: tuple[CNFAttribute, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "kind", _token(self.kind, "facet.kind"))
        object.__setattr__(self, "text_payload", _string(self.text_payload, "facet.text_payload", allow_empty=True))
        object.__setattr__(self, "attributes", _tuple_attributes(self.attributes))

    @classmethod
    def build(
        cls,
        kind: str,
        text_payload: str = "",
        attributes: Mapping[str, JsonValue] | Sequence[CNFAttribute] | None = None,
    ) -> CNFFacet:
        return cls(kind=kind, text_payload=text_payload, attributes=_tuple_attributes(attributes))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "kind": self.kind,
            "text_payload": self.text_payload,
            "attributes": [attribute.to_canonical_dict() for attribute in self.attributes],
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CNFExtension:
    """An extension carried by an adapter; v0 blocks all unowned extensions."""

    kind: str
    value: JsonValue

    def __post_init__(self) -> None:
        object.__setattr__(self, "kind", _token(self.kind, "extension.kind"))
        object.__setattr__(self, "value", _json(self.value, f"extension {self.kind!r}"))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {"kind": self.kind, "value": self.value}


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CNFStateUnit:
    """One flat row from selected typed state (not a replacement IR node).

    ``parent_identity`` and ``order_key`` are typed structure supplied by the
    selected-state owner.  They are used for reference/order checks only; this
    module does not materialize a tree.  ``requested_disposition`` is an
    optional typed directive from a profile owner.  It is never inferred from
    text and unadmitted directives block.
    """

    identity: CNFIntrinsicIdentity | None
    kind: str
    label: str
    order_key: str
    parent_identity: str | None = None
    occupancy: str = "live"
    text_payload: str = ""
    facets: tuple[CNFFacet, ...] = ()
    attributes: tuple[CNFAttribute, ...] = ()
    extensions: tuple[CNFExtension, ...] = ()
    requested_disposition: str | None = None
    disposition_rule_id: str = ""

    def __post_init__(self) -> None:
        if self.identity is not None and type(self.identity) is not CNFIntrinsicIdentity:
            raise CNFError("unit.identity must be exactly CNFIntrinsicIdentity or None")
        object.__setattr__(self, "kind", _token(self.kind, "unit.kind"))
        object.__setattr__(self, "label", _string(self.label, "unit.label", allow_empty=True))
        object.__setattr__(self, "order_key", _token(self.order_key, "unit.order_key"))
        if self.parent_identity is not None:
            object.__setattr__(self, "parent_identity", _token(self.parent_identity, "unit.parent_identity"))
        object.__setattr__(self, "occupancy", _string(self.occupancy, "unit.occupancy"))
        object.__setattr__(self, "text_payload", _string(self.text_payload, "unit.text_payload", allow_empty=True))
        object.__setattr__(self, "facets", _tuple_facets(self.facets))
        object.__setattr__(self, "attributes", _tuple_attributes(self.attributes))
        object.__setattr__(self, "extensions", _tuple_extensions(self.extensions))
        if self.requested_disposition is not None:
            object.__setattr__(self, "requested_disposition", _string(self.requested_disposition, "unit.requested_disposition"))
        object.__setattr__(self, "disposition_rule_id", _string(self.disposition_rule_id, "unit.disposition_rule_id", allow_empty=True))

    @classmethod
    def build(
        cls,
        *,
        identity: CNFIntrinsicIdentity | None,
        kind: str,
        label: str,
        order_key: str,
        parent_identity: str | None = None,
        occupancy: str = "live",
        text_payload: str = "",
        facets: Sequence[CNFFacet] = (),
        attributes: Mapping[str, JsonValue] | Sequence[CNFAttribute] | None = None,
        extensions: Sequence[CNFExtension] = (),
        requested_disposition: str | None = None,
        disposition_rule_id: str = "",
    ) -> CNFStateUnit:
        return cls(
            identity=identity,
            kind=kind,
            label=label,
            order_key=order_key,
            parent_identity=parent_identity,
            occupancy=occupancy,
            text_payload=text_payload,
            facets=tuple(facets),
            attributes=_tuple_attributes(attributes),
            extensions=tuple(extensions),
            requested_disposition=requested_disposition,
            disposition_rule_id=disposition_rule_id,
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.cnf.foundation.input_unit.v0",
            "identity": self.identity.to_canonical_dict() if self.identity is not None else None,
            "kind": self.kind,
            "label": self.label,
            "order_key": self.order_key,
            "parent_identity": self.parent_identity,
            "occupancy": self.occupancy,
            "text_payload": self.text_payload,
            "facets": [facet.to_canonical_dict() for facet in self.facets],
            "attributes": [attribute.to_canonical_dict() for attribute in self.attributes],
            "extensions": [extension.to_canonical_dict() for extension in self.extensions],
            "requested_disposition": self.requested_disposition,
            "disposition_rule_id": self.disposition_rule_id,
        }

    @property
    def input_unit_hash(self) -> str:
        return leaf_hash(_DOMAIN_INPUT_UNIT, self.to_canonical_dict())


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CNFSelectedStateContext:
    """Exact selection/context coordinates bound by one projection run."""

    jurisdiction: str
    frontend_id: str
    work_id: str
    as_of: str
    applicability_id: str
    language: str
    branch_id: str
    selected_source_id: str
    history_head: str
    source_account_head: str
    transition_account_head: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "jurisdiction", _token(self.jurisdiction, "context.jurisdiction"))
        object.__setattr__(self, "frontend_id", _token(self.frontend_id, "context.frontend_id"))
        object.__setattr__(self, "work_id", _token(self.work_id, "context.work_id"))
        object.__setattr__(self, "as_of", _token(self.as_of, "context.as_of"))
        object.__setattr__(self, "applicability_id", _token(self.applicability_id, "context.applicability_id"))
        object.__setattr__(self, "language", _token(self.language, "context.language"))
        object.__setattr__(self, "branch_id", _token(self.branch_id, "context.branch_id"))
        object.__setattr__(self, "selected_source_id", _token(self.selected_source_id, "context.selected_source_id"))
        object.__setattr__(self, "history_head", _hash(self.history_head, "context.history_head"))
        object.__setattr__(self, "source_account_head", _hash(self.source_account_head, "context.source_account_head"))
        object.__setattr__(self, "transition_account_head", _hash(self.transition_account_head, "context.transition_account_head"))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": f"{CNF_SCHEMA}.context",
            "jurisdiction": self.jurisdiction,
            "frontend_id": self.frontend_id,
            "work_id": self.work_id,
            "as_of": self.as_of,
            "applicability_id": self.applicability_id,
            "language": self.language,
            "branch_id": self.branch_id,
            "selected_source_id": self.selected_source_id,
            "history_head": self.history_head,
            "source_account_head": self.source_account_head,
            "transition_account_head": self.transition_account_head,
        }

    @property
    def context_root(self) -> str:
        return leaf_hash(_DOMAIN_CONTEXT, self.to_canonical_dict())


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CNFProfile:
    """A closed profile declaration; no profile rule is implied by text."""

    profile_id: str
    version: str
    supported_kinds: tuple[str, ...]
    supported_facets: tuple[str, ...]
    supported_attributes: tuple[str, ...] = ()
    admitted_rule_ids: tuple[str, ...] = (_RULE_TEXT_ENCODING,)
    normalize_nfc: bool = True
    normalize_line_endings: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "profile_id", _token(self.profile_id, "profile.profile_id"))
        object.__setattr__(self, "version", _token(self.version, "profile.version"))
        values = tuple(sorted({_token(value, "profile.supported_kinds") for value in self.supported_kinds}))
        object.__setattr__(self, 'supported_kinds', values)
        values = tuple(sorted({_token(value, "profile.supported_facets") for value in self.supported_facets}))
        object.__setattr__(self, 'supported_facets', values)
        values = tuple(sorted({_token(value, "profile.supported_attributes") for value in self.supported_attributes}))
        object.__setattr__(self, 'supported_attributes', values)
        values = tuple(sorted({_token(value, "profile.admitted_rule_ids") for value in self.admitted_rule_ids}))
        object.__setattr__(self, 'admitted_rule_ids', values)
        if type(self.normalize_nfc) is not bool or type(self.normalize_line_endings) is not bool:
            raise CNFError("profile text-normalization flags must be bool")

    @classmethod
    def conservative(cls, *, profile_id: str = "lawvm.cnf.foundation.conservative.v0") -> CNFProfile:
        return cls(
            profile_id=profile_id,
            version="0",
            supported_kinds=(
                "body",
                "cell",
                "chapter",
                "footnote",
                "heading",
                "header_cell",
                "intro",
                "item",
                "part",
                "row",
                "schedule",
                "schedule_entry",
                "section",
                "subitem",
                "subsection",
                "table",
                "wrap_up",
            ),
            supported_facets=("caption", "heading", "intro", "wording", "wrap_up"),
            supported_attributes=("colspan", "column_key", "language", "row_key", "rowspan"),
        )

    def with_admitted_directives(self) -> CNFProfile:
        """Return an explicit opt-in profile for typed empty directives.

        This helper does not make a legal rule safe.  The caller still has to
        supply an explicit directive and witnesses, while child/content checks
        below prevent broad structural deletion.  It exists only for seam
        qualification tests and future owner integration.
        """

        return CNFProfile(
            profile_id=f"{self.profile_id}.directive-test",
            version=self.version,
            supported_kinds=self.supported_kinds,
            supported_facets=self.supported_facets,
            supported_attributes=self.supported_attributes,
            admitted_rule_ids=tuple(
                (*self.admitted_rule_ids, _RULE_STRUCTURAL_COLLAPSE, _RULE_EXPLICIT_ELISION)
            ),
            normalize_nfc=self.normalize_nfc,
            normalize_line_endings=self.normalize_line_endings,
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": f"{CNF_SCHEMA}.profile",
            "profile_id": self.profile_id,
            "version": self.version,
            "supported_kinds": list(self.supported_kinds),
            "supported_facets": list(self.supported_facets),
            "supported_attributes": list(self.supported_attributes),
            "admitted_rule_ids": list(self.admitted_rule_ids),
            "normalize_nfc": self.normalize_nfc,
            "normalize_line_endings": self.normalize_line_endings,
        }

    @property
    def profile_root(self) -> str:
        return leaf_hash(_DOMAIN_PROFILE, self.to_canonical_dict())


CONSERVATIVE_PROFILE: Final[CNFProfile] = CNFProfile.conservative()


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CNFSelectedState:
    """Adapter input for an already selected/materialized typed state."""

    context: CNFSelectedStateContext
    context_root: str
    profile_id: str
    profile_root: str
    legal_state_root: str
    units: tuple[CNFStateUnit, ...]

    def __post_init__(self) -> None:
        if type(self.context) is not CNFSelectedStateContext:
            raise CNFError("selected_state.context must be exactly CNFSelectedStateContext")
        object.__setattr__(self, "context_root", _hash(self.context_root, "selected_state.context_root"))
        object.__setattr__(self, "profile_id", _token(self.profile_id, "selected_state.profile_id"))
        object.__setattr__(self, "profile_root", _hash(self.profile_root, "selected_state.profile_root"))
        object.__setattr__(self, "legal_state_root", _hash(self.legal_state_root, "selected_state.legal_state_root"))
        object.__setattr__(self, "units", tuple(self.units))
        if any(type(unit) is not CNFStateUnit for unit in self.units):
            raise CNFError("selected_state.units must contain exact CNFStateUnit carriers")

    @property
    def input_population_root(self) -> str:
        return _population_root(_DOMAIN_INPUT_POPULATION, (unit.input_unit_hash for unit in self.units))

    @property
    def selected_state_root(self) -> str:
        return leaf_hash(
            _DOMAIN_SELECTED_STATE,
            {
                "schema": f"{CNF_SCHEMA}.selected_state",
                "legal_state_root": self.legal_state_root,
                "context_root": self.context_root,
                "profile_id": self.profile_id,
                "profile_root": self.profile_root,
                "input_population_root": self.input_population_root,
            },
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": f"{CNF_SCHEMA}.selected_state",
            "legal_state_root": self.legal_state_root,
            "context_root": self.context_root,
            "profile_id": self.profile_id,
            "profile_root": self.profile_root,
            "input_population_root": self.input_population_root,
            "unit_count": len(self.units),
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CNFPredecessorEvidence:
    """Optional CTSF shadow evidence; it has no CNF or replay authority."""

    shadow_root: str
    residual_root: str
    observation_root: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "shadow_root", _hash(self.shadow_root, "predecessor.shadow_root"))
        object.__setattr__(self, "residual_root", _hash(self.residual_root, "predecessor.residual_root"))
        object.__setattr__(self, "observation_root", _hash(self.observation_root, "predecessor.observation_root"))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": f"{CNF_SCHEMA}.predecessor",
            "predecessor": CNF_PREDECESSOR,
            "shadow_root": self.shadow_root,
            "residual_root": self.residual_root,
            "observation_root": self.observation_root,
            "authority": CNF_AUTHORITY,
        }

    @property
    def commitment(self) -> str:
        return leaf_hash(_DOMAIN_PREDECESSOR, self.to_canonical_dict())


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CNFProjectedUnit:
    identity: CNFIntrinsicIdentity
    kind: str
    label: str
    order_key: str
    parent_identity: str | None
    occupancy: str
    text_payload: str
    facets: tuple[CNFFacet, ...]
    attributes: tuple[CNFAttribute, ...]
    source_unit_hash: str

    def __post_init__(self) -> None:
        if type(self.identity) is not CNFIntrinsicIdentity:
            raise CNFError("projected.identity must be exactly CNFIntrinsicIdentity")
        object.__setattr__(self, "kind", _token(self.kind, "projected.kind"))
        object.__setattr__(self, "label", _string(self.label, "projected.label", allow_empty=True))
        object.__setattr__(self, "order_key", _token(self.order_key, "projected.order_key"))
        if self.parent_identity is not None:
            object.__setattr__(self, "parent_identity", _token(self.parent_identity, "projected.parent_identity"))
        object.__setattr__(self, "occupancy", _string(self.occupancy, "projected.occupancy"))
        object.__setattr__(self, "text_payload", _string(self.text_payload, "projected.text_payload", allow_empty=True))
        object.__setattr__(self, "facets", _tuple_facets(self.facets))
        object.__setattr__(self, "attributes", _tuple_attributes(self.attributes))
        object.__setattr__(self, "source_unit_hash", _hash(self.source_unit_hash, "projected.source_unit_hash"))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": f"{CNF_SCHEMA}.projected_unit",
            "identity": self.identity.to_canonical_dict(),
            "kind": self.kind,
            "label": self.label,
            "order_key": self.order_key,
            "parent_identity": self.parent_identity,
            "occupancy": self.occupancy,
            "text_payload": self.text_payload,
            "facets": [facet.to_canonical_dict() for facet in self.facets],
            "attributes": [attribute.to_canonical_dict() for attribute in self.attributes],
            # Keep the input commitment in the canonical output row.  The
            # projection is re-derivable evidence, not a detached rendering;
            # omitting this field would allow two different input rows to
            # share an output commitment while retaining the same visible
            # payload.
            "source_unit_hash": self.source_unit_hash,
        }

    @property
    def output_unit_hash(self) -> str:
        return leaf_hash(_DOMAIN_OUTPUT_UNIT, self.to_canonical_dict())


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CNFWitness:
    input_unit_hash: str
    rule_id: str
    before_commitment: str
    after_commitment: str | None
    field: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "input_unit_hash", _hash(self.input_unit_hash, "witness.input_unit_hash"))
        object.__setattr__(self, "rule_id", _token(self.rule_id, "witness.rule_id"))
        object.__setattr__(self, "before_commitment", _hash(self.before_commitment, "witness.before_commitment"))
        if self.after_commitment is not None:
            object.__setattr__(self, "after_commitment", _hash(self.after_commitment, "witness.after_commitment"))
        object.__setattr__(self, "field", _token(self.field, "witness.field"))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": f"{CNF_SCHEMA}.witness",
            "input_unit_hash": self.input_unit_hash,
            "rule_id": self.rule_id,
            "before_commitment": self.before_commitment,
            "after_commitment": self.after_commitment,
            "field": self.field,
            "authority": CNF_AUTHORITY,
        }

    @property
    def witness_id(self) -> str:
        return leaf_hash(_DOMAIN_WITNESS, self.to_canonical_dict())


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CNFResidual:
    code: str
    input_unit_hash: str | None
    identity_key: str | None
    detail: str
    blocking: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "code", _token(self.code, "residual.code"))
        if self.input_unit_hash is not None:
            object.__setattr__(self, "input_unit_hash", _hash(self.input_unit_hash, "residual.input_unit_hash"))
        if self.identity_key is not None:
            object.__setattr__(self, "identity_key", _token(self.identity_key, "residual.identity_key"))
        object.__setattr__(self, "detail", _string(self.detail, "residual.detail"))
        if type(self.blocking) is not bool:
            raise CNFError("residual.blocking must be bool")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": f"{CNF_SCHEMA}.residual",
            "code": self.code,
            "input_unit_hash": self.input_unit_hash,
            "identity_key": self.identity_key,
            "detail": self.detail,
            "blocking": self.blocking,
            "authority": CNF_AUTHORITY,
        }

    @property
    def residual_id(self) -> str:
        return leaf_hash(_DOMAIN_RESIDUAL, self.to_canonical_dict())


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CNFDispositionRecord:
    input_unit_hash: str
    identity_key: str | None
    disposition: str
    rule_id: str
    witness_ids: tuple[str, ...] = ()
    residual_ids: tuple[str, ...] = ()
    output_identity_key: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "input_unit_hash", _hash(self.input_unit_hash, "disposition.input_unit_hash"))
        if self.identity_key is not None:
            object.__setattr__(self, "identity_key", _token(self.identity_key, "disposition.identity_key"))
        object.__setattr__(
            self,
            "disposition",
            _closed_value(self.disposition, CNFDisposition, "disposition.disposition"),
        )
        object.__setattr__(self, "rule_id", _string(self.rule_id, "disposition.rule_id"))
        object.__setattr__(self, "witness_ids", tuple(_hash(value, "disposition.witness_id") for value in self.witness_ids))
        object.__setattr__(self, "residual_ids", tuple(_hash(value, "disposition.residual_id") for value in self.residual_ids))
        if self.output_identity_key is not None:
            object.__setattr__(self, "output_identity_key", _token(self.output_identity_key, "disposition.output_identity_key"))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": f"{CNF_SCHEMA}.disposition",
            "input_unit_hash": self.input_unit_hash,
            "identity_key": self.identity_key,
            "disposition": self.disposition,
            "rule_id": self.rule_id,
            "witness_ids": list(self.witness_ids),
            "residual_ids": list(self.residual_ids),
            "output_identity_key": self.output_identity_key,
        }

    @property
    def disposition_hash(self) -> str:
        return leaf_hash(_DOMAIN_COVERAGE, self.to_canonical_dict())


def _population_root(domain: str, hashes: Iterable[str]) -> str:
    """Commit a population while retaining duplicate rows for diagnostics."""

    ordered = sorted(_hash(value, "population member") for value in hashes)
    return leaf_hash(domain, {"members": ordered})


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CNFAccount:
    status: str
    selected_state_root: str
    context_root: str
    profile_root: str
    input_population_root: str
    output_population_root: str
    coverage_root: str
    witness_root: str
    residual_root: str
    cnf_root: str | None
    strict: bool
    predecessor_commitment: str | None = None
    authority: str = CNF_AUTHORITY

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "status",
            _closed_value(self.status, CNFStatus, "account.status"),
        )
        object.__setattr__(self, 'selected_state_root', _hash(self.selected_state_root, "account.selected_state_root"))
        object.__setattr__(self, 'context_root', _hash(self.context_root, "account.context_root"))
        object.__setattr__(self, 'profile_root', _hash(self.profile_root, "account.profile_root"))
        object.__setattr__(self, 'input_population_root', _hash(self.input_population_root, "account.input_population_root"))
        object.__setattr__(self, 'output_population_root', _hash(self.output_population_root, "account.output_population_root"))
        object.__setattr__(self, 'coverage_root', _hash(self.coverage_root, "account.coverage_root"))
        object.__setattr__(self, 'witness_root', _hash(self.witness_root, "account.witness_root"))
        object.__setattr__(self, 'residual_root', _hash(self.residual_root, "account.residual_root"))
        if self.cnf_root is not None:
            object.__setattr__(self, "cnf_root", _hash(self.cnf_root, "account.cnf_root"))
        if type(self.strict) is not bool:
            raise CNFError("account.strict must be bool")
        object.__setattr__(self, "authority", _string(self.authority, "account.authority"))
        if self.predecessor_commitment is not None:
            object.__setattr__(self, "predecessor_commitment", _hash(self.predecessor_commitment, "account.predecessor_commitment"))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": f"{CNF_SCHEMA}.account",
            "status": self.status,
            "selected_state_root": self.selected_state_root,
            "context_root": self.context_root,
            "profile_root": self.profile_root,
            "input_population_root": self.input_population_root,
            "output_population_root": self.output_population_root,
            "coverage_root": self.coverage_root,
            "witness_root": self.witness_root,
            "residual_root": self.residual_root,
            "cnf_root": self.cnf_root,
            "strict": self.strict,
            "predecessor_commitment": self.predecessor_commitment,
            "authority": self.authority,
        }

    @property
    def account_root(self) -> str:
        return leaf_hash(_DOMAIN_ACCOUNT, self.to_canonical_dict())


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CNFProjection:
    status: str
    selected_state_root: str
    context_root: str
    profile_root: str
    projected_units: tuple[CNFProjectedUnit, ...]
    dispositions: tuple[CNFDispositionRecord, ...]
    witnesses: tuple[CNFWitness, ...]
    residuals: tuple[CNFResidual, ...]
    account: CNFAccount
    strict: bool
    predecessor: CNFPredecessorEvidence | None = None
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "status",
            _closed_value(self.status, CNFStatus, "projection.status"),
        )
        object.__setattr__(self, "selected_state_root", _hash(self.selected_state_root, "projection.selected_state_root"))
        object.__setattr__(self, "context_root", _hash(self.context_root, "projection.context_root"))
        object.__setattr__(self, "profile_root", _hash(self.profile_root, "projection.profile_root"))
        projected_units = tuple(self.projected_units)
        dispositions = tuple(self.dispositions)
        witnesses = tuple(self.witnesses)
        residuals = tuple(self.residuals)
        if any(type(unit) is not CNFProjectedUnit for unit in projected_units):
            raise CNFError("projection.projected_units must contain exact CNFProjectedUnit carriers")
        if any(type(record) is not CNFDispositionRecord for record in dispositions):
            raise CNFError("projection.dispositions must contain exact CNFDispositionRecord carriers")
        if any(type(witness) is not CNFWitness for witness in witnesses):
            raise CNFError("projection.witnesses must contain exact CNFWitness carriers")
        if any(type(residual) is not CNFResidual for residual in residuals):
            raise CNFError("projection.residuals must contain exact CNFResidual carriers")
        object.__setattr__(self, "projected_units", projected_units)
        object.__setattr__(self, "dispositions", dispositions)
        object.__setattr__(self, "witnesses", witnesses)
        object.__setattr__(self, "residuals", residuals)
        if type(self.account) is not CNFAccount:
            raise CNFError("projection.account must be exactly CNFAccount")
        if self.predecessor is not None and type(self.predecessor) is not CNFPredecessorEvidence:
            raise CNFError(
                "projection.predecessor must be exactly CNFPredecessorEvidence or None"
            )
        if type(self.strict) is not bool or type(self.replay_authorized) is not bool:
            raise CNFError("projection strict/replay_authorized fields must be bool")
        if self.replay_authorized:
            raise CNFError(
                "projection.replay_authorized is permanently false; "
                "a caller-carried flag cannot authorize replay"
            )

    @property
    def cnf_root(self) -> str | None:
        return self.account.cnf_root

    @property
    def account_root(self) -> str:
        return self.account.account_root

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": f"{CNF_SCHEMA}.projection",
            "status": self.status,
            "selected_state_root": self.selected_state_root,
            "context_root": self.context_root,
            "profile_root": self.profile_root,
            "projected_units": [unit.to_canonical_dict() for unit in self.projected_units],
            "dispositions": [record.to_canonical_dict() for record in self.dispositions],
            "witnesses": [witness.to_canonical_dict() for witness in self.witnesses],
            "residuals": [residual.to_canonical_dict() for residual in self.residuals],
            "account": self.account.to_canonical_dict(),
            "strict": self.strict,
            "predecessor": self.predecessor.to_canonical_dict() if self.predecessor is not None else None,
            "replay_authorized": self.replay_authorized,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CNFCheckIssue:
    code: str
    detail: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "code", _token(self.code, "check_issue.code"))
        object.__setattr__(self, "detail", _string(self.detail, "check_issue.detail"))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {"code": self.code, "detail": self.detail}


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CNFCheckReport:
    status: str
    issues: tuple[CNFCheckIssue, ...]
    recomputed_account_root: str
    result_root: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "status",
            _closed_value(self.status, CNFCheckStatus, "check.status"),
        )
        issues = tuple(self.issues)
        if any(type(issue) is not CNFCheckIssue for issue in issues):
            raise CNFError("check.issues must contain exact CNFCheckIssue carriers")
        object.__setattr__(self, "issues", issues)
        object.__setattr__(self, "recomputed_account_root", _hash(self.recomputed_account_root, "check.recomputed_account_root"))
        object.__setattr__(self, "result_root", leaf_hash(_DOMAIN_CHECK, self._body()))

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": f"{CNF_SCHEMA}.check",
            "status": self.status,
            "issues": [issue.to_canonical_dict() for issue in self.issues],
            "recomputed_account_root": self.recomputed_account_root,
        }

    def recompute_result_root(self) -> str:
        """Rebuild the checker report commitment from its typed body."""

        return leaf_hash(_DOMAIN_CHECK, self._body())

    def result_root_matches_body(self) -> bool:
        """Reject stale post-construction status/issue/root mutations."""

        try:
            return type(self.result_root) is str and self.result_root == self.recompute_result_root()
        except (AttributeError, TypeError, ValueError):
            return False

    @property
    def valid(self) -> bool:
        return (
            self.status in {CNFCheckStatus.VALID.value, CNFCheckStatus.VALID_BLOCKED.value}
            and not self.issues
            and self.result_root_matches_body()
        )

    @property
    def blocked(self) -> bool:
        return self.status == CNFCheckStatus.VALID_BLOCKED.value

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "result_root": self.result_root}


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _UnitDecision:
    index: int
    unit_hash: str
    identity_key: str | None
    disposition: str
    rule_id: str
    projected: CNFProjectedUnit | None
    witness_ids: tuple[str, ...]
    residual_ids: tuple[str, ...]


def _expected_disposition_for_check(
    unit: CNFStateUnit,
    profile: CNFProfile,
    *,
    global_blocked: bool,
    identity_counts: Counter[str],
    units_by_identity: Mapping[str, CNFStateUnit],
    cycle_members: set[str],
    child_counts: Counter[tuple[str | None, str]],
) -> CNFDisposition:
    """Re-derive one account disposition from typed input/profile facts."""

    unit_hash = unit.input_unit_hash
    if global_blocked or unit.identity is None:
        return CNFDisposition.BLOCKED
    identity_key = unit.identity.key
    if identity_counts[identity_key] > 1 or identity_key in cycle_members:
        return CNFDisposition.BLOCKED
    if unit.parent_identity is not None and unit.parent_identity not in units_by_identity:
        return CNFDisposition.BLOCKED
    if child_counts[(unit.parent_identity, unit.order_key)] > 1:
        return CNFDisposition.BLOCKED
    if _known_unit_residuals(unit, unit_hash, profile):
        return CNFDisposition.BLOCKED

    requested = unit.requested_disposition
    if requested is not None and requested not in {
        item.value for item in CNFDisposition
    }:
        return CNFDisposition.BLOCKED
    if requested == CNFDisposition.BLOCKED.value:
        return CNFDisposition.BLOCKED
    if requested in {
        CNFDisposition.STRUCTURALLY_COLLAPSED.value,
        CNFDisposition.EXPLICITLY_ELIDED.value,
    }:
        expected_rule = (
            _RULE_STRUCTURAL_COLLAPSE
            if requested == CNFDisposition.STRUCTURALLY_COLLAPSED.value
            else _RULE_EXPLICIT_ELISION
        )
        if (
            unit.disposition_rule_id != expected_rule
            or expected_rule not in profile.admitted_rule_ids
            or not _is_empty_payload(unit)
            or any(
                parent_identity == identity_key and count > 0
                for (parent_identity, _order_key), count in child_counts.items()
            )
        ):
            return CNFDisposition.BLOCKED
        return CNFDisposition(requested)

    expected_unit, changed = _project_unit(unit, unit_hash, profile)
    del expected_unit
    if requested == CNFDisposition.NORMALIZED.value:
        rule_id = unit.disposition_rule_id or _RULE_TEXT_ENCODING
        if rule_id not in profile.admitted_rule_ids or not changed:
            return CNFDisposition.BLOCKED
        return CNFDisposition.NORMALIZED
    if requested == CNFDisposition.RETAINED.value:
        return CNFDisposition.RETAINED if not changed else CNFDisposition.BLOCKED
    return CNFDisposition.NORMALIZED if changed else CNFDisposition.RETAINED


def _expected_disposition_proof(
    unit: CNFStateUnit,
    disposition: CNFDisposition,
    profile: CNFProfile,
) -> tuple[str, tuple[str, ...]]:
    """Rebuild the rule/witness obligations for one non-blocked row.

    The disposition enum alone is not an account proof: a caller can otherwise
    replace a normalized row with a forged rule (or drop its before/after
    witness) and recompute all aggregate roots coherently.  This helper stays
    on the typed CNF waist and mirrors the producer's narrow v0 rule families.
    Blocked rows are handled separately because parent propagation may retain a
    child witness while attaching a blocking residual.
    """

    if disposition is CNFDisposition.RETAINED:
        return unit.disposition_rule_id or "cnf.foundation.retain_input.v0", ()
    if disposition is CNFDisposition.STRUCTURALLY_COLLAPSED:
        rule_id = _RULE_STRUCTURAL_COLLAPSE
        witness = _witness(
            unit.input_unit_hash,
            rule_id,
            "unit",
            unit.to_canonical_dict(),
            None,
        )
        return rule_id, (witness.witness_id,)
    if disposition is CNFDisposition.EXPLICITLY_ELIDED:
        rule_id = _RULE_EXPLICIT_ELISION
        witness = _witness(
            unit.input_unit_hash,
            rule_id,
            "unit",
            unit.to_canonical_dict(),
            None,
        )
        return rule_id, (witness.witness_id,)
    if disposition is CNFDisposition.NORMALIZED:
        rule_id = unit.disposition_rule_id or _RULE_TEXT_ENCODING
        projected, changed = _project_unit(unit, unit.input_unit_hash, profile)
        if not changed:
            return rule_id, ()
        witness = _witness(
            unit.input_unit_hash,
            rule_id,
            "text_payload",
            unit.to_canonical_dict(),
            projected.to_canonical_dict(),
        )
        return rule_id, (witness.witness_id,)
    return unit.disposition_rule_id or "cnf.foundation.retain_input.v0", ()


def _normalise_text(text: str, profile: CNFProfile) -> str:
    result = text
    if profile.normalize_line_endings:
        result = result.replace("\r\n", "\n").replace("\r", "\n")
    if profile.normalize_nfc:
        result = unicodedata.normalize("NFC", result)
    return result


def _is_empty_payload(unit: CNFStateUnit) -> bool:
    return not unit.text_payload and all(
        not facet.text_payload and not facet.attributes for facet in unit.facets
    ) and not unit.attributes


def _project_unit(unit: CNFStateUnit, unit_hash: str, profile: CNFProfile) -> tuple[CNFProjectedUnit, bool]:
    text_payload = _normalise_text(unit.text_payload, profile)
    facets = tuple(
        CNFFacet(
            kind=facet.kind,
            text_payload=_normalise_text(facet.text_payload, profile),
            attributes=facet.attributes,
        )
        for facet in unit.facets
    )
    changed = text_payload != unit.text_payload or facets != unit.facets
    if unit.identity is None:
        raise CNFError("cannot project a unit without intrinsic identity")
    return (
        CNFProjectedUnit(
            identity=unit.identity,
            kind=unit.kind,
            label=unit.label,
            order_key=unit.order_key,
            parent_identity=unit.parent_identity,
            occupancy=unit.occupancy,
            text_payload=text_payload,
            facets=facets,
            attributes=unit.attributes,
            source_unit_hash=unit_hash,
        ),
        changed,
    )


def _residual(
    code: CNFResidualCode | str,
    unit: CNFStateUnit | None,
    detail: str,
) -> CNFResidual:
    return CNFResidual(
        code=str(code),
        input_unit_hash=unit.input_unit_hash if unit is not None else None,
        identity_key=unit.identity.key if unit is not None and unit.identity is not None else None,
        detail=detail,
    )


def _witness(unit_hash: str, rule_id: str, field: str, before: JsonValue, after: JsonValue | None) -> CNFWitness:
    before_commitment = leaf_hash(f"{_DOMAIN_WITNESS}.before", before)
    after_commitment = leaf_hash(f"{_DOMAIN_WITNESS}.after", after) if after is not None else None
    return CNFWitness(
        input_unit_hash=unit_hash,
        rule_id=rule_id,
        before_commitment=before_commitment,
        after_commitment=after_commitment,
        field=field,
    )


def _known_unit_residuals(
    unit: CNFStateUnit,
    unit_hash: str,
    profile: CNFProfile,
) -> list[CNFResidual]:
    residuals: list[CNFResidual] = []
    if unit.kind not in profile.supported_kinds:
        residuals.append(_residual(CNFResidualCode.UNKNOWN_NODE_KIND, unit, f"kind {unit.kind!r} is not in profile"))
    if unit.occupancy not in CNF_OCCUPANCY_VALUES:
        residuals.append(_residual(CNFResidualCode.UNKNOWN_OCCUPANCY, unit, f"occupancy {unit.occupancy!r} is not typed in v0"))
    facet_kinds = [facet.kind for facet in unit.facets]
    for kind in facet_kinds:
        if kind not in profile.supported_facets:
            residuals.append(_residual(CNFResidualCode.UNKNOWN_FACET, unit, f"facet {kind!r} is not in profile"))
    for kind in set(facet_kinds):
        if facet_kinds.count(kind) > 1:
            residuals.append(_residual(CNFResidualCode.DUPLICATE_FACET, unit, f"facet {kind!r} occurs more than once"))
    attribute_names = [attribute.name for attribute in unit.attributes]
    for name in attribute_names:
        if name not in profile.supported_attributes:
            residuals.append(_residual(CNFResidualCode.UNKNOWN_ATTRIBUTE, unit, f"attribute {name!r} is not in profile"))
    for name in set(attribute_names):
        if attribute_names.count(name) > 1:
            residuals.append(_residual(CNFResidualCode.DUPLICATE_ATTRIBUTE, unit, f"attribute {name!r} occurs more than once"))
    for extension in unit.extensions:
        residuals.append(_residual(CNFResidualCode.UNKNOWN_EXTENSION, unit, f"extension {extension.kind!r} has no v0 owner"))
    # A separate input hash parameter keeps the helper's intent explicit and
    # catches accidental future changes where ``unit`` is not the hashed row.
    if unit_hash != unit.input_unit_hash:
        raise CNFError("unit hash changed while validating the selected-state row")
    return residuals


def _cycle_members(units_by_identity: Mapping[str, CNFStateUnit]) -> set[str]:
    cycles: set[str] = set()
    for start in units_by_identity:
        seen: dict[str, int] = {}
        current: str | None = start
        while current is not None and current in units_by_identity:
            if current in seen:
                cycle = list(seen)[seen[current] :]
                cycles.update(cycle)
                break
            seen[current] = len(seen)
            current = units_by_identity[current].parent_identity
    return cycles


def project_selected_state(
    selected_state: CNFSelectedState,
    profile: CNFProfile = CONSERVATIVE_PROFILE,
    *,
    expected_context: CNFSelectedStateContext | None = None,
    strict: bool = False,
    predecessor: CNFPredecessorEvidence | None = None,
) -> CNFProjection:
    """Project selected typed state and emit a total account.

    ``selected_state`` is already selected/materialized input.  The optional
    ``expected_context`` is a caller-side binding check; it is never a fallback
    selector.  Any mismatch or unsupported feature blocks the account and
    leaves every input row represented in ``dispositions``.
    """

    if type(selected_state) is not CNFSelectedState:
        raise CNFError("selected_state must be exactly CNFSelectedState")
    if type(profile) is not CNFProfile:
        raise CNFError("profile must be exactly CNFProfile")
    if type(strict) is not bool:
        raise CNFError("strict must be bool")

    units = selected_state.units
    input_hashes = tuple(unit.input_unit_hash for unit in units)
    input_population_root = _population_root(_DOMAIN_INPUT_POPULATION, input_hashes)
    witnesses: list[CNFWitness] = []
    residuals: list[CNFResidual] = []
    global_residuals: list[CNFResidual] = []

    if selected_state.context_root != selected_state.context.context_root:
        global_residuals.append(_residual(CNFResidualCode.CONTEXT_MISMATCH, None, "selected context root does not rederive"))
    if expected_context is not None and expected_context.context_root != selected_state.context_root:
        global_residuals.append(
            _residual(
                CNFResidualCode.CONTEXT_MISMATCH,
                None,
                "selected context differs from the caller-supplied expected context",
            )
        )
    if selected_state.profile_id != profile.profile_id or selected_state.profile_root != profile.profile_root:
        global_residuals.append(
            _residual(
                CNFResidualCode.PROFILE_MISMATCH,
                None,
                "selected profile id/root differs from the requested profile",
            )
        )
    residuals.extend(global_residuals)

    identity_counts = Counter(unit.identity.key for unit in units if unit.identity is not None)
    units_by_identity: dict[str, CNFStateUnit] = {}
    for unit in units:
        if unit.identity is not None and identity_counts[unit.identity.key] == 1:
            units_by_identity[unit.identity.key] = unit
    cycle_members = _cycle_members(units_by_identity)

    child_counts: Counter[tuple[str | None, str]] = Counter((unit.parent_identity, unit.order_key) for unit in units)
    decisions: list[_UnitDecision] = []
    decision_by_identity: dict[str, list[int]] = defaultdict(list)

    def add_unit_residual(unit: CNFStateUnit, code: CNFResidualCode, detail: str) -> str:
        item = _residual(code, unit, detail)
        residuals.append(item)
        return item.residual_id

    for index, unit in enumerate(units):
        unit_hash = unit.input_unit_hash
        identity_key = unit.identity.key if unit.identity is not None else None
        unit_residuals = list(_known_unit_residuals(unit, unit_hash, profile))
        residual_ids = [item.residual_id for item in unit_residuals]
        residuals.extend(unit_residuals)
        if unit.identity is None:
            residual_ids.append(add_unit_residual(unit, CNFResidualCode.MISSING_INTRINSIC_IDENTITY, "adapter row has no intrinsic identity"))
        elif identity_counts[unit.identity.key] > 1:
            residual_ids.append(add_unit_residual(unit, CNFResidualCode.DUPLICATE_INTRINSIC_IDENTITY, f"identity {unit.identity.key!r} occurs {identity_counts[unit.identity.key]} times"))
        if unit.parent_identity is not None and unit.parent_identity not in units_by_identity:
            residual_ids.append(add_unit_residual(unit, CNFResidualCode.MISSING_PARENT, f"parent identity {unit.parent_identity!r} is absent or duplicated"))
        if child_counts[(unit.parent_identity, unit.order_key)] > 1:
            residual_ids.append(add_unit_residual(unit, CNFResidualCode.DUPLICATE_ORDER_KEY, f"order key {unit.order_key!r} is duplicated under the same parent"))
        if identity_key is not None and identity_key in cycle_members:
            residual_ids.append(add_unit_residual(unit, CNFResidualCode.STRUCTURAL_CYCLE, "parent relationship is cyclic"))

        requested = unit.requested_disposition
        projected: CNFProjectedUnit | None = None
        witness_ids: tuple[str, ...] = ()
        rule_id = unit.disposition_rule_id or "cnf.foundation.retain_input.v0"
        disposition = CNFDisposition.BLOCKED.value
        if not residual_ids and not global_residuals:
            if requested is not None and requested not in {item.value for item in CNFDisposition}:
                residual_ids.append(add_unit_residual(unit, CNFResidualCode.UNKNOWN_DISPOSITION, f"disposition {requested!r} is not a closed v0 value"))
            elif requested == CNFDisposition.BLOCKED.value:
                residual_ids.append(add_unit_residual(unit, CNFResidualCode.EXPLICIT_BLOCK, "adapter explicitly blocked this row"))
            elif requested in {CNFDisposition.STRUCTURALLY_COLLAPSED.value, CNFDisposition.EXPLICITLY_ELIDED.value}:
                expected_rule = _RULE_STRUCTURAL_COLLAPSE if requested == CNFDisposition.STRUCTURALLY_COLLAPSED.value else _RULE_EXPLICIT_ELISION
                if rule_id != expected_rule or rule_id not in profile.admitted_rule_ids:
                    residual_ids.append(add_unit_residual(unit, CNFResidualCode.PROFILE_RULE_NOT_ADMITTED, f"rule {rule_id!r} is not admitted by this profile"))
                elif not _is_empty_payload(unit):
                    residual_ids.append(add_unit_residual(unit, CNFResidualCode.DIRECTIVE_HAS_CONTENT, "collapse/elision directive carries typed content"))
                elif any(child.parent_identity == identity_key for child in units if identity_key is not None):
                    residual_ids.append(add_unit_residual(unit, CNFResidualCode.DIRECTIVE_HAS_CHILDREN, "collapse/elision would hide active descendants"))
                else:
                    witness = _witness(unit_hash, rule_id, "unit", unit.to_canonical_dict(), None)
                    witnesses.append(witness)
                    witness_ids = (witness.witness_id,)
                    disposition = requested
            elif requested == CNFDisposition.NORMALIZED.value:
                if not unit.disposition_rule_id:
                    rule_id = _RULE_TEXT_ENCODING
                if rule_id not in profile.admitted_rule_ids:
                    residual_ids.append(add_unit_residual(unit, CNFResidualCode.PROFILE_RULE_NOT_ADMITTED, f"rule {rule_id!r} is not admitted by this profile"))
                else:
                    projected, changed = _project_unit(unit, unit_hash, profile)
                    if not changed:
                        residual_ids.append(add_unit_residual(unit, CNFResidualCode.DISPOSITION_CONFLICT, "normalized directive changed no typed text field"))
                    else:
                        witness = _witness(unit_hash, rule_id, "text_payload", unit.to_canonical_dict(), projected.to_canonical_dict())
                        witnesses.append(witness)
                        witness_ids = (witness.witness_id,)
                        disposition = CNFDisposition.NORMALIZED.value
            elif requested == CNFDisposition.RETAINED.value:
                projected, changed = _project_unit(unit, unit_hash, profile)
                if changed:
                    residual_ids.append(add_unit_residual(unit, CNFResidualCode.DISPOSITION_CONFLICT, "retained directive conflicts with profile text encoding normalization"))
                else:
                    disposition = CNFDisposition.RETAINED.value
            else:
                projected, changed = _project_unit(unit, unit_hash, profile)
                if changed:
                    rule_id = _RULE_TEXT_ENCODING
                    witness = _witness(unit_hash, rule_id, "text_payload", unit.to_canonical_dict(), projected.to_canonical_dict())
                    witnesses.append(witness)
                    witness_ids = (witness.witness_id,)
                    disposition = CNFDisposition.NORMALIZED.value
                else:
                    disposition = CNFDisposition.RETAINED.value

        if residual_ids:
            disposition = CNFDisposition.BLOCKED.value
            projected = None
        decision = _UnitDecision(
            index=index,
            unit_hash=unit_hash,
            identity_key=identity_key,
            disposition=disposition,
            rule_id=rule_id,
            projected=projected,
            witness_ids=tuple(witness_ids),
            residual_ids=tuple(residual_ids),
        )
        decisions.append(decision)
        if identity_key is not None:
            decision_by_identity[identity_key].append(index)

    # Propagate a blocking parent status without constructing a replacement
    # tree.  A child remains accounted exactly once and is never silently
    # retained under an absent/collapsed parent.
    changed = True
    while changed:
        changed = False
        refreshed: list[_UnitDecision] = []
        for decision in decisions:
            unit = units[decision.index]
            if decision.disposition == CNFDisposition.BLOCKED.value or unit.parent_identity is None:
                refreshed.append(decision)
                continue
            parents = (
                decision_by_identity[unit.parent_identity]
                if unit.parent_identity in decision_by_identity
                else []
            )
            if len(parents) != 1:
                refreshed.append(decision)
                continue
            parent = decisions[parents[0]]
            if parent.disposition in {
                CNFDisposition.BLOCKED.value,
                CNFDisposition.STRUCTURALLY_COLLAPSED.value,
                CNFDisposition.EXPLICITLY_ELIDED.value,
            }:
                item = _residual(CNFResidualCode.PARENT_NOT_PROJECTED, unit, f"parent {unit.parent_identity!r} is not retained in the projection")
                residuals.append(item)
                refreshed.append(
                    _UnitDecision(
                        index=decision.index,
                        unit_hash=decision.unit_hash,
                        identity_key=decision.identity_key,
                        disposition=CNFDisposition.BLOCKED.value,
                        rule_id=decision.rule_id,
                        projected=None,
                        witness_ids=decision.witness_ids,
                        residual_ids=(
                            *decision.residual_ids,
                            item.residual_id,
                        ),
                    )
                )
                changed = True
            else:
                refreshed.append(decision)
        decisions = refreshed

    projected_units = tuple(
        sorted(
            (decision.projected for decision in decisions if decision.projected is not None),
            key=lambda unit: (unit.parent_identity or "", unit.order_key, unit.identity.key),
        )
    )
    dispositions = tuple(
        CNFDispositionRecord(
            input_unit_hash=decision.unit_hash,
            identity_key=decision.identity_key,
            disposition=decision.disposition,
            rule_id=decision.rule_id,
            witness_ids=decision.witness_ids,
            residual_ids=decision.residual_ids,
            output_identity_key=decision.projected.identity.key if decision.projected is not None else None,
        )
        for decision in decisions
    )
    output_population_root = _population_root(_DOMAIN_OUTPUT_POPULATION, (unit.output_unit_hash for unit in projected_units))
    coverage_root = _population_root(_DOMAIN_COVERAGE, (record.disposition_hash for record in dispositions))
    witness_root = _population_root(_DOMAIN_WITNESS, (witness.witness_id for witness in witnesses))
    residual_root = _population_root(_DOMAIN_RESIDUAL, (residual.residual_id for residual in residuals))
    is_blocked = bool(residuals) or any(record.disposition == CNFDisposition.BLOCKED.value for record in dispositions)
    status = CNFStatus.BLOCKED.value if is_blocked else CNFStatus.COMPLETE.value
    cnf_root = None if is_blocked else leaf_hash(
        _DOMAIN_CNF,
        {
            "schema": f"{CNF_SCHEMA}.projection",
            "context_root": selected_state.context_root,
            "profile_root": profile.profile_root,
            "output_population_root": output_population_root,
        },
    )
    predecessor_commitment = predecessor.commitment if predecessor is not None else None
    account = CNFAccount(
        status=status,
        selected_state_root=selected_state.selected_state_root,
        context_root=selected_state.context_root,
        profile_root=profile.profile_root,
        input_population_root=input_population_root,
        output_population_root=output_population_root,
        coverage_root=coverage_root,
        witness_root=witness_root,
        residual_root=residual_root,
        cnf_root=cnf_root,
        strict=strict,
        predecessor_commitment=predecessor_commitment,
    )
    return CNFProjection(
        status=status,
        selected_state_root=selected_state.selected_state_root,
        context_root=selected_state.context_root,
        profile_root=profile.profile_root,
        projected_units=projected_units,
        dispositions=dispositions,
        witnesses=tuple(witnesses),
        residuals=tuple(residuals),
        account=account,
        strict=strict,
        predecessor=predecessor,
        replay_authorized=False,
    )


def check_cnf_projection(
    projection: CNFProjection,
    selected_state: CNFSelectedState,
    profile: CNFProfile = CONSERVATIVE_PROFILE,
    *,
    expected_context: CNFSelectedStateContext | None = None,
) -> CNFCheckReport:
    """Independently rederive a projection account from its typed carriers."""

    # Keep the checker at the typed waist.  A subclass can override a derived
    # root property (for example ``account_root`` or ``profile_root``) while
    # retaining the carrier's shape; accepting it here would make stale or
    # lookalike commitments participate in rederivation.  The independent
    # expected-universe checker has the corresponding boundary for its two
    # inputs; this local checker must enforce the same rule for all of its
    # carriers before dereferencing any root.
    if type(projection) is not CNFProjection:
        raise CNFError("projection must be exactly CNFProjection")
    if type(selected_state) is not CNFSelectedState:
        raise CNFError("selected_state must be exactly CNFSelectedState")
    if type(profile) is not CNFProfile:
        raise CNFError("profile must be exactly CNFProfile")
    if expected_context is not None and type(expected_context) is not CNFSelectedStateContext:
        raise CNFError("expected_context must be exactly CNFSelectedStateContext or None")

    issues: list[CNFCheckIssue] = []
    residual_codes = {residual.code for residual in projection.residuals}
    if projection.replay_authorized:
        issues.append(
            CNFCheckIssue(
                code=CNFResidualCode.AUTHORITY_NOT_PROJECTION_ONLY.value,
                detail="projection marked replay_authorized",
            )
        )
    if projection.account.authority != CNF_AUTHORITY:
        issues.append(
            CNFCheckIssue(
                code=CNFResidualCode.AUTHORITY_NOT_PROJECTION_ONLY.value,
                detail="account authority is not projection_only",
            )
        )
    expected_context_root = expected_context.context_root if expected_context is not None else selected_state.context_root
    if (
        selected_state.context_root != selected_state.context.context_root
        or expected_context_root != selected_state.context_root
    ) and CNFResidualCode.CONTEXT_MISMATCH.value not in residual_codes:
        issues.append(
            CNFCheckIssue(
                code=CNFResidualCode.CONTEXT_MISMATCH.value,
                detail="context root does not match the selected/context binding",
            )
        )
    if (
        selected_state.profile_id != profile.profile_id
        or selected_state.profile_root != profile.profile_root
    ) and CNFResidualCode.PROFILE_MISMATCH.value not in residual_codes:
        issues.append(
            CNFCheckIssue(
                code=CNFResidualCode.PROFILE_MISMATCH.value,
                detail="profile id/root does not match the selected binding",
            )
        )
    if projection.account.selected_state_root != selected_state.selected_state_root:
        issues.append(
            CNFCheckIssue(
                code=CNFResidualCode.ACCOUNT_ROOT_MISMATCH.value,
                detail="selected_state_root differs",
            )
        )
    if projection.account.context_root != selected_state.context_root or projection.context_root != selected_state.context_root:
        issues.append(
            CNFCheckIssue(
                code=CNFResidualCode.ACCOUNT_ROOT_MISMATCH.value,
                detail="context_root differs",
            )
        )
    if projection.account.profile_root != profile.profile_root or projection.profile_root != profile.profile_root:
        issues.append(
            CNFCheckIssue(
                code=CNFResidualCode.ACCOUNT_ROOT_MISMATCH.value,
                detail="profile_root differs",
            )
        )

    expected_hashes = [unit.input_unit_hash for unit in selected_state.units]
    actual_hashes = [record.input_unit_hash for record in projection.dispositions]
    if Counter(expected_hashes) != Counter(actual_hashes) or len(expected_hashes) != len(actual_hashes):
        issues.append(
            CNFCheckIssue(
                code=CNFResidualCode.ACCOUNT_POPULATION_MISMATCH.value,
                detail="disposition population is not exactly the input population",
            )
        )
    input_population_root = _population_root(_DOMAIN_INPUT_POPULATION, expected_hashes)
    if projection.account.input_population_root != input_population_root:
        issues.append(
            CNFCheckIssue(
                code=CNFResidualCode.ACCOUNT_ROOT_MISMATCH.value,
                detail="input population root does not rederive",
            )
        )

    # The aggregate roots above are not enough to prove account conservation:
    # a forged projection could carry a well-formed witness/residual/output
    # row that is absent from every disposition, or point one disposition at a
    # row owned by another input.  Keep this check at the typed account waist;
    # it does not infer identity, selection, or legal meaning from any row.
    def account_issue(
        code: CNFResidualCode | str,
        subject: str,
        detail: str,
    ) -> CNFCheckIssue:
        code_value = code.value if isinstance(code, CNFResidualCode) else code
        return CNFCheckIssue(
            code=code_value,
            detail=f"{subject}: {detail}",
        )

    selected_by_input: dict[str, list[CNFStateUnit]] = defaultdict(list)
    for unit in selected_state.units:
        selected_by_input[unit.input_unit_hash].append(unit)
    identity_counts = Counter(
        unit.identity.key for unit in selected_state.units if unit.identity is not None
    )
    units_by_identity: dict[str, CNFStateUnit] = {}
    for unit in selected_state.units:
        if unit.identity is not None and identity_counts[unit.identity.key] == 1:
            units_by_identity[unit.identity.key] = unit
    cycle_members = _cycle_members(units_by_identity)
    child_counts: Counter[tuple[str | None, str]] = Counter(
        (unit.parent_identity, unit.order_key) for unit in selected_state.units
    )
    global_blocked = (
        selected_state.context_root != selected_state.context.context_root
        or expected_context_root != selected_state.context_root
        or selected_state.profile_id != profile.profile_id
        or selected_state.profile_root != profile.profile_root
    )
    expected_dispositions = {
        unit.input_unit_hash: _expected_disposition_for_check(
            unit,
            profile,
            global_blocked=global_blocked,
            identity_counts=identity_counts,
            units_by_identity=units_by_identity,
            cycle_members=cycle_members,
            child_counts=child_counts,
        )
        for unit in selected_state.units
    }
    # A projected child cannot survive a blocked/collapsed/elided parent.  The
    # checker repeats this typed propagation so a coherent forged account
    # cannot hide an ancestor-owned reference failure.
    for _ in range(len(selected_state.units)):
        changed = False
        for unit in selected_state.units:
            if unit.parent_identity is None:
                continue
            parent = units_by_identity.get(unit.parent_identity)
            if parent is None:
                continue
            parent_disposition = expected_dispositions.get(parent.input_unit_hash)
            if parent_disposition in {
                CNFDisposition.BLOCKED,
                CNFDisposition.STRUCTURALLY_COLLAPSED,
                CNFDisposition.EXPLICITLY_ELIDED,
            } and expected_dispositions.get(unit.input_unit_hash) not in {
                CNFDisposition.BLOCKED,
            }:
                expected_dispositions[unit.input_unit_hash] = CNFDisposition.BLOCKED
                changed = True
        if not changed:
            break

    dispositions_by_input: dict[str, list[CNFDispositionRecord]] = defaultdict(list)
    for record in projection.dispositions:
        dispositions_by_input[record.input_unit_hash].append(record)

    for unit in selected_state.units:
        if unit.parent_identity is not None and (
            identity_counts[unit.parent_identity] != 1
        ):
            issues.append(
                account_issue(
                    CNFResidualCode.PARENT_REFERENCE_MISMATCH,
                    f"selected[{unit.input_unit_hash}].parent_identity",
                    f"parent {unit.parent_identity!r} is not exactly one selected identity",
                )
            )
    valid_dispositions = {item.value for item in CNFDisposition}
    for record in projection.dispositions:
        if record.disposition not in valid_dispositions:
            issues.append(
                account_issue(
                    CNFResidualCode.DISPOSITION_VOCABULARY,
                    f"disposition[{record.input_unit_hash}].disposition",
                    f"{record.disposition!r} is not a registered v0 disposition",
                )
            )
            continue
        candidates = (
            selected_by_input[record.input_unit_hash]
            if record.input_unit_hash in selected_by_input
            else []
        )
        if len(candidates) != 1:
            issues.append(
                account_issue(
                    CNFResidualCode.DISPOSITION_IDENTITY_MISMATCH,
                    f"disposition[{record.input_unit_hash}].identity_key",
                    "disposition must bind exactly one selected input unit",
                )
            )
            continue
        selected_unit = require_unique_element(
            candidates,
            subject=f"disposition[{record.input_unit_hash}].selected_input_unit",
        )
        selected_identity = (
            selected_unit.identity.key if selected_unit.identity is not None else None
        )
        if record.identity_key != selected_identity:
            issues.append(
                account_issue(
                    CNFResidualCode.DISPOSITION_IDENTITY_MISMATCH,
                    f"disposition[{record.input_unit_hash}].identity_key",
                    f"expected={selected_identity!r}; actual={record.identity_key!r}",
                )
            )
        expected_disposition = expected_dispositions.get(record.input_unit_hash)
        if (
            expected_disposition is not None
            and record.disposition != expected_disposition.value
        ):
            issues.append(
                account_issue(
                    CNFResidualCode.DISPOSITION_STATUS_MISMATCH,
                    f"disposition[{record.input_unit_hash}].disposition",
                    f"expected={expected_disposition.value!r}; actual={record.disposition!r}",
                )
            )
        if expected_disposition is not None:
            if expected_disposition is CNFDisposition.BLOCKED:
                # A global context/profile blocker has no unit-owned residual;
                # every other blocked row must retain a local residual witness.
                # Parent propagation also attaches PARENT_NOT_PROJECTED, so it
                # remains covered by this conservation check.
                if not global_blocked and not record.residual_ids:
                    issues.append(
                        account_issue(
                            CNFResidualCode.DISPOSITION_RESIDUAL_REFERENCE_MISMATCH,
                            f"disposition[{record.input_unit_hash}].residual_ids",
                            "blocked disposition lacks a unit-owned residual witness",
                        )
                    )
            elif record.disposition == expected_disposition.value:
                expected_rule, expected_witness_ids = _expected_disposition_proof(
                    selected_unit, expected_disposition, profile
                )
                if record.rule_id != expected_rule:
                    issues.append(
                        account_issue(
                            CNFResidualCode.DISPOSITION_RULE_MISMATCH,
                            f"disposition[{record.input_unit_hash}].rule_id",
                            f"expected={expected_rule!r}; actual={record.rule_id!r}",
                        )
                    )
                if tuple(sorted(record.witness_ids)) != tuple(sorted(expected_witness_ids)):
                    issues.append(
                        account_issue(
                            CNFResidualCode.DISPOSITION_WITNESS_MISMATCH,
                            f"disposition[{record.input_unit_hash}].witness_ids",
                            "witness commitments do not match the expected before/after proof",
                        )
                    )

    witnesses_by_id: dict[str, list[CNFWitness]] = defaultdict(list)
    for witness in projection.witnesses:
        witnesses_by_id[witness.witness_id].append(witness)
    witness_references: Counter[str] = Counter()
    for record in projection.dispositions:
        for witness_id in record.witness_ids:
            witness_references[witness_id] += 1
            owned = (
                witnesses_by_id[witness_id]
                if witness_id in witnesses_by_id
                else []
            )
            if not owned:
                issues.append(
                    account_issue(
                        CNFResidualCode.DISPOSITION_WITNESS_REFERENCE_MISMATCH.value,
                        f"disposition[{record.input_unit_hash}].witness_ids",
                        f"witness {witness_id!r} is not present in the projection witness population",
                    )
                )
            elif any(item.input_unit_hash != record.input_unit_hash for item in owned):
                issues.append(
                    account_issue(
                        CNFResidualCode.WITNESS_OWNERSHIP_MISMATCH.value,
                        f"witness[{witness_id}].input_unit_hash",
                        "witness is referenced by a disposition for a different input unit; "
                        f"expected={record.input_unit_hash}; "
                        f"actual={','.join(item.input_unit_hash for item in owned)}",
                    )
                )
    for witness_id, owned in witnesses_by_id.items():
        if len(owned) > 1:
            issues.append(
                account_issue(
                    CNFResidualCode.DUPLICATE_WITNESS.value,
                    f"witness[{witness_id}]",
                    "witness population contains duplicate commitments",
                )
            )
        if witness_references[witness_id] != 1:
            issues.append(
                account_issue(
                        CNFResidualCode.WITNESS_OWNERSHIP_MISMATCH.value,
                        f"witness[{witness_id}].owner",
                        "every witness must be referenced by exactly one disposition; "
                        f"expected=1; actual={witness_references[witness_id]}",
                )
            )

    residuals_by_id: dict[str, list[CNFResidual]] = defaultdict(list)
    for residual in projection.residuals:
        residuals_by_id[residual.residual_id].append(residual)
    residual_references: Counter[str] = Counter()
    for record in projection.dispositions:
        for residual_id in record.residual_ids:
            residual_references[residual_id] += 1
            owned = (
                residuals_by_id[residual_id]
                if residual_id in residuals_by_id
                else []
            )
            if not owned:
                issues.append(
                    account_issue(
                        CNFResidualCode.DISPOSITION_RESIDUAL_REFERENCE_MISMATCH.value,
                        f"disposition[{record.input_unit_hash}].residual_ids",
                        f"residual {residual_id!r} is not present in the projection residual population",
                    )
                )
            elif any(
                item.input_unit_hash != record.input_unit_hash
                for item in owned
            ):
                issues.append(
                    account_issue(
                        CNFResidualCode.RESIDUAL_OWNERSHIP_MISMATCH.value,
                        f"residual[{residual_id}].input_unit_hash",
                        "unit residual is referenced by a disposition for a different input unit; "
                        f"expected={record.input_unit_hash}; "
                        "actual="
                        f"{','.join(item.input_unit_hash or '<global>' for item in owned)}",
                    )
                )
    for residual_id, owned in residuals_by_id.items():
        if len(owned) > 1:
            issues.append(
                account_issue(
                    CNFResidualCode.DUPLICATE_RESIDUAL.value,
                    f"residual[{residual_id}]",
                    "residual population contains duplicate commitments",
                )
            )
        for residual in owned:
            if residual.input_unit_hash is None:
                if residual.identity_key is not None:
                    issues.append(
                        account_issue(
                            CNFResidualCode.RESIDUAL_IDENTITY_MISMATCH,
                            f"residual[{residual_id}].identity_key",
                            "global residuals cannot bind a unit identity",
                        )
                    )
                continue
            candidates = (
                selected_by_input[residual.input_unit_hash]
                if residual.input_unit_hash in selected_by_input
                else []
            )
            if len(candidates) == 1:
                selected_for_residual = require_unique_element(
                    candidates,
                    subject=f"residual[{residual_id}].selected_input_unit",
                )
                expected_identity = (
                    selected_for_residual.identity.key
                    if selected_for_residual.identity is not None
                    else None
                )
            else:
                expected_identity = None
            if len(candidates) != 1 or residual.identity_key != expected_identity:
                issues.append(
                    account_issue(
                        CNFResidualCode.RESIDUAL_IDENTITY_MISMATCH,
                        f"residual[{residual_id}].identity_key",
                        f"expected={expected_identity!r}; actual={residual.identity_key!r}",
                    )
                )
        # Global residuals intentionally belong to the account rather than a
        # unit disposition.  Unit-scoped residuals must have one owner.
        if any(item.input_unit_hash is not None for item in owned) and residual_references[residual_id] != 1:
            issues.append(
                account_issue(
                        CNFResidualCode.RESIDUAL_OWNERSHIP_MISMATCH.value,
                        f"residual[{residual_id}].owner",
                        "every unit-scoped residual must be referenced by exactly one disposition; "
                        f"expected=1; actual={residual_references[residual_id]}",
                )
            )
        if all(item.input_unit_hash is None for item in owned) and residual_references[residual_id] != 0:
            issues.append(
                account_issue(
                        CNFResidualCode.RESIDUAL_OWNERSHIP_MISMATCH.value,
                        f"residual[{residual_id}].owner",
                        "global residuals cannot be attached to a unit disposition; "
                        f"expected=0; actual={residual_references[residual_id]}",
                )
            )

    output_by_source: dict[str, list[CNFProjectedUnit]] = defaultdict(list)
    for unit in projection.projected_units:
        output_by_source[unit.source_unit_hash].append(unit)
    projected_identity_keys = {
        unit.identity.key for unit in projection.projected_units
    }
    for source_unit_hash, outputs in output_by_source.items():
        owners = (
            dispositions_by_input[source_unit_hash]
            if source_unit_hash in dispositions_by_input
            else []
        )
        if len(outputs) != 1 or len(owners) != 1:
            issues.append(
                account_issue(
                        CNFResidualCode.OUTPUT_OWNERSHIP_MISMATCH.value,
                        f"output[{source_unit_hash}].owner",
                        "each projected output must be owned by exactly one disposition; "
                        f"expected=one output and one owner; "
                        f"actual={len(outputs)} outputs and {len(owners)} owners",
                )
            )
        elif owners[0].output_identity_key != outputs[0].identity.key:
            issues.append(
                account_issue(
                        CNFResidualCode.OUTPUT_OWNERSHIP_MISMATCH.value,
                        f"output[{source_unit_hash}].identity",
                        "projected output identity differs from its disposition owner; "
                        f"expected={owners[0].output_identity_key}; "
                        f"actual={outputs[0].identity.key}",
                    )
                )
        selected_candidates = (
            selected_by_input[source_unit_hash]
            if source_unit_hash in selected_by_input
            else []
        )
        if len(selected_candidates) == 1 and len(outputs) == 1:
            selected_unit = require_unique_element(
                selected_candidates,
                subject=f"output[{source_unit_hash}].selected_input_unit",
            )
            if selected_unit.identity is not None:
                expected_output, _changed = _project_unit(
                    selected_unit,
                    source_unit_hash,
                    profile,
                )
                if outputs[0].to_canonical_dict() != expected_output.to_canonical_dict():
                    issues.append(
                        account_issue(
                            CNFResidualCode.PAYLOAD_REDERIVATION_MISMATCH,
                            f"output[{source_unit_hash}]",
                            "projected payload is not re-derivable from the selected unit and profile",
                        )
                    )
                if outputs[0].parent_identity != selected_unit.parent_identity:
                    issues.append(
                        account_issue(
                            CNFResidualCode.PARENT_REFERENCE_MISMATCH,
                            f"output[{source_unit_hash}].parent_identity",
                            f"expected={selected_unit.parent_identity!r}; "
                            f"actual={outputs[0].parent_identity!r}",
                        )
                    )
                if outputs[0].parent_identity is not None and (
                    outputs[0].parent_identity not in projected_identity_keys
                ):
                    issues.append(
                        account_issue(
                            CNFResidualCode.PARENT_REFERENCE_MISMATCH,
                            f"output[{source_unit_hash}].parent_identity",
                            "projected output parent is not present in the projected identity set",
                        )
                    )
    for input_unit_hash, owners in dispositions_by_input.items():
        outputs = (
            output_by_source[input_unit_hash]
            if input_unit_hash in output_by_source
            else []
        )
        for owner in owners:
            expects_output = owner.disposition in {
                CNFDisposition.RETAINED.value,
                CNFDisposition.NORMALIZED.value,
            }
            if expects_output:
                if (
                    len(outputs) != 1
                    or owner.output_identity_key is None
                    or owner.output_identity_key != owner.identity_key
                ):
                    issues.append(
                        account_issue(
                            CNFResidualCode.DISPOSITION_OUTPUT_MISMATCH,
                            f"disposition[{input_unit_hash}].output_identity_key",
                            "retained/normalized dispositions require exactly one output "
                            "whose identity equals the disposition identity",
                        )
                    )
            elif outputs or owner.output_identity_key is not None:
                issues.append(
                    account_issue(
                        CNFResidualCode.DISPOSITION_OUTPUT_MISMATCH,
                        f"disposition[{input_unit_hash}].output_identity_key",
                        "collapsed, elided, and blocked dispositions cannot own an output",
                    )
                )
            if owner.output_identity_key is None and outputs:
                issues.append(
                    account_issue(
                        CNFResidualCode.OUTPUT_OWNERSHIP_MISMATCH.value,
                        f"disposition[{input_unit_hash}].output_identity_key",
                        "a disposition without an output identity owns a projected output",
                    )
                )
            elif owner.output_identity_key is not None and (
                len(outputs) != 1
                or outputs[0].identity.key != owner.output_identity_key
            ):
                issues.append(
                    account_issue(
                        CNFResidualCode.OUTPUT_OWNERSHIP_MISMATCH.value,
                        f"disposition[{input_unit_hash}].output_identity_key",
                        "a disposition output identity is not represented by exactly one projected output; "
                        f"expected={owner.output_identity_key}; "
                        f"actual={','.join(unit.identity.key for unit in outputs) or '<none>'}",
                    )
                )

    ordered_outputs = tuple(
        sorted(
            projection.projected_units,
            key=lambda unit: (
                unit.parent_identity or "",
                unit.order_key,
                unit.identity.key,
            ),
        )
    )
    if projection.projected_units != ordered_outputs:
        issues.append(
            CNFCheckIssue(
                code=CNFResidualCode.OUTPUT_ORDER_MISMATCH.value,
                detail="projected output order is not the profile-independent canonical order",
            )
        )

    for key, count in identity_counts.items():
        if count > 1 and CNFResidualCode.DUPLICATE_INTRINSIC_IDENTITY.value not in residual_codes:
            issues.append(
                CNFCheckIssue(
                    code=CNFResidualCode.DUPLICATE_INTRINSIC_IDENTITY.value,
                    detail=f"identity {key!r} occurs {count} times",
                )
            )
    output_keys = [unit.identity.key for unit in projection.projected_units]
    if len(output_keys) != len(set(output_keys)):
        issues.append(
            CNFCheckIssue(
                code=CNFResidualCode.DUPLICATE_INTRINSIC_IDENTITY.value,
                detail="projected output contains duplicate intrinsic identities",
            )
        )

    output_population_root = _population_root(_DOMAIN_OUTPUT_POPULATION, (unit.output_unit_hash for unit in projection.projected_units))
    coverage_root = _population_root(_DOMAIN_COVERAGE, (record.disposition_hash for record in projection.dispositions))
    witness_root = _population_root(_DOMAIN_WITNESS, (witness.witness_id for witness in projection.witnesses))
    residual_root = _population_root(_DOMAIN_RESIDUAL, (residual.residual_id for residual in projection.residuals))
    if projection.account.output_population_root != output_population_root:
        issues.append(
            CNFCheckIssue(
                code=CNFResidualCode.ACCOUNT_ROOT_MISMATCH.value,
                detail="output population root does not rederive",
            )
        )
    if projection.account.coverage_root != coverage_root:
        issues.append(
            CNFCheckIssue(
                code=CNFResidualCode.ACCOUNT_ROOT_MISMATCH.value,
                detail="coverage root does not rederive",
            )
        )
    if projection.account.witness_root != witness_root:
        issues.append(
            CNFCheckIssue(
                code=CNFResidualCode.ACCOUNT_ROOT_MISMATCH.value,
                detail="witness root does not rederive",
            )
        )
    if projection.account.residual_root != residual_root:
        issues.append(
            CNFCheckIssue(
                code=CNFResidualCode.ACCOUNT_ROOT_MISMATCH.value,
                detail="residual root does not rederive",
            )
        )

    expected_cnf_root = None
    if not projection.residuals and all(record.disposition != CNFDisposition.BLOCKED.value for record in projection.dispositions):
        expected_cnf_root = leaf_hash(
            _DOMAIN_CNF,
            {
                "schema": f"{CNF_SCHEMA}.projection",
                "context_root": selected_state.context_root,
                "profile_root": profile.profile_root,
                "output_population_root": output_population_root,
            },
        )
    if projection.account.cnf_root != expected_cnf_root:
        issues.append(
            CNFCheckIssue(
                code=CNFResidualCode.ACCOUNT_ROOT_MISMATCH.value,
                detail="cnf_root does not rederive",
            )
        )
    if projection.status == CNFStatus.BLOCKED.value and projection.account.cnf_root is not None:
        issues.append(
            CNFCheckIssue(
                code=CNFResidualCode.BLOCKED_WITH_ROOT.value,
                detail="blocked projection carries a positive cnf_root",
            )
        )
    if projection.status == CNFStatus.COMPLETE.value and projection.residuals:
        issues.append(
            CNFCheckIssue(
                code=CNFResidualCode.COMPLETE_WITH_RESIDUAL.value,
                detail="complete projection carries residuals",
            )
        )
    if projection.status == CNFStatus.COMPLETE.value and any(
        record.disposition == CNFDisposition.BLOCKED.value for record in projection.dispositions
    ):
        issues.append(
            CNFCheckIssue(
                code=CNFResidualCode.COMPLETE_WITH_BLOCKED_DISPOSITION.value,
                detail="complete projection contains a blocked disposition",
            )
        )
    if projection.account.status != projection.status:
        issues.append(
            CNFCheckIssue(
                code=CNFResidualCode.ACCOUNT_ROOT_MISMATCH.value,
                detail="account status differs from projection status",
            )
        )

    recomputed_account = CNFAccount(
        status=projection.status,
        selected_state_root=selected_state.selected_state_root,
        context_root=selected_state.context_root,
        profile_root=profile.profile_root,
        input_population_root=input_population_root,
        output_population_root=output_population_root,
        coverage_root=coverage_root,
        witness_root=witness_root,
        residual_root=residual_root,
        cnf_root=expected_cnf_root,
        strict=projection.strict,
        predecessor_commitment=projection.predecessor.commitment if projection.predecessor is not None else None,
    )
    if projection.account.account_root != recomputed_account.account_root:
        issues.append(
            CNFCheckIssue(
                code=CNFResidualCode.ACCOUNT_ROOT_MISMATCH.value,
                detail="account root does not rederive",
            )
        )
    if issues:
        return CNFCheckReport(status=CNFCheckStatus.INVALID.value, issues=tuple(issues), recomputed_account_root=recomputed_account.account_root)
    if projection.status == CNFStatus.BLOCKED.value:
        return CNFCheckReport(status=CNFCheckStatus.VALID_BLOCKED.value, issues=(), recomputed_account_root=recomputed_account.account_root)
    return CNFCheckReport(status=CNFCheckStatus.VALID.value, issues=(), recomputed_account_root=recomputed_account.account_root)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CNFOneSidedPopulationAccount:
    """Total counts for one snapshot's typed CNF population.

    The account is intentionally aggregate evidence.  Each input row remains
    owned by the underlying ``CNFProjection.dispositions`` population; these
    counts never select, compare, or reclassify a row.
    """

    input_units: int
    output_units: int
    retained_units: int
    normalized_units: int
    structurally_collapsed_units: int
    explicitly_elided_units: int
    blocked_units: int
    witness_count: int
    residual_count: int

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        value = self.input_units
        if type(value) is not int or value < 0:
            raise CNFOneSidedDiagnosticError(
                "population.input_units must be a non-negative integer"
            )
        value = self.output_units
        if type(value) is not int or value < 0:
            raise CNFOneSidedDiagnosticError(
                "population.output_units must be a non-negative integer"
            )
        value = self.retained_units
        if type(value) is not int or value < 0:
            raise CNFOneSidedDiagnosticError(
                "population.retained_units must be a non-negative integer"
            )
        value = self.normalized_units
        if type(value) is not int or value < 0:
            raise CNFOneSidedDiagnosticError(
                "population.normalized_units must be a non-negative integer"
            )
        value = self.structurally_collapsed_units
        if type(value) is not int or value < 0:
            raise CNFOneSidedDiagnosticError(
                "population.structurally_collapsed_units must be a non-negative integer"
            )
        value = self.explicitly_elided_units
        if type(value) is not int or value < 0:
            raise CNFOneSidedDiagnosticError(
                "population.explicitly_elided_units must be a non-negative integer"
            )
        value = self.blocked_units
        if type(value) is not int or value < 0:
            raise CNFOneSidedDiagnosticError(
                "population.blocked_units must be a non-negative integer"
            )
        value = self.witness_count
        if type(value) is not int or value < 0:
            raise CNFOneSidedDiagnosticError(
                "population.witness_count must be a non-negative integer"
            )
        value = self.residual_count
        if type(value) is not int or value < 0:
            raise CNFOneSidedDiagnosticError(
                "population.residual_count must be a non-negative integer"
            )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": CNF_ONE_SIDED_SCHEMA + ".population",
            "input_units": self.input_units,
            "output_units": self.output_units,
            "retained_units": self.retained_units,
            "normalized_units": self.normalized_units,
            "structurally_collapsed_units": self.structurally_collapsed_units,
            "explicitly_elided_units": self.explicitly_elided_units,
            "blocked_units": self.blocked_units,
            "witness_count": self.witness_count,
            "residual_count": self.residual_count,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CNFOneSidedDiagnostic:
    """Evidence-only result for one immutable selected-state snapshot.

    The carrier deliberately has no before/after, comparison, oracle, or
    continuity input.  ``entity_continuity`` is a fixed non-claim until a
    separate identity owner supplies that fact.  The full projection and its
    typed text rows remain owned by ``CNFProjection``; this diagnostic stores
    only CNF foundation roots, checker issues, residual IDs, and population
    counts, so no finite-selection owner root or source/synthetic text can
    leak into this diagnostic surface.
    """

    status: CNFOneSidedDiagnosticStatus
    check_status: str
    selected_state_root: str
    projection_selected_state_root: str
    context_root: str
    projection_context_root: str
    profile_root: str
    projection_profile_root: str
    account_root: str
    checker_result_root: str
    entity_continuity: str
    strict: bool
    population: CNFOneSidedPopulationAccount
    issue_codes: tuple[str, ...] = ()
    residual_codes: tuple[str, ...] = ()
    residual_ids: tuple[str, ...] = ()
    rule_id: str = CNF_ONE_SIDED_RULE_ID
    authority: str = "diagnostic_only"
    diagnostic_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.status, CNFOneSidedDiagnosticStatus):
            raise CNFOneSidedDiagnosticError(
                "diagnostic.status must be CNFOneSidedDiagnosticStatus"
            )
        object.__setattr__(
            self,
            "check_status",
            _closed_value(self.check_status, CNFCheckStatus, "diagnostic.check_status"),
        )
        object.__setattr__(self, 'selected_state_root',
            _hash(self.selected_state_root, "diagnostic.selected_state_root"),
        )
        object.__setattr__(self, 'projection_selected_state_root',
            _hash(self.projection_selected_state_root, "diagnostic.projection_selected_state_root"),
        )
        object.__setattr__(self, 'context_root',
            _hash(self.context_root, "diagnostic.context_root"),
        )
        object.__setattr__(self, 'projection_context_root',
            _hash(self.projection_context_root, "diagnostic.projection_context_root"),
        )
        object.__setattr__(self, 'profile_root',
            _hash(self.profile_root, "diagnostic.profile_root"),
        )
        object.__setattr__(self, 'projection_profile_root',
            _hash(self.projection_profile_root, "diagnostic.projection_profile_root"),
        )
        object.__setattr__(self, 'account_root',
            _hash(self.account_root, "diagnostic.account_root"),
        )
        object.__setattr__(self, 'checker_result_root',
            _hash(self.checker_result_root, "diagnostic.checker_result_root"),
        )
        if self.entity_continuity != CNF_ENTITY_CONTINUITY_NOT_COMPUTED:
            raise CNFOneSidedDiagnosticError(
                "diagnostic.entity_continuity must remain not_computed"
            )
        if type(self.strict) is not bool:
            raise CNFOneSidedDiagnosticError("diagnostic.strict must be bool")
        if type(self.population) is not CNFOneSidedPopulationAccount:
            raise CNFOneSidedDiagnosticError(
                "diagnostic.population must be exactly CNFOneSidedPopulationAccount"
            )
        disposition_total = sum(
            (
                self.population.retained_units,
                self.population.normalized_units,
                self.population.structurally_collapsed_units,
                self.population.explicitly_elided_units,
                self.population.blocked_units,
            )
        )
        if self.population.input_units != disposition_total:
            raise CNFOneSidedDiagnosticError(
                "diagnostic.population dispositions must total input_units"
            )
        if self.population.output_units > self.population.input_units:
            raise CNFOneSidedDiagnosticError(
                "diagnostic.population.output_units cannot exceed input_units"
            )
        codes = tuple(self.issue_codes)
        if any(type(code) is not str or not code.strip() for code in codes):
            raise CNFOneSidedDiagnosticError(
                "diagnostic.issue_codes must contain canonical text"
            )
        if tuple(sorted(set(codes))) != codes:
            raise CNFOneSidedDiagnosticError(
                "diagnostic.issue_codes must be sorted and duplicate-free"
            )
        object.__setattr__(self, 'issue_codes', codes)
        codes = tuple(self.residual_codes)
        if any(type(code) is not str or not code.strip() for code in codes):
            raise CNFOneSidedDiagnosticError(
                "diagnostic.residual_codes must contain canonical text"
            )
        if tuple(sorted(set(codes))) != codes:
            raise CNFOneSidedDiagnosticError(
                "diagnostic.residual_codes must be sorted and duplicate-free"
            )
        object.__setattr__(self, 'residual_codes', codes)
        codes = tuple(self.residual_ids)
        if any(type(code) is not str or not code.strip() for code in codes):
            raise CNFOneSidedDiagnosticError(
                "diagnostic.residual_ids must contain canonical text"
            )
        if tuple(sorted(set(codes))) != codes:
            raise CNFOneSidedDiagnosticError(
                "diagnostic.residual_ids must be sorted and duplicate-free"
            )
        object.__setattr__(self, 'residual_ids', codes)
        if self.rule_id != CNF_ONE_SIDED_RULE_ID:
            raise CNFOneSidedDiagnosticError(
                "diagnostic.rule_id is outside the one-sided diagnostic owner"
            )
        if self.authority != "diagnostic_only":
            raise CNFOneSidedDiagnosticError(
                "diagnostic.authority must be diagnostic_only"
            )
        if self.status is CNFOneSidedDiagnosticStatus.COMPLETE and (
            self.check_status != CNFCheckStatus.VALID.value
            or self.issue_codes
            or self.residual_ids
            or self.population.blocked_units
        ):
            raise CNFOneSidedDiagnosticError(
                "complete diagnostic must have a valid, residual-free population"
            )
        if self.status is CNFOneSidedDiagnosticStatus.BLOCKED and (
            self.check_status != CNFCheckStatus.VALID_BLOCKED.value
            or not self.residual_ids
            or not self.population.blocked_units
        ):
            raise CNFOneSidedDiagnosticError(
                "blocked diagnostic must retain a valid_blocked residual population"
            )
        if self.status is CNFOneSidedDiagnosticStatus.MISMATCH and (
            self.check_status != CNFCheckStatus.INVALID.value or not self.issue_codes
        ):
            raise CNFOneSidedDiagnosticError(
                "mismatch diagnostic must retain invalid checker issues"
            )
        object.__setattr__(
            self,
            "diagnostic_root",
            leaf_hash("cnf.one_sided.diagnostic.v1", self._body()),
        )

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": CNF_ONE_SIDED_SCHEMA,
            "status": self.status.value,
            "check_status": self.check_status,
            "selected_state_root": self.selected_state_root,
            "projection_selected_state_root": self.projection_selected_state_root,
            "context_root": self.context_root,
            "projection_context_root": self.projection_context_root,
            "profile_root": self.profile_root,
            "projection_profile_root": self.projection_profile_root,
            "account_root": self.account_root,
            "checker_result_root": self.checker_result_root,
            "entity_continuity": self.entity_continuity,
            "strict": self.strict,
            "population": self.population.to_canonical_dict(),
            "issue_codes": list(self.issue_codes),
            "residual_codes": list(self.residual_codes),
            "residual_ids": list(self.residual_ids),
            "rule_id": self.rule_id,
            "authority": self.authority,
            "authorizes_mutation": False,
            "replay_authorized": False,
            "grants_execution_permit": False,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "diagnostic_root": self.diagnostic_root}


def _one_sided_population_account(
    projection: CNFProjection,
) -> CNFOneSidedPopulationAccount:
    dispositions = tuple(projection.dispositions)
    counts = Counter(record.disposition for record in dispositions)
    return CNFOneSidedPopulationAccount(
        input_units=len(dispositions),
        output_units=len(projection.projected_units),
        retained_units=counts[CNFDisposition.RETAINED.value],
        normalized_units=counts[CNFDisposition.NORMALIZED.value],
        structurally_collapsed_units=counts[
            CNFDisposition.STRUCTURALLY_COLLAPSED.value
        ],
        explicitly_elided_units=counts[CNFDisposition.EXPLICITLY_ELIDED.value],
        blocked_units=counts[CNFDisposition.BLOCKED.value],
        witness_count=len(projection.witnesses),
        residual_count=len(projection.residuals),
    )


def diagnose_cnf_one_sided_projection(
    projection: CNFProjection,
    selected_state: CNFSelectedState,
    profile: CNFProfile = CONSERVATIVE_PROFILE,
    *,
    expected_context: CNFSelectedStateContext | None = None,
) -> CNFOneSidedDiagnostic:
    """Check one typed snapshot without accepting a comparison partner.

    ``check_cnf_projection`` is the independent checker and remains the sole
    owner of account re-derivation.  This wrapper only classifies that result
    and emits a compact, non-text diagnostic projection.
    """

    if type(projection) is not CNFProjection:
        raise CNFOneSidedDiagnosticError(
            "projection must be exactly CNFProjection"
        )
    if type(selected_state) is not CNFSelectedState:
        raise CNFOneSidedDiagnosticError(
            "selected_state must be exactly CNFSelectedState"
        )
    if type(profile) is not CNFProfile:
        raise CNFOneSidedDiagnosticError("profile must be exactly CNFProfile")
    if expected_context is not None and type(expected_context) is not CNFSelectedStateContext:
        raise CNFOneSidedDiagnosticError(
            "expected_context must be exactly CNFSelectedStateContext or None"
        )

    check = check_cnf_projection(
        projection,
        selected_state,
        profile,
        expected_context=expected_context,
    )
    if check.issues:
        status = CNFOneSidedDiagnosticStatus.MISMATCH
    elif projection.status == CNFStatus.BLOCKED.value:
        status = CNFOneSidedDiagnosticStatus.BLOCKED
    else:
        status = CNFOneSidedDiagnosticStatus.COMPLETE
    return CNFOneSidedDiagnostic(
        status=status,
        check_status=check.status,
        selected_state_root=selected_state.selected_state_root,
        projection_selected_state_root=projection.selected_state_root,
        context_root=selected_state.context_root,
        projection_context_root=projection.context_root,
        profile_root=profile.profile_root,
        projection_profile_root=projection.profile_root,
        account_root=projection.account_root,
        checker_result_root=check.result_root,
        entity_continuity=CNF_ENTITY_CONTINUITY_NOT_COMPUTED,
        strict=projection.strict,
        population=_one_sided_population_account(projection),
        issue_codes=tuple(sorted({issue.code for issue in check.issues})),
        residual_codes=tuple(sorted({residual.code for residual in projection.residuals})),
        residual_ids=tuple(sorted({residual.residual_id for residual in projection.residuals})),
    )


def diagnose_cnf_one_sided_snapshot(
    selected_state: CNFSelectedState,
    profile: CNFProfile = CONSERVATIVE_PROFILE,
    *,
    expected_context: CNFSelectedStateContext | None = None,
    strict: bool = False,
) -> CNFOneSidedDiagnostic:
    """Construct and independently check one immutable snapshot.

    This is deliberately a single-snapshot API: it has no ``before``,
    ``after``, oracle, or pairwise-normalization argument.  The caller owns
    selection and identity; this function only runs the existing typed CNF
    producer/checker and retains every residual.
    """

    if type(selected_state) is not CNFSelectedState:
        raise CNFOneSidedDiagnosticError(
            "selected_state must be exactly CNFSelectedState"
        )
    if type(profile) is not CNFProfile:
        raise CNFOneSidedDiagnosticError("profile must be exactly CNFProfile")
    if type(strict) is not bool:
        raise CNFOneSidedDiagnosticError("strict must be bool")
    projection = project_selected_state(
        selected_state,
        profile,
        expected_context=expected_context,
        strict=strict,
    )
    return diagnose_cnf_one_sided_projection(
        projection,
        selected_state,
        profile,
        expected_context=expected_context,
    )


__all__ = [
    "CNF_AUTHORITY",
    "CNF_CONSTRUCTIVE_ENTRYPOINT",
    "CNF_ENTITY_CONTINUITY_NOT_COMPUTED",
    "CNF_ONE_SIDED_RULE_ID",
    "CNF_ONE_SIDED_SCHEMA",
    "CNF_PREDECESSOR",
    "CNF_SCHEMA",
    "CNFAccount",
    "CNFAttribute",
    "CNFCheckIssue",
    "CNFCheckReport",
    "CNFCheckStatus",
    "CNFDisposition",
    "CNFError",
    "CNFOneSidedDiagnostic",
    "CNFOneSidedDiagnosticError",
    "CNFOneSidedDiagnosticStatus",
    "CNFOneSidedPopulationAccount",
    "CNFExtension",
    "CNFFacet",
    "CNFIntrinsicIdentity",
    "CNFPredecessorEvidence",
    "CNFProfile",
    "CNFProjectedUnit",
    "CNFProjection",
    "CNFResidual",
    "CNFResidualCode",
    "CNFSelectedState",
    "CNFSelectedStateContext",
    "CNFStateUnit",
    "CNFStatus",
    "CNFWitness",
    "CNF_OCCUPANCY_VALUES",
    "CONSERVATIVE_PROFILE",
    "check_cnf_projection",
    "diagnose_cnf_one_sided_projection",
    "diagnose_cnf_one_sided_snapshot",
    "project_selected_state",
]
