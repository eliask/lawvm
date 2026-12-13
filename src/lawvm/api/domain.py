"""LawVM Semantic API — public domain types (layer A).

Versioned DTOs shared by the Python service protocol (``service.py``), the HTTP
adapter (``app.py``), and the remote client (``sdk.py``). No framework imports,
no pydantic — frozen dataclasses + slots (repo convention, cf.
``core/compile_metadata.py``).

Design notes:
- The ``state`` result carries the ``lawvm.provision_state.v1`` seam payload as
  a documented, opaque value. Re-typing that large, versioned, hash-pinned
  contract would drift; the payload schema IS the witnessed contract
  (AGENTS.md §1.9: local JSON projection plumbing, named and witnessed).
- ``to_jsonable`` / ``canonical_json`` provide deterministic serialization used
  by the envelope and the ETag computation.
"""

import hashlib
import json
import math
import re
from dataclasses import dataclass, is_dataclass
from datetime import datetime, UTC
from types import MappingProxyType
from typing import Any, Literal, Union, cast, get_args
from collections.abc import Mapping, Sequence

from lawvm.core.effect_lifecycle import legal_address_from_wire, legal_address_wire
from lawvm.core.ir import LegalAddress
from lawvm.core.observation_registry import FINDING_REGISTRY
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.semantic_types import FacetKind
from lawvm.core.timeline_results import (
    MATERIALIZATION_MISSING_COVERAGE_RESIDUAL_REASON,
    MATERIALIZATION_MISSING_SCOPE_RESIDUAL_REASON,
    TimelineIssue,
    TimelineIssueKind,
)
from lawvm.timeline_integrity import break_wire_sort_key, occupancy_display_labels

JsonValue = Union[str, int, float, bool, None, "list[JsonValue]", "dict[str, JsonValue]"]

# Closed maturity vocabulary (pro note b §8). Not marketing text.
MATURITY_STABLE = "stable"
MATURITY_PREVIEW = "preview"
MATURITY_EXPERIMENTAL = "experimental"
MATURITY_UNSUPPORTED = "unsupported"
MATURITY_DEGRADED = "degraded"
MATURITY_VOCAB: frozenset[str] = frozenset(
    {MATURITY_STABLE, MATURITY_PREVIEW, MATURITY_EXPERIMENTAL, MATURITY_UNSUPPORTED, MATURITY_DEGRADED}
)

# Resolve outcome statuses.
RESOLVE_RESOLVED = "resolved"
RESOLVE_AMBIGUOUS = "ambiguous"
RESOLVE_UNRESOLVED = "unresolved"
RESOLVE_INVALID = "invalid"
RESOLVE_STATUS_VOCAB: frozenset[str] = frozenset(
    {RESOLVE_RESOLVED, RESOLVE_AMBIGUOUS, RESOLVE_UNRESOLVED, RESOLVE_INVALID}
)

# Detail levels (CONSULT_QUERIES.md Q4). Applied to the potentially large
# projections only; small control resources keep one fixed shape. A lower
# level omits data but never improves a claim/coverage/certificate disposition.
DETAIL_SUMMARY = "summary"
DETAIL_STANDARD = "standard"
DETAIL_AUDIT = "audit"
DETAIL_LEVELS: frozenset[str] = frozenset({DETAIL_SUMMARY, DETAIL_STANDARD, DETAIL_AUDIT})

# Finnish HE (hallituksen esitys / government proposal) citation vocabulary.
# A citation is recognized syntactically; recognition is not a registry or
# document resolution (CONSULT_QUERIES.md Q6).
HE_CITATION_SYNTACTIC = "syntactic_only"
# The only relation this surface answers: an enacted amendment's own source
# names the proposal. It is not the proposal's proposed operations.
HE_EFFECT_BASIS_ENACTED_AMENDMENT_CITATION = "enacted_amendment_cites_proposal"
EFFECT_COVERAGE_COMPLETE = "complete"
EFFECT_COVERAGE_PARTIAL = "partial"
EFFECT_COVERAGE_VOCAB: frozenset[str] = frozenset({EFFECT_COVERAGE_COMPLETE, EFFECT_COVERAGE_PARTIAL})

# A PIT selector is shared by state, document, structure, and projection
# surfaces.  Keeping this vocabulary in the domain layer prevents one HTTP
# route from silently accepting a selector that another route interprets
# differently.
QueryType = Literal["governing", "in_force"]
PIT_QUERY_TYPES: frozenset[str] = frozenset({"governing", "in_force"})

def normalize_query_type(value: object) -> QueryType:
    if not isinstance(value, str) or value not in PIT_QUERY_TYPES:
        raise QueryValidationError("query_type: must be 'governing' or 'in_force'")
    return cast(QueryType, value)


def normalize_territory(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise QueryValidationError("territory: must be a non-empty string when supplied")
    return value.strip()


def normalize_detail(requested: object) -> str:
    if not isinstance(requested, str) or requested not in DETAIL_LEVELS:
        raise QueryValidationError(f"detail: must be one of {sorted(DETAIL_LEVELS)}")
    return requested


class QueryValidationError(ValueError):
    """A request body did not form a valid domain query. Maps to HTTP 422."""


def _check_type(name: str, value: object, expected: type | tuple[type, ...]) -> Any:
    if not isinstance(value, expected):
        raise QueryValidationError(f"{name}: expected {getattr(expected, '__name__', expected)}, got {type(value).__name__}")
    return value


def to_jsonable(obj: Any) -> JsonValue:
    """Convert domain objects (dataclasses/tuples/lists/dicts/primitives) to JSON values."""
    if obj is None or isinstance(obj, (bool, int, str)):
        return obj
    if isinstance(obj, float):
        return obj
    if isinstance(obj, tuple):
        return [to_jsonable(v) for v in obj]
    if isinstance(obj, list):
        return [to_jsonable(v) for v in obj]
    if is_dataclass(obj):
        if isinstance(obj, type):
            raise TypeError(f"unexpected dataclass type {obj}")
        out: dict[str, JsonValue] = {}
        for f in getattr(obj, "__dataclass_fields__", {}):
            out[f] = to_jsonable(getattr(obj, f))
        return out
    if isinstance(obj, dict):
        return {str(k): to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, Mapping):
        return {str(k): to_jsonable(v) for k, v in obj.items()}
    raise TypeError(f"cannot serialize {type(obj).__name__}")


def canonical_json(obj: Any) -> str:
    """Deterministic JSON encoding (sorted keys) for ETag/hash use.

    ``allow_nan=False``: a nonfinite number must fail loudly here rather
    than emit the non-standard ``NaN``/``Infinity`` tokens, which a
    conforming independent consumer would parse or hash differently.
    """
    return json.dumps(
        to_jsonable(obj),
        sort_keys=True,
        ensure_ascii=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def iso_utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


# ---------------------------------------------------------------------------
# Release identity
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ReleaseIdentity:
    """Honest release identity for slice 1.

    ``immutable`` is False until a real immutable release registry exists; the
    id pins engine + data snapshot so responses are cacheable and traceable.
    """

    release_id: str
    engine: str
    engine_version: str
    data_snapshot: str
    immutable: bool
    note: str = ""


# ---------------------------------------------------------------------------
# Health / readiness / capabilities
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Readiness:
    ok: bool
    checks: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class CapabilitiesResult:
    api_version: str
    jurisdictions: tuple[str, ...]  # adapters registered
    languages: tuple[str, ...]  # union of language codes across jurisdictions
    selection_profiles: tuple[str, ...]
    operations: tuple[tuple[str, str], ...]  # (operation, maturity)


# ---------------------------------------------------------------------------
# Resolve
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ResolveQuery:
    reference: str
    jurisdiction: str = "fi"
    work: str | None = None  # optional work context for provision refs

    @classmethod
    def from_dict(cls, d: Mapping[str, object]) -> ResolveQuery:
        reference = d.get("reference")
        reference = _check_type("reference", reference, str)
        if not reference:
            raise QueryValidationError("reference: must be non-empty")
        jurisdiction = d.get("jurisdiction", "fi")
        jurisdiction = _check_type("jurisdiction", jurisdiction, str)
        work = d.get("work")
        if work is not None:
            work = _check_type("work", work, str)
        return cls(reference=reference.strip(), jurisdiction=str(jurisdiction), work=str(work) if work else None)


@dataclass(frozen=True, slots=True)
class ResolvedRef:
    kind: str  # work | provision | government_proposal | other
    status: str
    canonical_id: str | None = None
    engine_id: str | None = None
    address: str | None = None
    display: str = ""
    note: str = ""


@dataclass(frozen=True, slots=True)
class ResolveResult:
    reference: str
    jurisdiction: str
    outcome: ResolvedRef


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class StateQuery:
    statute_id: str  # public canonical form (num/year)
    provision: str  # LegalAddress string, e.g. "chapter:3/section:1"
    as_of: str  # YYYY-MM-DD
    jurisdiction: str = "fi"
    query_type: QueryType = "governing"
    territory: str | None = None
    include_ir: bool = False
    detail: str = DETAIL_STANDARD

    @classmethod
    def from_dict(cls, d: Mapping[str, object]) -> StateQuery:
        statute_id = d.get("statute_id")
        statute_id = _check_type("statute_id", statute_id, str)
        if not statute_id:
            raise QueryValidationError("statute_id: must be non-empty")
        provision = d.get("provision")
        provision = _check_type("provision", provision, str)
        if not provision:
            raise QueryValidationError("provision: must be non-empty")
        as_of = d.get("as_of")
        as_of = _check_type("as_of", as_of, str)
        if not _is_iso_date(as_of):
            raise QueryValidationError("as_of: must be YYYY-MM-DD")
        jurisdiction = d.get("jurisdiction", "fi")
        jurisdiction = _check_type("jurisdiction", jurisdiction, str)
        query_type = normalize_query_type(d.get("query_type", "governing"))
        territory = normalize_territory(d.get("territory"))
        include_ir = d.get("include_ir", False)
        include_ir = _check_type("include_ir", include_ir, bool)
        detail = normalize_detail(d.get("detail", DETAIL_STANDARD))
        return cls(
            statute_id=str(statute_id).strip(),
            provision=str(provision).strip(),
            as_of=str(as_of).strip(),
            jurisdiction=str(jurisdiction),
            query_type=query_type,
            territory=territory,
            include_ir=bool(include_ir),
            detail=detail,
        )


def _is_iso_date(value: str) -> bool:
    if len(value) != 10 or value[4] != "-" or value[7] != "-":
        return False
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return False
    return parsed.date().isoformat() == value


_MATERIALIZATION_SCOPE_KINDS = frozenset(
    {"timeline_issue", "missing_scope", "missing_coverage_certificate"}
)
# The producer projects ONLY blocking timeline issues as causes, and renders
# each rule id as ``timeline.{kind}``. The accepted vocabulary is therefore
# the registered kinds core's own TimelineIssue.blocking predicate declares
# blocking — a reflection of the core-owned policy evaluated through core
# itself, never a duplicated seam policy: a registered NONBLOCKING kind
# (e.g. empty_same_day_interval) can never mint a blocking cause.
_BLOCKING_TIMELINE_ISSUE_RULE_IDS = frozenset(
    f"timeline.{kind}"
    for kind in get_args(TimelineIssueKind)
    if TimelineIssue(kind=kind, message="blocking-vocabulary reflection").blocking
)
_MATERIALIZATION_VALUE_DISPOSITIONS = frozenset(
    {"substituted", "equal_no_substitution", "embedded_projection", "no_value", "withheld"}
)
_MATERIALIZATION_PROJECTION_SCHEMA = "lawvm.materialization_integrity_projection.v1"
_MATERIALIZATION_SELECTOR_BINDING: Mapping[str, object] = MappingProxyType(
    {
        "statute_id": "statute_id",
        "as_of": "query.as_of",
        "query_type": "query.query_type",
        "territory": "query.territory",
    }
)

_PROVISION_STATE_SCHEMA_V1 = "lawvm.provision_state.v1"
_PROVISION_STATE_SPEC_V04 = "0.4"
_PROVISION_STATE_SPEC_V05 = "0.5"
_PROVISION_STATE_STATUSES = frozenset(
    {
        "selected",
        "absent",
        "ambiguous_missing_scope",
        "ambiguous_equal_rank",
        "address_not_found",
        "ambiguous_address",
        "invalid_address",
        "invalid_query",
        "unsupported_jurisdiction",
        "expired",
        "expiry_unverified",
        "timeline_unverified",
        "materialization_unverified",
    }
)
_PROVISION_STATE_VERSION_KEYS = frozenset(
    {
        "effective",
        "enacted",
        "expires",
        "variant_kind",
        "content_state",
        "applicability",
    }
)
_PROVISION_STATE_VARIANT_KINDS = frozenset({"permanent", "temporary"})
_PROVISION_STATE_CONTENT_STATES = frozenset({"live", "tombstone"})
_PROVISION_STATE_QUERY_KEYS = frozenset(
    {"statute_id", "provision", "as_of", "query_type", "territory"}
)
_PROVISION_STATE_ADDRESS_KEYS = frozenset({"path", "special", "text"})
_TIMELINE_WINDOW_UNMATERIALIZED_CODE = "TEMPORAL.WINDOW_UNMATERIALIZED"
_TIMELINE_OCCUPANCY_VIOLATION_CODE = "APPLY.OCCUPANCY_POLICY_VIOLATION"
_TIMELINE_FAILED_OPERATION_CODE = "APPLY.FAILED_OPERATION"
_TIMELINE_BREAK_DIAGNOSTIC_CODES = frozenset(FINDING_REGISTRY) | frozenset(
    {_TIMELINE_WINDOW_UNMATERIALIZED_CODE}
)


def _validate_projected_cause_address(address: object) -> LegalAddress | None:
    """Reconstruct one projected cause address as the canonical typed carrier.

    The wire shape carries EVERY identity-bearing discriminator (path,
    special, ordinals, root, text); the display text is never trusted — it
    must equal the canonical rendering of the reconstructed address.
    """
    if address is None:
        return None
    if not isinstance(address, Mapping):
        raise ValueError(
            "materialization_integrity blocking cause address must be a "
            "structured address object or null"
        )
    address_map = cast("Mapping[str, object]", address)
    if set(address_map.keys()) != {"path", "special", "ordinals", "root", "text"}:
        raise ValueError(
            "materialization_integrity blocking cause address must carry "
            "exactly path, special, ordinals, root, and text"
        )
    path = address_map.get("path")
    if not isinstance(path, (list, tuple)):
        # Mirror core exactly: an EMPTY path is a legal whole-statute /
        # compartment-root address and must decode, not refuse.
        raise ValueError(
            "materialization_integrity blocking cause address path must be a list"
        )
    typed_path: list[tuple[str, str]] = []
    for segment in path:
        if not isinstance(segment, Mapping):
            raise ValueError(
                "materialization_integrity blocking cause address path segment "
                "must be an object"
            )
        segment_map = cast("Mapping[str, object]", segment)
        if set(segment_map.keys()) != {"kind", "label"}:
            raise ValueError(
                "materialization_integrity blocking cause address path segment "
                "must carry exactly kind and label"
            )
        kind = segment_map.get("kind")
        label = segment_map.get("label")
        if not isinstance(kind, str) or not kind or not isinstance(label, str):
            # Core requires a non-empty kind; the label may legally be empty.
            raise ValueError(
                "materialization_integrity blocking cause address path segment "
                "needs a non-empty kind and a string label"
            )
        typed_path.append((kind, label))
    special_value = address_map.get("special")
    if special_value is not None and not isinstance(special_value, str):
        raise ValueError(
            "materialization_integrity blocking cause address special must be "
            "a string or null"
        )
    try:
        special = None if special_value is None else FacetKind(special_value)
    except ValueError as exc:
        raise ValueError(
            "materialization_integrity blocking cause address special is not "
            "a known facet"
        ) from exc
    ordinals_value = address_map.get("ordinals")
    if not isinstance(ordinals_value, (list, tuple)):
        raise ValueError(
            "materialization_integrity blocking cause address ordinals must "
            "be a list"
        )
    typed_ordinals: list[tuple[int, int]] = []
    for row in ordinals_value:
        if not isinstance(row, Mapping):
            raise ValueError(
                "materialization_integrity blocking cause address ordinal "
                "must be an object"
            )
        row_map = cast("Mapping[str, object]", row)
        if set(row_map.keys()) != {"path_index", "ordinal"}:
            raise ValueError(
                "materialization_integrity blocking cause address ordinal "
                "must carry exactly path_index and ordinal"
            )
        path_index = row_map.get("path_index")
        ordinal = row_map.get("ordinal")
        if type(path_index) is not int or type(ordinal) is not int:
            raise ValueError(
                "materialization_integrity blocking cause address ordinal "
                "members must be integers"
            )
        typed_ordinals.append((path_index, ordinal))
    root = address_map.get("root")
    if root is not None and not isinstance(root, str):
        raise ValueError(
            "materialization_integrity blocking cause address root must be a "
            "string or null"
        )
    text = address_map.get("text")
    if not isinstance(text, str):
        # The display text of a legal empty-path address renders empty; the
        # canonical-rendering equality below stays the sole text authority.
        raise ValueError(
            "materialization_integrity blocking cause address text must be a string"
        )
    try:
        reconstructed = LegalAddress(
            path=tuple(typed_path),
            special=special,
            ordinals=tuple(typed_ordinals),
            root=root,
        )
    except (TypeError, ValueError) as exc:
        raise ValueError(
            "materialization_integrity blocking cause address does not "
            "reconstruct as a canonical LegalAddress"
        ) from exc
    if str(reconstructed) != text:
        raise ValueError(
            "materialization_integrity blocking cause address text must equal "
            "the canonical rendering of its structured members"
        )
    return reconstructed


def validated_materialization_projection(value: object) -> Mapping[str, object] | None:
    """Decode and validate one wire ``materialization_integrity`` projection.

    The wire carrier is a named lossy projection of the core account
    (``lawvm.materialization_integrity_projection.v1``); the blocking verdict
    is DERIVED from the cause population and any disagreement with the
    wire-supplied ``blocking_status`` label is rejected, so a forged clean
    label over real causes (or the reverse) can never launder through a
    consumer.
    """
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise ValueError("materialization_integrity must be an object")
    # Snapshot-freeze FIRST (one read of the caller's mapping), then validate
    # the frozen snapshot and return that identical object: a lying or
    # concurrently mutated Mapping cannot show one shape to validation and a
    # different shape to the retained carrier.
    projection = cast("Mapping[str, object]", _deep_frozen_json(value))
    expected_keys = {
        "projection_schema",
        "blocking_status",
        "value_disposition",
        "blocking_causes",
        "required_dimensions",
        "ambiguous_addresses",
        "coverage_status",
        "selector_binding",
    }
    if set(projection.keys()) != expected_keys:
        raise ValueError(
            "materialization_integrity must carry exactly the closed projection keys"
        )
    if projection.get("projection_schema") != _MATERIALIZATION_PROJECTION_SCHEMA:
        raise ValueError(
            "materialization_integrity.projection_schema must be "
            f"{_MATERIALIZATION_PROJECTION_SCHEMA!r}"
        )
    binding = projection.get("selector_binding")
    if not isinstance(binding, Mapping) or dict(
        cast("Mapping[str, object]", binding)
    ) != dict(_MATERIALIZATION_SELECTOR_BINDING):
        raise ValueError(
            "materialization_integrity.selector_binding must alias exactly the "
            "hash-committed top-level selector members"
        )
    causes = projection.get("blocking_causes")
    if not isinstance(causes, (list, tuple)):
        raise ValueError("materialization_integrity.blocking_causes must be a list")
    cause_identities: list[tuple[str, str, tuple[Any, ...]]] = []
    for cause in causes:
        if not isinstance(cause, Mapping):
            raise ValueError("materialization_integrity blocking cause must be an object")
        cause_map = cast("Mapping[str, object]", cause)
        if set(cause_map.keys()) != {"rule_id", "scope_kind", "address"}:
            raise ValueError(
                "materialization_integrity blocking cause must carry exactly "
                "rule_id, scope_kind, and address"
            )
        rule_id = cause_map.get("rule_id")
        if not isinstance(rule_id, str) or not rule_id:
            raise ValueError(
                "materialization_integrity blocking cause needs a non-empty rule_id"
            )
        scope_kind = cause_map.get("scope_kind")
        if scope_kind not in _MATERIALIZATION_SCOPE_KINDS:
            raise ValueError(
                "materialization_integrity blocking cause has an unknown scope_kind"
            )
        # Closed rule/scope relation: residual-owned rule ids may not
        # masquerade as timeline issues and vice versa, and the coverage
        # cause never carries an address.
        if scope_kind == "missing_scope":
            if rule_id != MATERIALIZATION_MISSING_SCOPE_RESIDUAL_REASON:
                raise ValueError(
                    "a missing_scope blocking cause must carry the canonical "
                    "missing-scope rule id"
                )
        elif scope_kind == "missing_coverage_certificate":
            if rule_id != MATERIALIZATION_MISSING_COVERAGE_RESIDUAL_REASON:
                raise ValueError(
                    "a missing_coverage_certificate blocking cause must carry "
                    "the canonical missing-certificate rule id"
                )
            if cause_map.get("address") is not None:
                raise ValueError(
                    "a missing_coverage_certificate blocking cause never "
                    "carries an address"
                )
        elif rule_id in (
            MATERIALIZATION_MISSING_SCOPE_RESIDUAL_REASON,
            MATERIALIZATION_MISSING_COVERAGE_RESIDUAL_REASON,
        ):
            raise ValueError(
                "a residual-owned rule id cannot masquerade as a "
                "timeline_issue blocking cause"
            )
        elif rule_id not in _BLOCKING_TIMELINE_ISSUE_RULE_IDS:
            # Closed against the kinds core itself declares BLOCKING: an
            # invented rule id — or a registered nonblocking kind promoted
            # into the blocking language — is an incoherent cause, never a
            # diagnostic.
            raise ValueError(
                "a timeline_issue blocking cause must carry a registered "
                "blocking timeline rule id"
            )
        reconstructed = _validate_projected_cause_address(cause_map.get("address"))
        if reconstructed is None:
            address_key: tuple[Any, ...] = (0, "", (), "", ())
        else:
            address_key = (
                1,
                reconstructed.root or "",
                reconstructed.path,
                reconstructed.special.value if reconstructed.special is not None else "",
                reconstructed.ordinals,
            )
        cause_identities.append((cast(str, scope_kind), rule_id, address_key))
    if cause_identities != sorted(cause_identities):
        raise ValueError(
            "materialization_integrity blocking causes must be in canonical "
            "structural order"
        )
    if len(set(cause_identities)) != len(cause_identities):
        raise ValueError(
            "materialization_integrity blocking causes must not carry exact "
            "duplicates"
        )
    ambiguous = projection.get("ambiguous_addresses")
    if not isinstance(ambiguous, (list, tuple)):
        raise ValueError(
            "materialization_integrity.ambiguous_addresses must be a list"
        )
    ambiguous_identities: list[tuple[Any, ...]] = []
    for entry in ambiguous:
        reconstructed_entry = _validate_projected_cause_address(entry)
        if reconstructed_entry is None:
            raise ValueError(
                "materialization_integrity.ambiguous_addresses entries must "
                "be structured addresses"
            )
        ambiguous_identities.append(
            (
                reconstructed_entry.root or "",
                reconstructed_entry.path,
                reconstructed_entry.special.value
                if reconstructed_entry.special is not None
                else "",
                reconstructed_entry.ordinals,
            )
        )
    if ambiguous_identities != sorted(ambiguous_identities):
        raise ValueError(
            "materialization_integrity.ambiguous_addresses must be in "
            "canonical structural order"
        )
    if len(set(ambiguous_identities)) != len(ambiguous_identities):
        raise ValueError(
            "materialization_integrity.ambiguous_addresses must be unique"
        )
    derived_blocking = bool(causes)
    wire_blocking_status = projection.get("blocking_status")
    if wire_blocking_status not in ("blocking", "clean"):
        raise ValueError(
            "materialization_integrity.blocking_status must be blocking or clean"
        )
    if (wire_blocking_status == "blocking") != derived_blocking:
        raise ValueError(
            "materialization_integrity.blocking_status must agree with the "
            "cause population; the wire label is never trusted"
        )
    dims = projection.get("required_dimensions")
    if (
        not isinstance(dims, (list, tuple))
        or not all(isinstance(d, str) and d for d in dims)
        or len(set(dims)) != len(dims)
    ):
        raise ValueError(
            "materialization_integrity.required_dimensions must be unique "
            "non-empty strings"
        )
    cause_kinds = tuple(
        cast("Mapping[str, object]", c).get("scope_kind")
        for c in causes
        if isinstance(c, Mapping)
    )
    cert = projection.get("coverage_status")
    if cert not in ("present", "absent"):
        raise ValueError(
            "materialization_integrity.coverage_status must be present or absent"
        )
    if cert == "absent" and "missing_coverage_certificate" not in cause_kinds:
        raise ValueError("an absent coverage certificate must carry its blocking cause")
    if cert == "present" and "missing_coverage_certificate" in cause_kinds:
        raise ValueError(
            "a present coverage certificate cannot carry a missing-certificate cause"
        )
    disposition = projection.get("value_disposition")
    if disposition not in _MATERIALIZATION_VALUE_DISPOSITIONS:
        raise ValueError(
            "materialization_integrity.value_disposition is not in the closed set"
        )
    if derived_blocking != (disposition == "withheld"):
        raise ValueError(
            "value_disposition withheld iff the projection is blocking"
        )
    return projection


def check_state_payload_materialization_invariant(
    payload: Mapping[str, object],
    *,
    full_payload: bool = True,
) -> Mapping[str, object] | None:
    """Enforce the seam §7.5 producer invariant over one state payload.

    Returns the VALIDATED immutable projection (or None when no
    materialization was attempted). A blocking projection is legal under
    EXACTLY ONE status — ``materialization_unverified`` — every other status
    (selected, absent, address_not_found, expired, ...) rejects it. With
    ``full_payload`` the withholding contract over the value members is
    enforced too; side-pair checks (compare) pass ``full_payload=False``
    because a side carries no value members.
    """
    account = validated_materialization_projection(
        payload.get("materialization_integrity")
    )
    blocking = account is not None and account.get("blocking_status") == "blocking"
    status = payload.get("provision_status") or payload.get("status")
    if status == "materialization_unverified":
        if not blocking:
            raise ValueError(
                "materialization_unverified requires a blocking "
                "materialization_integrity account on the seam payload"
            )
        if full_payload:
            # §7.5 withholding contract: the blocking response asserts NO
            # value — null version, an explicit unavailable text block, and
            # no content derivation.
            if "version" not in payload or payload.get("version") is not None:
                raise ValueError(
                    "materialization_unverified must carry an explicit version=null"
                )
            text = payload.get("text")
            if not isinstance(text, Mapping):
                raise ValueError(
                    "materialization_unverified must carry an explicit text block"
                )
            text_map = cast("Mapping[str, object]", text)
            if text_map.get("available") is not False:
                raise ValueError(
                    "materialization_unverified must carry text.available=false"
                )
            if text_map.get("rendered") != "":
                raise ValueError(
                    "materialization_unverified must carry empty rendered text"
                )
            if payload.get("content_derivation") is not None:
                raise ValueError(
                    "materialization_unverified must not carry a content derivation"
                )
            # The complete no-asserted-value relation (adds the empty
            # content-hash and structured-ir closures the member checks
            # above do not cover).
            _check_state_no_asserted_value(
                payload,
                provision_status="materialization_unverified",
                require_version_member=True,
                require_text_member=True,
            )
    elif blocking:
        raise ValueError(
            f"status {status!r} must never carry a blocking "
            "materialization_integrity account; only "
            "materialization_unverified may (spec §7.5)"
        )
    if account is not None and not blocking:
        # Clean-state CONTROL relation: the clean dispositions are bound to
        # their producer outcomes, so a coherently rehashed row cannot
        # relabel a clean no-value outcome as an asserted value (selected)
        # or the reverse. This relation holds on EVERY carrier shape —
        # compare sides included (full_payload gates only the value-member
        # checks below, which a side pair does not carry).
        disposition = account.get("value_disposition")
        if status == "absent":
            if disposition != "no_value":
                raise ValueError(
                    "a clean materialization under absent must carry "
                    "value_disposition=no_value"
                )
        elif disposition == "no_value" and status not in (
            "timeline_unverified",
            "expired",
            "expiry_unverified",
            # The honest unresolved shapes: an attempted clean
            # materialization whose tree supplies no (unique) candidate is
            # conserved onto the original resolution outcome.
            "address_not_found",
            "ambiguous_address",
        ):
            # no_value legally coexists only with the target-absence /
            # unresolved outcomes or a non-value status that outranks
            # absence on the ladder.
            raise ValueError(
                f"value_disposition=no_value must never serve status {status!r}"
            )
        if status == "selected" and disposition not in (
            "substituted",
            "equal_no_substitution",
            "embedded_projection",
        ):
            raise ValueError(
                "selected requires a value-bearing clean disposition"
            )
        if disposition in (
            "substituted",
            "equal_no_substitution",
        ) and status != "selected":
            # The reverse relation, closed to the producer's exact state
            # machine: the composite materialization pass that mints these
            # dispositions only runs on a value-serving selected path (the
            # producer nulls the version BEFORE that pass whenever a ladder
            # refusal outranks), so no other status can honestly carry them.
            raise ValueError(
                f"a value-bearing clean disposition must never serve status {status!r}"
            )
        if disposition == "embedded_projection" and status not in (
            "selected",
            "timeline_unverified",
            "expired",
            "expiry_unverified",
        ):
            # An embedded-descendant carrier is bound at RESOLUTION, before
            # status precedence: a higher-priority ladder refusal (governing
            # timeline break, fixed-term expiry, unverified expiry bound)
            # withholds the value while honestly conserving the
            # already-materialized clean embedded account. Every remaining
            # status (unresolved conserve shapes, selection refusals such as
            # ambiguous_equal_rank/ambiguous_missing_scope, early invalid or
            # unsupported outcomes) refuses it in BOTH directions.
            raise ValueError(
                f"a value-bearing clean disposition must never serve status {status!r}"
            )
        if full_payload:
            if disposition == "no_value":
                # Unresolved payloads carry no version member at all; a
                # present member must be an explicit null.
                if payload.get("version") is not None:
                    raise ValueError(
                        "a no_value materialization must never carry a version"
                    )
                if payload.get("content_derivation") is not None:
                    raise ValueError(
                        "a no_value materialization must not carry a content derivation"
                    )
            if status == "selected":
                if payload.get("version") is None:
                    raise ValueError(
                        "selected with an attempted materialization requires a "
                        "present version"
                    )
                text = payload.get("text")
                if not isinstance(text, Mapping) or cast(
                    "Mapping[str, object]", text
                ).get("available") is not True:
                    raise ValueError(
                        "selected with an attempted materialization requires "
                        "text.available=true"
                    )
            else:
                # §7.5 withholding, closed at EVERY full state-carrier
                # admission (StateResult, SDK batch), not only the bundle-row
                # status codec: a non-selected status with an attempted clean
                # materialization asserts NO value — no version, no available
                # or rendered text, no content derivation, no structured ir,
                # empty content hashes — even when its disposition
                # (embedded_projection under a ladder refusal) records that
                # a value WAS
                # materialized before the refusal outranked it. Members stay
                # optional here: the honest unresolved conserve shapes carry
                # no version/text member at all.
                _check_state_no_asserted_value(
                    payload,
                    provision_status=str(status),
                    require_version_member=False,
                    require_text_member=False,
                )
    if full_payload and account is None and status != "selected":
        # §7.5 withholding on the NO-account route: a non-selected response
        # that never attempted a whole-statute materialization (genuine
        # direct-timeline absent, the unresolved conserve shapes, early
        # invalid/unsupported outcomes) still asserts NO value. Without this
        # branch the clean-relation block above never runs — account is None
        # — and StateResult/SDK admission (which consume only this
        # invariant, not the complete status codec) would admit a
        # hash-coherent payload carrying a reinserted value member.
        _check_state_no_asserted_value(
            payload,
            provision_status=str(status),
            require_version_member=False,
            require_text_member=False,
        )
    return account


def _check_state_date_member(
    value: object,
    *,
    member: str,
    allow_empty: bool = False,
    allow_base_sentinel: bool = False,
) -> None:
    if type(value) is not str:
        raise ValueError(f"{member} must be an exact string date")
    if allow_empty and value == "":
        return
    if allow_base_sentinel and value == "0000-00-00":
        return
    if not _is_iso_date(value):
        raise ValueError(f"{member} must be a real YYYY-MM-DD date")


def _check_state_query(
    payload: Mapping[str, object],
    *,
    require_valid_as_of: bool,
) -> Mapping[str, object]:
    query = payload.get("query")
    if not isinstance(query, Mapping):
        raise ValueError("provision-state payload requires a query object")
    query_map = cast("Mapping[str, object]", query)
    if set(query_map) != _PROVISION_STATE_QUERY_KEYS:
        raise ValueError(
            "query must carry exactly statute_id, provision, as_of, "
            "query_type, and territory"
        )
    statute_id = payload.get("statute_id")
    if type(statute_id) is not str or not statute_id:
        raise ValueError("statute_id must be an exact non-empty string")
    if query_map.get("statute_id") != statute_id:
        raise ValueError("query.statute_id must equal payload statute_id")
    provision = query_map.get("provision")
    if type(provision) is not str or not provision:
        raise ValueError("query.provision must be an exact non-empty string")
    as_of = query_map.get("as_of")
    if require_valid_as_of:
        _check_state_date_member(as_of, member="query.as_of")
    query_type = query_map.get("query_type")
    if type(query_type) is not str or not query_type:
        raise ValueError("query.query_type must be an exact non-empty string")
    territory = query_map.get("territory")
    if territory is not None and type(territory) is not str:
        raise ValueError("query.territory must be an exact string or null")
    return query_map


def _check_exact_effect_address(value: object, *, member: str) -> LegalAddress:
    try:
        address = legal_address_from_wire(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{member} does not carry a valid legal address") from exc
    if not address.path or canonical_json(value) != canonical_json(legal_address_wire(address)):
        raise ValueError(f"{member} must carry the canonical exact legal address")
    return address


def _check_state_address_wire(
    value: object, *, member: str, include_identity: bool = False,
) -> LegalAddress:
    if not isinstance(value, Mapping):
        raise ValueError(f"{member} must be a structured address object")
    address_map = cast("Mapping[str, object]", value)
    if include_identity:
        if not _PROVISION_STATE_ADDRESS_KEYS <= set(address_map) <= _PROVISION_STATE_ADDRESS_KEYS | {"root", "ordinals"}:
            raise ValueError(f"{member} has the wrong address members")
        compact = {key: val for key, val in address_map.items() if key != "text"}
        if compact["special"] is None:
            del compact["special"]
        address = _check_exact_effect_address(compact, member=member)
        if address_map["text"] != str(address):
            raise ValueError(f"{member}.text must equal the canonical address display")
        return address
    if set(address_map) != _PROVISION_STATE_ADDRESS_KEYS:
        raise ValueError(f"{member} must carry exactly path, special, and text")
    path = address_map.get("path")
    if not isinstance(path, (list, tuple)) or not path:
        raise ValueError(f"{member}.path must be a non-empty list")
    typed_path: list[tuple[str, str]] = []
    for segment in path:
        if not isinstance(segment, Mapping):
            raise ValueError(f"{member}.path entries must be objects")
        segment_map = cast("Mapping[str, object]", segment)
        if set(segment_map) != {"kind", "label"}:
            raise ValueError(
                f"{member}.path entries must carry exactly kind and label"
            )
        kind = segment_map.get("kind")
        label = segment_map.get("label")
        if type(kind) is not str or not kind or type(label) is not str:
            raise ValueError(
                f"{member}.path entries require a non-empty kind and string label"
            )
        typed_path.append((kind, label))
    special_value = address_map.get("special")
    if special_value is not None and type(special_value) is not str:
        raise ValueError(f"{member}.special must be an exact string or null")
    try:
        special = None if special_value is None else FacetKind(special_value)
        address = LegalAddress(path=tuple(typed_path), special=special)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{member} does not reconstruct as a canonical address") from exc
    text = address_map.get("text")
    if type(text) is not str or text != str(address):
        raise ValueError(
            f"{member}.text must equal the canonical rendering of path and special"
        )
    return address


def _check_state_resolved_address_query_relation(
    payload: Mapping[str, object],
    query: Mapping[str, object],
) -> LegalAddress:
    address = _check_state_address_wire(
        payload.get("resolved_address"), member="resolved_address",
        include_identity=payload.get("spec_version") == _PROVISION_STATE_SPEC_V05,
    )
    requested = cast(str, query["provision"])
    canonical = str(address)
    path_display = canonical
    if payload.get("spec_version") == _PROVISION_STATE_SPEC_V05 and address.root is not None:
        path_display = canonical.removeprefix(f"@{address.root} ")
    if canonical != requested and path_display != requested and not path_display.endswith(f"/{requested}"):
        raise ValueError(
            "resolved_address must equal query.provision or contain it as the "
            "canonical unique-suffix address"
        )
    return address


def _check_state_version(version: object) -> Mapping[str, object]:
    if not isinstance(version, Mapping):
        raise ValueError("selected requires a version object")
    version_map = cast("Mapping[str, object]", version)
    if set(version_map) != _PROVISION_STATE_VERSION_KEYS:
        raise ValueError(
            "selected version must carry exactly the seam §2.2 member set"
        )
    _check_state_date_member(
        version_map.get("effective"),
        member="version.effective",
        allow_base_sentinel=True,
    )
    _check_state_date_member(
        version_map.get("enacted"),
        member="version.enacted",
        allow_empty=True,
        allow_base_sentinel=True,
    )
    _check_state_date_member(
        version_map.get("expires"),
        member="version.expires",
        allow_empty=True,
    )
    if version_map.get("variant_kind") not in _PROVISION_STATE_VARIANT_KINDS:
        raise ValueError("version.variant_kind is outside the closed seam vocabulary")
    if version_map.get("content_state") not in _PROVISION_STATE_CONTENT_STATES:
        raise ValueError("version.content_state is outside the closed seam vocabulary")
    applicability = version_map.get("applicability")
    if not isinstance(applicability, (list, tuple)):
        raise ValueError("version.applicability must be a list")
    for predicate in applicability:
        if not isinstance(predicate, Mapping):
            raise ValueError("version.applicability entries must be objects")
        predicate_map = cast("Mapping[str, object]", predicate)
        if set(predicate_map) != {"dimension", "includes"}:
            raise ValueError(
                "version.applicability entries must carry exactly dimension and includes"
            )
        dimension = predicate_map.get("dimension")
        includes = predicate_map.get("includes")
        if type(dimension) is not str or not dimension:
            raise ValueError(
                "version.applicability.dimension must be an exact non-empty string"
            )
        if not isinstance(includes, (list, tuple)):
            raise ValueError("version.applicability.includes must be a list")
        include_values = list(includes)
        if any(type(item) is not str or not item for item in include_values):
            raise ValueError(
                "version.applicability.includes must contain exact non-empty strings"
            )
        if include_values != sorted(set(include_values)):
            raise ValueError(
                "version.applicability.includes must be sorted and duplicate-free"
            )
    return version_map


def _check_state_equal_rank_selection(
    payload: Mapping[str, object],
    *,
    query: Mapping[str, object],
    resolved_address: LegalAddress,
) -> None:
    selection = payload.get("selection")
    if not isinstance(selection, Mapping):
        raise ValueError(
            "ambiguous_equal_rank requires typed selection evidence"
        )
    selection_map = cast("Mapping[str, object]", selection)
    if set(selection_map) != {
        "selection_status",
        "required_dimensions",
        "certificate",
    }:
        raise ValueError(
            "ambiguous_equal_rank selection must carry exactly the producer "
            "selection members"
        )
    if selection_map.get("selection_status") != "ambiguous_equal_rank":
        raise ValueError(
            "ambiguous_equal_rank selection evidence has the wrong status"
        )
    required_dimensions = selection_map.get("required_dimensions")
    if not isinstance(required_dimensions, (list, tuple)) or required_dimensions:
        raise ValueError(
            "ambiguous_equal_rank selection requires empty required_dimensions"
        )
    selection_coverage = selection_map.get("certificate")
    if not isinstance(selection_coverage, Mapping):
        raise ValueError(
            "ambiguous_equal_rank requires a selection certificate"
        )
    selection_coverage_map = cast("Mapping[str, object]", selection_coverage)
    expected_selection_coverage_members = {
        "address",
        "as_of",
        "query_type",
        "territory",
        "selected_rail",
        "candidate_count",
        "selected_effective",
        "selected_enacted",
        "required_dimensions",
    }
    if set(selection_coverage_map) != expected_selection_coverage_members:
        raise ValueError(
            "ambiguous_equal_rank selection certificate has the wrong member set"
        )
    selection_coverage_address = _check_state_address_wire(
        selection_coverage_map.get("address"), member="selection.certificate.address",
        include_identity=payload.get("spec_version") == _PROVISION_STATE_SPEC_V05,
    )
    if selection_coverage_address != resolved_address:
        raise ValueError(
            "ambiguous_equal_rank selection certificate address must equal "
            "resolved_address"
        )
    for selection_coverage_member, query_member in (
        ("as_of", "as_of"),
        ("query_type", "query_type"),
        ("territory", "territory"),
    ):
        if selection_coverage_map.get(selection_coverage_member) != query.get(
            query_member
        ):
            raise ValueError(
                "ambiguous_equal_rank selection certificate selector must equal query"
            )
    if selection_coverage_map.get("selected_rail") != "ambiguous_equal_rank":
        raise ValueError(
            "ambiguous_equal_rank selection certificate has the wrong rail"
        )
    candidate_count = selection_coverage_map.get("candidate_count")
    if type(candidate_count) is not int or candidate_count < 2:
        raise ValueError(
            "ambiguous_equal_rank selection certificate requires at least two candidates"
        )
    if selection_coverage_map.get(
        "selected_effective"
    ) != "" or selection_coverage_map.get("selected_enacted") != "":
        raise ValueError(
            "ambiguous_equal_rank selection certificate must withhold selected dates"
        )
    selection_coverage_dimensions = selection_coverage_map.get("required_dimensions")
    if not isinstance(
        selection_coverage_dimensions, (list, tuple)
    ) or selection_coverage_dimensions:
        raise ValueError(
            "ambiguous_equal_rank selection certificate requires empty "
            "required_dimensions"
        )


def _check_state_text(
    payload: Mapping[str, object],
    *,
    provision_status: str,
    required: bool,
    available: bool,
) -> None:
    if "text" not in payload:
        if required:
            raise ValueError(
                f"{provision_status} requires an explicit text block"
            )
        return
    text = payload.get("text")
    if not isinstance(text, Mapping):
        raise ValueError(f"{provision_status} text must be an object")
    text_map = cast("Mapping[str, object]", text)
    if set(text_map) != {"rendered", "available"}:
        raise ValueError(
            f"{provision_status} text must carry exactly rendered and available"
        )
    if type(text_map.get("rendered")) is not str:
        raise ValueError(
            f"{provision_status} text.rendered must be an exact string"
        )
    if text_map.get("available") is not available:
        raise ValueError(
            f"{provision_status} requires "
            f"text.available={str(available).lower()}"
        )
    if not available and text_map.get("rendered") != "":
        raise ValueError(f"{provision_status} must not carry rendered text")


def _check_state_no_asserted_value(
    payload: Mapping[str, object],
    *,
    provision_status: str,
    require_version_member: bool,
    require_text_member: bool,
) -> None:
    if require_version_member and "version" not in payload:
        raise ValueError(
            f"{provision_status} requires an explicit version=null member"
        )
    if payload.get("version") is not None:
        raise ValueError(f"{provision_status} must not carry a version value")
    _check_state_text(
        payload,
        provision_status=provision_status,
        required=require_text_member,
        available=False,
    )
    if payload.get("content_derivation") is not None:
        raise ValueError(
            f"{provision_status} must not carry a content derivation"
        )
    # Structured IR is a separately served state value deliberately OUTSIDE
    # the derived_state_hash preimage: a reinserted `ir` leaves the recorded
    # hash coherent, so withholding must close the member here — absent or
    # null under every non-selected status; on refusals the producer emits
    # null or omits the member entirely, depending on the branch.
    if payload.get("ir") is not None:
        raise ValueError(
            f"{provision_status} must not carry a structured ir value"
        )
    hashes = payload.get("hashes")
    if hashes is not None:
        if not isinstance(hashes, Mapping):
            raise ValueError(f"{provision_status} hashes must be an object")
        hashes_map = cast("Mapping[str, object]", hashes)
        if hashes_map.get("content_hash", "") != "":
            raise ValueError(
                f"{provision_status} must carry an empty content_hash"
            )
        if hashes_map.get("structured_content_hash", "") != "":
            raise ValueError(
                f"{provision_status} must carry an empty structured_content_hash"
            )


def _check_state_expiry_evidence(
    payload: Mapping[str, object], *, unverified: bool
) -> None:
    expiry = payload.get("expiry")
    if not isinstance(expiry, Mapping):
        raise ValueError("expiry status requires an expiry evidence block")
    expiry_map = cast("Mapping[str, object]", expiry)
    source_statute = expiry_map.get("source_statute")
    if type(source_statute) is not str or not source_statute:
        raise ValueError("expiry.source_statute must be an exact non-empty string")
    if source_statute != payload.get("statute_id"):
        raise ValueError("expiry.source_statute must equal payload statute_id")
    if expiry_map.get("scope") != "whole_statute":
        raise ValueError("expiry.scope must be 'whole_statute'")
    query = _check_state_query(payload, require_valid_as_of=True)
    _check_state_resolved_address_query_relation(payload, query)
    if unverified:
        if expiry_map.get("kind") != "fixed_term_statute_unverified":
            raise ValueError(
                "expiry_unverified requires kind=fixed_term_statute_unverified"
            )
        diagnostic = expiry_map.get("diagnostic")
        if type(diagnostic) is not str or not diagnostic:
            raise ValueError("expiry_unverified requires a blocking diagnostic code")
        if expiry_map.get("blocking") is not True:
            raise ValueError("expiry_unverified requires expiry.blocking=true")
        if "valid_until" in payload or "expires" in payload:
            raise ValueError(
                "expiry_unverified must not assert valid_until or expires dates"
            )
        return
    if expiry_map.get("kind") != "fixed_term_statute":
        raise ValueError("expired requires expiry.kind=fixed_term_statute")
    valid_until = payload.get("valid_until")
    expires = payload.get("expires")
    _check_state_date_member(valid_until, member="valid_until")
    _check_state_date_member(expires, member="expires")
    if expiry_map.get("valid_until") != valid_until:
        raise ValueError("expired valid_until must match expiry.valid_until")
    if expiry_map.get("expires_on") != expires:
        raise ValueError("expired expires must match expiry.expires_on")
    as_of = cast(str, query["as_of"])
    if not cast(str, valid_until) < cast(str, expires) <= as_of:
        raise ValueError(
            "expired dates must satisfy valid_until < expires <= query.as_of"
        )


def _check_state_timeline_break(
    value: object,
    *,
    as_of: str,
    member: str,
    include_identity: bool,
    resolved_address: LegalAddress | None,
) -> tuple[tuple[str, ...], bool]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{member} must be an object")
    break_map = cast("Mapping[str, object]", value)
    scope = break_map.get("scope")
    expected_members = {
        "amendment_id",
        "diagnostic_code",
        "scope",
        "target_unit_kind",
        "target_section",
        "target_chapter",
        "effective",
        "reason",
    }
    if scope == "window":
        expected_members.add("window")
    if include_identity:
        expected_members.update({"target_address", "op_id"})
    if set(break_map) != expected_members:
        raise ValueError(f"{member} has the wrong typed TimelineBreak member set")
    amendment_id = break_map.get("amendment_id")
    diagnostic_code = break_map.get("diagnostic_code")
    if type(amendment_id) is not str or not amendment_id:
        raise ValueError(f"{member}.amendment_id must be an exact non-empty string")
    if (
        type(diagnostic_code) is not str
        or diagnostic_code not in _TIMELINE_BREAK_DIAGNOSTIC_CODES
    ):
        raise ValueError(
            f"{member}.diagnostic_code must be in the registered timeline-break vocabulary"
        )
    if scope not in {"statute", "address", "window"}:
        raise ValueError(f"{member}.scope is outside the TimelineBreak vocabulary")
    for string_member in (
        "target_unit_kind",
        "target_section",
        "target_chapter",
        "effective",
        "reason",
    ):
        if type(break_map.get(string_member)) is not str:
            raise ValueError(f"{member}.{string_member} must be an exact string")
    effective = cast(str, break_map["effective"])
    _check_state_date_member(
        effective,
        member=f"{member}.effective",
        allow_empty=True,
    )
    target = None
    if include_identity:
        _check_optional_operation_id(break_map["op_id"], member=f"{member}.op_id")
        if break_map["target_address"] is not None:
            target = _check_exact_effect_address(break_map["target_address"], member=f"{member}.target_address")
            target_section, target_chapter = occupancy_display_labels({}, target)
            if (
                scope not in {"address", "window"}
                or target.leaf_kind() != "section"
                or break_map["target_unit_kind"] != "section"
                or break_map["target_section"] != target_section
                or break_map["target_chapter"] != target_chapter
            ):
                raise ValueError(f"{member} scope and labels must agree with target_address")
            if resolved_address is not None and not resolved_address.has_prefix(target):
                raise ValueError(f"{member}.target_address does not govern resolved_address")
    if scope == "window":
        if diagnostic_code != _TIMELINE_WINDOW_UNMATERIALIZED_CODE:
            raise ValueError(
                f"{member} window scope requires the registered window diagnostic"
            )
        window = break_map.get("window")
        if not isinstance(window, Mapping):
            raise ValueError(f"{member}.window must be an object")
        window_map = cast("Mapping[str, object]", window)
        window_members = {
            "start",
            "end",
            "bounds",
            "source_statute",
            "occupant_source_statute",
            "occupant_effective",
            "rule_id",
        }
        if include_identity:
            window_members.update({"occupant_address", "occupant_op_id"})
        if set(window_map) != window_members:
            raise ValueError(f"{member}.window has the wrong typed member set")
        for string_member in (
            "start",
            "end",
            "bounds",
            "source_statute",
            "occupant_source_statute",
            "occupant_effective",
            "rule_id",
        ):
            if type(window_map.get(string_member)) is not str:
                raise ValueError(
                    f"{member}.window.{string_member} must be an exact string"
                )
        start = cast(str, window_map["start"])
        end = cast(str, window_map["end"])
        occupant_effective = cast(str, window_map["occupant_effective"])
        _check_state_date_member(
            start, member=f"{member}.window.start", allow_empty=True
        )
        _check_state_date_member(
            end, member=f"{member}.window.end", allow_empty=True
        )
        _check_state_date_member(
            occupant_effective,
            member=f"{member}.window.occupant_effective",
            allow_empty=True,
        )
        if start and end and start >= end:
            raise ValueError(f"{member}.window requires start < end")
        if window_map.get("bounds") != "start_inclusive_end_exclusive":
            raise ValueError(f"{member}.window carries the wrong bounds convention")
        if window_map.get("source_statute") != amendment_id:
            raise ValueError(
                f"{member}.window.source_statute must equal amendment_id"
            )
        if start != effective:
            raise ValueError(f"{member}.window.start must equal effective")
        if include_identity:
            _check_optional_operation_id(window_map["occupant_op_id"], member=f"{member}.window.occupant_op_id")
            if window_map["occupant_address"] is not None:
                occupant = _check_exact_effect_address(
                    window_map["occupant_address"], member=f"{member}.window.occupant_address",
                )
                if occupant.leaf_kind() != "section":
                    raise ValueError(f"{member}.window.occupant_address must identify a section")
        governs = not start or not end or start <= as_of < end
        if include_identity and not governs:
            raise ValueError(f"{member} window must govern query.as_of")
    else:
        if diagnostic_code == _TIMELINE_WINDOW_UNMATERIALIZED_CODE:
            raise ValueError(
                f"{member} window diagnostic requires window scope and evidence"
            )
        if scope == "address" and diagnostic_code not in {
            _TIMELINE_OCCUPANCY_VIOLATION_CODE,
            _TIMELINE_FAILED_OPERATION_CODE,
        }:
            raise ValueError(
                f"{member} address scope is not emitted for this diagnostic family"
            )
        if (
            diagnostic_code == _TIMELINE_FAILED_OPERATION_CODE
            and scope != "address"
        ):
            raise ValueError(f"{member} failed-operation break must be address scoped")
        if diagnostic_code == _TIMELINE_OCCUPANCY_VIOLATION_CODE:
            expected_scope = "address" if target is not None or break_map.get("target_section") else "statute"
            if scope != expected_scope:
                raise ValueError(
                    f"{member} occupancy scope must agree with target_section"
                )
        governs = not effective or effective <= as_of
    return break_wire_sort_key(break_map, include_identity=include_identity), governs


def _check_optional_operation_id(value: object, *, member: str) -> None:
    if value is not None and (type(value) is not str or not value or value != value.strip()):
        raise ValueError(f"{member} must be an exact non-empty operation ID or null")


def _check_state_timeline_evidence(
    payload: Mapping[str, object], *, include_identity: bool,
) -> None:
    query = _check_state_query(payload, require_valid_as_of=True)
    as_of = cast(str, query["as_of"])
    resolved_address = None
    if payload.get("resolved_address") is not None:
        resolved_address = _check_state_resolved_address_query_relation(payload, query)
    marker = payload.get("timeline_broken_at")
    integrity = payload.get("timeline_integrity")
    if not isinstance(marker, Mapping) or not isinstance(integrity, Mapping):
        raise ValueError(
            "timeline_unverified requires timeline_broken_at and timeline_integrity evidence"
        )
    marker_map = cast("Mapping[str, object]", marker)
    integrity_map = cast("Mapping[str, object]", integrity)
    if set(marker_map) != {"amendment_id", "diagnostic_code"}:
        raise ValueError(
            "timeline_broken_at must carry exactly amendment_id and diagnostic_code"
        )
    amendment_id = marker_map.get("amendment_id")
    diagnostic_code = marker_map.get("diagnostic_code")
    if type(amendment_id) is not str or not amendment_id:
        raise ValueError("timeline_broken_at.amendment_id must be non-empty")
    if (
        type(diagnostic_code) is not str
        or diagnostic_code not in _TIMELINE_BREAK_DIAGNOSTIC_CODES
    ):
        raise ValueError(
            "timeline_broken_at.diagnostic_code must be in the registered "
            "timeline-break vocabulary"
        )
    expected_integrity_members = {
        "timeline_status",
        "blocking",
        "broken_at",
        "breaks",
    }
    if "resolution_status" in integrity_map:
        expected_integrity_members.add("resolution_status")
    if set(integrity_map) != expected_integrity_members:
        raise ValueError("timeline_integrity has the wrong typed member set")
    if integrity_map.get("timeline_status") != "timeline_broken":
        raise ValueError(
            "timeline_unverified requires timeline_integrity.timeline_status=timeline_broken"
        )
    blocking = integrity_map.get("blocking")
    status = payload.get("provision_status")
    if (
        type(blocking) is not bool
        or status == "timeline_unverified" and not blocking
        or status not in {"timeline_unverified", "materialization_unverified"} and blocking
    ):
        raise ValueError("timeline_integrity.blocking must agree with the provision status")
    broken_at = integrity_map.get("broken_at")
    breaks = integrity_map.get("breaks")
    if not isinstance(broken_at, Mapping):
        raise ValueError("timeline_integrity.broken_at must be an object")
    if not isinstance(breaks, (list, tuple)) or not breaks:
        raise ValueError("timeline_integrity.breaks must be a non-empty list")
    typed_breaks: list[tuple[tuple[str, ...], bool]] = []
    break_identities: list[str] = []
    for index, item in enumerate(breaks):
        typed_breaks.append(
            _check_state_timeline_break(
                item,
                as_of=as_of,
                member=f"timeline_integrity.breaks[{index}]",
                include_identity=include_identity,
                resolved_address=resolved_address,
            )
        )
        break_identities.append(canonical_json(item))
    sort_keys = [sort_key for sort_key, _governs in typed_breaks]
    if sort_keys != sorted(sort_keys):
        raise ValueError("timeline_integrity.breaks must be in producer sort order")
    if len(set(break_identities)) != len(break_identities):
        raise ValueError("timeline_integrity.breaks must not contain duplicates")
    broken_sort_key, broken_governs = _check_state_timeline_break(
        broken_at,
        as_of=as_of,
        member="timeline_integrity.broken_at",
        include_identity=include_identity,
        resolved_address=resolved_address,
    )
    broken_at_map = cast("Mapping[str, object]", broken_at)
    if (
        broken_at_map.get("amendment_id") != amendment_id
        or broken_at_map.get("diagnostic_code") != diagnostic_code
    ):
        raise ValueError(
            "timeline_broken_at must identify timeline_integrity.broken_at"
        )
    if canonical_json(broken_at) not in break_identities:
        raise ValueError(
            "timeline_integrity.breaks must contain the exact broken_at witness"
        )
    if blocking != broken_governs or blocking != any(governs for _, governs in typed_breaks):
        raise ValueError(
            "timeline_integrity blocking evidence must agree with the breaks governing query.as_of"
        )
    first_governing_key = next(
        (sort_key for sort_key, governs in typed_breaks if governs), sort_keys[0],
    )
    if broken_sort_key != first_governing_key:
        raise ValueError(
            "timeline_integrity.broken_at must be the first governing break"
        )
    resolution_status = integrity_map.get("resolution_status")
    if resolution_status is not None and resolution_status not in {
        "address_not_found",
        "ambiguous_address",
    }:
        raise ValueError(
            "timeline_integrity.resolution_status is outside the unresolved vocabulary"
        )


def _check_state_resolution_evidence(
    payload: Mapping[str, object], *, provision_status: str
) -> None:
    if payload.get("resolved_address") is not None:
        raise ValueError(f"{provision_status} requires resolved_address=null")
    diagnostic = payload.get("diagnostic")
    if provision_status == "invalid_address" and not isinstance(
        diagnostic, Mapping
    ):
        raise ValueError("invalid_address requires a diagnostic evidence block")
    if diagnostic is not None and not isinstance(diagnostic, Mapping):
        raise ValueError(
            f"{provision_status} diagnostic must be an object when present"
        )
    candidates = payload.get("address_candidates")
    if not isinstance(candidates, (list, tuple)):
        raise ValueError(
            f"{provision_status} requires an address_candidates list"
        )
    if any(not isinstance(candidate, Mapping) for candidate in candidates):
        raise ValueError(
            f"{provision_status} address_candidates entries must be objects"
        )
    if provision_status == "ambiguous_address" and len(candidates) < 2:
        raise ValueError("ambiguous_address requires at least two address candidates")
    if provision_status != "ambiguous_address" and candidates:
        raise ValueError(
            f"{provision_status} must not carry address candidates"
        )


def _check_state_temporal_schedule(
    payload: Mapping[str, object],
    query: Mapping[str, object],
    version: Mapping[str, object],
    address: LegalAddress,
) -> None:
    schedule = payload["temporal_schedule"]
    if not isinstance(schedule, Mapping) or set(schedule) != {
        "materialization_status", "scheduler", "hash_role", "deltas",
    } or (
        schedule["materialization_status"] != "materialized"
        or schedule["scheduler"] != "temporal_write_interval_stage_1"
        or schedule["hash_role"] != "excluded_from_derived_state_hash"
    ):
        raise ValueError("temporal_schedule has the wrong materialized schedule shape")
    deltas = schedule["deltas"]
    if not isinstance(deltas, (tuple, list)) or len(deltas) != 1:
        raise ValueError("temporal_schedule must identify one selected write")
    delta = deltas[0]
    if not isinstance(delta, Mapping) or set(delta) != {
        "schedule_status", "scheduled_version_id", "diagnostic_code",
        "occupant_source_work_id", "occupant_effective", "occupant_op_id", "interval",
    } or (
        delta["schedule_status"] != "materialized"
        or delta["diagnostic_code"] != _TIMELINE_WINDOW_UNMATERIALIZED_CODE
    ):
        raise ValueError("temporal_schedule delta has the wrong identity or members")
    for member in ("scheduled_version_id", "occupant_source_work_id", "occupant_op_id"):
        if not delta[member]:
            raise ValueError(f"temporal_schedule delta requires {member}")
        _check_optional_operation_id(delta[member], member=f"temporal_schedule.{member}")
    interval = delta["interval"]
    if not isinstance(interval, Mapping) or set(interval) != {
        "write_id", "op_id", "fold_sequence", "target_address", "action", "effective",
        "expires", "bounds", "enacted", "variant_kind", "payload_hash", "source_work_id",
        "source_locator", "receipt_id", "origin_rule_id", "provenance_findings",
    }:
        raise ValueError("temporal_schedule interval has the wrong typed members")
    for member in ("write_id", "op_id", "source_work_id", "source_locator", "receipt_id", "payload_hash"):
        if not interval[member]:
            raise ValueError(f"temporal_schedule interval requires {member}")
        _check_optional_operation_id(interval[member], member=f"temporal_schedule.interval.{member}")
    if (
        type(interval["fold_sequence"]) is not int or interval["fold_sequence"] < 0
        or interval["action"] not in ("insert", "replace")
        or interval["variant_kind"] != "temporary"
        or interval["bounds"] != "start_inclusive_end_exclusive"
        or interval["origin_rule_id"] != "temporally_disjoint_twin_insert"
        or interval["provenance_findings"] not in (
            [_TIMELINE_WINDOW_UNMATERIALIZED_CODE], (_TIMELINE_WINDOW_UNMATERIALIZED_CODE,),
        )
    ):
        raise ValueError("temporal_schedule interval has the wrong write vocabulary")
    target = _check_exact_effect_address(interval["target_address"], member="temporal_schedule.interval.target_address")
    if target != address or target.leaf_kind() != "section" or target.special is not None:
        raise ValueError("temporal_schedule target must equal the exact resolved section")
    if (
        any(interval[member] != version[member] for member in ("effective", "expires", "enacted", "variant_kind"))
        or not cast(str, version["effective"]) <= cast(str, query["as_of"]) < cast(str, version["expires"])
        or delta["occupant_effective"] != version["expires"]
    ):
        raise ValueError("temporal_schedule window must agree with the selected version and query")
    source = payload.get("source")
    hashes = payload.get("hashes")
    if (
        not isinstance(source, Mapping) or source.get("statute_id") != interval["source_work_id"]
        or not isinstance(hashes, Mapping) or hashes.get("content_hash") != interval["payload_hash"]
    ):
        raise ValueError("temporal_schedule write must agree with the selected content and source")


def check_state_payload_status_relations(payload: Mapping[str, object]) -> None:
    """Validate the closed seam status/evidence/value relations for one payload.

    Dispatch is keyed by the payload's exact ``(schema, spec_version)`` identity;
    for historical 0.4 and draft 0.5. This checks
    closed control values, typed evidence, value withholding, and local
    selector/date/address relations. It deliberately does NOT re-derive version
    facts or content from replay; that remains the certificate spec §7.2
    family-verifier obligation.
    """
    if not isinstance(payload, Mapping):
        raise ValueError("provision-state payload must be an object")
    payload = frozen_state_payload_snapshot(payload)
    schema = payload.get("schema")
    spec_version = payload.get("spec_version")
    if schema != _PROVISION_STATE_SCHEMA_V1 or spec_version not in (
        _PROVISION_STATE_SPEC_V04, _PROVISION_STATE_SPEC_V05,
    ):
        raise ValueError(
            "no state status-relation validator is registered for payload identity "
            f"{schema!r} / {spec_version!r}"
        )
    status = payload.get("provision_status")
    if type(status) is not str or status not in _PROVISION_STATE_STATUSES:
        raise ValueError(f"provision_status is outside the closed seam {spec_version} vocabulary")
    include_identity = spec_version == _PROVISION_STATE_SPEC_V05
    if include_identity and status != "timeline_unverified" and (
        "timeline_integrity" in payload or "timeline_broken_at" in payload
    ):
        _check_state_timeline_evidence(payload, include_identity=include_identity)
    if include_identity and status != "selected" and "temporal_schedule" in payload:
        raise ValueError("temporal_schedule requires an asserted temporary selection")

    if status == "selected":
        query = _check_state_query(payload, require_valid_as_of=True)
        version = _check_state_version(payload.get("version"))
        if version.get("content_state") != "live":
            raise ValueError("selected requires version.content_state=live")
        if cast(str, version["effective"]) > cast(str, query["as_of"]):
            raise ValueError(
                "selected requires version.effective <= query.as_of"
            )
        _check_state_text(
            payload,
            provision_status=status,
            required=True,
            available=True,
        )
        resolved = _check_state_resolved_address_query_relation(payload, query)
        if include_identity and "temporal_schedule" in payload:
            _check_state_temporal_schedule(payload, query, version, resolved)
        return

    if status == "expired":
        _check_state_no_asserted_value(
            payload,
            provision_status=status,
            require_version_member=True,
            require_text_member=True,
        )
        _check_state_expiry_evidence(payload, unverified=False)
        return

    if status == "expiry_unverified":
        _check_state_no_asserted_value(
            payload,
            provision_status=status,
            require_version_member=True,
            require_text_member=True,
        )
        _check_state_expiry_evidence(payload, unverified=True)
        return

    if status == "timeline_unverified":
        _check_state_no_asserted_value(
            payload,
            provision_status=status,
            require_version_member=False,
            require_text_member=False,
        )
        _check_state_timeline_evidence(payload, include_identity=include_identity)
        return

    if status == "ambiguous_equal_rank":
        _check_state_no_asserted_value(
            payload,
            provision_status=status,
            require_version_member=True,
            require_text_member=True,
        )
        query = _check_state_query(payload, require_valid_as_of=True)
        resolved_address = _check_state_resolved_address_query_relation(
            payload, query
        )
        _check_state_equal_rank_selection(
            payload,
            query=query,
            resolved_address=resolved_address,
        )
        return

    if status == "materialization_unverified":
        check_state_payload_materialization_invariant(payload)
        _check_state_no_asserted_value(
            payload,
            provision_status=status,
            require_version_member=True,
            require_text_member=True,
        )
        return

    _check_state_no_asserted_value(
        payload,
        provision_status=status,
        require_version_member=False,
        require_text_member=False,
    )
    if status == "absent":
        query = _check_state_query(payload, require_valid_as_of=True)
        _check_state_resolved_address_query_relation(payload, query)
        return
    if status in {"address_not_found", "ambiguous_address", "invalid_address"}:
        _check_state_resolution_evidence(
            payload,
            provision_status=status,
        )
        return
    if status == "ambiguous_missing_scope":
        query = _check_state_query(payload, require_valid_as_of=True)
        selection = payload.get("selection")
        if not isinstance(selection, Mapping):
            raise ValueError(
                "ambiguous_missing_scope requires resolved_address and selection evidence"
            )
        _check_state_resolved_address_query_relation(payload, query)
        selection_map = cast("Mapping[str, object]", selection)
        dimensions = selection_map.get("required_dimensions")
        if selection_map.get("selection_status") != status or not isinstance(
            dimensions, (list, tuple)
        ):
            raise ValueError(
                "ambiguous_missing_scope selection evidence has the wrong status/shape"
            )
        if not dimensions or any(type(item) is not str or not item for item in dimensions):
            raise ValueError(
                "ambiguous_missing_scope requires non-empty required_dimensions"
            )
        return
    if status == "invalid_query":
        if payload.get("resolved_address") is not None or not isinstance(
            payload.get("diagnostic"), Mapping
        ):
            raise ValueError("invalid_query requires null resolution and diagnostic evidence")
        return
    supported = payload.get("supported_jurisdictions")
    if (
        not isinstance(supported, (list, tuple))
        or list(supported) != ["fi"]
        or payload.get("jurisdiction") in supported
    ):
        raise ValueError(
            "unsupported_jurisdiction requires the closed supported_jurisdictions evidence"
        )


def check_compare_wire_invariant(data: Mapping[str, object]) -> Mapping[str, object]:
    """Validate one wire compare result's control-plane coherence.

    The remote SDK returns compare results as wire dicts (typed
    reconstruction deferred); this enforces the same status/diff/sides and
    per-side account invariants as :class:`CompareResult` construction, so
    the raw-dict boundary cannot launder a blocking side. Freeze-first: ONE
    immutable snapshot is taken before any read, every check runs on that
    snapshot, and the snapshot — never the caller's live Mapping — is what
    this function returns; a two-faced Mapping cannot show one shape to
    validation and another to the consumer.
    """
    if not isinstance(data, Mapping):
        raise ValueError("compare wire result must be an object")
    data = cast("Mapping[str, object]", _deep_frozen_json(data))
    left = data.get("left_status")
    right = data.get("right_status")
    both_selected = left == "selected" and right == "selected"
    expected = "compared" if both_selected else "unavailable_state"
    if data.get("comparison_status") != expected:
        raise ValueError(
            "compare wire result comparison_status must be derived from the "
            f"side statuses: expected {expected!r}"
        )
    diff = data.get("diff")
    if expected == "unavailable_state" and diff is not None:
        raise ValueError("an unavailable_state compare wire result must carry diff=null")
    if expected == "compared" and not isinstance(diff, str):
        raise ValueError("a compared wire result must carry a string diff")
    expected_sides = [
        side
        for side, status in (("left", left), ("right", right))
        if status != "selected"
    ]
    if list(cast("list[object]", data.get("blocking_sides") or [])) != expected_sides:
        raise ValueError(
            "compare wire result blocking_sides must name exactly the "
            "non-selected sides"
        )
    for status, key in (
        (left, "left_materialization_integrity"),
        (right, "right_materialization_integrity"),
    ):
        check_state_payload_materialization_invariant(
            {
                "provision_status": status,
                "materialization_integrity": data.get(key),
            },
            full_payload=False,
        )
    return data


_JSON_LEAF_TYPES = (str, int, float, bool, type(None))


def _deep_frozen_json(value: object) -> object:
    """Rebuild a value under the EXACT closed JSON carrier grammar, immutably.

    Containers are exactly ``dict``/``MappingProxyType`` (rebuilt as
    ``MappingProxyType`` over a fresh dict) and exactly ``list``/``tuple``
    (rebuilt as fresh tuples); leaves are exactly ``str``/``int``/``float``/
    ``bool``/``None``. Everything else — custom Sequences, Mapping
    subclasses, primitive subclasses, arbitrary objects — is REJECTED, never
    returned by reference: a caller-owned mutable or lying leaf must not
    survive into the validated snapshot. Mapping keys must be exactly
    ``str``; non-string keys are rejected, never silently stringified (a
    stringification collision would merge two distinct keys)."""
    if type(value) is dict or type(value) is MappingProxyType:
        rebuilt: dict[str, object] = {}
        for k, v in cast("Mapping[object, object]", value).items():
            if type(k) is not str:
                raise ValueError(
                    "wire payload mapping keys must be exactly str"
                )
            rebuilt[k] = _deep_frozen_json(v)
        return MappingProxyType(rebuilt)
    if type(value) is list or type(value) is tuple:
        return tuple(_deep_frozen_json(v) for v in cast("Sequence[object]", value))
    if type(value) in _JSON_LEAF_TYPES:
        if type(value) is float and not math.isfinite(value):
            # JSON numbers are finite; NaN/Infinity would verify locally
            # while hashing or parsing differently for a conforming
            # independent consumer.
            raise ValueError(
                "wire payload numbers must be finite; NaN and infinities are "
                "outside the closed JSON carrier grammar"
            )
        return value
    raise ValueError(
        f"wire payload value of type {type(value).__name__} is outside the "
        "closed JSON carrier grammar"
    )


def frozen_state_payload_snapshot(payload: Mapping[str, object]) -> Mapping[str, object]:
    """One-read immutable snapshot of a live state payload Mapping.

    Consumers that validate and then reuse a payload (compare, batch) take
    this snapshot FIRST so validation and consumption see one identical
    object.
    """
    return cast("Mapping[str, object]", _deep_frozen_json(payload))


@dataclass(frozen=True, slots=True)
class StateResult:
    query: StateQuery
    release: ReleaseIdentity
    payload: Mapping[str, object]  # lawvm.provision_state.v1 seam payload

    def __post_init__(self) -> None:
        # Seam 0.4 producer invariant, validated identically for local and
        # remote construction (the SDK passes wire data straight here).
        # Freeze FIRST, validate the frozen snapshot, retain that identical
        # object: a lying or concurrently mutated Mapping cannot show one
        # shape to validation and another to the retained carrier, and the
        # carrier itself is read-only top to bottom.
        frozen = cast("Mapping[str, object]", _deep_frozen_json(self.payload))
        check_state_payload_materialization_invariant(frozen)
        object.__setattr__(self, "payload", frozen)

    @property
    def status(self) -> str:
        value = self.payload.get("provision_status") or self.payload.get("status")
        return str(value or "")

    @property
    def spec_version(self) -> str:
        return str(self.payload.get("spec_version") or "")

    @property
    def materialization_integrity(self) -> Mapping[str, object] | None:
        """The VALIDATED projection, never the raw wire object."""
        return validated_materialization_projection(
            self.payload.get("materialization_integrity")
        )


# ---------------------------------------------------------------------------
# Timeline / work
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class TimelineQuery:
    statute_id: str
    provision: str  # exact address within the transition-graph db
    jurisdiction: str = "fi"
    detail: str = DETAIL_STANDARD

    @classmethod
    def from_dict(cls, d: Mapping[str, object]) -> TimelineQuery:
        statute_id = d.get("statute_id")
        statute_id = _check_type("statute_id", statute_id, str)
        if not statute_id:
            raise QueryValidationError("statute_id: must be non-empty")
        provision = d.get("provision")
        provision = _check_type("provision", provision, str)
        if not provision:
            raise QueryValidationError("provision: must be non-empty for timeline")
        jurisdiction = d.get("jurisdiction", "fi")
        jurisdiction = _check_type("jurisdiction", jurisdiction, str)
        detail = normalize_detail(d.get("detail", DETAIL_STANDARD))
        return cls(
            statute_id=str(statute_id).strip(),
            provision=str(provision).strip(),
            jurisdiction=str(jurisdiction),
            detail=detail,
        )


@dataclass(frozen=True, slots=True)
class TimelineVersion:
    effective: str
    expires: str | None
    content_hash: str | None
    content_state: str  # live | tombstone
    action: str | None = None
    source_id: str | None = None
    source_ref: str | None = None
    transition_id: str | None = None


@dataclass(frozen=True, slots=True)
class TimelineResult:
    statute_id: str
    provision: str
    change_dates: tuple[str, ...]
    versions: tuple[TimelineVersion, ...]
    derived: bool = True


@dataclass(frozen=True, slots=True)
class WorkSummary:
    statute_id: str  # canonical num/year
    engine_id: str
    title: str
    jurisdiction: str
    change_dates: tuple[str, ...]
    current_url: str = ""
    amendment_url: str = ""
    languages: tuple[str, ...] = ()  # language codes with a source XML in the archive


# ---------------------------------------------------------------------------
# Batch
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class BatchItem:
    key: str
    op: str  # resolve | state | timeline | compare
    query: ResolveQuery | StateQuery | TimelineQuery | CompareQuery


@dataclass(frozen=True, slots=True)
class BatchResultItem:
    key: str
    op: str
    ok: bool
    data: JsonValue | None = None
    error: str | None = None
    # Same requested/provided/note account the single-call envelope uses.
    # Absent on a transport that did not project; never a silent standard
    # reconstruction of an audit_unavailable result.
    detail: JsonValue | None = None


@dataclass(frozen=True, slots=True)
class BatchResult:
    release: ReleaseIdentity
    items: tuple[BatchResultItem, ...]


# ---------------------------------------------------------------------------
# Structure (slice 2) — per-date whole-work TOC / address projection
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class StructureQuery:
    statute_id: str
    as_of: str  # YYYY-MM-DD
    jurisdiction: str = "fi"
    query_type: QueryType = "governing"
    territory: str | None = None

    @classmethod
    def from_dict(cls, d: Mapping[str, object]) -> StructureQuery:
        statute_id = _check_type("statute_id", d.get("statute_id"), str)
        if not statute_id:
            raise QueryValidationError("statute_id: must be non-empty")
        as_of = _check_type("as_of", d.get("as_of"), str)
        if not _is_iso_date(as_of):
            raise QueryValidationError("as_of: must be YYYY-MM-DD")
        jurisdiction = _check_type("jurisdiction", d.get("jurisdiction", "fi"), str)
        query_type = normalize_query_type(d.get("query_type", "governing"))
        territory = normalize_territory(d.get("territory"))
        return cls(
            statute_id=statute_id.strip(),
            as_of=as_of.strip(),
            jurisdiction=jurisdiction,
            query_type=query_type,
            territory=territory,
        )


@dataclass(frozen=True, slots=True)
class StructureNode:
    address: str
    kind: str
    label: str
    num: str
    heading: str


@dataclass(frozen=True, slots=True)
class StructureResult:
    statute_id: str
    as_of: str
    nodes: tuple[StructureNode, ...]
    query_type: QueryType = "governing"
    territory: str | None = None
    available: bool = True


# ---------------------------------------------------------------------------
# Compare (slice 2) — two-state selector + diff + change atoms
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class StateSelector:
    statute_id: str
    provision: str
    as_of: str
    jurisdiction: str = "fi"
    query_type: QueryType = "governing"
    territory: str | None = None

    @classmethod
    def from_dict(cls, d: Mapping[str, object]) -> StateSelector:
        query = StateQuery.from_dict(
            {
                "statute_id": d.get("statute_id"),
                "provision": d.get("provision"),
                "as_of": d.get("as_of"),
                "jurisdiction": d.get("jurisdiction", "fi"),
                "query_type": d.get("query_type", "governing"),
                "territory": d.get("territory"),
            }
        )
        return cls(
            statute_id=query.statute_id,
            provision=query.provision,
            as_of=query.as_of,
            jurisdiction=query.jurisdiction,
            query_type=query.query_type,
            territory=query.territory,
        )


@dataclass(frozen=True, slots=True)
class CompareQuery:
    left: StateSelector
    right: StateSelector
    detail: str = DETAIL_STANDARD

    @classmethod
    def from_dict(cls, d: Mapping[str, object]) -> CompareQuery:
        left = _check_type("left", d.get("left"), dict)
        right = _check_type("right", d.get("right"), dict)
        detail = normalize_detail(d.get("detail", DETAIL_STANDARD))
        return cls(
            left=StateSelector.from_dict(cast(Mapping[str, object], left)),
            right=StateSelector.from_dict(cast(Mapping[str, object], right)),
            detail=detail,
        )


@dataclass(frozen=True, slots=True)
class ChangeAtom:
    effective_date: str
    action: str
    target_address: str
    transition_id: str
    source_id: str | None = None
    source_ref: str | None = None
    pre_hash: str | None = None
    post_hash: str | None = None


@dataclass(frozen=True, slots=True)
class CompareResult:
    """Derived comparison of one provision's state at two dates.

    ``comparison_status`` is the control signal: ``compared`` iff BOTH sides
    are ``selected``; every other side status (timeline_unverified,
    materialization_unverified, absence, ambiguity, invalid queries, ...)
    yields ``unavailable_state`` with ``diff=None`` — ``""`` is reserved for
    comparable equality and never aliases "not comparable". ``change_atoms``
    are separately labelled historical evidence, not a comparison verdict.
    """

    statute_id: str
    provision: str
    left_status: str
    right_status: str
    comparison_status: str  # "compared" | "unavailable_state"
    diff: str | None  # unified diff; '' = comparable equality; None = not comparable
    change_atoms: tuple[ChangeAtom, ...]
    blocking_sides: tuple[str, ...] = ()
    left_materialization_integrity: Mapping[str, object] | None = None
    right_materialization_integrity: Mapping[str, object] | None = None
    derived: bool = True

    def __post_init__(self) -> None:
        both_selected = self.left_status == "selected" and self.right_status == "selected"
        expected = "compared" if both_selected else "unavailable_state"
        if self.comparison_status != expected:
            raise ValueError(
                "CompareResult.comparison_status must be derived from the side "
                f"statuses: expected {expected!r}"
            )
        if self.comparison_status == "unavailable_state" and self.diff is not None:
            raise ValueError("an unavailable_state comparison must carry diff=None")
        if self.comparison_status == "compared" and not isinstance(self.diff, str):
            raise ValueError("a compared result must carry a string diff ('' for equality)")
        expected_sides = tuple(
            side
            for side, status in (("left", self.left_status), ("right", self.right_status))
            if status != "selected"
        )
        if tuple(self.blocking_sides) != expected_sides:
            raise ValueError(
                "CompareResult.blocking_sides must name exactly the non-selected "
                f"sides in left,right order: expected {expected_sides!r}"
            )
        # Normalize to an immutable tuple: a caller-held list can never
        # mutate the constructed carrier.
        object.__setattr__(self, "blocking_sides", expected_sides)
        # Each side runs the SAME paired status/account invariant as a state
        # payload, and the retained accounts are the VALIDATED immutable
        # copies — later mutation of the caller's objects changes nothing.
        for field_name, status, account in (
            ("left_materialization_integrity", self.left_status, self.left_materialization_integrity),
            ("right_materialization_integrity", self.right_status, self.right_materialization_integrity),
        ):
            validated = check_state_payload_materialization_invariant(
                {"provision_status": status, "materialization_integrity": account},
                full_payload=False,
            )
            object.__setattr__(self, field_name, validated)


# ---------------------------------------------------------------------------
# Documents / effects (slice 2/3) — derived over transition-graph source artifacts
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Effect:
    work_id: str
    transition_id: str
    effective_date: str
    action: str
    target_address: str
    pre_hash: str | None = None
    post_hash: str | None = None
    source_id: str | None = None
    source_ref: str | None = None


@dataclass(frozen=True, slots=True)
class EffectsResult:
    document_id: str
    document_kind: str | None
    title: str | None
    works: tuple[str, ...]
    effects: tuple[Effect, ...]
    derived: bool = True


@dataclass(frozen=True, slots=True)
class Document:
    document_id: str
    kind: str  # statute | amendment
    title: str
    url: str
    published_on: str
    works: tuple[str, ...]  # served works that reference this document


@dataclass(frozen=True, slots=True)
class DocumentsResult:
    documents: tuple[Document, ...]


@dataclass(frozen=True, slots=True)
class ProvisionLinksResult:
    document_id: str
    links: tuple[tuple[str, str], ...]  # (work_id, address)
    derived: bool = True


@dataclass(frozen=True, slots=True)
class EffectSetQuery:
    documents: tuple[str, ...]
    jurisdiction: str = "fi"

    @classmethod
    def from_dict(cls, d: Mapping[str, object]) -> EffectSetQuery:
        raw = d.get("documents")
        if not isinstance(raw, list) or not raw:
            raise QueryValidationError("effect-sets: 'documents' must be a non-empty list of references")
        docs: list[str] = []
        for index, item in enumerate(raw):
            if isinstance(item, str) and item.strip():
                docs.append(item.strip())
                continue
            if isinstance(item, dict):
                value = cast(Mapping[str, object], item).get("value")
                if isinstance(value, str) and value.strip():
                    docs.append(value.strip())
                    continue
            raise QueryValidationError(
                f"effect-sets: documents[{index}] is not a document reference"
            )
        if not docs:
            raise QueryValidationError("effect-sets: no usable document references")
        jurisdiction = _check_type("jurisdiction", d.get("jurisdiction", "fi"), str)
        return cls(documents=tuple(docs), jurisdiction=jurisdiction)


@dataclass(frozen=True, slots=True)
class EffectSetResultItem:
    document_id: str
    resolved: bool
    title: str | None = None
    note: str | None = None
    effects: tuple[Effect, ...] = ()


@dataclass(frozen=True, slots=True)
class EffectSetResult:
    items: tuple[EffectSetResultItem, ...]
    unresolved: tuple[str, ...]
    coverage: str  # complete | partial
    derived: bool = True


# ---------------------------------------------------------------------------
# Search / events / upcoming / exports (slice 3) — derived over served works
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SearchQuery:
    q: str
    jurisdiction: str = "fi"
    max_hits: int = 50
    cursor: str | None = None  # opaque resume token bound to (release, jurisdiction, q)
    detail: str = DETAIL_STANDARD

    @classmethod
    def from_dict(cls, d: Mapping[str, object]) -> SearchQuery:
        q = _check_type("q", d.get("q"), str)
        if not q.strip():
            raise QueryValidationError("search: 'q' must be non-empty")
        jurisdiction = _check_type("jurisdiction", d.get("jurisdiction", "fi"), str)
        max_hits = _coerce_int(d.get("max_hits", 50), "max_hits")
        cursor = d.get("cursor")
        if cursor in (None, ""):
            cursor = None
        else:
            cursor = _check_type("cursor", cursor, str)
        detail = normalize_detail(d.get("detail", DETAIL_STANDARD))
        return cls(
            q=q.strip(),
            jurisdiction=jurisdiction,
            max_hits=max(1, min(int(max_hits), 200)),
            cursor=str(cursor) if cursor else None,
            detail=detail,
        )


@dataclass(frozen=True, slots=True)
class SearchHit:
    work_id: str
    date: str
    address: str
    snippet: str


@dataclass(frozen=True, slots=True)
class SearchResult:
    q: str
    hits: tuple[SearchHit, ...]
    works: tuple[str, ...] = ()
    works_inspected: int = 0
    bytes_inspected: int = 0
    scan_complete: bool = True  # False when the hit limit cut the scan short
    has_more: bool = False
    next_cursor: str | None = None
    derived: bool = True
    available: bool = True


@dataclass(frozen=True, slots=True)
class EventsQuery:
    jurisdiction: str = "fi"
    since_date: str | None = None
    cursor: str | None = None  # opaque token bound to (release, jurisdiction, since_date)
    limit: int = 50

    @classmethod
    def from_dict(cls, d: Mapping[str, object]) -> EventsQuery:
        jurisdiction = _check_type("jurisdiction", d.get("jurisdiction", "fi"), str)
        since_date = d.get("since_date")
        if since_date in (None, ""):
            since_date = None
        else:
            since_date = _check_type("since_date", since_date, str)
            if not _is_iso_date(since_date):
                raise QueryValidationError("since_date: must be YYYY-MM-DD")
        cursor = d.get("cursor")
        if cursor in (None, ""):
            cursor = None
        else:
            cursor = _check_type("cursor", cursor, str)
        limit = _coerce_int(d.get("limit", 50), "limit")
        return cls(
            jurisdiction=jurisdiction,
            since_date=str(since_date) if since_date else None,
            cursor=str(cursor) if cursor else None,
            limit=max(1, min(limit, 500)),
        )


def _coerce_int(value: object, name: str) -> int:
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value)
    raise QueryValidationError(f"{name}: must be an integer")


@dataclass(frozen=True, slots=True)
class Event:
    event_id: str
    work_id: str
    date: str
    kind: str  # transition
    action: str
    target_address: str
    transition_id: str
    source_id: str | None = None


@dataclass(frozen=True, slots=True)
class EventsResult:
    events: tuple[Event, ...]
    next_cursor: str | None  # opaque, release+query bound; None when exhausted
    has_more: bool
    derived: bool = True


@dataclass(frozen=True, slots=True)
class UpcomingEffectsResult:
    as_of: str
    effects: tuple[Effect, ...]
    derived: bool = True


_HE_CITATION_RE = compile_classifier_regex(
    r"HE(?P<number>[0-9-]{1,20})/(?P<year>[0-9]{4})",
    re.IGNORECASE,
    classifier_id="lawvm.api.domain.he_citation",
)


@dataclass(frozen=True, slots=True)
class HeCitation:
    """A syntactically recognized Finnish HE citation (``HE 42/2023 vp``).

    Recognition is not resolution: this value carries no registry row, source
    digest, or proposal document, and must not be presented as a resolved HE
    document or as the proposal's own text.

    ``number_key`` is the whole number token of the citation with digit-group
    zero padding removed, so ``HE 0042/2023 vp`` and ``HE 42/2023 vp`` share one
    identity. A compound producer spelling such as ``42-43`` stays one whole
    key; its components are never expanded into separate citations.
    """

    reference: str
    number_key: str
    year: int

    @property
    def identity(self) -> tuple[str, int]:
        return (self.number_key, self.year)


def canonical_he_citation_key(value: object) -> tuple[str, int] | None:
    """Return the ``(number key, year)`` identity of a Finnish HE citation spelling.

    This is the one identity rule shared by a query and by the carriers stored
    in a served export, so a spelled-identically-check cannot diverge from the
    extraction the export already performed. ``None`` means the spelling is not
    an HE citation under that rule; callers decide whether that is a rejected
    query or an unreadable carrier.
    """

    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    if text[-2:].lower() == "vp":
        text = text[:-2].rstrip()
    # Solidus spacing is not part of the identity, so compare the compact form.
    match = _HE_CITATION_RE.fullmatch(text.replace(" ", ""))
    if match is None:
        return None
    groups = match.group("number").split("-")
    if len(groups) > 4:
        return None
    for group in groups:
        if not group.isascii() or not group.isdigit() or len(group) > 4 or int(group) < 1:
            return None
    return "-".join(str(int(group)) for group in groups), int(match.group("year"))


def normalize_he_citation(value: object) -> HeCitation:
    """Parse one Finnish HE citation into its canonical ``HE n/yyyy vp`` form.

    Accepted spellings are the citation forms a Finnish source or consumer
    actually writes: ``HE 42/2023``, ``HE 42/2023 vp``, ``HE42/2023``, spacing
    variants around the solidus, zero-padded numbers as the exporter emits them
    (``HE 0042/2023 vp``), and a compound number token as one whole key
    (``HE 42-43/2023 vp``). Everything else is rejected instead of guessed,
    because a wrong proposal number would select another proposal's effects.
    """

    if not isinstance(value, str) or not value.strip():
        raise QueryValidationError("reference: required Finnish HE citation like 'HE 42/2023 vp'")
    key = canonical_he_citation_key(value)
    if key is None:
        raise QueryValidationError(f"reference: expected a Finnish HE citation like 'HE 42/2023 vp', got {value!r}")
    number_key, year = key
    return HeCitation(reference=f"HE {number_key}/{year:04d} vp", number_key=number_key, year=year)


HE_EFFECT_LIMITS: tuple[str, ...] = (
    "One HE citation per amendment source is retained by the exporter (the first AKN proposal href, "
    "else the first HE text match); other citations in the same amendment are not indexed, so an "
    "empty answer for one of those does not rule out enacted effects that cite it.",
    "Effects are the enacted transitions of served transition-graph exports, not the proposal's text or proposed operations.",
    "The served transition-graph population is not the whole Finnish corpus; an empty answer means no "
    "retained citation carrier in those exports matched, not that the Finnish corpus lacks such a citation.",
    "Citation identity compares the whole number token and the year; a zero-padded spelling matches its unpadded form "
    "and an emitted compound key matches only that whole key.",
    "A transition row whose source_ref and he_ref name different citations is reported as a residual, never as a match.",
)


@dataclass(frozen=True, slots=True)
class HeEffectsResidual:
    """One served work whose HE citation carrier could not be read.

    A residual keeps a partial scan from reading as a verified empty answer.
    """

    work_id: str
    rule_id: str
    detail: str


@dataclass(frozen=True, slots=True)
class HeEffectsResult:
    """Enacted effects selected by an amendment's own proposal citation."""

    proposal_reference: str
    jurisdiction: str
    proposal_resolution: str
    proposal_document_available: bool
    effect_basis: str
    present: bool
    coverage: str
    works_scanned: tuple[str, ...]
    works_with_citation: tuple[str, ...]
    effects: tuple[Effect, ...]
    residuals: tuple[HeEffectsResidual, ...]
    limits: tuple[str, ...]
    derived: bool = True

    def __post_init__(self) -> None:
        if self.coverage not in EFFECT_COVERAGE_VOCAB:
            raise ValueError(f"unsupported effect coverage: {self.coverage!r}")
        if self.present is not bool(self.effects):
            raise ValueError("present must state whether any effect was found")


@dataclass(frozen=True, slots=True)
class ExportArtifact:
    export_id: str
    kind: str  # transition_graph | statute_family_graph | regime_graph
    work_id: str
    title: str
    schema: str
    media_type: str
    size_bytes: int
    sha256: str
    download_path: str  # relative URL path
    jurisdiction: str = ""
    language: str = ""
    aliases: tuple[str, ...] = ()
    segment_ids: tuple[str, ...] = ()
    default_segment_id: str | None = None


@dataclass(frozen=True, slots=True)
class ExportReadResidual:
    """A catalogued export whose bytes could not be stat'd or digested.

    The export id stays on the list. Omitting it would make a later download
    look like the artifact had never been catalogued.
    """

    export_id: str
    rule_id: str
    detail: str
    work_id: str = ""


@dataclass(frozen=True, slots=True)
class ExportsResult:
    artifacts: tuple[ExportArtifact, ...]
    residuals: tuple[ExportReadResidual, ...] = ()


@dataclass(frozen=True, slots=True)
class RegimeWorkSummary:
    work_id: str
    title: str
    jurisdiction: str
    language: str
    artifact: str
    effective_from: str | None
    effective_until: str | None
    # Physical segment identity is exposed separately from work identity so a
    # family SQLite descriptor can be normalized without guessing table keys.
    segment_id: str = ""


@dataclass(frozen=True, slots=True)
class RegimeBoundarySummary:
    transition_id: str
    predecessor_work_ids: tuple[str, ...]
    successor_work_ids: tuple[str, ...]
    effective_from: str
    disposition: str
    witness_ids: tuple[str, ...]
    rule_id: str


@dataclass(frozen=True, slots=True)
class RegimeSummary:
    regime_id: str
    title: str
    jurisdiction: str
    language: str
    schema: str
    export_id: str
    works: tuple[RegimeWorkSummary, ...]
    boundaries: tuple[RegimeBoundarySummary, ...]


@dataclass(frozen=True, slots=True)
class RegimesResult:
    regimes: tuple[RegimeSummary, ...]


@dataclass(frozen=True, slots=True)
class RegimeTransitionsResult:
    regime_id: str
    transitions: tuple[RegimeBoundarySummary, ...]


@dataclass(frozen=True, slots=True)
class RegimeSubjectSummary:
    work_id: str
    role: str
    address: str | None


@dataclass(frozen=True, slots=True)
class RegimeEffectSummary:
    regime_id: str
    transition_id: str
    effect_id: str
    effect: str
    valid_from: str
    effective_until: str | None
    disposition: str
    rule_id: str
    witness_ids: tuple[str, ...]
    source_work_ids: tuple[str, ...]
    target_work_ids: tuple[str, ...]
    scope: str
    source_subjects: tuple[RegimeSubjectSummary, ...] = ()
    target_subjects: tuple[RegimeSubjectSummary, ...] = ()
    claim_maximum_axis: str = ""
    claim_excluded_axes: tuple[str, ...] = ()
    witness_text: str = ""
    evidence_refs: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RegimeEffectsResult:
    regime_id: str
    effects: tuple[RegimeEffectSummary, ...]


@dataclass(frozen=True, slots=True)
class RegimeCorrespondenceSummary:
    regime_id: str
    boundary_id: str
    predecessor_address: str | None
    successor_address: str | None
    status: str
    raw_status: str
    score: float | None
    text_similarity: float | None
    token_overlap: float | None
    rule_id: str
    candidate_addresses: tuple[str, ...]
    predecessor_components: tuple[RegimeSubjectSummary, ...] = ()
    successor_components: tuple[RegimeSubjectSummary, ...] = ()
    claim_axis: str = ""
    claim_maximum_axis: str = ""
    claim_excluded_axes: tuple[str, ...] = ()
    evidence_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RegimeComparisonAccountSummary:
    transition_id: str
    comparison_profile: str
    predecessor_snapshot_date: str | None
    successor_snapshot_date: str | None
    predecessor_total: int
    predecessor_accounted: int
    successor_total: int
    successor_accounted: int


@dataclass(frozen=True, slots=True)
class RegimeCorrespondenceResult:
    regime_id: str
    boundary_id: str | None
    rows: tuple[RegimeCorrespondenceSummary, ...]
    accounts: tuple[RegimeComparisonAccountSummary, ...] = ()


@dataclass(frozen=True, slots=True)
class RegimeAtDateResult:
    regime_id: str
    as_of: str
    primary_work_ids: tuple[str, ...]
    legacy_relevant_work_ids: tuple[str, ...]
    active_effect_ids: tuple[str, ...]
    residuals: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RegimeComponentLineageSummary:
    """One non-authorizing component relation carried by a witnessed effect."""

    regime_id: str
    transition_id: str
    lineage_id: str
    relation_kind: str
    disposition: str
    predecessor_components: tuple[RegimeSubjectSummary, ...]
    successor_components: tuple[RegimeSubjectSummary, ...]
    claim_maximum_axis: str
    claim_excluded_axes: tuple[str, ...]
    evidence_ids: tuple[str, ...]
    rule_id: str
    replay_authorized: bool = False


@dataclass(frozen=True, slots=True)
class RegimeComponentLineageResult:
    regime_id: str
    work_id: str | None
    address: str | None
    rows: tuple[RegimeComponentLineageSummary, ...]


# ---------------------------------------------------------------------------
# Jurisdiction-neutral document model — multilingual source trees, provision
# text by language, and a version/date inventory. Nothing here is fi-specific:
# ``jurisdiction`` is an explicit field, ``language`` is an open code, and the
# AKN-derived dates use LawVM's canonical vocabulary (enactment_date =
# FRBRWork dateIssued, published = datePublished, commencement = first
# effective date).
# ---------------------------------------------------------------------------


def normalize_language(lang: object) -> str:
    """Validate LawVM's canonical wire language code.

    LawVM uses the ISO-639-1 primary language code internally (``fi``, ``sv``,
    ``en``); ISO-639-3 source/locator codes such as Finlex ``fin``/``swe`` are
    converted at the owning acquisition adapter, never admitted as a second
    internal spelling.
    """
    if not isinstance(lang, str):
        raise QueryValidationError("language: must be a language code string")
    value = lang.strip().lower()
    primary = value.split("-", 1)[0]
    if (
        not value
        or len(value) > 8
        or not value.replace("-", "").isalnum()
        or len(primary) != 2
    ):
        raise QueryValidationError(f"language: invalid code {lang!r}")
    return value


@dataclass(frozen=True, slots=True)
class DocumentResult:
    work_id: str
    jurisdiction: str
    language: str  # served language code
    title: str
    node_kinds: tuple[str, ...]  # distinct structural kinds present
    tree: Mapping[str, object]  # kind/label/num/text/address plus occurrence-local eId
    source: str = "official_source"
    best_effort: bool = True
    as_of: str | None = None
    query_type: QueryType = "governing"
    territory: str | None = None
    available: bool = True


@dataclass(frozen=True, slots=True)
class ProvisionTextResult:
    work_id: str
    jurisdiction: str
    language: str
    address: str
    available: bool
    text: str = ""
    source: str = "official_source"
    as_of: str | None = None
    query_type: QueryType = "governing"
    territory: str | None = None


@dataclass(frozen=True, slots=True)
class SnapshotInfo:
    id: str  # consolidated snapshot id, e.g. "fin@20230701"
    language: str
    date: str | None  # best-effort YYYY-MM-DD parse; None when opaque


@dataclass(frozen=True, slots=True)
class VersionInfo:
    effective: str  # inventory boundary date; not proof of execution/commencement
    kind: str  # original | amendment (source effective) | expiry | checkpoint
    source_id: str | None = None
    title: str | None = None
    published_on: str | None = None
    source_ref: str | None = None


@dataclass(frozen=True, slots=True)
class WorkVersionsResult:
    work_id: str
    jurisdiction: str
    title: str
    enactment_date: str | None  # FRBRWork dateIssued (annettu)
    published: str | None  # datePublished
    commencement: str | None  # independently resolved commencement; never first checkpoint
    languages: tuple[str, ...]  # language codes with a source XML in the archive
    versions: tuple[VersionInfo, ...]
    snapshots: tuple[SnapshotInfo, ...]  # official consolidated PIT snapshots available
    best_effort: bool = True


# Document format vocabulary for ``GET /v1/works/{id}/document``.  ``source``
# is the repaired source-document AKN projection (profile ``lawvm.source``),
# not a byte-for-byte archive dump.
DOCUMENT_FORMAT_TREE = "tree"
DOCUMENT_FORMAT_FLAT = "flat"
DOCUMENT_FORMAT_JSON = "json"
DOCUMENT_FORMAT_AKN = "akn"
DOCUMENT_FORMAT_XML = "xml"
DOCUMENT_FORMAT_SOURCE = "source"
DocumentFormat = Literal["json", "tree", "flat", "akn", "xml", "source"]
DOCUMENT_FORMATS: frozenset[str] = frozenset(
    {
        DOCUMENT_FORMAT_JSON,
        DOCUMENT_FORMAT_TREE,
        DOCUMENT_FORMAT_FLAT,
        DOCUMENT_FORMAT_AKN,
        DOCUMENT_FORMAT_XML,
        DOCUMENT_FORMAT_SOURCE,
    }
)


@dataclass(frozen=True, slots=True)
class FlatDocumentRow:
    """One addressed node in the flat document projection.

    ``content`` is the node's OWN prose (intro/paragraphs inside its
    ``content`` subtree); addressed children are separate rows, so the flat
    projection is the loadable/indexable shape of the same tree.  ``eId`` is
    a source-occurrence witness for this expression, not a cross-language
    identity key.
    """

    address: str
    kind: str
    label: str
    num: str
    heading: str
    eId: str | None = None
    content: str = ""


@dataclass(frozen=True, slots=True)
class FlatDocumentResult:
    work_id: str
    jurisdiction: str
    language: str
    title: str
    body: tuple[FlatDocumentRow, ...]
    as_of: str | None = None
    source: str = "official_source"
    best_effort: bool = True
    query_type: QueryType = "governing"
    territory: str | None = None
    available: bool = True


@dataclass(frozen=True, slots=True)
class DocumentNodeResult:
    """A subtree selected by address (or expression-local eId) in one tree.

    ``found`` is a typed 200 outcome: an unknown address returns ``found:
    False`` with no node, never an HTTP 404.
    """

    work_id: str
    jurisdiction: str
    language: str
    address: str
    found: bool
    node: Mapping[str, object] | None = None
    source: str = "official_source"
    as_of: str | None = None
    query_type: QueryType = "governing"
    territory: str | None = None
    available: bool = True


@dataclass(frozen=True, slots=True)
class ProvisionHistoryVersion:
    """One point-in-time version of a provision, with its rendered content.

    ``content_available`` is separate from ``content``: a version whose blob is
    absent from the export reports ``content_available: False`` (honest
    residual), never a fake empty text.
    """

    effective: str
    expires: str | None
    content: str
    content_available: bool
    content_hash: str | None = None
    action: str | None = None
    source_id: str | None = None
    source_title: str | None = None
    published_on: str | None = None
    source_ref: str | None = None
    transition_id: str | None = None


@dataclass(frozen=True, slots=True)
class ProvisionHistoryResult:
    work_id: str
    jurisdiction: str
    language: str
    address: str
    available: bool  # False when the requested language/export has no PIT trail
    versions: tuple[ProvisionHistoryVersion, ...] = ()
    note: str = ""
    resolved_address: str | None = None
