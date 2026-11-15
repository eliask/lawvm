"""Canonical JSON and content-address helpers for promotion-chain carriers."""

import hashlib
from enum import StrEnum
from collections.abc import Mapping, Sequence

from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.substrate.canonical_json import (
    CanonicalJsonError as _SubstrateCanonicalJsonError,
    JsonValue,
    canonical_json_bytes as _substrate_canonical_json_bytes,
)

_HASH_RE = compile_classifier_regex(
    r"^sha256:[0-9a-f]{64}$",
    classifier_id="core.promotion_chain_carriers.hashing.sha256",
    enable_prefilter=False,
)

SCHEMA_SOURCE_WITNESS_SET = "lawvm.source_witness_set.v1"
SCHEMA_CANDIDATE_SET = "lawvm.candidate_set.v1"
SCHEMA_TRANSITION_CONTEXT = "lawvm.transition_context.v1"
SCHEMA_PINNED_STATE_CHECKPOINT_V2 = "lawvm.pinned_state_checkpoint.v2"
SCHEMA_TRANSITION_CONTEXT_V2 = "lawvm.transition_context.v2"
SCHEMA_SEMANTIC_REGISTRY_SNAPSHOT = "lawvm.semantic_registry_snapshot.v1"
SCHEMA_EXECUTION_SUBJECT = "lawvm.execution_subject.v4"
SCHEMA_CANDIDATE_CLAIM = "lawvm.candidate_claim.v1"
SCHEMA_AUTHORIZATION_ASSESSMENT = "lawvm.authorization_assessment.v1"
SCHEMA_DRY_RUN_TRANSITION_PROOF = "lawvm.dry_run_transition_proof.v2"
SCHEMA_ADJUDICATION_DECISION = "lawvm.adjudication_decision.v2"
SCHEMA_PROMOTION_DOSSIER = "lawvm.promotion_dossier.v3"
SCHEMA_EXECUTION_PERMIT = "lawvm.execution_permit.v1"
SCHEMA_PERMIT_MINT_RESULT = "lawvm.permit_mint_result.v1"
SCHEMA_PERMIT_MINT_REJECTION = "lawvm.permit_mint_rejection.v1"
SCHEMA_PROMOTION_RESIDUAL = "lawvm.promotion_residual.v1"
SCHEMA_PROMOTION_RESIDUAL_DISPOSITION = (
    "lawvm.promotion_residual_disposition.v1"
)

_DOMAIN_CANDIDATE_CLAIM = "promotion_candidate_claim"
_DOMAIN_AUTHORIZATION_ASSESSMENT = "promotion_authorization_assessment"
_DOMAIN_DRY_RUN_TRANSITION_PROOF = "promotion_dry_run_transition_proof"
_DOMAIN_ADJUDICATION_DECISION = "promotion_adjudication_decision"
_DOMAIN_PROMOTION_DOSSIER = "promotion_dossier"
_DOMAIN_EXECUTION_PERMIT = "promotion_execution_permit"
_DOMAIN_PERMIT_MINT_RESULT = "promotion_permit_mint_result"
_DOMAIN_PERMIT_MINT_REJECTION = "promotion_permit_mint_rejection"
_DOMAIN_PROMOTION_RESIDUAL = "promotion_residual"
_DOMAIN_PROMOTION_RESIDUAL_DISPOSITION = "promotion_residual_disposition"
_DOMAIN_MUTATION_REGION = "promotion_mutation_region"
_DOMAIN_OPERATION_MATERIALITY = "promotion_operation_materiality"
_DOMAIN_PREDICTED_RECEIPT_SET = "promotion_predicted_receipt_set"

# First-link carrier domains (consumed with the substrate root algebra
# ``leaf_hash`` / ``set_root`` / ``map_root`` per the transition-account design 2026-07-16
# §0, not the promotion-local ``content_address``). Kept here so every
# promotion-chain domain tag has one owner.
_DOMAIN_SOURCE_WITNESS_RECORD = "promotion_source_witness_record"
_DOMAIN_SOURCE_WITNESS_SET = "promotion_source_witness_set"
_DOMAIN_CANDIDATE_RECORD = "promotion_candidate_record"
_DOMAIN_CANDIDATE_SET_REJECTED = "promotion_candidate_set_rejected"
_DOMAIN_CANDIDATE_SET_PENDING = "promotion_candidate_set_pending"
_DOMAIN_CANDIDATE_SET_RESIDUAL = "promotion_candidate_set_residual"
_DOMAIN_CANDIDATE_SET_COVERAGE = "promotion_candidate_set_coverage"
_DOMAIN_CANDIDATE_SET = "promotion_candidate_set"
_DOMAIN_PINNED_CHECKPOINT = "promotion_pinned_checkpoint"
_DOMAIN_TRANSITION_CONTEXT = "promotion_transition_context"
_DOMAIN_PINNED_STATE_CHECKPOINT_V2 = "promotion_pinned_state_checkpoint.v2"
_DOMAIN_TRANSITION_CONTEXT_V2 = "promotion_transition_context.v2"
_DOMAIN_POLICY_PROFILE_BINDING_V2 = "promotion_policy_profile_binding.v2"
_DOMAIN_SEMANTIC_REGISTRY_MEMBER = "promotion_semantic_registry_member.v1"
_DOMAIN_SEMANTIC_REGISTRY_SNAPSHOT = "promotion_semantic_registry_snapshot.v1"
_DOMAIN_TRANSITION_SELECTION_COORDINATES = "promotion_transition_selection_coordinates.v1"
_DOMAIN_TRANSITION_OCCURRENCE_PENDING_DETAIL = (
    "promotion_transition_occurrence_pending_detail.v1"
)
_DOMAIN_EXECUTION_SUBJECT_MEMBER = "promotion_execution_subject_member"
_DOMAIN_EXECUTION_SUBJECT = "promotion_execution_subject"
# The subject builder recomputes these two commitments FROM the closed executable
# projection and requires equality with the bound CandidateClaim's stored values,
# so claim materiality and the executable operation cannot be parallel unchecked
# authorities (execution-subject review 2026-07-16 HIGH 3). An adapter/claim
# producer MUST mint the claim's payload/extent commitments with these same domains.
_DOMAIN_ELABORATED_PAYLOAD = "promotion_execution_subject_elaborated_payload"
_DOMAIN_APPLICABILITY_EXTENT = "promotion_execution_subject_applicability_extent"

class CanonicalJsonError(ValueError):
    """A value cannot be encoded by the promotion-chain canonical JSON profile."""


def _reject_non_canonical[T](value: T, path: str = "<root>") -> None:
    """Reject values whose JSON encoding is ambiguous or non-portable."""

    if isinstance(value, str):
        for index, character in enumerate(value):
            code_point = ord(character)
            if 0xD800 <= code_point <= 0xDFFF:
                raise CanonicalJsonError(
                    "Unicode surrogate code point "
                    f"U+{code_point:04X} is forbidden at {path}[{index}]; "
                    "canonical JSON admits Unicode scalar values only"
                )
        return
    if value is None or isinstance(value, bool):
        return
    if isinstance(value, float):
        raise CanonicalJsonError(
            f"float is forbidden in canonical JSON at {path}; use an integer or string"
        )
    if isinstance(value, int):
        return
    if isinstance(value, Mapping):
        for key, inner in value.items():
            if not isinstance(key, str):
                raise CanonicalJsonError(
                    f"canonical JSON mapping key at {path} must be a string, "
                    f"got {type(key).__name__}"
                )
            _reject_non_canonical(key, f"{path}.<key>")
            _reject_non_canonical(inner, f"{path}.{key}")
        return
    if isinstance(value, list | tuple):
        for index, inner in enumerate(value):
            _reject_non_canonical(inner, f"{path}[{index}]")
        return
    raise CanonicalJsonError(
        f"value of type {type(value).__name__} is not canonical JSON at {path}"
    )


def canonical_json_bytes(value: JsonValue) -> bytes:
    """Return deterministic ``lawvm.canonical_json.v1`` UTF-8 bytes.

    The profile is deliberately identical to the substrate and certificate
    canonicalization spine: historical BMP escapes, literal astral scalars,
    sorted object keys, compact separators, and no surrogate/float/set/bytes
    values.
    """

    _reject_non_canonical(value)

    try:
        return _substrate_canonical_json_bytes(value)
    except _SubstrateCanonicalJsonError as exc:
        raise CanonicalJsonError(str(exc)) from exc


def canonical_json_hash(value: JsonValue) -> str:
    """Return ``sha256:...`` over :func:`canonical_json_bytes`."""

    return "sha256:" + hashlib.sha256(canonical_json_bytes(value)).hexdigest()


def content_address(domain: str, value: JsonValue) -> str:
    """Return a domain-separated content address for one canonical JSON value."""

    normalized_domain = str(domain or "").strip()
    if not normalized_domain:
        raise ValueError("content-address domain is required")
    if "\x00" in normalized_domain:
        raise ValueError("content-address domain cannot contain NUL")
    digest = hashlib.sha256()
    digest.update(b"lawvm:" + normalized_domain.encode("utf-8") + b"\x00")
    digest.update(canonical_json_bytes(value))
    return "sha256:" + digest.hexdigest()


def _canonicalize_detail[T](
    value: T,
    _ancestors: tuple[int, ...] = (),
) -> JsonValue:
    """Deterministically fold an arbitrary value into a canonical-JSON-safe shape.

    Must NOT depend on ``PYTHONHASHSEED`` or dict/set iteration order: floats are
    stringified, sets are sorted by their canonical bytes, mappings sort by key
    (via the canonical encoder), and any other object becomes its type name.
    Cyclic built-in containers use a structural reference to their ancestor
    rather than recursing forever. Two equal inputs always fold to identical
    bytes across processes.
    """

    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, str):
        return "str:" + value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return "float:" + repr(value)
    if isinstance(value, bytes):
        return "bytes:" + value.hex()
    if isinstance(value, Mapping | list | tuple | set | frozenset):
        value_id = id(value)
        if value_id in _ancestors:
            return ["cycle_ref", _ancestors.index(value_id)]
        ancestors = (*_ancestors, value_id)
    else:
        ancestors = _ancestors
    if isinstance(value, Mapping):
        # Canonical JSON only permits string mapping keys.  Preserve the
        # distinction between non-canonical key types instead of coercing them
        # with ``str``: ``{1: value}`` and ``{"1": value}`` are different
        # diagnostics and must not collapse to one evidence commitment.  Keep
        # the ordinary all-string mapping shape stable for existing fixtures;
        # only the recovery representation needs the explicit typed-key lane.
        if all(isinstance(key, str) for key in value):
            normalized_mapping: dict[str, JsonValue] = {}
            for key, inner in value.items():
                if not isinstance(key, str):
                    raise CanonicalJsonError(
                        "mapping key type changed during detail normalization"
                    )
                normalized_mapping[key] = _canonicalize_detail(inner, ancestors)
            return normalized_mapping
        pairs = [
            [
                _canonicalize_detail(key, ancestors),
                _canonicalize_detail(inner, ancestors),
            ]
            for key, inner in value.items()
        ]
        return [
            "mapping",
            sorted(pairs, key=canonical_json_bytes),
        ]
    if isinstance(value, (list, tuple)):
        return [_canonicalize_detail(inner, ancestors) for inner in value]
    if isinstance(value, (set, frozenset)):
        normalized = [_canonicalize_detail(inner, ancestors) for inner in value]
        return sorted(normalized, key=canonical_json_bytes)
    # Arbitrary objects: the default repr embeds a memory address (non-deterministic
    # across processes), so commit to the fully-qualified type name instead. This is
    # deterministic-but-lossy, which is correct here — the detail is already a
    # blocking residual; this commitment is a diagnostic distinguisher, not a gate.
    return "type:" + type(value).__module__ + "." + type(value).__qualname__


def detail_commitment[T](domain: str, detail: Mapping[str, T]) -> str:
    """Domain-separated commitment to an unnormalized ``detail`` mapping.

    The promotion waist requires such detail empty after named normalization; when
    it is not, the residual carries this commitment so two DIFFERENT unnormalized
    details always yield DIFFERENT residuals (the actual pathology is not lost).
    A non-canonical detail (float, set, …) must NOT crash, must NOT collapse to a
    single value, and must commit deterministically across processes — it folds
    through :func:`_canonicalize_detail` (order- and hashseed-independent).
    """

    materialized = dict(detail)
    try:
        return content_address(domain, materialized)
    except (CanonicalJsonError, RecursionError, ValueError, TypeError):
        try:
            folded = _canonicalize_detail(materialized)
        except RecursionError:
            # A cyclic detail cannot be committed structurally; commit a stable
            # marker so it neither crashes nor collides across processes.
            folded = "cyclic_detail"
        return content_address(domain, {"noncanonical_detail": folded})


def is_content_hash(value: str) -> bool:
    """Return whether ``value`` is a canonical lower-case SHA-256 identifier."""

    return bool(_HASH_RE.fullmatch(str(value or "")))


def _normalize_required(value: str, field_name: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(f"{field_name} is required")
    return normalized


def _normalize_optional(value: str | None) -> str:
    return str(value or "").strip()


def _require_hash(value: str, field_name: str) -> str:
    normalized = _normalize_required(value, field_name)
    if not is_content_hash(normalized):
        raise ValueError(f"{field_name} must be a sha256:<64-lower-hex> content hash")
    return normalized


def _normalize_ordered(values: Sequence[str], field_name: str) -> tuple[str, ...]:
    normalized: list[str] = []
    for index, value in enumerate(values):
        item = _normalize_required(str(value), f"{field_name}[{index}]")
        normalized.append(item)
    return tuple(normalized)


def _normalize_set(values: Sequence[str], field_name: str) -> tuple[str, ...]:
    normalized = _normalize_ordered(values, field_name)
    return tuple(sorted(set(normalized)))


def _normalize_hash_set(values: Sequence[str], field_name: str) -> tuple[str, ...]:
    normalized = tuple(
        _require_hash(str(value), f"{field_name}[{index}]")
        for index, value in enumerate(values)
    )
    return tuple(sorted(set(normalized)))


def _normalize_address(
    value: Sequence[tuple[str, str]],
) -> tuple[tuple[str, str], ...]:
    if not value:
        raise ValueError("target_address must contain at least one typed level")
    normalized: list[tuple[str, str]] = []
    for index, pair in enumerate(value):
        if not isinstance(pair, tuple) or len(pair) != 2:
            raise TypeError(
                f"target_address[{index}] must be a (kind, label) tuple"
            )
        kind = _normalize_required(pair[0], f"target_address[{index}].kind")
        label = _normalize_required(pair[1], f"target_address[{index}].label")
        normalized.append((kind, label))
    return tuple(normalized)


def _require_enum(value: JsonValue, enum_type: type[StrEnum], field_name: str) -> None:
    if not isinstance(value, enum_type):
        raise TypeError(f"{field_name} must be {enum_type.__name__}")


def _require_bool(value: JsonValue, field_name: str) -> bool:
    if not isinstance(value, bool):
        raise TypeError(f"{field_name} must be bool")
    return value


def _enum_values(values: Sequence[StrEnum]) -> list[str]:
    return [value.value for value in values]
