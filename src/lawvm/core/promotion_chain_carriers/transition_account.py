"""Transition-account records, legacy draft, and private RC0 content owner.

The public surface in this module remains the closed 15-leaf
expected-transition-account UNVALIDATED DRAFT SKELETON (transition-account design
2026-07-16 §2.3/§3; readiness note, Step B).

⚠️ UNVALIDATED DRAFT — DO NOT CONSUME AS A CHECKED ACCOUNT. The transition-account design review
ruled the ten cross-category
invariants are DEFERRED here, so this builder does NOT prove the account is a total expected
account. It therefore emits the DRAFT schema ``lawvm.expected_transition_account_draft.v0``
(NOT the real ``lawvm.expected_transition_account.v1``) so dry-run v2 / permit v2 / VERIFIER_V0
structurally cannot bind it. This is an inert historical compatibility
scaffold with no current consumer; final names, schema version, and permit
topology remain deliberately unfrozen.

``UnvalidatedTransitionAccountDraft`` is an inert closed-shape historical
precursor. No permit binds this draft. Its shape commits before/after state, every closed
operation subject, resolver binding, write receipt, observed write audit,
mutation-boundary proof, occupancy proof, migration event, finding, accepted
item, rejected item, residual, the coverage certificate, and every authorized
no-op — as a ``map_root`` over the exact closed 15-key vocabulary plus a
required ``__meta__`` key, so a missing/added/renamed category changes the
root rather than silently aliasing an empty category with an absent one.

EVIDENCE ONLY. ``authorizes_mutation`` is always ``False``: constructing this
account, however complete, grants no replay authority (transition-account specification §0 — "nothing
below permits the builder, dossier, dry-run, or permit constructor to
self-authorize"). This module is not imported by, and must not import, any
apply/replay/permit/mint code.

SKELETON SCOPE (this commit). This module builds:

  * the closed :class:`TransitionAccountLeafKind` enum (exactly the 15
    leaves of transition-account specification §3 lines 300-317);
  * the three genuinely-new nested records transition-account specification §2.3 names
    (:class:`OccupancyProofRecord`, :class:`AuthorizedNoOpDisposition`,
    :class:`MigrationAccountRecord`) plus the two account-side projections
    (:class:`ClosedOperationSubjectRecord`, :class:`AcceptedAccountItem`),
    each with its own recomputed leaf hash and no independent public schema
    (owned by ``SCHEMA_EXPECTED_TRANSITION_ACCOUNT``, transition-account specification §1 "no independent
    schema ID is to be minted for ... each transition-account leaf");
  * :class:`UnvalidatedTransitionAccountDraft` and
    :func:`build_transition_account_draft`,
    which assemble the closed, always-15-keys-present ``map_root`` from
    supplied typed inputs and validate each supplied record's OWN
    self-consistency (type, recomputed sub-identity, e.g. a
    :class:`~lawvm.core.resolver_binding.ResolverBinding`'s ``binding_id``).

NOT built here — the ten cross-category invariants transition-account specification §3 lines 343-354
require (cardinality/ordinal alignment against the execution-subject members,
receipt/audit pairing, mutation-boundary containment, coverage arithmetic,
migration ordering, mintability). Those need the Step-A execution-subject
member-population inputs and the T3a dry-run's dynamic leaves (actual write
receipts / observed audits / after-state), which do not exist yet (readiness
note Step B gap-list, last bullet: "Partially buildable now ... but the
cross-check invariants need Step-A subjects and the T3a dynamic leaves").
:data:`DeferredCrossCategoryInvariant` is the typed marker naming exactly
those ten deferred checks; nothing in this module consumes it as an
authority gate — it exists so the gap is documented in code, not only in
notes.

The draft is deleted when its remaining fixtures have been migrated to the
qualified neutral owner, or retained only by an explicit compatibility
decision backed by a real consumer. It must not teach a future authority
topology merely because older design notes named one.

PRIVATE RC0 SCOPE. The V2 preflight also hands its second stable capture to a
private, role-neutral content owner here. That owner emits a bounded compact
commitment, not a validated account or self-contained proof. It supports only
the current clean all-write frontier, has no replay consumer, and must be
deleted or replaced when heterogeneous qualification ratifies a final
grammar. It deliberately does not reuse the legacy draft's hash domains.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum, StrEnum
from itertools import islice
import json
from typing import ClassVar, TypeVar

from lawvm.core.canonical_intent import (
    CoverageMode,
    ExecutionContract,
    InsertOrder,
    OccupancyPolicy,
    PlaceholderPolicy,
)
from lawvm.core.filter_result import RejectedItem
from lawvm.core.frozen_values import FrozenDict
from lawvm.core.ir import LegalAddress
from lawvm.core.mutation_boundary import TreePath, TreePaths, tree_path_to_diagnostic_string
from lawvm.core.mutation_boundary_proof import MutationBoundaryProof
from lawvm.core.observation_registry import get_finding_spec, validate_finding_projection
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.occupancy import (
    OccupancyAction,
    OccupancyClass,
    OccupancyTransition,
    SlotIdentity,
    SlotState,
    validate_transition,
)
from lawvm.core.phase_result import Finding
from lawvm.core.provenance import MigrationEvent, SourceAnchor
from lawvm.core.resolver_binding import (
    KNOWN_RUNG_IDS,
    ResolverCandidateSet,
    WIDENING_RUNG_IDS,
    ResolverBinding,
    binding_id_for,
)
from lawvm.core.semantic_types import FacetKind
from lawvm.core.stage_result import (
    NOT_ASSERTED_COVERAGE,
    CoverageAssertionState,
    CoverageCertificate,
)
from lawvm.core.totalization import NoopIdempotent
from lawvm.core.write_receipt import DivergenceKind, WriteReceipt
from lawvm.substrate.roots import leaf_hash, map_root, seq_root, set_root
from lawvm.substrate.selection import SelectionProfile

from .candidate import CandidateClaim
from .candidate_set import CandidateRecord
from .commitments import (
    PinnedCheckpoint,
    TransitionContextDescriptor,
    TransitionContextDescriptorV2,
)
from .execution_subject import (
    ExecutionSubjectDescriptor,
    ExecutionSubjectMember,
    SubjectKind,
    closed_address_projection,
)
from .hashing import (
    JsonValue,
    _normalize_required,
    _require_enum,
    _require_hash,
    canonical_json_bytes,
    detail_commitment,
    is_content_hash,
)
from .state_snapshot import SCHEMA_IR_STATE_SNAPSHOT, ImmutableIRStateSnapshot
from .types import (
    DependencyHead,
    DependencyStatus,
    EffectiveTimeScope,
    PayloadMaterialityKind,
    ProofCheckStatus,
    PromotionResidual,
)

T = TypeVar("T")

type _WireValue = (
    JsonValue
    | bytes
    | Enum
    | Mapping[str, JsonValue]
)

type _FindingDetailOwned = (
    str
    | bool
    | int
    | float
    | bytes
    | None
    | Enum
    | Mapping[str, _FindingDetailOwned]
    | tuple[_FindingDetailOwned, ...]
    | frozenset[_FindingDetailOwned]
)

# ---------------------------------------------------------------------------
# Schema / domain constants — LOCAL to this file. Do NOT hoist into
# ``hashing.py`` here; the owning module retains that consolidation. Naming
# mirrors the existing ``_DOMAIN_*`` convention in
# ``hashing.py`` so the eventual hoist is a pure move.
# ---------------------------------------------------------------------------

#: Public schema — DRAFT. The transition-account design review ruled that emitting
#: the final ``lawvm.expected_transition_account.v1`` schema/root while the ten
#: cross-category invariants are DEFERRED is a false-completeness/laundering surface: a
#: consumer cannot distinguish a checked account from a checks-deferred one. This
#: SKELETON emits an explicitly-unvalidated DRAFT schema
#: that cannot satisfy any current authority contract. Final account names,
#: versions, and permit topology remain deliberately unfrozen.
SCHEMA_EXPECTED_TRANSITION_ACCOUNT = "lawvm.expected_transition_account_draft.v0"

#: The ``map_root`` domain for the DRAFT account. Distinct from every qualified
#: neutral-owner domain so the compatibility scaffold cannot collide with a
#: ratified account over the same leaf material.
_DOMAIN_TRANSITION_ACCOUNT = "promotion_expected_transition_account_draft.v0"
_DOMAIN_TRANSITION_ACCOUNT_META = "promotion_expected_transition_account.meta"
_DOMAIN_TRANSITION_ACCOUNT_BEFORE_STATE = "promotion_expected_transition_account.before_state"
_DOMAIN_TRANSITION_ACCOUNT_AFTER_STATE = "promotion_expected_transition_account.after_state"
_DOMAIN_TRANSITION_ACCOUNT_COVERAGE = "promotion_expected_transition_account.coverage"

# Private release-candidate identity for the checked V2 all-write profile.
# It is intentionally neither the draft identity above nor the reserved final
# v1 identity.  Nothing outside this module/validation seam may consume it as
# a stable public schema until the heterogeneous qualification matrix and a
# fresh owner review ratify the concrete wire grammar.
_SCHEMA_TRANSITION_ACCOUNT_CONTENT_RC0 = (
    "lawvm.transition_account_content.rc0"
)
_DOMAIN_TRANSITION_ACCOUNT_CONTENT_RC0 = (
    "promotion_transition_account_content.rc0"
)
_DOMAIN_TRANSITION_ACCOUNT_CONTENT_RC0_META = (
    "promotion_transition_account_content.rc0.meta"
)

# Per-category sequence/set roots (the "seq_root/set_root of leaf hashes"
# layer, one level below the top map_root).
_DOMAIN_CLOSED_OPERATION_SUBJECT_SEQ = "promotion_expected_transition_account.closed_operation_subject"
_DOMAIN_RESOLVER_BINDING_SEQ = "promotion_expected_transition_account.resolver_binding"
_DOMAIN_WRITE_RECEIPT_SEQ = "promotion_expected_transition_account.write_receipt"
_DOMAIN_OBSERVED_WRITE_AUDIT_SEQ = "promotion_expected_transition_account.observed_write_audit"
_DOMAIN_MUTATION_BOUNDARY_PROOF_SEQ = "promotion_expected_transition_account.mutation_boundary_proof"
_DOMAIN_OCCUPANCY_PROOF_SEQ = "promotion_expected_transition_account.occupancy_proof"
_DOMAIN_MIGRATION_LINEAGE_EVENT_SEQ = "promotion_expected_transition_account.migration_lineage_event"
_DOMAIN_FINDING_SET = "promotion_expected_transition_account.finding"
_DOMAIN_ACCEPTED_ITEM_SEQ = "promotion_expected_transition_account.accepted_item"
_DOMAIN_REJECTED_ITEM_SET = "promotion_expected_transition_account.rejected_item"
_DOMAIN_RESIDUAL_ITEM_SET = "promotion_expected_transition_account.residual_item"
_DOMAIN_AUTHORIZED_NOOP_DISPOSITION_SEQ = (
    "promotion_expected_transition_account.authorized_noop_disposition"
)

# Per-element canonicalization domains for REUSED existing carriers (the
# element body is hashed once here before folding into the category root
# above; these are NOT new public identities, just this waist's own
# domain-separated element leaf).
_DOMAIN_RESOLVER_BINDING_ELEMENT = "promotion_expected_transition_account.resolver_binding.element"
_DOMAIN_WRITE_RECEIPT_ELEMENT = "promotion_expected_transition_account.write_receipt.element"
_DOMAIN_OBSERVED_WRITE_AUDIT_ELEMENT = (
    "promotion_expected_transition_account.observed_write_audit.element"
)
_DOMAIN_MUTATION_BOUNDARY_PROOF_ELEMENT = (
    "promotion_expected_transition_account.mutation_boundary_proof.element"
)
_DOMAIN_MUTATION_BOUNDARY_PROOF_DETAIL = (
    "promotion_expected_transition_account.mutation_boundary_proof.detail"
)
_DOMAIN_FINDING_ELEMENT = "promotion_expected_transition_account.finding.element"
_DOMAIN_FINDING_DETAIL = "promotion_expected_transition_account.finding.detail"
_DOMAIN_REJECTED_ITEM_ELEMENT = "promotion_expected_transition_account.rejected_item.element"

# Nested-record domains — closed projections owned by
# ``SCHEMA_EXPECTED_TRANSITION_ACCOUNT`` (transition-account specification §1: "No independent schema ID
# is to be minted for ... each transition-account leaf").
_DOMAIN_OCCUPANCY_PROOF_RECORD = "promotion_occupancy_proof_record"
_DOMAIN_AUTHORIZED_NOOP_DISPOSITION = "promotion_authorized_noop_disposition"
_DOMAIN_MIGRATION_ACCOUNT_RECORD = "promotion_migration_account_record"
_DOMAIN_CLOSED_OPERATION_SUBJECT_RECORD = "promotion_closed_operation_subject_record"
_DOMAIN_ACCEPTED_ACCOUNT_ITEM = "promotion_accepted_account_item"
_DOMAIN_RESOLVER_BINDING_ACCOUNT_RECORD = "promotion_resolver_binding_account_record"
_MAX_RESOLVER_ACCOUNT_MEMBERS = 100_000
_MAX_RESOLVER_PATH_DEPTH = 64
_MAX_RESOLVER_LIST_ITEMS = 1_000
_MAX_RESOLVER_DETAIL_ITEMS = 1_000
_MAX_RESOLVER_TEXT_LENGTH = 400
_MAX_RESOLVER_CANDIDATE_COUNT = 10_000_000
_MAX_WRITE_RECEIPT_PATHS = 100_000
_MAX_WRITE_RECEIPT_RULE_IDS = 100_000
_MAX_WRITE_RECEIPT_HASHES = 100_000
_MAX_LANDED_EVIDENCE_TEXT_LENGTH = 400
_MAX_LANDED_EVIDENCE_TOTAL_TEXT = 1_000_000
_MAX_FINDING_DETAIL_DEPTH = 64
_MAX_FINDING_DETAIL_NODES = 10_000
_MAX_FINDING_DETAIL_TEXT = 1_000_000
_DOMAIN_WRITE_RECEIPT_ACCOUNT_RECORD = "promotion_write_receipt_account_record"
_DOMAIN_OBSERVED_WRITE_AUDIT_ACCOUNT_RECORD = "promotion_observed_write_audit_account_record"
_DOMAIN_MUTATION_BOUNDARY_PROOF_ACCOUNT_RECORD = (
    "promotion_mutation_boundary_proof_account_record"
)

# ---------------------------------------------------------------------------
# The closed 15-leaf vocabulary (transition-account specification §3 lines 300-317, verbatim names/values)
# ---------------------------------------------------------------------------


class TransitionAccountLeafKind(StrEnum):
    """The exact closed 15-member leaf vocabulary of the expected-transition
    account (transition-account design 2026-07-16 §3). Every member here is a
    ``map_root`` key; every key must be present in a constructed account even
    when its collection is empty, so omission/addition changes the root
    rather than aliasing with an empty category.
    """

    BEFORE_STATE = "before_state"
    AFTER_STATE = "after_state"
    CLOSED_OPERATION_SUBJECT = "closed_operation_subject"
    RESOLVER_BINDING = "resolver_binding"
    WRITE_RECEIPT = "write_receipt"
    OBSERVED_WRITE_AUDIT = "observed_write_audit"
    MUTATION_BOUNDARY_PROOF = "mutation_boundary_proof"
    OCCUPANCY_PROOF = "occupancy_proof"
    MIGRATION_LINEAGE_EVENT = "migration_lineage_event"
    FINDING = "finding"
    ACCEPTED_ITEM = "accepted_item"
    REJECTED_ITEM = "rejected_item"
    RESIDUAL_ITEM = "residual_item"
    COVERAGE = "coverage"
    AUTHORIZED_NOOP_DISPOSITION = "authorized_noop_disposition"


#: The literal ``__meta__`` key alongside the 15 vocabulary keys (transition-account specification §3:
#: "The account root is a map_root(...) with exactly these fifteen keys plus a
#: required __meta__ key").
_META_KEY = "__meta__"


class DeferredCrossCategoryInvariant(StrEnum):
    """Typed marker for the ten transition-account specification §3 (lines 343-354) cross-category
    invariants this SKELETON's :func:`build_transition_account_draft` does NOT yet
    enforce.

    Full enforcement is GATED on the execution-subject member
    population inputs and the T3a dry-run's dynamic leaves (actual write
    receipts / observed audits / after-state) — see
    current readiness gap list. This enum
    is a documentation/TODO marker only: nothing in this module reads it as a
    gate, and its presence must never be mistaken for the invariant itself
    being checked.
    """

    ALL_CATEGORIES_PRESENT_NO_EXTRA = "all_fifteen_categories_and_meta_present_no_extra_category"
    SUBJECT_CONTEXT_ROOTS_RECOMPUTE_EQUAL_META = (
        "subject_and_context_roots_recompute_and_equal_meta"
    )
    BEFORE_AFTER_SNAPSHOT_RECIPE_AND_CHECKPOINT_RECONCILIATION = (
        "before_and_after_snapshot_roots_use_the_owned_state_recipe_checkpoint_compatibility_"
        "is_schema_aware_and_never_raw_hash_equality"
    )
    CARDINALITY_ORDINAL_ALIGNED_WITH_SUBJECT = (
        "closed_subjects_bindings_mutation_proofs_occupancy_proofs_accepted_items_"
        "cardinality_and_ordinal_aligned_with_execution_subject_members"
    )
    EVERY_RECEIPT_HAS_ONE_RECOMPUTED_AUDIT_WITHIN_BOUNDARY = (
        "every_write_receipt_has_exactly_one_recomputed_audit_landed_writes_within_"
        "mutation_boundary_proof_region"
    )
    ACCEPTED_MEMBER_OWNS_RECEIPT_XOR_AUTHORIZED_NOOP = (
        "every_accepted_member_owns_at_least_one_write_receipt_or_exactly_one_"
        "authorized_noop_disposition"
    )
    NOOP_ONLY_AFTER_EQUALS_BEFORE_NO_WRITES_NO_MIGRATIONS = (
        "a_noop_only_transition_has_after_state_root_equal_before_state_root_"
        "no_write_receipts_or_audits_no_migration_events"
    )
    MIGRATION_REFERENCES_RESOLVE_ORDERING_EQUALS_SORT_KEY = (
        "migration_source_and_member_references_resolve_and_ordering_equals_"
        "migration_event_sort_key"
    )
    COVERAGE_ARITHMETIC_AND_MINTABILITY = (
        "coverage_arithmetic_is_valid_mintability_requires_totality_no_violations_"
        "no_blocking_residuals_no_rejected_items"
    )
    OLD_DERIVED_ROOTS_RECOMPUTED_AS_CROSSCHECKS_ONLY = (
        "old_predicted_receipt_set_root_and_observed_write_audit_root_recomputed_"
        "from_account_contents_as_compatibility_crosschecks_never_sole_authority"
    )


class MigrationWitnessDisposition(StrEnum):
    """How a migration's legacy dynamic witness was closed before this waist."""

    NO_LEGACY_WITNESS = "no_legacy_witness"
    NORMALIZED_BY_RULE = "normalized_by_rule"


# ---------------------------------------------------------------------------
# Small canonical-projection helpers for REUSED existing carriers. Each
# enumerates every semantic field explicitly — no ``__dict__``/``repr``/
# ``getattr``-over-unknown-shape, per transition-account specification §2.3 "The builder accepts typed
# records only ... dynamic __dict__, repr, getattr, caller-provided leaf
# hashes, and projection-row IDs are forbidden."
# ---------------------------------------------------------------------------


def _path_pairs(path: TreePath | None) -> JsonValue:
    if path is None:
        return None
    return [[kind, label] for kind, label in path]


def _path_seq(paths: TreePaths) -> JsonValue:
    return [_path_pairs(path) for path in paths]


def _require_exact_string[T](value: T, field_name: str, *, required: bool) -> str:
    if type(value) is not str:
        raise TypeError(f"{field_name} must be exactly a string")
    if required and not value.strip():
        raise ValueError(f"{field_name} is required")
    return value


def _require_canonical_string[T](value: T, field_name: str, *, required: bool) -> str:
    text = _require_exact_string(value, field_name, required=required)
    if text != text.strip():
        raise ValueError(f"{field_name} must be canonical trimmed text")
    return text


def _validate_string_tuple[T](
    values: T,
    field_name: str,
    *,
    items_required: bool = True,
) -> None:
    if type(values) is not tuple:
        raise TypeError(f"{field_name} must be exactly a tuple")
    for index, value in enumerate(values):
        _require_canonical_string(
            value,
            f"{field_name}[{index}]",
            required=items_required,
        )
    if len(set(values)) != len(values):
        raise ValueError(f"{field_name} must not contain duplicates")


def _validate_tree_path[T](path: T, field_name: str) -> None:
    if type(path) is not tuple:
        raise TypeError(f"{field_name} must be exactly a tree-path tuple")
    for index, step in enumerate(path):
        if type(step) is not tuple or len(step) != 2:
            raise TypeError(f"{field_name}[{index}] must be exactly a two-string tuple")
        kind, label = step
        _require_canonical_string(kind, f"{field_name}[{index}].kind", required=True)
        _require_canonical_string(label, f"{field_name}[{index}].label", required=False)


def _validate_optional_tree_path[T](path: T, field_name: str) -> None:
    if path is None:
        return
    _validate_tree_path(path, field_name)


def _validate_tree_paths[T](paths: T, field_name: str) -> None:
    if type(paths) is not tuple:
        raise TypeError(f"{field_name} must be exactly a tuple of tree paths")
    for index, path in enumerate(paths):
        _validate_tree_path(path, f"{field_name}[{index}]")


def _validate_string_mapping[T](
    values: T,
    field_name: str,
    *,
    exact_type: type,
) -> dict[str, str]:
    if type(values) is not exact_type:
        raise TypeError(f"{field_name} must be exactly {exact_type.__name__}")
    if not isinstance(values, Mapping):
        raise TypeError(f"{field_name} must be a mapping")
    captured = dict(values)
    for key, value in captured.items():
        key_text = _require_canonical_string(key, f"{field_name}.key", required=True)
        _require_exact_string(value, f"{field_name}[{key_text!r}]", required=False)
    return captured


def _validate_structural_hash_mapping[T](values: T, field_name: str) -> dict[str, str]:
    captured = _validate_string_mapping(values, field_name, exact_type=FrozenDict)
    for key, value in captured.items():
        if type(value) is not str:
            raise TypeError(f"{field_name}[{key!r}] must be exactly a string")
        if value and (len(value) != 64 or any(character not in "0123456789abcdef" for character in value)):
            raise ValueError(
                f"{field_name}[{key!r}] must be empty or a 64-lower-hex structural hash"
            )
    return captured


def _capture_detail_value[T](value: T, field_name: str) -> JsonValue:
    if value is None:
        return None
    if type(value) is str:
        return value
    if type(value) is bool:
        return value
    if type(value) is int:
        return value
    if type(value) is float:
        return "float:" + repr(value)
    if type(value) is bytes:
        return "bytes:" + value.hex()
    if isinstance(value, Enum):
        return {
            "enum_type": type(value).__module__ + "." + type(value).__qualname__,
            "value": _capture_detail_value(
                value.value,
                f"{field_name}.enum_value",
            ),
        }
    if type(value) is dict or type(value) is FrozenDict:
        captured: dict[str, JsonValue] = {}
        for key, inner in dict(value).items():
            key_text = _require_canonical_string(key, f"{field_name}.key", required=True)
            captured[key_text] = _capture_detail_value(inner, f"{field_name}[{key_text!r}]")
        return captured
    if isinstance(value, Mapping):
        raise TypeError(
            f"{field_name} contains a dynamic mapping {type(value).__name__}; "
            "normalize it before the transition-account waist"
        )
    if type(value) is tuple:
        return [
            _capture_detail_value(inner, f"{field_name}[{index}]")
            for index, inner in enumerate(value)
        ]
    if type(value) is frozenset:
        captured_items = [
            _capture_detail_value(inner, f"{field_name}[]")
            for inner in value
        ]
        return sorted(captured_items, key=canonical_json_bytes)
    if isinstance(value, list | tuple | set | frozenset):
        raise TypeError(
            f"{field_name} contains a non-canonical container {type(value).__name__}"
        )
    return "type:" + type(value).__module__ + "." + type(value).__qualname__


def _capture_detail_mapping(values: FrozenDict, field_name: str) -> dict[str, JsonValue]:
    captured = _capture_detail_value(values, field_name)
    if type(captured) is not dict:
        raise TypeError(f"{field_name} must capture to an exact dict")
    return captured


def _validate_source_anchor(anchor: SourceAnchor) -> None:
    if type(anchor) is not SourceAnchor:
        raise TypeError("source_anchor must be exactly a SourceAnchor")
    _require_canonical_string(
        anchor.source_artifact_id,
        "SourceAnchor.source_artifact_id",
        required=True,
    )
    if type(anchor.byte_offset) is not int:
        raise TypeError("SourceAnchor.byte_offset must be exactly an int")
    if anchor.byte_offset < 0:
        raise ValueError("SourceAnchor.byte_offset must be >= 0")
    if type(anchor.byte_len) is not int:
        raise TypeError("SourceAnchor.byte_len must be exactly an int")
    if anchor.byte_len <= 0:
        raise ValueError("SourceAnchor.byte_len must be > 0")
    _require_canonical_string(anchor.quote_hash, "SourceAnchor.quote_hash", required=True)
    _require_hash(anchor.quote_hash, "SourceAnchor.quote_hash")


def _validate_legal_address(address: LegalAddress, field_name: str) -> None:
    if type(address) is not LegalAddress:
        raise TypeError(f"{field_name} must be exactly a LegalAddress")
    _validate_tree_path(address.path, f"{field_name}.path")
    if address.special is not None and type(address.special) is not FacetKind:
        raise TypeError(f"{field_name}.special must be exactly a FacetKind or None")
    if type(address.ordinals) is not tuple:
        raise TypeError(f"{field_name}.ordinals must be exactly a tuple")
    seen_indices: set[int] = set()
    for position, pair in enumerate(address.ordinals):
        if type(pair) is not tuple or len(pair) != 2:
            raise TypeError(f"{field_name}.ordinals[{position}] must be exactly an int pair")
        index, ordinal = pair
        if type(index) is not int or type(ordinal) is not int:
            raise TypeError(f"{field_name}.ordinals[{position}] must contain exact ints")
        if not 0 <= index < len(address.path):
            raise ValueError(f"{field_name}.ordinals[{position}] index is outside the path")
        if ordinal < 1:
            raise ValueError(f"{field_name}.ordinals[{position}] ordinal must be >= 1")
        if index in seen_indices:
            raise ValueError(f"{field_name}.ordinals contains duplicate index {index}")
        seen_indices.add(index)
    if address.root is not None:
        _require_canonical_string(address.root, f"{field_name}.root", required=True)


def _validate_migration_event(event: MigrationEvent) -> None:
    if type(event) is not MigrationEvent:
        raise TypeError("migration event must be exactly a MigrationEvent")
    _require_canonical_string(event.event_id, "MigrationEvent.event_id", required=True)
    if type(event.kind) is not str or event.kind not in {"renumber", "move", "split", "merge"}:
        raise ValueError("MigrationEvent.kind is outside its closed vocabulary")
    _validate_legal_address(event.from_address, "MigrationEvent.from_address")
    _validate_legal_address(event.to_address, "MigrationEvent.to_address")
    _require_canonical_string(event.effective, "MigrationEvent.effective", required=False)
    _require_canonical_string(
        event.source_statute,
        "MigrationEvent.source_statute",
        required=False,
    )
    if event.witness is not None:
        raise ValueError(
            "MigrationEvent.witness must be normalized before the transition-account waist"
        )


def _source_anchor_projection(anchor: SourceAnchor | None) -> JsonValue:
    if anchor is None:
        return None
    _validate_source_anchor(anchor)
    return anchor.as_jsonable()


def _resolver_binding_leaf_hash(
    binding: ResolverBinding,
    *,
    schema: str = SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
    domain: str = _DOMAIN_RESOLVER_BINDING_ELEMENT,
) -> str:
    if type(binding) is not ResolverBinding:
        raise TypeError("resolver_bindings entries must be exactly ResolverBinding")
    for field_name, value, required in (
        ("binding_id", binding.binding_id, True),
        ("op_label", binding.op_label, True),
        ("target_text", binding.target_text, True),
        ("policy_id", binding.policy_id, True),
    ):
        _require_canonical_string(value, f"ResolverBinding.{field_name}", required=required)
    _validate_optional_tree_path(binding.target_path, "ResolverBinding.target_path")
    if type(binding.binding_status) is not str or binding.binding_status not in {
        "resolved",
        "ambiguous",
        "not_found",
        "blocked_by_policy",
    }:
        raise ValueError("ResolverBinding.binding_status is outside its closed vocabulary")
    if binding.rung_id is not None:
        _require_canonical_string(binding.rung_id, "ResolverBinding.rung_id", required=True)
        if binding.rung_id not in KNOWN_RUNG_IDS:
            raise ValueError("ResolverBinding.rung_id is not registered")
    if binding.candidate_count is not None:
        if type(binding.candidate_count) is not int:
            raise TypeError("ResolverBinding.candidate_count must be exactly an int or None")
        if binding.candidate_count < 0:
            raise ValueError("ResolverBinding.candidate_count must be >= 0")
    if binding.candidate_set is not None:
        if type(binding.candidate_set) is not ResolverCandidateSet:
            raise TypeError(
                "ResolverBinding.candidate_set must be exactly "
                "ResolverCandidateSet or None"
            )
        _validate_tree_paths(
            binding.candidate_set.paths,
            "ResolverBinding.candidate_set.paths",
        )
        if len(binding.candidate_set.paths) > _MAX_RESOLVER_CANDIDATE_COUNT:
            raise ValueError(
                "ResolverBinding.candidate_set.paths exceeds its item bound"
            )
        if type(binding.candidate_set.complete) is not bool:
            raise TypeError(
                "ResolverBinding.candidate_set.complete must be exactly bool"
            )
    if type(binding.fallback_used) is not bool:
        raise TypeError("ResolverBinding.fallback_used must be exactly a bool")
    if binding.fallback_rule_id is not None:
        _require_canonical_string(
            binding.fallback_rule_id,
            "ResolverBinding.fallback_rule_id",
            required=True,
        )
    _validate_string_tuple(binding.rejection_reasons, "ResolverBinding.rejection_reasons")
    _validate_string_tuple(binding.finding_refs, "ResolverBinding.finding_refs")
    detail = _validate_string_mapping(
        binding.detail,
        "ResolverBinding.detail",
        exact_type=FrozenDict,
    )
    if binding.binding_status == "resolved" and binding.target_path is None:
        raise ValueError("resolved ResolverBinding requires a target_path")
    if binding.binding_status != "resolved" and binding.target_path is not None:
        raise ValueError("an unresolved ResolverBinding must not carry a target_path")
    if binding.rung_id in WIDENING_RUNG_IDS and (
        not binding.fallback_used or binding.fallback_rule_id is None
    ):
        raise ValueError("a widening ResolverBinding rung requires a named fallback rule")
    if binding.fallback_used and binding.fallback_rule_id is None:
        raise ValueError("ResolverBinding.fallback_used requires fallback_rule_id")
    if not binding.fallback_used and binding.fallback_rule_id is not None:
        raise ValueError("ResolverBinding.fallback_rule_id requires fallback_used")
    # Structural self-consistency: the stored id must equal a live recompute
    # (transition-account specification §3 resolver_binding row: "recompute binding_id_for, then hash the
    # complete binding projection").
    recomputed_id = binding_id_for(
        op_label=binding.op_label,
        target_text=binding.target_text,
        rung_id=binding.rung_id,
        target_path=binding.target_path,
    )
    if recomputed_id != binding.binding_id:
        raise ValueError(
            "ResolverBinding.binding_id does not match its recomputed "
            f"binding_id_for(...) ({binding.binding_id!r} != {recomputed_id!r})"
        )
    body: dict[str, JsonValue] = {
        "schema": schema,
        "record": "resolver_binding",
        "binding_id": binding.binding_id,
        "op_label": binding.op_label,
        "target_text": binding.target_text,
        "target_path": _path_pairs(binding.target_path),
        "binding_status": binding.binding_status,
        "policy_id": binding.policy_id,
        "rung_id": binding.rung_id,
        "candidate_count": binding.candidate_count,
        "fallback_used": binding.fallback_used,
        "fallback_rule_id": binding.fallback_rule_id,
        "rejection_reasons": list(binding.rejection_reasons),
        "finding_refs": list(binding.finding_refs),
        "detail": detail,
    }
    if binding.candidate_set is not None:
        body["candidate_set"] = {
            "paths": _path_seq(binding.candidate_set.paths),
            "complete": binding.candidate_set.complete,
        }
    return leaf_hash(domain, body)


def _write_receipt_leaf_hash(
    receipt: WriteReceipt,
    receipt_ordinal: int,
    *,
    schema: str = SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
    domain: str = _DOMAIN_WRITE_RECEIPT_ELEMENT,
) -> str:
    if type(receipt) is not WriteReceipt:
        raise TypeError("write_receipts entries must be exactly WriteReceipt")
    for field_name, value in (
        ("op_id", receipt.op_id),
        ("helper", receipt.helper),
        ("action", receipt.action),
    ):
        _require_canonical_string(value, f"WriteReceipt.{field_name}", required=True)
    _validate_optional_tree_path(receipt.bound_target_path, "WriteReceipt.bound_target_path")
    _validate_optional_tree_path(receipt.landed_primary_path, "WriteReceipt.landed_primary_path")
    for field_name, paths in (
        ("created_paths", receipt.created_paths),
        ("replaced_paths", receipt.replaced_paths),
        ("removed_paths", receipt.removed_paths),
        ("consumed_paths", receipt.consumed_paths),
        ("placeholder_created_paths", receipt.placeholder_created_paths),
        ("placeholder_consumed_paths", receipt.placeholder_consumed_paths),
    ):
        _validate_tree_paths(paths, f"WriteReceipt.{field_name}")
    if type(receipt.renumbered_paths) is not tuple:
        raise TypeError("WriteReceipt.renumbered_paths must be exactly a tuple")
    for index, pair in enumerate(receipt.renumbered_paths):
        if type(pair) is not tuple or len(pair) != 2:
            raise TypeError(f"WriteReceipt.renumbered_paths[{index}] must be exactly a path pair")
        _validate_tree_path(pair[0], f"WriteReceipt.renumbered_paths[{index}].from")
        _validate_tree_path(pair[1], f"WriteReceipt.renumbered_paths[{index}].to")
    for field_name, values in (
        ("recovery_rule_ids", receipt.recovery_rule_ids),
        ("migration_rule_ids", receipt.migration_rule_ids),
        ("fallback_rule_ids", receipt.fallback_rule_ids),
    ):
        _validate_string_tuple(values, f"WriteReceipt.{field_name}")
    pre_hashes = _validate_structural_hash_mapping(
        receipt.pre_hashes,
        "WriteReceipt.pre_hashes",
    )
    post_hashes = _validate_structural_hash_mapping(
        receipt.post_hashes,
        "WriteReceipt.post_hashes",
    )
    if receipt.divergence_kind is not None and type(receipt.divergence_kind) is not DivergenceKind:
        raise TypeError("WriteReceipt.divergence_kind must be exactly a DivergenceKind or None")
    if receipt.source_anchor is not None:
        _validate_source_anchor(receipt.source_anchor)
    # ``receipt_ordinal`` is the occurrence envelope's declared apply
    # order (transition-account specification §3 write_receipt row: "Each leaf includes member_ordinal and
    # receipt_ordinal, so two occurrence-distinct equal receipts do not
    # collapse."). True member correlation is one of the ten DEFERRED
    # cross-category invariants (see
    # ``DeferredCrossCategoryInvariant.CARDINALITY_ORDINAL_ALIGNED_WITH_SUBJECT``);
    # the explicit ordinal gives occurrence-distinctness independently of
    # Python sequence position.
    body: dict[str, JsonValue] = {
        "schema": schema,
        "record": "write_receipt",
        "receipt_ordinal": receipt_ordinal,
        "op_id": receipt.op_id,
        "helper": receipt.helper,
        "action": receipt.action,
        "bound_target_path": _path_pairs(receipt.bound_target_path),
        "landed_primary_path": _path_pairs(receipt.landed_primary_path),
        "created_paths": _path_seq(receipt.created_paths),
        "replaced_paths": _path_seq(receipt.replaced_paths),
        "removed_paths": _path_seq(receipt.removed_paths),
        "consumed_paths": _path_seq(receipt.consumed_paths),
        "renumbered_paths": [
            [_path_pairs(before), _path_pairs(after)] for before, after in receipt.renumbered_paths
        ],
        "placeholder_created_paths": _path_seq(receipt.placeholder_created_paths),
        "placeholder_consumed_paths": _path_seq(receipt.placeholder_consumed_paths),
        "recovery_rule_ids": list(receipt.recovery_rule_ids),
        "migration_rule_ids": list(receipt.migration_rule_ids),
        "fallback_rule_ids": list(receipt.fallback_rule_ids),
        "pre_hashes": pre_hashes,
        "post_hashes": post_hashes,
        "divergence_kind": (
            receipt.divergence_kind.value if receipt.divergence_kind is not None else None
        ),
        "source_anchor": _source_anchor_projection(receipt.source_anchor),
    }
    return leaf_hash(domain, body)


def _observed_write_audit_leaf_hash(
    audit: ObservedWriteAudit,
    audit_ordinal: int,
    *,
    schema: str = SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
    domain: str = _DOMAIN_OBSERVED_WRITE_AUDIT_ELEMENT,
) -> str:
    if type(audit) is not ObservedWriteAudit:
        raise TypeError("observed_write_audits entries must be exactly ObservedWriteAudit")
    _require_canonical_string(audit.op_id, "ObservedWriteAudit.op_id", required=True)
    for field_name, paths in (
        ("observed_changed_paths", audit.observed_changed_paths),
        ("receipt_declared_paths", audit.receipt_declared_paths),
        ("undeclared_paths", audit.undeclared_paths),
        ("unobserved_declared_paths", audit.unobserved_declared_paths),
    ):
        _validate_tree_paths(paths, f"ObservedWriteAudit.{field_name}")
    if type(audit.audit_status) is not str or audit.audit_status not in {
        "clean",
        "qualified",
        "violation",
    }:
        raise ValueError("ObservedWriteAudit.audit_status is outside its closed vocabulary")
    _validate_string_tuple(audit.matched_rule_ids, "ObservedWriteAudit.matched_rule_ids")
    if audit.audit_status == "qualified" and not audit.matched_rule_ids:
        raise ValueError("ObservedWriteAudit.qualified requires matched_rule_ids")
    body: dict[str, JsonValue] = {
        "schema": schema,
        "record": "observed_write_audit",
        "audit_ordinal": audit_ordinal,
        "op_id": audit.op_id,
        "observed_changed_paths": _path_seq(audit.observed_changed_paths),
        "receipt_declared_paths": _path_seq(audit.receipt_declared_paths),
        "undeclared_paths": _path_seq(audit.undeclared_paths),
        "unobserved_declared_paths": _path_seq(audit.unobserved_declared_paths),
        "audit_status": audit.audit_status,
        "matched_rule_ids": list(audit.matched_rule_ids),
    }
    return leaf_hash(domain, body)


def _mutation_boundary_proof_leaf_hash(
    proof: MutationBoundaryProof,
    *,
    schema: str = SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
    domain: str = _DOMAIN_MUTATION_BOUNDARY_PROOF_ELEMENT,
    detail_domain: str = _DOMAIN_MUTATION_BOUNDARY_PROOF_DETAIL,
) -> str:
    if type(proof) is not MutationBoundaryProof:
        raise TypeError("mutation_boundary_proofs entries must be exactly MutationBoundaryProof")
    for field_name, value in (
        ("proof_id", proof.proof_id),
        ("jurisdiction", proof.jurisdiction),
        ("materialization_surface", proof.materialization_surface),
        ("operation_id", proof.operation_id),
        ("owner_phase", proof.owner_phase),
        ("rule_id", proof.rule_id),
        ("safe_default", proof.safe_default),
    ):
        _require_canonical_string(value, f"MutationBoundaryProof.{field_name}", required=True)
    for field_name, value in (("helper", proof.helper), ("outcome", proof.outcome)):
        _require_canonical_string(value, f"MutationBoundaryProof.{field_name}", required=False)
    if type(proof.boundary_proof_status) is not str or proof.boundary_proof_status not in {
        "proved",
        "proved_with_allowance",
        "unresolved",
        "violated",
    }:
        raise ValueError("MutationBoundaryProof.boundary_proof_status is outside its vocabulary")
    for field_name, paths in (
        ("selected_target_paths", proof.selected_target_paths),
        ("allowed_mutation_regions", proof.allowed_mutation_regions),
        ("changed_paths", proof.changed_paths),
        ("covered_changed_paths", proof.covered_changed_paths),
        ("unexplained_changed_paths", proof.unexplained_changed_paths),
        ("declared_allowance_paths", proof.declared_allowance_paths),
        ("declared_recovery_paths", proof.declared_recovery_paths),
        ("declared_migration_paths", proof.declared_migration_paths),
    ):
        _validate_tree_paths(paths, f"MutationBoundaryProof.{field_name}")
    for field_name, values in (
        ("declared_recovery_rule_ids", proof.declared_recovery_rule_ids),
        ("declared_migration_rule_ids", proof.declared_migration_rule_ids),
        ("matched_allowance_rule_ids", proof.matched_allowance_rule_ids),
        ("result_codes", proof.result_codes),
        ("forbidden_shortcuts", proof.forbidden_shortcuts),
    ):
        _validate_string_tuple(values, f"MutationBoundaryProof.{field_name}")
    if not proof.forbidden_shortcuts:
        raise ValueError("MutationBoundaryProof.forbidden_shortcuts is required")
    if type(proof.path_set_invariant_holds) is not bool:
        raise TypeError("MutationBoundaryProof.path_set_invariant_holds must be exactly a bool")
    if type(proof.detail) is not FrozenDict:
        raise TypeError("MutationBoundaryProof.detail must be exactly FrozenDict")
    proof_detail = _capture_detail_mapping(proof.detail, "MutationBoundaryProof.detail")
    body: dict[str, JsonValue] = {
        "schema": schema,
        "record": "mutation_boundary_proof",
        "proof_id": proof.proof_id,
        "jurisdiction": proof.jurisdiction,
        "materialization_surface": proof.materialization_surface,
        "operation_id": proof.operation_id,
        "owner_phase": proof.owner_phase,
        "rule_id": proof.rule_id,
        "boundary_proof_status": proof.boundary_proof_status,
        "helper": proof.helper,
        "outcome": proof.outcome,
        "selected_target_paths": [
            tree_path_to_diagnostic_string(path) for path in proof.selected_target_paths
        ],
        "allowed_mutation_regions": [
            tree_path_to_diagnostic_string(path) for path in proof.allowed_mutation_regions
        ],
        "changed_paths": [tree_path_to_diagnostic_string(path) for path in proof.changed_paths],
        "covered_changed_paths": [
            tree_path_to_diagnostic_string(path) for path in proof.covered_changed_paths
        ],
        "unexplained_changed_paths": [
            tree_path_to_diagnostic_string(path) for path in proof.unexplained_changed_paths
        ],
        "declared_allowance_paths": [
            tree_path_to_diagnostic_string(path) for path in proof.declared_allowance_paths
        ],
        "declared_recovery_paths": [
            tree_path_to_diagnostic_string(path) for path in proof.declared_recovery_paths
        ],
        "declared_recovery_rule_ids": list(proof.declared_recovery_rule_ids),
        "declared_migration_paths": [
            tree_path_to_diagnostic_string(path) for path in proof.declared_migration_paths
        ],
        "declared_migration_rule_ids": list(proof.declared_migration_rule_ids),
        "matched_allowance_rule_ids": list(proof.matched_allowance_rule_ids),
        "result_codes": list(proof.result_codes),
        "path_set_invariant_holds": proof.path_set_invariant_holds,
        "safe_default": proof.safe_default,
        "forbidden_shortcuts": list(proof.forbidden_shortcuts),
        "detail": detail_commitment(detail_domain, proof_detail),
    }
    return leaf_hash(domain, body)


def _finding_leaf_hash(
    finding: Finding,
    *,
    schema: str = SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
    domain: str = _DOMAIN_FINDING_ELEMENT,
    detail_domain: str = _DOMAIN_FINDING_DETAIL,
) -> str:
    if type(finding) is not Finding:
        raise TypeError("findings entries must be exactly Finding")
    _require_canonical_string(finding.kind, "Finding.kind", required=True)
    _require_canonical_string(finding.role, "Finding.role", required=True)
    _require_canonical_string(finding.stage, "Finding.stage", required=True)
    _require_canonical_string(
        finding.source_statute,
        "Finding.source_statute",
        required=False,
    )
    if type(finding.blocking) is not bool:
        raise TypeError("Finding.blocking must be exactly a bool")
    if type(finding.detail) is not FrozenDict:
        raise TypeError("Finding.detail must be exactly FrozenDict")
    finding_detail = _capture_detail_mapping(finding.detail, "Finding.detail")
    validate_finding_projection(finding.kind, finding.role, finding.blocking)
    spec = get_finding_spec(finding.kind)
    if spec is None:
        # transition-account specification §3 finding row: "Unknown/unregistered detail shape becomes a
        # blocking residual rather than open JSON at the account waist." This
        # skeleton fails loudly instead of auto-emitting that residual; wiring
        # the auto-residual behaviour is part of the deferred cross-category
        # work, not a silent accept.
        raise ValueError(
            f"Finding.kind {finding.kind!r} does not resolve in FINDING_REGISTRY; "
            "an unregistered kind must become a blocking residual, not an open "
            "account leaf (transition-account design 2026-07-16 §3)"
        )
    body: dict[str, JsonValue] = {
        "schema": schema,
        "record": "finding",
        "kind": finding.kind,
        "role": finding.role,
        "stage": finding.stage,
        "source_statute": finding.source_statute,
        "blocking": finding.blocking,
        "detail_commitment": detail_commitment(detail_domain, finding_detail),
        "registry_phase": spec.phase,
        "registry_family": spec.family,
        "registry_default_enforcement": spec.default_enforcement,
        "registry_owner": spec.owner,
        "registry_role": spec.role,
    }
    return leaf_hash(domain, body)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FindingAccountProjection:
    """Deep-owned finding plus its existing account-set leaf identity."""

    finding: Finding
    finding_leaf_hash: str = field(init=False)

    def __post_init__(self) -> None:
        if type(self.finding) is not Finding:
            raise TypeError("finding must be exactly Finding")
        object.__setattr__(self, "finding_leaf_hash",
            _finding_leaf_hash(self.finding),
        )


def _finding_detail_size[T](value: T, *, depth: int) -> tuple[int, int]:
    if depth > _MAX_FINDING_DETAIL_DEPTH:
        raise ValueError("Finding.detail exceeds the maximum nesting depth")
    if value is None or type(value) in {bool, int, float}:
        return 1, 0
    if type(value) is str:
        return 1, len(value)
    if type(value) is bytes:
        return 1, len(value)
    if isinstance(value, Enum):
        enum_nodes, enum_text = _finding_detail_size(
            value.value,
            depth=depth + 1,
        )
        return (
            enum_nodes + 1,
            enum_text + len(type(value).__module__) + len(type(value).__qualname__),
        )
    if type(value) is FrozenDict:
        nodes = 1
        text = 0
        for key, inner in value.items():
            canonical_key = _require_canonical_string(
                key,
                "Finding.detail.key",
                required=True,
            )
            inner_nodes, inner_text = _finding_detail_size(
                inner,
                depth=depth + 1,
            )
            nodes += inner_nodes
            text += len(canonical_key) + inner_text
            if (
                nodes > _MAX_FINDING_DETAIL_NODES
                or text > _MAX_FINDING_DETAIL_TEXT
            ):
                raise ValueError("Finding.detail exceeds its resource bounds")
        return nodes, text
    if type(value) is tuple or type(value) is frozenset:
        nodes = 1
        text = 0
        for inner in value:
            inner_nodes, inner_text = _finding_detail_size(
                inner,
                depth=depth + 1,
            )
            nodes += inner_nodes
            text += inner_text
            if (
                nodes > _MAX_FINDING_DETAIL_NODES
                or text > _MAX_FINDING_DETAIL_TEXT
            ):
                raise ValueError("Finding.detail exceeds its resource bounds")
        return nodes, text
    raise TypeError(
        "Finding.detail contains an unsupported or dynamic value "
        f"{type(value).__name__}"
    )


def _own_finding_detail_value[T](value: T) -> _FindingDetailOwned:
    if value is None:
        return None
    if type(value) is str:
        return value
    if type(value) is bool:
        return value
    if type(value) is int:
        return value
    if type(value) is float:
        return value
    if type(value) is bytes:
        return value
    if isinstance(value, Enum):
        return value
    if type(value) is FrozenDict:
        return FrozenDict(
            {
                key: _own_finding_detail_value(inner)
                for key, inner in value.items()
            }
        )
    if type(value) is tuple:
        return tuple(_own_finding_detail_value(inner) for inner in value)
    if type(value) is frozenset:
        return frozenset(_own_finding_detail_value(inner) for inner in value)
    raise TypeError(
        "Finding.detail contains an unsupported or dynamic value "
        f"{type(value).__name__}"
    )


def capture_finding_account_projection(
    finding: Finding,
) -> FindingAccountProjection:
    """Reconstruct one exact registered finding for the account set."""

    if type(finding) is not Finding:
        raise TypeError("finding must be exactly Finding")
    if type(finding.detail) is not FrozenDict:
        raise TypeError("Finding.detail must be exactly FrozenDict")
    _finding_detail_size(finding.detail, depth=0)
    owned_detail = _own_finding_detail_value(finding.detail)
    if type(owned_detail) is not FrozenDict:
        raise TypeError("Finding.detail must own to exactly FrozenDict")
    owned = Finding(
        kind=finding.kind,
        role=finding.role,
        stage=finding.stage,
        detail=owned_detail,
        source_statute=finding.source_statute,
        blocking=finding.blocking,
    )
    return FindingAccountProjection(finding=owned)


def _coverage_certificate_leaf_hash(
    coverage: CoverageCertificate,
    *,
    schema: str = SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
    domain: str = _DOMAIN_TRANSITION_ACCOUNT_COVERAGE,
) -> str:
    if type(coverage) is not CoverageCertificate:
        raise TypeError("coverage must be exactly CoverageCertificate")
    _require_canonical_string(coverage.unit, "CoverageCertificate.unit", required=False)
    for field_name, value in (
        ("total", coverage.total),
        ("owned", coverage.owned),
        ("benign", coverage.benign),
        ("residual", coverage.residual),
        ("violation", coverage.violation),
    ):
        if type(value) is not int:
            raise TypeError(f"CoverageCertificate.{field_name} must be exactly an int")
        if value < 0:
            raise ValueError(f"CoverageCertificate.{field_name} must be non-negative")
    if type(coverage.totality_claimed) is not bool:
        raise TypeError("CoverageCertificate.totality_claimed must be exactly a bool")
    if type(coverage.assertion_state) is not CoverageAssertionState:
        raise TypeError("CoverageCertificate.assertion_state must be CoverageAssertionState")
    _require_canonical_string(
        coverage.universe_identity, "CoverageCertificate.universe_identity", required=False
    )
    _require_canonical_string(
        coverage.universe_enumeration_root,
        "CoverageCertificate.universe_enumeration_root",
        required=False,
    )
    body: dict[str, JsonValue] = {
        "schema": schema,
        "record": "coverage",
        "unit": coverage.unit,
        "total": coverage.total,
        "owned": coverage.owned,
        "benign": coverage.benign,
        "residual": coverage.residual,
        "violation": coverage.violation,
        "totality_claimed": coverage.totality_claimed,
        "assertion_state": str(coverage.assertion_state),
        "universe_identity": coverage.universe_identity,
        "universe_enumeration_root": coverage.universe_enumeration_root,
    }
    return leaf_hash(domain, body)


# ---------------------------------------------------------------------------
# Occupancy-contract sub-projections (canonical_intent.ExecutionContract and
# its nested OccupancyPolicy), for OccupancyProofRecord below.
# ---------------------------------------------------------------------------


def _validate_occupancy_policy(policy: OccupancyPolicy) -> None:
    if type(policy) is not OccupancyPolicy:
        raise TypeError("ExecutionContract.occupancy must be exactly OccupancyPolicy")
    for field_name, values in (
        ("primary_expected_from", policy.primary_expected_from),
        ("allowed_from", policy.allowed_from),
    ):
        if type(values) is not frozenset:
            raise TypeError(f"OccupancyPolicy.{field_name} must be exactly a frozenset")
        if any(type(value) is not OccupancyClass for value in values):
            raise TypeError(f"OccupancyPolicy.{field_name} must contain exact OccupancyClass values")
    if not policy.primary_expected_from <= policy.allowed_from:
        raise ValueError("OccupancyPolicy.primary_expected_from must be a subset of allowed_from")
    if type(policy.result) is not OccupancyClass:
        raise TypeError("OccupancyPolicy.result must be exactly OccupancyClass")


def _validate_execution_contract(contract: ExecutionContract) -> None:
    if type(contract) is not ExecutionContract:
        raise TypeError("contract must be exactly ExecutionContract")
    _validate_occupancy_policy(contract.occupancy)
    if type(contract.coverage) is not CoverageMode:
        raise TypeError("ExecutionContract.coverage must be exactly CoverageMode")
    if contract.insert_order is not None and type(contract.insert_order) is not InsertOrder:
        raise TypeError("ExecutionContract.insert_order must be exactly InsertOrder or None")
    if contract.placeholder is not None and type(contract.placeholder) is not PlaceholderPolicy:
        raise TypeError("ExecutionContract.placeholder must be exactly PlaceholderPolicy or None")


def _validate_slot_identity(identity: SlotIdentity, field_name: str) -> None:
    if type(identity) is not SlotIdentity:
        raise TypeError(f"{field_name} must be exactly SlotIdentity")
    if type(identity.parent_path) is not tuple:
        raise TypeError(f"{field_name}.parent_path must be exactly a tuple")
    for index, step in enumerate(identity.parent_path):
        _require_canonical_string(step, f"{field_name}.parent_path[{index}]", required=True)
    _require_canonical_string(identity.kind, f"{field_name}.kind", required=True)
    _require_canonical_string(identity.label, f"{field_name}.label", required=False)


def _validate_slot_state(state: SlotState, field_name: str) -> None:
    if type(state) is not SlotState:
        raise TypeError(f"{field_name} must be exactly SlotState")
    _validate_slot_identity(state.identity, f"{field_name}.identity")
    if type(state.occupancy) is not OccupancyClass:
        raise TypeError(f"{field_name}.occupancy must be exactly OccupancyClass")
    for nested_name, value in (
        ("last_modified_by", state.last_modified_by),
        ("tombstone_text", state.tombstone_text),
    ):
        if value is not None:
            _require_exact_string(value, f"{field_name}.{nested_name}", required=False)


def _validate_occupancy_transition(transition: OccupancyTransition) -> None:
    if type(transition) is not OccupancyTransition:
        raise TypeError("validated_transition must be exactly OccupancyTransition")
    if type(transition.from_state) is not OccupancyClass:
        raise TypeError("OccupancyTransition.from_state must be exactly OccupancyClass")
    if type(transition.to_state) is not OccupancyClass:
        raise TypeError("OccupancyTransition.to_state must be exactly OccupancyClass")
    if type(transition.action) is not OccupancyAction:
        raise TypeError("OccupancyTransition.action must be exactly OccupancyAction")
    expected_to = validate_transition(transition.action, transition.from_state)
    if transition.to_state is not expected_to:
        raise ValueError("OccupancyTransition.to_state disagrees with validate_transition")


def _occupancy_policy_dict(policy: OccupancyPolicy) -> dict[str, JsonValue]:
    _validate_occupancy_policy(policy)
    return {
        "primary_expected_from": sorted(member.value for member in policy.primary_expected_from),
        "allowed_from": sorted(member.value for member in policy.allowed_from),
        "result": policy.result.value,
    }


def _execution_contract_dict(contract: ExecutionContract) -> dict[str, JsonValue]:
    _validate_execution_contract(contract)
    return {
        "occupancy": _occupancy_policy_dict(contract.occupancy),
        "coverage": contract.coverage.value,
        "insert_order": contract.insert_order.value if contract.insert_order is not None else None,
        "placeholder": contract.placeholder.value if contract.placeholder is not None else None,
    }


def _slot_identity_dict(identity: SlotIdentity) -> dict[str, JsonValue]:
    _validate_slot_identity(identity, "SlotIdentity")
    return {
        "parent_path": list(identity.parent_path),
        "kind": identity.kind,
        "label": identity.label,
    }


def _slot_state_dict(state: SlotState) -> dict[str, JsonValue]:
    _validate_slot_state(state, "SlotState")
    return {
        "identity": _slot_identity_dict(state.identity),
        "occupancy": state.occupancy.value,
        "last_modified_by": state.last_modified_by,
        "tombstone_text": state.tombstone_text,
    }


def _occupancy_transition_dict(transition: OccupancyTransition) -> dict[str, JsonValue]:
    _validate_occupancy_transition(transition)
    return {
        "from_state": transition.from_state.value,
        "to_state": transition.to_state.value,
        "action": transition.action.value,
    }


def _migration_event_dict(event: MigrationEvent) -> dict[str, JsonValue]:
    # Deliberately does NOT touch ``event.witness`` (``object | None`` —
    # cannot cross this typed waist; transition-account specification §2.3: "must be normalized to that
    # source leaf by a named adapter or produces a blocking residual. It is
    # never serialized by repr or silently omitted."). The normalized witness
    # proxy is carried as :attr:`MigrationAccountRecord.source_witness_record_leaf_hash`
    # alongside this projection, not folded into it.
    _validate_migration_event(event)
    return {
        "schema": SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
        "record": "migration_event",
        "event_id": event.event_id,
        "kind": event.kind,
        "from_address": closed_address_projection(event.from_address),
        "to_address": closed_address_projection(event.to_address),
        "effective": event.effective,
        "source_statute": event.source_statute,
    }


def _rejected_item_leaf_hash(
    rejected: RejectedItem,
    *,
    schema: str = SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
    domain: str = _DOMAIN_REJECTED_ITEM_ELEMENT,
) -> str:
    if type(rejected) is not RejectedItem:
        raise TypeError("rejected_items entries must be exactly RejectedItem")
    _require_exact_string(rejected.reason, "RejectedItem.reason", required=True)
    _require_exact_string(rejected.reason_code, "RejectedItem.reason_code", required=False)
    if type(rejected.blocking) is not bool:
        raise TypeError("RejectedItem.blocking must be exactly a bool")
    item = rejected.item
    if type(item) is not ClosedOperationSubjectRecord:
        raise TypeError(
            "RejectedItem.item must be exactly a ClosedOperationSubjectRecord in this "
            "draft account waist"
        )
    item_projection = {
        **item._identity_body(),
        "closed_operation_subject_leaf_hash": item.recompute_leaf_hash(),
    }
    body: dict[str, JsonValue] = {
        "schema": schema,
        "record": "rejected_item",
        "item": item_projection,
        "reason": rejected.reason,
        "reason_code": rejected.reason_code,
        "blocking": rejected.blocking,
    }
    return leaf_hash(domain, body)


def _promotion_residual_live_id(residual: PromotionResidual) -> str:
    if type(residual) is not PromotionResidual:
        raise TypeError("residuals entries must be exactly PromotionResidual")
    _require_canonical_string(residual.code, "PromotionResidual.code", required=True)
    if type(residual.blocking) is not bool:
        raise TypeError("PromotionResidual.blocking must be exactly a bool")
    if type(residual.open) is not bool:
        raise TypeError("PromotionResidual.open must be exactly a bool")
    _require_canonical_string(
        residual.subject_id,
        "PromotionResidual.subject_id",
        required=False,
    )
    _require_canonical_string(
        residual.detail_hash,
        "PromotionResidual.detail_hash",
        required=False,
    )
    if residual.detail_hash:
        _require_hash(residual.detail_hash, "PromotionResidual.detail_hash")
    return residual.recompute_id()


# ---------------------------------------------------------------------------
# The three genuinely-new nested records (transition-account specification §2.3) plus the two account-side
# projections. None mints an independent public schema; each is a closed
# nested projection owned by ``SCHEMA_EXPECTED_TRANSITION_ACCOUNT``.
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ClosedOperationSubjectRecord:
    """Account-side projection of an already-hashed execution-subject member.

    Not a new operation identity (transition-account specification §2.3): it cross-references the member
    leaf hash, the bound ``CandidateClaim`` id/candidate id, and the resolver
    binding, plus a NON-AUTHORITATIVE ``LegalOperation.op_id`` trace handle.
    """

    member_ordinal: int
    member_leaf_hash: str
    candidate_claim_id: str
    candidate_id: str
    op_id_trace: str
    resolver_binding_id: str
    closed_operation_subject_leaf_hash: str = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.member_ordinal, int) or isinstance(self.member_ordinal, bool):
            raise TypeError("member_ordinal must be an int")
        if self.member_ordinal < 0:
            raise ValueError("member_ordinal must be non-negative")
        object.__setattr__(self, "member_leaf_hash", _require_hash(self.member_leaf_hash, "member_leaf_hash")
        )
        object.__setattr__(self, 'candidate_claim_id', _normalize_required(self.candidate_claim_id, 'candidate_claim_id')
        )
        object.__setattr__(self, 'candidate_id', _normalize_required(self.candidate_id, 'candidate_id')
        )
        object.__setattr__(self, 'op_id_trace', _normalize_required(self.op_id_trace, 'op_id_trace')
        )
        object.__setattr__(self, 'resolver_binding_id', _normalize_required(self.resolver_binding_id, 'resolver_binding_id')
        )
        object.__setattr__(self, "closed_operation_subject_leaf_hash",
            leaf_hash(_DOMAIN_CLOSED_OPERATION_SUBJECT_RECORD, self._identity_body()),
        )

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
            "record": "closed_operation_subject_record",
            "member_ordinal": self.member_ordinal,
            "member_leaf_hash": self.member_leaf_hash,
            "candidate_claim_id": self.candidate_claim_id,
            "candidate_id": self.candidate_id,
            "op_id_trace": self.op_id_trace,
            "resolver_binding_id": self.resolver_binding_id,
        }

    def recompute_leaf_hash(self) -> str:
        return leaf_hash(
            _DOMAIN_CLOSED_OPERATION_SUBJECT_RECORD,
            _validated_closed_operation_subject_body(
                self,
                schema=SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
            ),
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **self._identity_body(),
            "closed_operation_subject_leaf_hash": self.closed_operation_subject_leaf_hash,
        }


def _validated_closed_operation_subject_body(
    record: ClosedOperationSubjectRecord,
    *,
    schema: str,
) -> dict[str, JsonValue]:
    if type(record) is not ClosedOperationSubjectRecord:
        raise TypeError("record must be exactly ClosedOperationSubjectRecord")
    _require_ordinal(record.member_ordinal, "member_ordinal")
    if type(record.member_leaf_hash) is not str:
        raise TypeError("member_leaf_hash must be exactly a str")
    _require_hash(record.member_leaf_hash, "member_leaf_hash")
    _require_exact_normalized_string(record.candidate_claim_id, "candidate_claim_id")
    _require_exact_normalized_string(record.candidate_id, "candidate_id")
    _require_exact_normalized_string(record.op_id_trace, "op_id_trace")
    _require_exact_normalized_string(record.resolver_binding_id, "resolver_binding_id")
    return {
        **record._identity_body(),
        "schema": schema,
    }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AcceptedAccountItem:
    """Small account projection binding an accepted member to its subject hash.

    No standalone schema/ID is minted (transition-account specification §2.3).
    """

    member_ordinal: int
    subject_leaf_hash: str
    accepted_account_item_leaf_hash: str = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.member_ordinal, int) or isinstance(self.member_ordinal, bool):
            raise TypeError("member_ordinal must be an int")
        if self.member_ordinal < 0:
            raise ValueError("member_ordinal must be non-negative")
        if type(self.subject_leaf_hash) is not str:
            raise TypeError("subject_leaf_hash must be exactly a str")
        object.__setattr__(self, "subject_leaf_hash", _require_hash(self.subject_leaf_hash, "subject_leaf_hash")
        )
        object.__setattr__(self, "accepted_account_item_leaf_hash",
            leaf_hash(_DOMAIN_ACCEPTED_ACCOUNT_ITEM, self._identity_body()),
        )

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
            "record": "accepted_account_item",
            "member_ordinal": self.member_ordinal,
            "subject_leaf_hash": self.subject_leaf_hash,
        }

    def recompute_leaf_hash(self) -> str:
        _validate_occurrence_header(self.member_ordinal, self.subject_leaf_hash)
        return leaf_hash(_DOMAIN_ACCEPTED_ACCOUNT_ITEM, self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **self._identity_body(),
            "accepted_account_item_leaf_hash": self.accepted_account_item_leaf_hash,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OccupancyProofRecord:
    """Per-member occupancy proof (transition-account specification §2.3). Non-applicable is an explicit
    typed disposition, never absence (transition-account specification §3 occupancy_proof row)."""

    member_ordinal: int
    subject_leaf_hash: str
    slot_identity: SlotIdentity
    observed_before: SlotState
    intended_action: OccupancyAction
    contract: ExecutionContract
    validated_transition: OccupancyTransition | None
    disposition: ProofCheckStatus
    reason_code: str
    occupancy_proof_leaf_hash: str = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.member_ordinal, int) or isinstance(self.member_ordinal, bool):
            raise TypeError("member_ordinal must be an int")
        if self.member_ordinal < 0:
            raise ValueError("member_ordinal must be non-negative")
        if type(self.subject_leaf_hash) is not str:
            raise TypeError("subject_leaf_hash must be exactly a str")
        object.__setattr__(self, "subject_leaf_hash", _require_hash(self.subject_leaf_hash, "subject_leaf_hash")
        )
        if not isinstance(self.slot_identity, SlotIdentity):
            raise TypeError("slot_identity must be SlotIdentity")
        if not isinstance(self.observed_before, SlotState):
            raise TypeError("observed_before must be SlotState")
        if not isinstance(self.intended_action, OccupancyAction):
            raise TypeError("intended_action must be OccupancyAction")
        if not isinstance(self.contract, ExecutionContract):
            raise TypeError("contract must be ExecutionContract")
        if self.validated_transition is not None and not isinstance(
            self.validated_transition, OccupancyTransition
        ):
            raise TypeError("validated_transition must be OccupancyTransition or None")
        _require_enum(self.disposition, ProofCheckStatus, "disposition")
        object.__setattr__(self, "reason_code", _normalize_required(self.reason_code, "reason_code")
        )
        object.__setattr__(self, "occupancy_proof_leaf_hash",
            self.recompute_leaf_hash(),
        )

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
            "record": "occupancy_proof_record",
            "member_ordinal": self.member_ordinal,
            "subject_leaf_hash": self.subject_leaf_hash,
            "slot_identity": _slot_identity_dict(self.slot_identity),
            "observed_before": _slot_state_dict(self.observed_before),
            "intended_action": self.intended_action.value,
            "contract": _execution_contract_dict(self.contract),
            "validated_transition": (
                _occupancy_transition_dict(self.validated_transition)
                if self.validated_transition is not None
                else None
            ),
            "disposition": self.disposition.value,
            "reason_code": self.reason_code,
        }

    def recompute_leaf_hash(self) -> str:
        _validate_occurrence_header(self.member_ordinal, self.subject_leaf_hash)
        _validate_slot_identity(self.slot_identity, "slot_identity")
        _validate_slot_state(self.observed_before, "observed_before")
        if self.observed_before.identity != self.slot_identity:
            raise ValueError("observed_before.identity must equal slot_identity")
        if type(self.intended_action) is not OccupancyAction:
            raise TypeError("intended_action must be exactly OccupancyAction")
        _validate_execution_contract(self.contract)
        if type(self.disposition) is not ProofCheckStatus:
            raise TypeError("disposition must be exactly ProofCheckStatus")
        _require_exact_normalized_string(self.reason_code, "reason_code")
        if self.validated_transition is None:
            if self.disposition is ProofCheckStatus.CLEAN:
                raise ValueError("a clean OccupancyProofRecord requires validated_transition")
        else:
            _validate_occupancy_transition(self.validated_transition)
            if self.disposition is not ProofCheckStatus.CLEAN:
                raise ValueError("validated_transition requires a clean occupancy disposition")
            if self.validated_transition.from_state is not self.observed_before.occupancy:
                raise ValueError("validated_transition.from_state must equal observed occupancy")
            if self.validated_transition.action is not self.intended_action:
                raise ValueError("validated_transition.action must equal intended_action")
            if self.observed_before.occupancy not in self.contract.occupancy.allowed_from:
                raise ValueError("observed occupancy is outside the contract allowed_from set")
            if self.validated_transition.to_state is not self.contract.occupancy.result:
                raise ValueError("validated transition result must equal the occupancy contract result")
        return leaf_hash(_DOMAIN_OCCUPANCY_PROOF_RECORD, self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._identity_body(), "occupancy_proof_leaf_hash": self.occupancy_proof_leaf_hash}


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AuthorizedNoOpDisposition:
    """Wraps a bare ``NoopIdempotent`` code with the proof/subject bindings
    transition-account specification §2.3 requires: "a bare no-op code is not execution authorization."
    """

    member_ordinal: int
    subject_leaf_hash: str
    noop: NoopIdempotent
    authorization_rule_id: str
    resolver_binding_id: str
    mutation_boundary_proof_id: str
    occupancy_reason_code: str
    authorized_noop_leaf_hash: str = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.member_ordinal, int) or isinstance(self.member_ordinal, bool):
            raise TypeError("member_ordinal must be an int")
        if self.member_ordinal < 0:
            raise ValueError("member_ordinal must be non-negative")
        object.__setattr__(self, "subject_leaf_hash", _require_hash(self.subject_leaf_hash, "subject_leaf_hash")
        )
        if not isinstance(self.noop, NoopIdempotent):
            raise TypeError("noop must be NoopIdempotent")
        object.__setattr__(self, 'authorization_rule_id', _normalize_required(self.authorization_rule_id, 'authorization_rule_id')
        )
        object.__setattr__(self, 'resolver_binding_id', _normalize_required(self.resolver_binding_id, 'resolver_binding_id')
        )
        object.__setattr__(self, 'mutation_boundary_proof_id', _normalize_required(self.mutation_boundary_proof_id, 'mutation_boundary_proof_id')
        )
        object.__setattr__(self, 'occupancy_reason_code', _normalize_required(self.occupancy_reason_code, 'occupancy_reason_code')
        )
        object.__setattr__(self, "authorized_noop_leaf_hash",
            leaf_hash(_DOMAIN_AUTHORIZED_NOOP_DISPOSITION, self._identity_body()),
        )

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
            "record": "authorized_noop_disposition",
            "member_ordinal": self.member_ordinal,
            "subject_leaf_hash": self.subject_leaf_hash,
            "noop_code": self.noop.code,
            "authorization_rule_id": self.authorization_rule_id,
            "resolver_binding_id": self.resolver_binding_id,
            "mutation_boundary_proof_id": self.mutation_boundary_proof_id,
            "occupancy_reason_code": self.occupancy_reason_code,
        }

    def recompute_leaf_hash(self) -> str:
        _validate_occurrence_header(self.member_ordinal, self.subject_leaf_hash)
        if type(self.noop) is not NoopIdempotent:
            raise TypeError("noop must be exactly NoopIdempotent")
        _require_exact_normalized_string(self.noop.code, "noop.code")
        _require_exact_normalized_string(
            self.authorization_rule_id, "authorization_rule_id"
        )
        _require_exact_normalized_string(self.resolver_binding_id, "resolver_binding_id")
        _require_exact_normalized_string(
            self.mutation_boundary_proof_id, "mutation_boundary_proof_id"
        )
        _require_exact_normalized_string(
            self.occupancy_reason_code, "occupancy_reason_code"
        )
        return leaf_hash(_DOMAIN_AUTHORIZED_NOOP_DISPOSITION, self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._identity_body(), "authorized_noop_leaf_hash": self.authorized_noop_leaf_hash}


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MigrationAccountRecord:
    """Member-bound migration with an owned legacy-witness disposition.

    Needed because ``MigrationEvent.witness`` is ``object | None`` and
    therefore cannot cross the account waist as a semantic carrier; the caller
    must normalize a non-``None`` legacy witness to a
    source-witness-set leaf (or produce a blocking residual) before handing
    it here — this record never touches ``event.witness`` itself.
    """

    event: MigrationEvent
    source_witness_record_leaf_hash: str
    member_ordinal: int
    subject_leaf_hash: str
    witness_disposition: MigrationWitnessDisposition
    normalization_rule_id: str = ""
    migration_account_leaf_hash: str = field(init=False)

    def __post_init__(self) -> None:
        if type(self.event) is not MigrationEvent:
            raise TypeError("MigrationAccountRecord.event must be exactly a MigrationEvent")
        if self.event.witness is not None:
            raise ValueError(
                "MigrationEvent.witness must be normalized before the transition-account waist"
            )
        object.__setattr__(self, "source_witness_record_leaf_hash",
            _require_hash(
                self.source_witness_record_leaf_hash, "source_witness_record_leaf_hash"
            ),
        )
        _require_ordinal(self.member_ordinal, "member_ordinal")
        object.__setattr__(self, "subject_leaf_hash", _require_hash(self.subject_leaf_hash, "subject_leaf_hash")
        )
        _require_enum(
            self.witness_disposition,
            MigrationWitnessDisposition,
            "witness_disposition",
        )
        if type(self.normalization_rule_id) is not str:
            raise TypeError("normalization_rule_id must be exactly a str")
        rule_id = self.normalization_rule_id.strip()
        if rule_id != self.normalization_rule_id:
            raise ValueError("normalization_rule_id must be canonical trimmed text")
        if self.witness_disposition is MigrationWitnessDisposition.NORMALIZED_BY_RULE:
            if not rule_id:
                raise ValueError("NORMALIZED_BY_RULE requires normalization_rule_id")
        elif rule_id:
            raise ValueError("NO_LEGACY_WITNESS must not carry normalization_rule_id")
        object.__setattr__(self, "normalization_rule_id", rule_id)
        object.__setattr__(self, "migration_account_leaf_hash",
            leaf_hash(_DOMAIN_MIGRATION_ACCOUNT_RECORD, self._identity_body()),
        )

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
            "record": "migration_account_record",
            "event": _migration_event_dict(self.event),
            "source_witness_record_leaf_hash": self.source_witness_record_leaf_hash,
            "member_ordinal": self.member_ordinal,
            "subject_leaf_hash": self.subject_leaf_hash,
            "witness_disposition": self.witness_disposition.value,
            "normalization_rule_id": self.normalization_rule_id,
        }

    def recompute_leaf_hash(self) -> str:
        if type(self.event) is not MigrationEvent:
            raise TypeError("MigrationAccountRecord.event must be exactly a MigrationEvent")
        if self.event.witness is not None:
            raise ValueError(
                "MigrationEvent.witness must be normalized before the transition-account waist"
            )
        _validate_occurrence_header(self.member_ordinal, self.subject_leaf_hash)
        if type(self.source_witness_record_leaf_hash) is not str:
            raise TypeError("source_witness_record_leaf_hash must be exactly a str")
        _require_hash(
            self.source_witness_record_leaf_hash,
            "source_witness_record_leaf_hash",
        )
        _require_enum(
            self.witness_disposition,
            MigrationWitnessDisposition,
            "witness_disposition",
        )
        if type(self.normalization_rule_id) is not str:
            raise TypeError("normalization_rule_id must be exactly a str")
        rule_id = self.normalization_rule_id.strip()
        if rule_id != self.normalization_rule_id:
            raise ValueError("normalization_rule_id must be canonical trimmed text")
        if self.witness_disposition is MigrationWitnessDisposition.NORMALIZED_BY_RULE:
            if not rule_id:
                raise ValueError("NORMALIZED_BY_RULE requires normalization_rule_id")
        elif rule_id:
            raise ValueError("NO_LEGACY_WITNESS must not carry normalization_rule_id")
        return leaf_hash(_DOMAIN_MIGRATION_ACCOUNT_RECORD, self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **self._identity_body(),
            "migration_account_leaf_hash": self.migration_account_leaf_hash,
        }


def _require_ordinal[T](value: T, field_name: str) -> None:
    if type(value) is not int:
        raise TypeError(f"{field_name} must be exactly an int")
    if value < 0:
        raise ValueError(f"{field_name} must be non-negative")


def _validate_occurrence_header[T, U](member_ordinal: T, subject_leaf_hash: U) -> None:
    _require_ordinal(member_ordinal, "member_ordinal")
    if type(subject_leaf_hash) is not str:
        raise TypeError("subject_leaf_hash must be exactly a str")
    _require_hash(subject_leaf_hash, "subject_leaf_hash")


def _require_exact_normalized_string[T](value: T, field_name: str) -> str:
    if type(value) is not str:
        raise TypeError(f"{field_name} must be exactly a str")
    normalized = value.strip()
    if not normalized:
        raise ValueError(f"{field_name} is required")
    if normalized != value:
        raise ValueError(f"{field_name} must be canonical trimmed text")
    return normalized


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ResolverBindingAccountRecord:
    """Member-occurrence envelope over a resolver binding."""

    member_ordinal: int
    subject_leaf_hash: str
    binding: ResolverBinding
    resolver_binding_account_leaf_hash: str = field(init=False)

    def __post_init__(self) -> None:
        _require_ordinal(self.member_ordinal, "member_ordinal")
        object.__setattr__(self, "subject_leaf_hash", _require_hash(self.subject_leaf_hash, "subject_leaf_hash")
        )
        if type(self.binding) is not ResolverBinding:
            raise TypeError("binding must be exactly a ResolverBinding")
        object.__setattr__(self, "resolver_binding_account_leaf_hash",
            self.recompute_leaf_hash(),
        )

    def recompute_leaf_hash(self) -> str:
        _validate_occurrence_header(self.member_ordinal, self.subject_leaf_hash)
        return leaf_hash(
            _DOMAIN_RESOLVER_BINDING_ACCOUNT_RECORD,
            {
                "schema": SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
                "record": "resolver_binding_account_record",
                "member_ordinal": self.member_ordinal,
                "subject_leaf_hash": self.subject_leaf_hash,
                "binding_leaf_hash": _resolver_binding_leaf_hash(self.binding),
            },
        )


class ResolverBindingAccountRecordIdentityStale(ValueError):
    """A resolver account envelope disagrees with its detached reconstruction."""


def _bounded_resolver_text(value: str, field_name: str, *, required: bool) -> str:
    text = _require_canonical_string(value, field_name, required=required)
    if len(text) > _MAX_RESOLVER_TEXT_LENGTH:
        raise ValueError(f"{field_name} exceeds {_MAX_RESOLVER_TEXT_LENGTH} characters")
    return text


def capture_resolver_binding_account_record(
    record: ResolverBindingAccountRecord,
) -> ResolverBindingAccountRecord:
    """Return a bounded, deeply owned resolver envelope and verify its cache."""

    if type(record) is not ResolverBindingAccountRecord:
        raise TypeError("record must be exactly ResolverBindingAccountRecord")
    if (
        type(record.member_ordinal) is not int
        or not 0 <= record.member_ordinal < _MAX_RESOLVER_ACCOUNT_MEMBERS
    ):
        raise TypeError("member_ordinal must be an exact bounded non-negative int")
    if type(record.subject_leaf_hash) is not str:
        raise TypeError("subject_leaf_hash must be exactly str")
    _require_hash(record.subject_leaf_hash, "subject_leaf_hash")
    binding = record.binding
    if type(binding) is not ResolverBinding:
        raise TypeError("binding must be exactly ResolverBinding")
    target_path = binding.target_path
    if target_path is not None:
        if type(target_path) is not tuple:
            raise TypeError("ResolverBinding.target_path must be exactly tuple or None")
        if len(target_path) > _MAX_RESOLVER_PATH_DEPTH:
            raise ValueError("ResolverBinding.target_path exceeds its depth bound")
        owned_target_path: list[tuple[str, str]] = []
        for index, step in enumerate(target_path):
            if type(step) is not tuple or len(step) != 2:
                raise TypeError("ResolverBinding.target_path entries must be exact pairs")
            owned_target_path.append(
                (
                    _bounded_resolver_text(
                        step[0], f"target_path[{index}].kind", required=True
                    ),
                    _bounded_resolver_text(
                        step[1], f"target_path[{index}].label", required=False
                    ),
                )
            )
        target_path = tuple(owned_target_path)
    captured_lists: dict[str, tuple[str, ...]] = {}
    for field_name, values in (
        ("rejection_reasons", binding.rejection_reasons),
        ("finding_refs", binding.finding_refs),
    ):
        if type(values) is not tuple:
            raise TypeError(f"ResolverBinding.{field_name} must be exactly tuple")
        if len(values) > _MAX_RESOLVER_LIST_ITEMS:
            raise ValueError(f"ResolverBinding.{field_name} exceeds its item bound")
        captured_lists[field_name] = tuple(
            _bounded_resolver_text(
                value,
                f"ResolverBinding.{field_name}[{index}]",
                required=True,
            )
            for index, value in enumerate(values)
        )
    if type(binding.detail) not in (dict, FrozenDict):
        raise TypeError(
            "ResolverBinding.detail must be exactly dict or FrozenDict"
        )
    if len(binding.detail) > _MAX_RESOLVER_DETAIL_ITEMS:
        raise ValueError("ResolverBinding.detail exceeds its item bound")
    detail_items = tuple(
        islice(binding.detail.items(), _MAX_RESOLVER_DETAIL_ITEMS + 1)
    )
    if len(detail_items) > _MAX_RESOLVER_DETAIL_ITEMS:
        raise ValueError("ResolverBinding.detail grew beyond its item bound during capture")
    detail = {
        _bounded_resolver_text(key, "ResolverBinding.detail.key", required=True):
        _bounded_resolver_text(
            value,
            f"ResolverBinding.detail[{key!r}]",
            required=False,
        )
        for key, value in detail_items
    }
    candidate_count = binding.candidate_count
    if candidate_count is not None and type(candidate_count) is not int:
        raise TypeError("ResolverBinding.candidate_count must be exactly int or None")
    if candidate_count is not None and not 0 <= candidate_count <= _MAX_RESOLVER_CANDIDATE_COUNT:
        raise ValueError("ResolverBinding.candidate_count exceeds its numeric bound")
    candidate_set = binding.candidate_set
    if candidate_set is not None:
        if type(candidate_set) is not ResolverCandidateSet:
            raise TypeError(
                "ResolverBinding.candidate_set must be exactly "
                "ResolverCandidateSet or None"
            )
        if len(candidate_set.paths) > _MAX_RESOLVER_CANDIDATE_COUNT:
            raise ValueError(
                "ResolverBinding.candidate_set.paths exceeds its item bound"
            )
        candidate_set = ResolverCandidateSet(
            paths=tuple(
                tuple(
                    (
                        _bounded_resolver_text(
                            step[0],
                            f"ResolverBinding.candidate_set.paths[{index}].kind",
                            required=True,
                        ),
                        _bounded_resolver_text(
                            step[1],
                            f"ResolverBinding.candidate_set.paths[{index}].label",
                            required=False,
                        ),
                    )
                    for step in path
                )
                for index, path in enumerate(candidate_set.paths)
            ),
            complete=candidate_set.complete,
        )
    if type(binding.fallback_used) is not bool:
        raise TypeError("ResolverBinding.fallback_used must be exactly bool")
    owned_binding = ResolverBinding(
        binding_id=_bounded_resolver_text(binding.binding_id, "binding_id", required=True),
        op_label=_bounded_resolver_text(binding.op_label, "op_label", required=True),
        target_text=_bounded_resolver_text(binding.target_text, "target_text", required=True),
        target_path=target_path,
        binding_status=_bounded_resolver_text(
            binding.binding_status, "binding_status", required=True
        ),  # ty: ignore[invalid-argument-type]
        policy_id=_bounded_resolver_text(binding.policy_id, "policy_id", required=True),
        rung_id=(
            _bounded_resolver_text(binding.rung_id, "rung_id", required=True)
            if binding.rung_id is not None
            else None
        ),
        candidate_count=candidate_count,
        fallback_used=binding.fallback_used,
        fallback_rule_id=(
            _bounded_resolver_text(
                binding.fallback_rule_id, "fallback_rule_id", required=True
            )
            if binding.fallback_rule_id is not None
            else None
        ),
        rejection_reasons=captured_lists["rejection_reasons"],
        finding_refs=captured_lists["finding_refs"],
        candidate_set=candidate_set,
        detail=detail,
    )
    owned_record = ResolverBindingAccountRecord(
        member_ordinal=record.member_ordinal,
        subject_leaf_hash=record.subject_leaf_hash,
        binding=owned_binding,
    )
    if (
        type(record.resolver_binding_account_leaf_hash) is not str
        or record.resolver_binding_account_leaf_hash
        != owned_record.resolver_binding_account_leaf_hash
    ):
        raise ResolverBindingAccountRecordIdentityStale(
            "resolver account envelope cached identity is stale"
        )
    return owned_record


@dataclass(frozen=True, slots=True, match_args=False)
class WriteReceiptAccountRecord:
    """Member/global-occurrence envelope over one landed-write receipt."""

    member_ordinal: int
    receipt_ordinal: int
    subject_leaf_hash: str
    receipt: WriteReceipt
    write_receipt_account_leaf_hash: str = field(init=False)

    def __post_init__(self) -> None:
        _require_ordinal(self.member_ordinal, "member_ordinal")
        _require_ordinal(self.receipt_ordinal, "receipt_ordinal")
        object.__setattr__(self, "subject_leaf_hash", _require_hash(self.subject_leaf_hash, "subject_leaf_hash")
        )
        if type(self.receipt) is not WriteReceipt:
            raise TypeError("receipt must be exactly a WriteReceipt")
        object.__setattr__(self, "write_receipt_account_leaf_hash", self.recompute_leaf_hash())

    def recompute_leaf_hash(self) -> str:
        _validate_occurrence_header(self.member_ordinal, self.subject_leaf_hash)
        _require_ordinal(self.receipt_ordinal, "receipt_ordinal")
        return leaf_hash(
            _DOMAIN_WRITE_RECEIPT_ACCOUNT_RECORD,
            {
                "schema": SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
                "record": "write_receipt_account_record",
                "member_ordinal": self.member_ordinal,
                "receipt_ordinal": self.receipt_ordinal,
                "subject_leaf_hash": self.subject_leaf_hash,
                "receipt_leaf_hash": _write_receipt_leaf_hash(
                    self.receipt, self.receipt_ordinal
                ),
            },
        )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ObservedWriteAuditAccountRecord:
    """Member/receipt-occurrence envelope over one observed-write audit."""

    member_ordinal: int
    receipt_ordinal: int
    subject_leaf_hash: str
    audit: ObservedWriteAudit
    observed_write_audit_account_leaf_hash: str = field(init=False)

    def __post_init__(self) -> None:
        _require_ordinal(self.member_ordinal, "member_ordinal")
        _require_ordinal(self.receipt_ordinal, "receipt_ordinal")
        object.__setattr__(self, "subject_leaf_hash", _require_hash(self.subject_leaf_hash, "subject_leaf_hash")
        )
        if type(self.audit) is not ObservedWriteAudit:
            raise TypeError("audit must be exactly an ObservedWriteAudit")
        object.__setattr__(self, "observed_write_audit_account_leaf_hash",
            self.recompute_leaf_hash(),
        )

    def recompute_leaf_hash(self) -> str:
        _validate_occurrence_header(self.member_ordinal, self.subject_leaf_hash)
        _require_ordinal(self.receipt_ordinal, "receipt_ordinal")
        return leaf_hash(
            _DOMAIN_OBSERVED_WRITE_AUDIT_ACCOUNT_RECORD,
            {
                "schema": SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
                "record": "observed_write_audit_account_record",
                "member_ordinal": self.member_ordinal,
                "receipt_ordinal": self.receipt_ordinal,
                "subject_leaf_hash": self.subject_leaf_hash,
                "audit_leaf_hash": _observed_write_audit_leaf_hash(
                    self.audit, self.receipt_ordinal
                ),
            },
        )


class LandedWriteAccountRecordIdentityStale(ValueError):
    """A landed-write account envelope disagrees with its detached capture."""


def _preflight_capture_text[T](value: T, field_name: str, consumed: int) -> int:
    if type(value) is not str:
        raise TypeError(f"{field_name} must be exactly str")
    if len(value) > _MAX_LANDED_EVIDENCE_TEXT_LENGTH:
        raise ValueError(f"{field_name} exceeds its text-length bound")
    consumed += len(value)
    if consumed > _MAX_LANDED_EVIDENCE_TOTAL_TEXT:
        raise ValueError("landed-write evidence exceeds its aggregate text budget")
    return consumed


def _preflight_capture_path[T](path: T, field_name: str, consumed: int) -> int:
    if type(path) is not tuple:
        raise TypeError(f"{field_name} must be exactly tuple")
    if len(path) > _MAX_RESOLVER_PATH_DEPTH:
        raise ValueError(f"{field_name} exceeds its path-depth bound")
    for index, step in enumerate(path):
        if type(step) is not tuple or len(step) != 2:
            raise TypeError(f"{field_name}[{index}] must be exactly a string pair")
        consumed = _preflight_capture_text(
            step[0], f"{field_name}[{index}].kind", consumed
        )
        consumed = _preflight_capture_text(
            step[1], f"{field_name}[{index}].label", consumed
        )
    return consumed


def _owned_tree_paths(paths: TreePaths, field_name: str) -> TreePaths:
    if type(paths) is not tuple:
        raise TypeError(f"{field_name} must be exactly a tuple")
    if len(paths) > _MAX_WRITE_RECEIPT_PATHS:
        raise ValueError(f"{field_name} exceeds its path-count bound")
    _validate_tree_paths(paths, field_name)
    return tuple(tuple(step) for step in paths)


def _owned_rule_ids(values: tuple[str, ...], field_name: str) -> tuple[str, ...]:
    if type(values) is not tuple:
        raise TypeError(f"{field_name} must be exactly a tuple")
    if len(values) > _MAX_WRITE_RECEIPT_RULE_IDS:
        raise ValueError(f"{field_name} exceeds its item-count bound")
    _validate_string_tuple(values, field_name)
    return tuple(values)


def _preflight_write_receipt_capture_bounds(receipt: WriteReceipt) -> None:
    if type(receipt) is not WriteReceipt:
        raise TypeError("receipt must be exactly WriteReceipt")
    consumed = 0
    for field_name, value in (
        ("op_id", receipt.op_id),
        ("helper", receipt.helper),
        ("action", receipt.action),
    ):
        consumed = _preflight_capture_text(
            value, f"WriteReceipt.{field_name}", consumed
        )
    for field_name, path in (
        ("bound_target_path", receipt.bound_target_path),
        ("landed_primary_path", receipt.landed_primary_path),
    ):
        if path is not None and type(path) is not tuple:
            raise TypeError(f"WriteReceipt.{field_name} must be exactly tuple or None")
        if path is not None:
            consumed = _preflight_capture_path(
                path, f"WriteReceipt.{field_name}", consumed
            )
    for field_name, paths in (
        ("created_paths", receipt.created_paths),
        ("replaced_paths", receipt.replaced_paths),
        ("removed_paths", receipt.removed_paths),
        ("consumed_paths", receipt.consumed_paths),
        ("placeholder_created_paths", receipt.placeholder_created_paths),
        ("placeholder_consumed_paths", receipt.placeholder_consumed_paths),
    ):
        if type(paths) is not tuple:
            raise TypeError(f"WriteReceipt.{field_name} must be exactly tuple")
        if len(paths) > _MAX_WRITE_RECEIPT_PATHS:
            raise ValueError(f"WriteReceipt.{field_name} exceeds its path-count bound")
        for index, path in enumerate(paths):
            consumed = _preflight_capture_path(
                path, f"WriteReceipt.{field_name}[{index}]", consumed
            )
    if type(receipt.renumbered_paths) is not tuple:
        raise TypeError("WriteReceipt.renumbered_paths must be exactly tuple")
    if len(receipt.renumbered_paths) > _MAX_WRITE_RECEIPT_PATHS:
        raise ValueError("WriteReceipt.renumbered_paths exceeds its path-count bound")
    for index, pair in enumerate(receipt.renumbered_paths):
        if type(pair) is not tuple or len(pair) != 2:
            raise TypeError(
                f"WriteReceipt.renumbered_paths[{index}] must be exactly a path pair"
            )
        consumed = _preflight_capture_path(
            pair[0], f"WriteReceipt.renumbered_paths[{index}].from", consumed
        )
        consumed = _preflight_capture_path(
            pair[1], f"WriteReceipt.renumbered_paths[{index}].to", consumed
        )
    for field_name, values in (
        ("recovery_rule_ids", receipt.recovery_rule_ids),
        ("migration_rule_ids", receipt.migration_rule_ids),
        ("fallback_rule_ids", receipt.fallback_rule_ids),
    ):
        if type(values) is not tuple:
            raise TypeError(f"WriteReceipt.{field_name} must be exactly tuple")
        if len(values) > _MAX_WRITE_RECEIPT_RULE_IDS:
            raise ValueError(f"WriteReceipt.{field_name} exceeds its item-count bound")
        for index, value in enumerate(values):
            consumed = _preflight_capture_text(
                value, f"WriteReceipt.{field_name}[{index}]", consumed
            )
    for field_name, values in (
        ("pre_hashes", receipt.pre_hashes),
        ("post_hashes", receipt.post_hashes),
    ):
        if type(values) is not FrozenDict:
            raise TypeError(f"WriteReceipt.{field_name} must be exactly FrozenDict")
        if len(values) > _MAX_WRITE_RECEIPT_HASHES:
            raise ValueError(f"WriteReceipt.{field_name} exceeds its item-count bound")
        for key, value in values.items():
            consumed = _preflight_capture_text(
                key, f"WriteReceipt.{field_name}.key", consumed
            )
            consumed = _preflight_capture_text(
                value, f"WriteReceipt.{field_name}[{key!r}]", consumed
            )
    if receipt.source_anchor is not None:
        if type(receipt.source_anchor) is not SourceAnchor:
            raise TypeError("WriteReceipt.source_anchor must be exactly SourceAnchor or None")
        for field_name, value in (
            ("byte_offset", receipt.source_anchor.byte_offset),
            ("byte_len", receipt.source_anchor.byte_len),
        ):
            if type(value) is not int:
                raise TypeError(
                    f"WriteReceipt.source_anchor.{field_name} must be exactly int"
                )
            if not 0 <= value <= 2**63 - 1:
                raise ValueError(
                    f"WriteReceipt.source_anchor.{field_name} exceeds its integer bound"
                )
        consumed = _preflight_capture_text(
            receipt.source_anchor.source_artifact_id,
            "WriteReceipt.source_anchor.source_artifact_id",
            consumed,
        )
        _preflight_capture_text(
            receipt.source_anchor.quote_hash,
            "WriteReceipt.source_anchor.quote_hash",
            consumed,
        )


def _preflight_observed_audit_capture_bounds(audit: ObservedWriteAudit) -> None:
    if type(audit) is not ObservedWriteAudit:
        raise TypeError("audit must be exactly ObservedWriteAudit")
    consumed = _preflight_capture_text(
        audit.op_id, "ObservedWriteAudit.op_id", 0
    )
    consumed = _preflight_capture_text(
        audit.audit_status, "ObservedWriteAudit.audit_status", consumed
    )
    for field_name, paths in (
        ("observed_changed_paths", audit.observed_changed_paths),
        ("receipt_declared_paths", audit.receipt_declared_paths),
        ("undeclared_paths", audit.undeclared_paths),
        ("unobserved_declared_paths", audit.unobserved_declared_paths),
    ):
        if type(paths) is not tuple:
            raise TypeError(f"ObservedWriteAudit.{field_name} must be exactly tuple")
        if len(paths) > _MAX_WRITE_RECEIPT_PATHS:
            raise ValueError(
                f"ObservedWriteAudit.{field_name} exceeds its path-count bound"
            )
        for index, path in enumerate(paths):
            consumed = _preflight_capture_path(
                path, f"ObservedWriteAudit.{field_name}[{index}]", consumed
            )
    if type(audit.matched_rule_ids) is not tuple:
        raise TypeError("ObservedWriteAudit.matched_rule_ids must be exactly tuple")
    if len(audit.matched_rule_ids) > _MAX_WRITE_RECEIPT_RULE_IDS:
        raise ValueError(
            "ObservedWriteAudit.matched_rule_ids exceeds its item-count bound"
        )
    for index, value in enumerate(audit.matched_rule_ids):
        consumed = _preflight_capture_text(
            value, f"ObservedWriteAudit.matched_rule_ids[{index}]", consumed
        )


def capture_write_receipt_account_record(
    record: WriteReceiptAccountRecord,
) -> WriteReceiptAccountRecord:
    """Deeply own one bounded receipt occurrence and reject stale identity."""

    if type(record) is not WriteReceiptAccountRecord:
        raise TypeError("record must be exactly WriteReceiptAccountRecord")
    if type(record.member_ordinal) is not int or not (
        0 <= record.member_ordinal < _MAX_RESOLVER_ACCOUNT_MEMBERS
    ):
        raise TypeError("member_ordinal must be an exact bounded non-negative int")
    if type(record.receipt_ordinal) is not int or not (
        0 <= record.receipt_ordinal < _MAX_WRITE_RECEIPT_PATHS
    ):
        raise TypeError("receipt_ordinal must be an exact bounded non-negative int")
    if type(record.subject_leaf_hash) is not str:
        raise TypeError("subject_leaf_hash must be exactly str")
    _require_hash(record.subject_leaf_hash, "subject_leaf_hash")
    _preflight_write_receipt_capture_bounds(record.receipt)
    live_leaf = record.recompute_leaf_hash()
    receipt = record.receipt
    source_anchor = receipt.source_anchor
    owned_anchor = (
        SourceAnchor(
            source_artifact_id=source_anchor.source_artifact_id,
            byte_offset=source_anchor.byte_offset,
            byte_len=source_anchor.byte_len,
            quote_hash=source_anchor.quote_hash,
        )
        if source_anchor is not None
        else None
    )
    owned_receipt = WriteReceipt(
        op_id=receipt.op_id,
        helper=receipt.helper,
        action=receipt.action,
        bound_target_path=(
            tuple(receipt.bound_target_path)
            if receipt.bound_target_path is not None
            else None
        ),
        landed_primary_path=(
            tuple(receipt.landed_primary_path)
            if receipt.landed_primary_path is not None
            else None
        ),
        created_paths=_owned_tree_paths(
            receipt.created_paths, "WriteReceipt.created_paths"
        ),
        replaced_paths=_owned_tree_paths(
            receipt.replaced_paths, "WriteReceipt.replaced_paths"
        ),
        removed_paths=_owned_tree_paths(
            receipt.removed_paths, "WriteReceipt.removed_paths"
        ),
        consumed_paths=_owned_tree_paths(
            receipt.consumed_paths, "WriteReceipt.consumed_paths"
        ),
        renumbered_paths=tuple(
            (tuple(before), tuple(after))
            for before, after in receipt.renumbered_paths
        ),
        placeholder_created_paths=_owned_tree_paths(
            receipt.placeholder_created_paths,
            "WriteReceipt.placeholder_created_paths",
        ),
        placeholder_consumed_paths=_owned_tree_paths(
            receipt.placeholder_consumed_paths,
            "WriteReceipt.placeholder_consumed_paths",
        ),
        recovery_rule_ids=_owned_rule_ids(
            receipt.recovery_rule_ids, "WriteReceipt.recovery_rule_ids"
        ),
        migration_rule_ids=_owned_rule_ids(
            receipt.migration_rule_ids, "WriteReceipt.migration_rule_ids"
        ),
        fallback_rule_ids=_owned_rule_ids(
            receipt.fallback_rule_ids, "WriteReceipt.fallback_rule_ids"
        ),
        pre_hashes=dict(receipt.pre_hashes),
        post_hashes=dict(receipt.post_hashes),
        divergence_kind=receipt.divergence_kind,
        source_anchor=owned_anchor,
    )
    owned_record = WriteReceiptAccountRecord(
        member_ordinal=record.member_ordinal,
        receipt_ordinal=record.receipt_ordinal,
        subject_leaf_hash=record.subject_leaf_hash,
        receipt=owned_receipt,
    )
    if (
        type(record.write_receipt_account_leaf_hash) is not str
        or record.write_receipt_account_leaf_hash != live_leaf
        or owned_record.write_receipt_account_leaf_hash != live_leaf
    ):
        raise LandedWriteAccountRecordIdentityStale(
            "write-receipt account envelope cached identity is stale"
        )
    return owned_record


def capture_observed_write_audit_account_record(
    record: ObservedWriteAuditAccountRecord,
) -> ObservedWriteAuditAccountRecord:
    """Deeply own one bounded audit occurrence and reject stale identity."""

    if type(record) is not ObservedWriteAuditAccountRecord:
        raise TypeError("record must be exactly ObservedWriteAuditAccountRecord")
    if type(record.member_ordinal) is not int or not (
        0 <= record.member_ordinal < _MAX_RESOLVER_ACCOUNT_MEMBERS
    ):
        raise TypeError("member_ordinal must be an exact bounded non-negative int")
    if type(record.receipt_ordinal) is not int or not (
        0 <= record.receipt_ordinal < _MAX_WRITE_RECEIPT_PATHS
    ):
        raise TypeError("receipt_ordinal must be an exact bounded non-negative int")
    if type(record.subject_leaf_hash) is not str:
        raise TypeError("subject_leaf_hash must be exactly str")
    _require_hash(record.subject_leaf_hash, "subject_leaf_hash")
    _preflight_observed_audit_capture_bounds(record.audit)
    live_leaf = record.recompute_leaf_hash()
    if (
        type(record.observed_write_audit_account_leaf_hash) is not str
        or record.observed_write_audit_account_leaf_hash != live_leaf
    ):
        raise LandedWriteAccountRecordIdentityStale(
            "observed-write-audit account envelope cached identity is stale"
        )
    audit = record.audit
    owned_audit = ObservedWriteAudit(
        op_id=audit.op_id,
        observed_changed_paths=_owned_tree_paths(
            audit.observed_changed_paths,
            "ObservedWriteAudit.observed_changed_paths",
        ),
        receipt_declared_paths=_owned_tree_paths(
            audit.receipt_declared_paths,
            "ObservedWriteAudit.receipt_declared_paths",
        ),
        undeclared_paths=_owned_tree_paths(
            audit.undeclared_paths,
            "ObservedWriteAudit.undeclared_paths",
        ),
        unobserved_declared_paths=_owned_tree_paths(
            audit.unobserved_declared_paths,
            "ObservedWriteAudit.unobserved_declared_paths",
        ),
        audit_status=audit.audit_status,
        matched_rule_ids=_owned_rule_ids(
            audit.matched_rule_ids, "ObservedWriteAudit.matched_rule_ids"
        ),
    )
    owned_record = ObservedWriteAuditAccountRecord(
        member_ordinal=record.member_ordinal,
        receipt_ordinal=record.receipt_ordinal,
        subject_leaf_hash=record.subject_leaf_hash,
        audit=owned_audit,
    )
    if owned_record.observed_write_audit_account_leaf_hash != live_leaf:
        raise LandedWriteAccountRecordIdentityStale(
            "observed-write-audit account envelope cached identity is stale"
        )
    return owned_record


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MutationBoundaryProofAccountRecord:
    """Member-occurrence envelope over one mutation-boundary proof."""

    member_ordinal: int
    apply_sequence_ordinal: int
    subject_leaf_hash: str
    proof: MutationBoundaryProof
    mutation_boundary_proof_account_leaf_hash: str = field(init=False)

    def __post_init__(self) -> None:
        _require_ordinal(self.member_ordinal, "member_ordinal")
        _require_ordinal(self.apply_sequence_ordinal, "apply_sequence_ordinal")
        object.__setattr__(self, "subject_leaf_hash", _require_hash(self.subject_leaf_hash, "subject_leaf_hash")
        )
        if type(self.proof) is not MutationBoundaryProof:
            raise TypeError("proof must be exactly a MutationBoundaryProof")
        object.__setattr__(self, "mutation_boundary_proof_account_leaf_hash",
            self.recompute_leaf_hash(),
        )

    def recompute_leaf_hash(self) -> str:
        _validate_occurrence_header(self.member_ordinal, self.subject_leaf_hash)
        _require_ordinal(self.apply_sequence_ordinal, "apply_sequence_ordinal")
        return leaf_hash(
            _DOMAIN_MUTATION_BOUNDARY_PROOF_ACCOUNT_RECORD,
            {
                "schema": SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
                "record": "mutation_boundary_proof_account_record",
                "member_ordinal": self.member_ordinal,
                "apply_sequence_ordinal": self.apply_sequence_ordinal,
                "subject_leaf_hash": self.subject_leaf_hash,
                "proof_leaf_hash": _mutation_boundary_proof_leaf_hash(self.proof),
            },
        )


def _validated_candidate_claim(claim: CandidateClaim, field_name: str) -> CandidateClaim:
    if type(claim) is not CandidateClaim:
        raise TypeError(f"{field_name} must be exactly CandidateClaim")
    if type(claim.candidate) is not CandidateRecord:
        raise TypeError(f"{field_name}.candidate must be exactly CandidateRecord")
    for hash_field, value in (
        ("source_witness_set_id", claim.source_witness_set_id),
        ("candidate_set_hash", claim.candidate_set_hash),
        ("payload_materiality_commitment", claim.payload_materiality_commitment()),
        ("extent_commitment", claim.extent_commitment()),
    ):
        _require_canonical_string(value, f"{field_name}.{hash_field}", required=True)
        _require_hash(value, f"{field_name}.{hash_field}")
    for string_field, value in (
        ("candidate_id", claim.candidate_id()),
        ("action_family", claim.action_family()),
        ("branch_id", claim.branch_id),
        ("authority_regime", claim.authority_regime()),
        ("jurisdiction", claim.jurisdiction),
        ("parser_lineage_id", claim.parser_lineage_id),
        ("elaborator_lineage_id", claim.elaborator_lineage_id),
        ("lowerer_lineage_id", claim.lowerer_lineage_id),
    ):
        _require_canonical_string(
            value,
            f"{field_name}.{string_field}",
            required=True,
        )
    if type(claim.target_address) is not tuple or not claim.target_address:
        raise TypeError(f"{field_name}.target_address must be a non-empty exact tuple")
    for index, pair in enumerate(claim.target_address):
        if type(pair) is not tuple or len(pair) != 2:
            raise TypeError(f"{field_name}.target_address[{index}] must be exactly a pair")
        _require_canonical_string(
            pair[0],
            f"{field_name}.target_address[{index}].kind",
            required=True,
        )
        _require_canonical_string(
            pair[1],
            f"{field_name}.target_address[{index}].label",
            required=True,
        )
    if type(claim.payload_materiality_kind()) is not PayloadMaterialityKind:
        raise TypeError(f"{field_name}.payload_materiality_kind must be exact PayloadMaterialityKind")
    kind = claim.payload_materiality_kind()
    if type(kind.value) is not str or PayloadMaterialityKind._value2member_map_.get(kind.value) is not kind:
        raise ValueError(f"{field_name}.candidate.payload_materiality_kind must be registered")
    scope = claim.effective_time_scope()
    if type(scope) is not EffectiveTimeScope:
        raise TypeError(f"{field_name}.effective_time_scope must be exactly EffectiveTimeScope")
    _require_canonical_string(scope.valid_from, f"{field_name}.valid_from", required=True)
    _require_canonical_string(scope.valid_to, f"{field_name}.valid_to", required=False)
    _require_canonical_string(scope.recorded_at, f"{field_name}.recorded_at", required=False)
    rebuilt_scope = EffectiveTimeScope(
        valid_from=scope.valid_from,
        valid_to=scope.valid_to,
        recorded_at=scope.recorded_at,
    )
    set_fields = (
        ("target_region", claim.target_region()),
        ("expected_migration_paths", claim.expected_migration_paths()),
        ("expected_recovery_paths", claim.expected_recovery_paths()),
        ("expected_editorial_projection_paths", claim.expected_editorial_projection_paths()),
        ("forbidden_shortcuts", claim.forbidden_shortcuts),
    )
    for set_field, values in set_fields:
        _validate_string_tuple(values, f"{field_name}.{set_field}")
        if values != tuple(sorted(values)):
            raise ValueError(f"{field_name}.{set_field} must be canonically sorted")
    if not claim.target_region():
        raise ValueError(f"{field_name}.target_region must not be empty")
    _validate_string_tuple(claim.residual_ids, f"{field_name}.residual_ids")
    if claim.residual_ids != tuple(sorted(claim.residual_ids)):
        raise ValueError(f"{field_name}.residual_ids must be canonically sorted")
    for index, residual_id in enumerate(claim.residual_ids):
        _require_hash(residual_id, f"{field_name}.residual_ids[{index}]")
    owned = CandidateClaim(
        source_witness_set_id=claim.source_witness_set_id,
        candidate_set_hash=claim.candidate_set_hash,
        candidate=CandidateRecord(
            candidate_id=claim.candidate_id(),
            action_family=claim.action_family(),
            target_address=claim.target_address,
            target_region=claim.target_region(),
            payload_materiality_kind=claim.payload_materiality_kind(),
            payload_materiality_commitment=claim.payload_materiality_commitment(),
            effective_time_scope=rebuilt_scope,
            extent_commitment=claim.extent_commitment(),
            branch_id=claim.branch_id,
            authority_regime=claim.authority_regime(),
            jurisdiction=claim.jurisdiction,
            expected_migration_paths=claim.expected_migration_paths(),
            expected_recovery_paths=claim.expected_recovery_paths(),
            expected_editorial_projection_paths=claim.expected_editorial_projection_paths(),
        ),
        parser_lineage_id=claim.parser_lineage_id,
        elaborator_lineage_id=claim.elaborator_lineage_id,
        lowerer_lineage_id=claim.lowerer_lineage_id,
        residual_ids=claim.residual_ids,
        forbidden_shortcuts=claim.forbidden_shortcuts,
    )

    for name, cached, rebuilt in (
        (
            "target_region_commitment",
            claim.candidate.target_region_commitment,
            owned.candidate.target_region_commitment,
        ),
        (
            "operation_materiality_commitment",
            claim.candidate.operation_materiality_commitment,
            owned.candidate.operation_materiality_commitment,
        ),
        (
            "candidate_record_leaf_hash",
            claim.candidate.candidate_record_leaf_hash,
            owned.candidate.candidate_record_leaf_hash,
        ),
    ):
        _require_canonical_string(cached, f"{field_name}.candidate.{name}", required=True)
        if cached != rebuilt:
            raise ValueError(f"{field_name}.candidate.{name} differs from live reconstruction")
    return owned


def _validated_execution_subject_root(subject: ExecutionSubjectDescriptor) -> str:
    if type(subject) is not ExecutionSubjectDescriptor:
        raise TypeError("execution_subject must be exactly ExecutionSubjectDescriptor")
    if type(subject.kind) is not SubjectKind:
        raise TypeError("ExecutionSubjectDescriptor.kind must be exactly SubjectKind")
    if type(subject.members) is not tuple:
        raise TypeError("ExecutionSubjectDescriptor.members must be exactly a tuple")
    rebuilt_members: list[ExecutionSubjectMember] = []
    for index, member in enumerate(subject.members):
        if type(member) is not ExecutionSubjectMember:
            raise TypeError(
                f"ExecutionSubjectDescriptor.members[{index}] must be exactly ExecutionSubjectMember"
            )
        _require_ordinal(member.member_ordinal, f"ExecutionSubjectMember[{index}].member_ordinal")
        rebuilt_claim = _validated_candidate_claim(
            member.candidate_claim,
            f"ExecutionSubjectMember[{index}].candidate_claim",
        )
        _require_canonical_string(
            member.resolver_binding_id,
            f"ExecutionSubjectMember[{index}].resolver_binding_id",
            required=True,
        )
        _require_exact_string(
            member._closed_operation_canonical,
            f"ExecutionSubjectMember[{index}]._closed_operation_canonical",
            required=True,
        )
        rebuilt = ExecutionSubjectMember(
            member_ordinal=member.member_ordinal,
            candidate_claim=rebuilt_claim,
            resolver_binding_id=member.resolver_binding_id,
            closed_executable_operation=member._parsed_operation(),
        )
        rebuilt_members.append(rebuilt)
    if subject.atomic_group_id is not None:
        _require_canonical_string(
            subject.atomic_group_id,
            "ExecutionSubjectDescriptor.atomic_group_id",
            required=True,
        )
    rebuilt_subject = ExecutionSubjectDescriptor(
        kind=subject.kind,
        members=tuple(rebuilt_members),
        atomic_group_id=subject.atomic_group_id,
    )
    return rebuilt_subject.recompute_root()


def _validated_dependency_head(head: DependencyHead, field_name: str) -> DependencyHead:
    if type(head) is not DependencyHead:
        raise TypeError(f"{field_name} must be exactly DependencyHead")
    _require_canonical_string(head.dependency_id, f"{field_name}.dependency_id", required=True)
    _require_canonical_string(head.head_hash, f"{field_name}.head_hash", required=True)
    _require_hash(head.head_hash, f"{field_name}.head_hash")
    if type(head.dependency_status) is not DependencyStatus:
        raise TypeError(f"{field_name}.dependency_status must be exactly DependencyStatus")
    _require_canonical_string(
        head.superseded_by_head,
        f"{field_name}.superseded_by_head",
        required=False,
    )
    if head.superseded_by_head:
        _require_hash(head.superseded_by_head, f"{field_name}.superseded_by_head")
    return DependencyHead(
        dependency_id=head.dependency_id,
        head_hash=head.head_hash,
        dependency_status=head.dependency_status,
        superseded_by_head=head.superseded_by_head,
    )


def _validated_transition_context_root(context: TransitionContextDescriptor) -> str:
    if type(context) is not TransitionContextDescriptor:
        raise TypeError("transition_context must be exactly TransitionContextDescriptor")
    checkpoint = context.checkpoint
    if type(checkpoint) is not PinnedCheckpoint:
        raise TypeError("TransitionContextDescriptor.checkpoint must be exactly PinnedCheckpoint")
    _require_canonical_string(checkpoint.work_id, "PinnedCheckpoint.work_id", required=True)
    _require_canonical_string(checkpoint.as_of, "PinnedCheckpoint.as_of", required=True)
    _require_canonical_string(
        checkpoint.before_state_root,
        "PinnedCheckpoint.before_state_root",
        required=True,
    )
    _require_hash(checkpoint.before_state_root, "PinnedCheckpoint.before_state_root")
    if type(checkpoint.node_count) is not int:
        raise TypeError("PinnedCheckpoint.node_count must be exactly an int")
    if checkpoint.node_count < 0:
        raise ValueError("PinnedCheckpoint.node_count must be non-negative")
    rebuilt_checkpoint = PinnedCheckpoint(
        work_id=checkpoint.work_id,
        as_of=checkpoint.as_of,
        before_state_root=checkpoint.before_state_root,
        node_count=checkpoint.node_count,
    )
    profile = context.temporal_selection_profile
    if type(profile) is not SelectionProfile:
        raise TypeError(
            "TransitionContextDescriptor.temporal_selection_profile must be exactly SelectionProfile"
        )
    for field_name, value in (
        ("profile_id", profile.profile_id),
        ("effect_date_axis", profile.effect_date_axis),
        ("account_axis", profile.account_axis),
        ("branch_axis", profile.branch_axis),
        ("scope_policy", profile.scope_policy),
        ("contingency_policy", profile.contingency_policy),
        ("retroactivity_policy", profile.retroactivity_policy),
        ("ultra_activity_policy", profile.ultra_activity_policy),
    ):
        _require_canonical_string(
            value,
            f"SelectionProfile.{field_name}",
            required=True,
        )
    _require_exact_string(profile.description, "SelectionProfile.description", required=False)
    rebuilt_profile = SelectionProfile(
        profile_id=profile.profile_id,
        effect_date_axis=profile.effect_date_axis,
        account_axis=profile.account_axis,
        branch_axis=profile.branch_axis,
        scope_policy=profile.scope_policy,
        contingency_policy=profile.contingency_policy,
        retroactivity_policy=profile.retroactivity_policy,
        ultra_activity_policy=profile.ultra_activity_policy,
        description=profile.description,
    )
    for field_name, value in (
        ("deterministic_runner_id", context.deterministic_runner_id),
        ("apply_code_id", context.apply_code_id),
        ("policy_id", context.policy_id),
        ("profile_id", context.profile_id),
        ("checker_id", context.checker_id),
    ):
        _require_canonical_string(
            value,
            f"TransitionContextDescriptor.{field_name}",
            required=True,
        )
    _require_canonical_string(
        context.policy_profile_fingerprint,
        "TransitionContextDescriptor.policy_profile_fingerprint",
        required=True,
    )
    _require_hash(
        context.policy_profile_fingerprint,
        "TransitionContextDescriptor.policy_profile_fingerprint",
    )
    _validate_string_tuple(context.schema_ids, "TransitionContextDescriptor.schema_ids")
    if not context.schema_ids:
        raise ValueError("TransitionContextDescriptor.schema_ids must not be empty")
    if context.schema_ids != tuple(sorted(context.schema_ids)):
        raise ValueError("TransitionContextDescriptor.schema_ids must be canonically sorted")
    rebuilt_heads: dict[str, tuple[DependencyHead, ...]] = {}
    for field_name, heads in (
        ("dependency_heads", context.dependency_heads),
        ("revocation_heads", context.revocation_heads),
    ):
        if type(heads) is not tuple:
            raise TypeError(f"TransitionContextDescriptor.{field_name} must be exactly a tuple")
        rebuilt = tuple(
            _validated_dependency_head(head, f"TransitionContextDescriptor.{field_name}[{index}]")
            for index, head in enumerate(heads)
        )
        if rebuilt != tuple(sorted(rebuilt, key=lambda item: item.dependency_id)):
            raise ValueError(f"TransitionContextDescriptor.{field_name} must be canonically sorted")
        rebuilt_heads[field_name] = rebuilt
    rebuilt_context = TransitionContextDescriptor(
        checkpoint=rebuilt_checkpoint,
        deterministic_runner_id=context.deterministic_runner_id,
        apply_code_id=context.apply_code_id,
        schema_ids=context.schema_ids,
        policy_id=context.policy_id,
        profile_id=context.profile_id,
        policy_profile_fingerprint=context.policy_profile_fingerprint,
        checker_id=context.checker_id,
        temporal_selection_profile=rebuilt_profile,
        dependency_heads=rebuilt_heads["dependency_heads"],
        revocation_heads=rebuilt_heads["revocation_heads"],
    )
    return rebuilt_context.recompute_root()


def _typed_tuple(values: Sequence[T], expected_type: type[T], field_name: str) -> tuple[T, ...]:
    if type(values) is not tuple:
        raise TypeError(f"{field_name} must be exactly a tuple")
    for index, value in enumerate(values):
        if type(value) is not expected_type:
            raise TypeError(f"{field_name}[{index}] must be exactly {expected_type.__name__}")
    return tuple(values)


# ---------------------------------------------------------------------------
# UnvalidatedTransitionAccountDraft
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class UnvalidatedTransitionAccountDraft:
    """Unvalidated closed-shape draft (transition-account design 2026-07-16 §2.3).

    EVIDENCE ONLY — ``authorizes_mutation`` is always ``False``. The identical
    shape/builder is used for both the dry-run's EXPECTED account and a later
    provisional-ACTUAL account; there is no expected/actual discriminator in
    the root (transition-account specification §3: "equivalent accounts must hash identically").

    See the module docstring and :data:`DeferredCrossCategoryInvariant` for
    exactly what this SKELETON does not yet cross-check.
    """

    execution_subject: ExecutionSubjectDescriptor
    transition_context: TransitionContextDescriptor
    before_state: ImmutableIRStateSnapshot
    after_state: ImmutableIRStateSnapshot
    closed_operation_subjects: tuple[ClosedOperationSubjectRecord, ...]
    resolver_bindings: tuple[ResolverBindingAccountRecord, ...]
    write_receipts: tuple[WriteReceiptAccountRecord, ...]
    observed_write_audits: tuple[ObservedWriteAuditAccountRecord, ...]
    mutation_boundary_proofs: tuple[MutationBoundaryProofAccountRecord, ...]
    occupancy_proofs: tuple[OccupancyProofRecord, ...]
    migrations: tuple[MigrationAccountRecord, ...]
    findings: tuple[Finding, ...]
    accepted_items: tuple[AcceptedAccountItem, ...]
    rejected_items: tuple[RejectedItem, ...]
    residuals: tuple[PromotionResidual, ...]
    coverage: CoverageCertificate
    authorized_noops: tuple[AuthorizedNoOpDisposition, ...]
    expected_transition_account_root: str = field(init=False)

    # Plain class attribute (not a dataclass field — no annotation), matching
    # the existing ``CandidateClaim.authorizes_mutation = False`` precedent
    # (candidate.py): mere construction never grants replay authority (transition-account specification §0).
    authorizes_mutation = False
    checkpoint_reconciliation_proved: ClassVar[bool] = False
    schema: ClassVar[str] = SCHEMA_EXPECTED_TRANSITION_ACCOUNT

    def __post_init__(self) -> None:
        if not isinstance(self.execution_subject, ExecutionSubjectDescriptor):
            raise TypeError("execution_subject must be ExecutionSubjectDescriptor")
        if not isinstance(self.transition_context, TransitionContextDescriptor):
            raise TypeError("transition_context must be TransitionContextDescriptor")
        if type(self.before_state) is not ImmutableIRStateSnapshot:
            raise TypeError("before_state must be exactly ImmutableIRStateSnapshot")
        if type(self.after_state) is not ImmutableIRStateSnapshot:
            raise TypeError("after_state must be exactly ImmutableIRStateSnapshot")
        object.__setattr__(self, "closed_operation_subjects",
            _typed_tuple(
                self.closed_operation_subjects,
                ClosedOperationSubjectRecord,
                "closed_operation_subjects",
            ),
        )
        object.__setattr__(self, "resolver_bindings",
            _typed_tuple(
                self.resolver_bindings,
                ResolverBindingAccountRecord,
                "resolver_bindings",
            ),
        )
        object.__setattr__(self, "write_receipts",
            _typed_tuple(
                self.write_receipts,
                WriteReceiptAccountRecord,
                "write_receipts",
            ),
        )
        object.__setattr__(self, "observed_write_audits",
            _typed_tuple(
                self.observed_write_audits,
                ObservedWriteAuditAccountRecord,
                "observed_write_audits",
            ),
        )
        object.__setattr__(self, "mutation_boundary_proofs",
            _typed_tuple(
                self.mutation_boundary_proofs,
                MutationBoundaryProofAccountRecord,
                "mutation_boundary_proofs",
            ),
        )
        object.__setattr__(self, "occupancy_proofs",
            _typed_tuple(self.occupancy_proofs, OccupancyProofRecord, "occupancy_proofs"),
        )
        object.__setattr__(self, "migrations", _typed_tuple(self.migrations, MigrationAccountRecord, "migrations")
        )
        object.__setattr__(self, "findings", _typed_tuple(self.findings, Finding, "findings"))
        object.__setattr__(self, "accepted_items",
            _typed_tuple(self.accepted_items, AcceptedAccountItem, "accepted_items"),
        )
        object.__setattr__(self, "rejected_items",
            _typed_tuple(self.rejected_items, RejectedItem, "rejected_items"),
        )
        object.__setattr__(self, "residuals", _typed_tuple(self.residuals, PromotionResidual, "residuals")
        )
        if not isinstance(self.coverage, CoverageCertificate):
            raise TypeError("coverage must be CoverageCertificate")
        object.__setattr__(self, "authorized_noops",
            _typed_tuple(self.authorized_noops, AuthorizedNoOpDisposition, "authorized_noops"),
        )
        object.__setattr__(self, "expected_transition_account_root", self._compute_root())

    def _leaves(self) -> dict[str, str]:
        execution_subject_root = _validated_execution_subject_root(self.execution_subject)
        transition_context_root = _validated_transition_context_root(self.transition_context)
        if type(self.before_state) is not ImmutableIRStateSnapshot:
            raise TypeError("before_state must be exactly ImmutableIRStateSnapshot")
        if type(self.after_state) is not ImmutableIRStateSnapshot:
            raise TypeError("after_state must be exactly ImmutableIRStateSnapshot")
        before_state_snapshot_root = self.before_state.recompute_root()
        after_state_snapshot_root = self.after_state.recompute_root()
        _typed_tuple(
            self.closed_operation_subjects,
            ClosedOperationSubjectRecord,
            "closed_operation_subjects",
        )
        _typed_tuple(
            self.resolver_bindings,
            ResolverBindingAccountRecord,
            "resolver_bindings",
        )
        _typed_tuple(
            self.write_receipts,
            WriteReceiptAccountRecord,
            "write_receipts",
        )
        _typed_tuple(
            self.observed_write_audits,
            ObservedWriteAuditAccountRecord,
            "observed_write_audits",
        )
        _typed_tuple(
            self.mutation_boundary_proofs,
            MutationBoundaryProofAccountRecord,
            "mutation_boundary_proofs",
        )
        _typed_tuple(self.occupancy_proofs, OccupancyProofRecord, "occupancy_proofs")
        _typed_tuple(self.migrations, MigrationAccountRecord, "migrations")
        _typed_tuple(self.findings, Finding, "findings")
        _typed_tuple(self.accepted_items, AcceptedAccountItem, "accepted_items")
        _typed_tuple(self.rejected_items, RejectedItem, "rejected_items")
        _typed_tuple(self.residuals, PromotionResidual, "residuals")
        if type(self.coverage) is not CoverageCertificate:
            raise TypeError("coverage must be exactly CoverageCertificate")
        _typed_tuple(
            self.authorized_noops,
            AuthorizedNoOpDisposition,
            "authorized_noops",
        )
        before_state_leaf = leaf_hash(
            _DOMAIN_TRANSITION_ACCOUNT_BEFORE_STATE,
            {
                "schema": SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
                "record": "before_state",
                "before_state_snapshot_root": before_state_snapshot_root,
            },
        )
        after_state_leaf = leaf_hash(
            _DOMAIN_TRANSITION_ACCOUNT_AFTER_STATE,
            {
                "schema": SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
                "record": "after_state",
                "after_state_snapshot_root": after_state_snapshot_root,
            },
        )
        closed_operation_subject_root = seq_root(
            _DOMAIN_CLOSED_OPERATION_SUBJECT_SEQ,
            [record.recompute_leaf_hash() for record in self.closed_operation_subjects],
        )
        resolver_binding_root = seq_root(
            _DOMAIN_RESOLVER_BINDING_SEQ,
            [record.recompute_leaf_hash() for record in self.resolver_bindings],
        )
        write_receipt_root = seq_root(
            _DOMAIN_WRITE_RECEIPT_SEQ,
            [record.recompute_leaf_hash() for record in self.write_receipts],
        )
        observed_write_audit_root = seq_root(
            _DOMAIN_OBSERVED_WRITE_AUDIT_SEQ,
            [record.recompute_leaf_hash() for record in self.observed_write_audits],
        )
        mutation_boundary_proof_root = seq_root(
            _DOMAIN_MUTATION_BOUNDARY_PROOF_SEQ,
            [record.recompute_leaf_hash() for record in self.mutation_boundary_proofs],
        )
        occupancy_proof_root = seq_root(
            _DOMAIN_OCCUPANCY_PROOF_SEQ,
            [record.recompute_leaf_hash() for record in self.occupancy_proofs],
        )
        migration_lineage_event_root = seq_root(
            _DOMAIN_MIGRATION_LINEAGE_EVENT_SEQ,
            [record.recompute_leaf_hash() for record in self.migrations],
        )
        finding_root = set_root(
            _DOMAIN_FINDING_SET,
            [_finding_leaf_hash(finding) for finding in self.findings],
        )
        accepted_item_root = seq_root(
            _DOMAIN_ACCEPTED_ITEM_SEQ,
            [record.recompute_leaf_hash() for record in self.accepted_items],
        )
        rejected_item_root = set_root(
            _DOMAIN_REJECTED_ITEM_SET,
            [_rejected_item_leaf_hash(rejected) for rejected in self.rejected_items],
        )
        residual_item_root = set_root(
            _DOMAIN_RESIDUAL_ITEM_SET,
            [_promotion_residual_live_id(residual) for residual in self.residuals],
        )
        coverage_leaf = _coverage_certificate_leaf_hash(self.coverage)
        authorized_noop_disposition_root = seq_root(
            _DOMAIN_AUTHORIZED_NOOP_DISPOSITION_SEQ,
            [record.recompute_leaf_hash() for record in self.authorized_noops],
        )

        meta_leaf = leaf_hash(
            _DOMAIN_TRANSITION_ACCOUNT_META,
            {
                "schema": SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
                "record": _META_KEY,
                "leaf_vocabulary": [kind.value for kind in TransitionAccountLeafKind],
                "execution_subject_root": execution_subject_root,
                "transition_context_root": transition_context_root,
            },
        )

        return {
            TransitionAccountLeafKind.BEFORE_STATE.value: before_state_leaf,
            TransitionAccountLeafKind.AFTER_STATE.value: after_state_leaf,
            TransitionAccountLeafKind.CLOSED_OPERATION_SUBJECT.value: closed_operation_subject_root,
            TransitionAccountLeafKind.RESOLVER_BINDING.value: resolver_binding_root,
            TransitionAccountLeafKind.WRITE_RECEIPT.value: write_receipt_root,
            TransitionAccountLeafKind.OBSERVED_WRITE_AUDIT.value: observed_write_audit_root,
            TransitionAccountLeafKind.MUTATION_BOUNDARY_PROOF.value: mutation_boundary_proof_root,
            TransitionAccountLeafKind.OCCUPANCY_PROOF.value: occupancy_proof_root,
            TransitionAccountLeafKind.MIGRATION_LINEAGE_EVENT.value: migration_lineage_event_root,
            TransitionAccountLeafKind.FINDING.value: finding_root,
            TransitionAccountLeafKind.ACCEPTED_ITEM.value: accepted_item_root,
            TransitionAccountLeafKind.REJECTED_ITEM.value: rejected_item_root,
            TransitionAccountLeafKind.RESIDUAL_ITEM.value: residual_item_root,
            TransitionAccountLeafKind.COVERAGE.value: coverage_leaf,
            TransitionAccountLeafKind.AUTHORIZED_NOOP_DISPOSITION.value: (
                authorized_noop_disposition_root
            ),
            _META_KEY: meta_leaf,
        }

    def _compute_root(self) -> str:
        return map_root(_DOMAIN_TRANSITION_ACCOUNT, self._leaves())

    def recompute_root(self) -> str:
        """Recompute the account root live from every current leaf.

        Every one of the 15 vocabulary keys plus ``__meta__`` is always
        present (transition-account specification §3), so a tamper that adds, removes, or renames a
        category — not just one that mutates a leaf value — changes this
        root.
        """

        return self._compute_root()

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        leaves = self._leaves()
        return {
            **leaves,
            "expected_transition_account_root": map_root(_DOMAIN_TRANSITION_ACCOUNT, leaves),
        }


def build_transition_account_draft(
    *,
    execution_subject: ExecutionSubjectDescriptor,
    transition_context: TransitionContextDescriptor,
    before_state: ImmutableIRStateSnapshot,
    after_state: ImmutableIRStateSnapshot,
    closed_operation_subjects: Sequence[ClosedOperationSubjectRecord] = (),
    resolver_bindings: Sequence[ResolverBindingAccountRecord] = (),
    write_receipts: Sequence[WriteReceiptAccountRecord] = (),
    observed_write_audits: Sequence[ObservedWriteAuditAccountRecord] = (),
    mutation_boundary_proofs: Sequence[MutationBoundaryProofAccountRecord] = (),
    occupancy_proofs: Sequence[OccupancyProofRecord] = (),
    migrations: Sequence[MigrationAccountRecord] = (),
    findings: Sequence[Finding] = (),
    accepted_items: Sequence[AcceptedAccountItem] = (),
    rejected_items: Sequence[RejectedItem] = (),
    residuals: Sequence[PromotionResidual] = (),
    coverage: CoverageCertificate = NOT_ASSERTED_COVERAGE,
    authorized_noops: Sequence[AuthorizedNoOpDisposition] = (),
) -> UnvalidatedTransitionAccountDraft:
    """SKELETON builder (transition-account specification §3; readiness note Step B).

    Assembles the closed, always-15-keys-plus-``__meta__``-present
    ``map_root`` from supplied typed inputs, and validates each supplied
    record's OWN self-consistency (type; e.g. a
    :class:`~lawvm.core.resolver_binding.ResolverBinding`'s ``binding_id``
    recompute). The SAME builder is used for both the dry-run's EXPECTED
    account and a later provisional-ACTUAL account — there is no expected/
    actual discriminator in the shape or the root.

    NOT enforced here — the ten cross-category invariants of transition-account specification §3 lines
    343-354 (see :data:`DeferredCrossCategoryInvariant` for the exact named
    list): cardinality/ordinal alignment against ``execution_subject``
    members, write-receipt/observed-audit pairing and mutation-boundary
    containment, the accepted-member-owns-receipt-xor-noop rule, no-op-only
    after==before, migration ordering/reference resolution, coverage
    arithmetic and mintability, and the OLD derived-root cross-checks. Full
    enforcement is GATED on the Step-A execution-subject member-population
    inputs and the T3a dry-run's dynamic leaves, neither of which exist yet.
    """

    return UnvalidatedTransitionAccountDraft(
        execution_subject=execution_subject,
        transition_context=transition_context,
        before_state=before_state,
        after_state=after_state,
        closed_operation_subjects=tuple(closed_operation_subjects),
        resolver_bindings=tuple(resolver_bindings),
        write_receipts=tuple(write_receipts),
        observed_write_audits=tuple(observed_write_audits),
        mutation_boundary_proofs=tuple(mutation_boundary_proofs),
        occupancy_proofs=tuple(occupancy_proofs),
        migrations=tuple(migrations),
        findings=tuple(findings),
        accepted_items=tuple(accepted_items),
        rejected_items=tuple(rejected_items),
        residuals=tuple(residuals),
        coverage=coverage,
        authorized_noops=tuple(authorized_noops),
    )


# ---------------------------------------------------------------------------
# Private V2 release-candidate account-content owner.
# ---------------------------------------------------------------------------


class _TransitionAccountContentCodecError(ValueError):
    """The private RC account commitment does not satisfy its closed codec."""


_RC0_CODEC_MAX_BYTES = 32_768
def _rc0_category_domain(kind: TransitionAccountLeafKind, algebra: str) -> str:
    return f"{_DOMAIN_TRANSITION_ACCOUNT_CONTENT_RC0}.{kind.value}.{algebra}"


def _rc0_nested_domain(record: str) -> str:
    return f"{_DOMAIN_TRANSITION_ACCOUNT_CONTENT_RC0}.{record}"


def _rc0_body(
    body: dict[str, JsonValue],
) -> dict[str, JsonValue]:
    return {
        **body,
        "schema": _SCHEMA_TRANSITION_ACCOUNT_CONTENT_RC0,
    }


type _RC0SequenceRecord = (
    ClosedOperationSubjectRecord
    | ResolverBindingAccountRecord
    | WriteReceiptAccountRecord
    | ObservedWriteAuditAccountRecord
    | MutationBoundaryProofAccountRecord
    | OccupancyProofRecord
    | MigrationAccountRecord
    | AcceptedAccountItem
    | AuthorizedNoOpDisposition
)


def _rc0_record_leaf_hash(record: _RC0SequenceRecord) -> str:
    """Recompute one nested account leaf under the coherent RC0 recipe."""

    schema = _SCHEMA_TRANSITION_ACCOUNT_CONTENT_RC0
    if type(record) is ClosedOperationSubjectRecord:
        return leaf_hash(
            _rc0_nested_domain("closed_operation_subject.record"),
            _validated_closed_operation_subject_body(
                record,
                schema=_SCHEMA_TRANSITION_ACCOUNT_CONTENT_RC0,
            ),
        )
    if type(record) is ResolverBindingAccountRecord:
        return leaf_hash(
            _rc0_nested_domain("resolver_binding.account_record"),
            {
                "schema": schema,
                "record": "resolver_binding_account_record",
                "member_ordinal": record.member_ordinal,
                "subject_leaf_hash": record.subject_leaf_hash,
                "binding_leaf_hash": _resolver_binding_leaf_hash(
                    record.binding,
                    schema=schema,
                    domain=_rc0_nested_domain("resolver_binding.element"),
                ),
            },
        )
    if type(record) is WriteReceiptAccountRecord:
        return leaf_hash(
            _rc0_nested_domain("write_receipt.account_record"),
            {
                "schema": schema,
                "record": "write_receipt_account_record",
                "member_ordinal": record.member_ordinal,
                "receipt_ordinal": record.receipt_ordinal,
                "subject_leaf_hash": record.subject_leaf_hash,
                "receipt_leaf_hash": _write_receipt_leaf_hash(
                    record.receipt,
                    record.receipt_ordinal,
                    schema=schema,
                    domain=_rc0_nested_domain("write_receipt.element"),
                ),
            },
        )
    if type(record) is ObservedWriteAuditAccountRecord:
        return leaf_hash(
            _rc0_nested_domain("observed_write_audit.account_record"),
            {
                "schema": schema,
                "record": "observed_write_audit_account_record",
                "member_ordinal": record.member_ordinal,
                "receipt_ordinal": record.receipt_ordinal,
                "subject_leaf_hash": record.subject_leaf_hash,
                "audit_leaf_hash": _observed_write_audit_leaf_hash(
                    record.audit,
                    record.receipt_ordinal,
                    schema=schema,
                    domain=_rc0_nested_domain("observed_write_audit.element"),
                ),
            },
        )
    if type(record) is MutationBoundaryProofAccountRecord:
        return leaf_hash(
            _rc0_nested_domain("mutation_boundary_proof.account_record"),
            {
                "schema": schema,
                "record": "mutation_boundary_proof_account_record",
                "member_ordinal": record.member_ordinal,
                "apply_sequence_ordinal": record.apply_sequence_ordinal,
                "subject_leaf_hash": record.subject_leaf_hash,
                "proof_leaf_hash": _mutation_boundary_proof_leaf_hash(
                    record.proof,
                    schema=schema,
                    domain=_rc0_nested_domain("mutation_boundary_proof.element"),
                    detail_domain=_rc0_nested_domain(
                        "mutation_boundary_proof.detail"
                    ),
                ),
            },
        )
    if type(record) is OccupancyProofRecord:
        return leaf_hash(
            _rc0_nested_domain("occupancy_proof.record"),
            _rc0_body(record._identity_body()),
        )
    if type(record) is AcceptedAccountItem:
        return leaf_hash(
            _rc0_nested_domain("accepted_item.record"),
            _rc0_body(record._identity_body()),
        )
    if type(record) is AuthorizedNoOpDisposition:
        return leaf_hash(
            _rc0_nested_domain("authorized_noop_disposition.record"),
            _rc0_body(record._identity_body()),
        )
    raise TypeError(
        f"unsupported RC0 transition-account record type {type(record).__name__}"
    )


def _rc0_sequence_root(
    kind: TransitionAccountLeafKind,
    records: Sequence[_RC0SequenceRecord],
) -> str:
    return seq_root(
        _rc0_category_domain(kind, "sequence"),
        [_rc0_record_leaf_hash(record) for record in records],
    )


def _rc0_set_root(
    kind: TransitionAccountLeafKind,
    leaf_hashes: tuple[str, ...],
) -> str:
    return set_root(
        _rc0_category_domain(kind, "set"),
        leaf_hashes,
    )


def _rc0_meta_leaf(
    *,
    execution_subject_root: str,
    transition_context_root: str,
) -> str:
    return leaf_hash(
        _DOMAIN_TRANSITION_ACCOUNT_CONTENT_RC0_META,
        {
            "schema": _SCHEMA_TRANSITION_ACCOUNT_CONTENT_RC0,
            "record": _META_KEY,
            "leaf_vocabulary": [
                kind.value for kind in TransitionAccountLeafKind
            ],
            "execution_subject_root": execution_subject_root,
            "transition_context_root": transition_context_root,
        },
    )


def _rc0_account_root(
    *,
    execution_subject_root: str,
    transition_context_root: str,
    category_roots: tuple[tuple[str, str], ...],
) -> str:
    leaves = dict(category_roots)
    leaves[_META_KEY] = _rc0_meta_leaf(
        execution_subject_root=execution_subject_root,
        transition_context_root=transition_context_root,
    )
    return map_root(_DOMAIN_TRANSITION_ACCOUNT_CONTENT_RC0, leaves)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _TransitionAccountRC0:
    """Compact RC commitment only; it is not a self-contained proof.

    RC0 is deleted or replaced when heterogeneous qualification ratifies the
    final account grammar. It never acquires replay authority by longevity.
    """

    execution_subject_root: str
    transition_context_root: str
    category_roots: tuple[tuple[str, str], ...]
    transition_account_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    proves_validation: ClassVar[bool] = False
    schema: ClassVar[str] = _SCHEMA_TRANSITION_ACCOUNT_CONTENT_RC0

    def __post_init__(self) -> None:
        for field_name, value in (
            ("execution_subject_root", self.execution_subject_root),
            ("transition_context_root", self.transition_context_root),
        ):
            if type(value) is not str:
                raise TypeError(f"{field_name} must be exactly str")
            _require_hash(value, field_name)
        if type(self.category_roots) is not tuple:
            raise TypeError("category_roots must be exactly tuple")
        expected_keys = tuple(kind.value for kind in TransitionAccountLeafKind)
        actual_keys: list[str] = []
        for index, pair in enumerate(self.category_roots):
            if (
                type(pair) is not tuple
                or len(pair) != 2
                or type(pair[0]) is not str
                or type(pair[1]) is not str
            ):
                raise TypeError(
                    f"category_roots[{index}] must be an exact (str, str) pair"
                )
            actual_keys.append(pair[0])
            _require_hash(pair[1], f"category_roots[{index}].root")
        if tuple(actual_keys) != expected_keys:
            raise ValueError(
                "category_roots must contain the exact ordered closed vocabulary"
            )
        object.__setattr__(self, "transition_account_root",
            _rc0_account_root(
                execution_subject_root=self.execution_subject_root,
                transition_context_root=self.transition_context_root,
                category_roots=self.category_roots,
            ),
        )

    def recompute_root(self) -> str:
        return _rc0_account_root(
            execution_subject_root=self.execution_subject_root,
            transition_context_root=self.transition_context_root,
            category_roots=self.category_roots,
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": _SCHEMA_TRANSITION_ACCOUNT_CONTENT_RC0,
            "leaf_vocabulary": [
                kind.value for kind in TransitionAccountLeafKind
            ],
            "execution_subject_root": self.execution_subject_root,
            "transition_context_root": self.transition_context_root,
            **dict(self.category_roots),
            "transition_account_root": self.transition_account_root,
        }

    def to_canonical_bytes(self) -> bytes:
        return canonical_json_bytes(self.to_canonical_dict())

    @classmethod
    def from_canonical_bytes(
        cls,
        payload: bytes,
    ) -> _TransitionAccountRC0:
        if cls is not _TransitionAccountRC0:
            raise _TransitionAccountContentCodecError(
                "RC0 account decoder requires the exact RC0 value type"
            )
        if type(payload) is not bytes:
            raise _TransitionAccountContentCodecError(
                "RC0 account payload must be exactly bytes"
            )
        if not payload or len(payload) > _RC0_CODEC_MAX_BYTES:
            raise _TransitionAccountContentCodecError(
                "RC0 account payload is empty or exceeds its byte bound"
            )
        try:
            text = payload.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise _TransitionAccountContentCodecError(
                "RC0 account payload is not UTF-8"
            ) from exc

        def _unique_object(
            pairs: list[tuple[str, JsonValue]],
        ) -> Mapping[str, JsonValue]:
            result: dict[str, JsonValue] = {}
            for key, value in pairs:
                if key in result:
                    raise _TransitionAccountContentCodecError(
                        f"RC0 account payload duplicates field {key!r}"
                    )
                result[key] = value
            return result

        try:
            decoded = json.loads(text, object_pairs_hook=_unique_object)
        except _TransitionAccountContentCodecError:
            raise
        except ValueError as exc:
            raise _TransitionAccountContentCodecError(
                "RC0 account payload is not valid bounded JSON"
            ) from exc
        if type(decoded) is not dict:
            raise _TransitionAccountContentCodecError(
                "RC0 account payload must be an exact object"
            )
        mapping = decoded
        category_keys = tuple(kind.value for kind in TransitionAccountLeafKind)
        expected_keys = {
            "schema",
            "leaf_vocabulary",
            "execution_subject_root",
            "transition_context_root",
            *category_keys,
            "transition_account_root",
        }
        if set(mapping) != expected_keys:
            raise _TransitionAccountContentCodecError(
                "RC0 account payload has missing or unknown fields"
            )
        if mapping["schema"] != _SCHEMA_TRANSITION_ACCOUNT_CONTENT_RC0:
            raise _TransitionAccountContentCodecError(
                "RC0 account payload has the wrong schema"
            )
        if mapping["leaf_vocabulary"] != list(category_keys):
            raise _TransitionAccountContentCodecError(
                "RC0 account payload has the wrong closed vocabulary"
            )
        execution_subject_root = mapping["execution_subject_root"]
        transition_context_root = mapping["transition_context_root"]
        if (
            type(execution_subject_root) is not str
            or type(transition_context_root) is not str
        ):
            raise _TransitionAccountContentCodecError(
                "RC0 account subject/context roots must be exact strings"
            )
        category_roots: list[tuple[str, str]] = []
        for key in category_keys:
            value = mapping[key]
            if type(value) is not str:
                raise _TransitionAccountContentCodecError(
                    f"RC0 account category {key!r} must be an exact string"
                )
            category_roots.append((key, value))
        try:
            value = _TransitionAccountRC0(
                execution_subject_root=execution_subject_root,
                transition_context_root=transition_context_root,
                category_roots=tuple(category_roots),
            )
        except (TypeError, ValueError) as exc:
            raise _TransitionAccountContentCodecError(
                "RC0 account payload contains a malformed commitment"
            ) from exc
        if mapping["transition_account_root"] != value.transition_account_root:
            raise _TransitionAccountContentCodecError(
                "RC0 account payload carries a stale account root"
            )
        if value.to_canonical_bytes() != payload:
            raise _TransitionAccountContentCodecError(
                "RC0 account payload is not canonical"
            )
        return value


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _ReconstructedTransitionAccountLanesRC0:
    """Typed process-local lanes supplied to the inert RC0 content owner.

    This is a composition boundary, not a wire schema or a validation result.
    It keeps an independent reconstruction's already-owned typed facts together
    before the neutral content owner derives category roots.  No field grants
    replay authority, and the RC0 profile remains narrower than the eventual
    heterogeneous account grammar.
    """

    execution_subject_root: str
    transition_context_root: str
    before_state_root: str
    after_state_root: str
    closed_operation_subjects: tuple[ClosedOperationSubjectRecord, ...]
    resolver_bindings: tuple[ResolverBindingAccountRecord, ...]
    write_receipts: tuple[WriteReceiptAccountRecord, ...]
    observed_write_audits: tuple[ObservedWriteAuditAccountRecord, ...]
    mutation_boundary_proofs: tuple[MutationBoundaryProofAccountRecord, ...]
    occupancy_proofs: tuple[OccupancyProofRecord, ...]
    migrations: tuple[MigrationAccountRecord, ...]
    findings: tuple[Finding, ...]
    accepted_items: tuple[AcceptedAccountItem, ...]
    rejected_items: tuple[RejectedItem[ClosedOperationSubjectRecord], ...]
    residuals: tuple[PromotionResidual, ...]
    coverage: CoverageCertificate
    authorized_noops: tuple[AuthorizedNoOpDisposition, ...]

    def __post_init__(self) -> None:
        for field_name, root in (
            ("execution_subject_root", self.execution_subject_root),
            ("transition_context_root", self.transition_context_root),
            ("before_state_root", self.before_state_root),
            ("after_state_root", self.after_state_root),
        ):
            if type(root) is not str or not is_content_hash(root):
                raise ValueError(
                    f"{field_name} must be a canonical content hash"
                )
        exact_lanes = (
            (
                "closed_operation_subjects",
                self.closed_operation_subjects,
                ClosedOperationSubjectRecord,
            ),
            (
                "resolver_bindings",
                self.resolver_bindings,
                ResolverBindingAccountRecord,
            ),
            ("write_receipts", self.write_receipts, WriteReceiptAccountRecord),
            (
                "observed_write_audits",
                self.observed_write_audits,
                ObservedWriteAuditAccountRecord,
            ),
            (
                "mutation_boundary_proofs",
                self.mutation_boundary_proofs,
                MutationBoundaryProofAccountRecord,
            ),
            ("occupancy_proofs", self.occupancy_proofs, OccupancyProofRecord),
            ("migrations", self.migrations, MigrationAccountRecord),
            ("findings", self.findings, Finding),
            ("accepted_items", self.accepted_items, AcceptedAccountItem),
            ("rejected_items", self.rejected_items, RejectedItem),
            ("residuals", self.residuals, PromotionResidual),
            (
                "authorized_noops",
                self.authorized_noops,
                AuthorizedNoOpDisposition,
            ),
        )
        for field_name, lane, item_type in exact_lanes:
            if type(lane) is not tuple:
                raise TypeError(
                    f"{field_name} must be an exact tuple of {item_type.__name__}"
                )
            if any(type(item) is not item_type for item in lane):
                raise TypeError(
                    f"{field_name} must be an exact tuple of {item_type.__name__}"
                )
        if type(self.coverage) is not CoverageCertificate:
            raise TypeError("coverage must be exactly CoverageCertificate")


def _build_transition_account_rc0_from_reconstructed_lanes(
    lanes: _ReconstructedTransitionAccountLanesRC0,
) -> _TransitionAccountRC0:
    """Canonical RC0 value builder for independently reconstructed typed lanes."""

    if type(lanes) is not _ReconstructedTransitionAccountLanesRC0:
        raise TypeError(
            "reconstructed lanes must be exactly "
            "_ReconstructedTransitionAccountLanesRC0"
        )

    finding_hashes = tuple(
        _finding_leaf_hash(
            finding,
            schema=_SCHEMA_TRANSITION_ACCOUNT_CONTENT_RC0,
            domain=_rc0_nested_domain("finding.element"),
            detail_domain=_rc0_nested_domain("finding.detail"),
        )
        for finding in lanes.findings
    )
    rejected_hashes = tuple(
        _rejected_item_leaf_hash(
            rejected,
            schema=_SCHEMA_TRANSITION_ACCOUNT_CONTENT_RC0,
            domain=_rc0_nested_domain("rejected_item.element"),
        )
        for rejected in lanes.rejected_items
    )
    residual_hashes = tuple(
        _promotion_residual_live_id(residual) for residual in lanes.residuals
    )
    category_roots = (
        (
            TransitionAccountLeafKind.BEFORE_STATE.value,
            lanes.before_state_root,
        ),
        (
            TransitionAccountLeafKind.AFTER_STATE.value,
            lanes.after_state_root,
        ),
        (
            TransitionAccountLeafKind.CLOSED_OPERATION_SUBJECT.value,
            _rc0_sequence_root(
                TransitionAccountLeafKind.CLOSED_OPERATION_SUBJECT,
                lanes.closed_operation_subjects,
            ),
        ),
        (
            TransitionAccountLeafKind.RESOLVER_BINDING.value,
            _rc0_sequence_root(
                TransitionAccountLeafKind.RESOLVER_BINDING,
                lanes.resolver_bindings,
            ),
        ),
        (
            TransitionAccountLeafKind.WRITE_RECEIPT.value,
            _rc0_sequence_root(
                TransitionAccountLeafKind.WRITE_RECEIPT,
                lanes.write_receipts,
            ),
        ),
        (
            TransitionAccountLeafKind.OBSERVED_WRITE_AUDIT.value,
            _rc0_sequence_root(
                TransitionAccountLeafKind.OBSERVED_WRITE_AUDIT,
                lanes.observed_write_audits,
            ),
        ),
        (
            TransitionAccountLeafKind.MUTATION_BOUNDARY_PROOF.value,
            _rc0_sequence_root(
                TransitionAccountLeafKind.MUTATION_BOUNDARY_PROOF,
                lanes.mutation_boundary_proofs,
            ),
        ),
        (
            TransitionAccountLeafKind.OCCUPANCY_PROOF.value,
            _rc0_sequence_root(
                TransitionAccountLeafKind.OCCUPANCY_PROOF,
                lanes.occupancy_proofs,
            ),
        ),
        (
            TransitionAccountLeafKind.MIGRATION_LINEAGE_EVENT.value,
            _rc0_sequence_root(
                TransitionAccountLeafKind.MIGRATION_LINEAGE_EVENT,
                lanes.migrations,
            ),
        ),
        (
            TransitionAccountLeafKind.FINDING.value,
            _rc0_set_root(TransitionAccountLeafKind.FINDING, finding_hashes),
        ),
        (
            TransitionAccountLeafKind.ACCEPTED_ITEM.value,
            _rc0_sequence_root(
                TransitionAccountLeafKind.ACCEPTED_ITEM,
                lanes.accepted_items,
            ),
        ),
        (
            TransitionAccountLeafKind.REJECTED_ITEM.value,
            _rc0_set_root(TransitionAccountLeafKind.REJECTED_ITEM, rejected_hashes),
        ),
        (
            TransitionAccountLeafKind.RESIDUAL_ITEM.value,
            _rc0_set_root(TransitionAccountLeafKind.RESIDUAL_ITEM, residual_hashes),
        ),
        (
            TransitionAccountLeafKind.COVERAGE.value,
            _coverage_certificate_leaf_hash(
                lanes.coverage,
                schema=_SCHEMA_TRANSITION_ACCOUNT_CONTENT_RC0,
                domain=_rc0_nested_domain("coverage"),
            ),
        ),
        (
            TransitionAccountLeafKind.AUTHORIZED_NOOP_DISPOSITION.value,
            _rc0_sequence_root(
                TransitionAccountLeafKind.AUTHORIZED_NOOP_DISPOSITION,
                lanes.authorized_noops,
            ),
        ),
    )
    return _TransitionAccountRC0(
        execution_subject_root=lanes.execution_subject_root,
        transition_context_root=lanes.transition_context_root,
        category_roots=category_roots,
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _TransitionAccountContentRC0:
    """Detached typed owner for the narrow checked V2 account content.

    This replaces the validation module's identity-less scaffold.  It banks
    only content from the second stable capture and emits an inert RC
    commitment value.  It is not a validation receipt, verifier result,
    permit, admission, or publication record.
    """

    execution_subject: ExecutionSubjectDescriptor
    transition_context: TransitionContextDescriptorV2 = field(
        compare=False,
        repr=False,
    )
    before_state: ImmutableIRStateSnapshot
    after_state: ImmutableIRStateSnapshot
    closed_operation_subjects: tuple[ClosedOperationSubjectRecord, ...]
    resolver_bindings: tuple[ResolverBindingAccountRecord, ...]
    write_receipts: tuple[WriteReceiptAccountRecord, ...]
    observed_write_audits: tuple[ObservedWriteAuditAccountRecord, ...]
    mutation_boundary_proofs: tuple[MutationBoundaryProofAccountRecord, ...]
    occupancy_proofs: tuple[OccupancyProofRecord, ...]
    migrations: tuple[MigrationAccountRecord, ...]
    findings: tuple[Finding, ...]
    accepted_items: tuple[AcceptedAccountItem, ...]
    rejected_items: tuple[RejectedItem[ClosedOperationSubjectRecord], ...]
    residuals: tuple[PromotionResidual, ...]
    coverage: CoverageCertificate
    authorized_noops: tuple[AuthorizedNoOpDisposition, ...]
    account_value: _TransitionAccountRC0 = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    proves_validation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.execution_subject) is not ExecutionSubjectDescriptor:
            raise TypeError(
                "execution_subject must be exactly ExecutionSubjectDescriptor"
            )
        if type(self.transition_context) is not TransitionContextDescriptorV2:
            raise TypeError(
                "transition_context must be exactly TransitionContextDescriptorV2"
            )
        if (
            self.execution_subject.execution_subject_root
            != self.execution_subject.recompute_root()
        ):
            raise ValueError("execution subject carries a stale root")
        if (
            self.transition_context.transition_context_root()
            != self.transition_context.recompute_root()
        ):
            raise ValueError("transition context carries a stale root")
        for field_name, snapshot in (
            ("before_state", self.before_state),
            ("after_state", self.after_state),
        ):
            if type(snapshot) is not ImmutableIRStateSnapshot:
                raise TypeError(
                    f"{field_name} must be exactly ImmutableIRStateSnapshot"
                )
            if snapshot.snapshot_root != snapshot.recompute_root():
                raise ValueError(f"{field_name} carries a stale snapshot root")
        checkpoint = self.transition_context.checkpoint
        if checkpoint.state_snapshot_schema != SCHEMA_IR_STATE_SNAPSHOT:
            raise ValueError(
                "transition context checkpoint has an unsupported state snapshot schema"
            )
        if checkpoint.before_state_snapshot_root != self.before_state.snapshot_root:
            raise ValueError(
                "transition context checkpoint disagrees with before-state root"
            )
        if checkpoint.node_count != self.before_state.node_count:
            raise ValueError(
                "transition context checkpoint disagrees with before-state node count"
            )
        typed_lanes = (
            (
                "closed_operation_subjects",
                self.closed_operation_subjects,
                ClosedOperationSubjectRecord,
            ),
            ("resolver_bindings", self.resolver_bindings, ResolverBindingAccountRecord),
            ("write_receipts", self.write_receipts, WriteReceiptAccountRecord),
            (
                "observed_write_audits",
                self.observed_write_audits,
                ObservedWriteAuditAccountRecord,
            ),
            (
                "mutation_boundary_proofs",
                self.mutation_boundary_proofs,
                MutationBoundaryProofAccountRecord,
            ),
            ("occupancy_proofs", self.occupancy_proofs, OccupancyProofRecord),
            ("migrations", self.migrations, MigrationAccountRecord),
            ("findings", self.findings, Finding),
            ("accepted_items", self.accepted_items, AcceptedAccountItem),
            ("residuals", self.residuals, PromotionResidual),
            ("authorized_noops", self.authorized_noops, AuthorizedNoOpDisposition),
        )
        for field_name, values, expected_type in typed_lanes:
            if type(values) is not tuple or any(
                type(value) is not expected_type for value in values
            ):
                raise TypeError(
                    f"{field_name} must be an exact tuple of {expected_type.__name__}"
                )
        if type(self.rejected_items) is not tuple or any(
            type(value) is not RejectedItem for value in self.rejected_items
        ):
            raise TypeError("rejected_items must be an exact tuple of RejectedItem")
        if type(self.coverage) is not CoverageCertificate:
            raise TypeError("coverage must be exactly CoverageCertificate")
        if (
            self.rejected_items
            or self.residuals
            or self.migrations
        ):
            raise ValueError(
                "RC0 emission requires the current clean no-migration frontier"
            )
        object.__setattr__(self, "account_value", self.recompute_value())

    def execution_subject_root(self) -> str:
        return self.execution_subject.recompute_root()

    def transition_context_root(self) -> str:
        return self.transition_context.recompute_root()

    def before_state_root(self) -> str:
        return self.before_state.recompute_root()

    def after_state_root(self) -> str:
        return self.after_state.recompute_root()

    def recompute_value(self) -> _TransitionAccountRC0:
        return _build_transition_account_rc0_from_reconstructed_lanes(
            _ReconstructedTransitionAccountLanesRC0(
                execution_subject_root=self.execution_subject_root(),
                transition_context_root=self.transition_context_root(),
                before_state_root=self.before_state_root(),
                after_state_root=self.after_state_root(),
                closed_operation_subjects=self.closed_operation_subjects,
                resolver_bindings=self.resolver_bindings,
                write_receipts=self.write_receipts,
                observed_write_audits=self.observed_write_audits,
                mutation_boundary_proofs=self.mutation_boundary_proofs,
                occupancy_proofs=self.occupancy_proofs,
                migrations=self.migrations,
                findings=self.findings,
                accepted_items=self.accepted_items,
                rejected_items=self.rejected_items,
                residuals=self.residuals,
                coverage=self.coverage,
                authorized_noops=self.authorized_noops,
            )
        )


__all__ = [
    "SCHEMA_EXPECTED_TRANSITION_ACCOUNT",
    "TransitionAccountLeafKind",
    "DeferredCrossCategoryInvariant",
    "MigrationWitnessDisposition",
    "ClosedOperationSubjectRecord",
    "AcceptedAccountItem",
    "OccupancyProofRecord",
    "AuthorizedNoOpDisposition",
    "MigrationAccountRecord",
    "ResolverBindingAccountRecord",
    "ResolverBindingAccountRecordIdentityStale",
    "capture_resolver_binding_account_record",
    "WriteReceiptAccountRecord",
    "ObservedWriteAuditAccountRecord",
    "LandedWriteAccountRecordIdentityStale",
    "capture_write_receipt_account_record",
    "capture_observed_write_audit_account_record",
    "MutationBoundaryProofAccountRecord",
    "FindingAccountProjection",
    "capture_finding_account_projection",
    "ImmutableIRStateSnapshot",
    "UnvalidatedTransitionAccountDraft",
    "build_transition_account_draft",
]
