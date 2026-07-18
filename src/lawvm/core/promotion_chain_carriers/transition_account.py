"""Closed 15-leaf expected-transition-account UNVALIDATED DRAFT SKELETON (sol permit
design 2026-07-16 §2.3/§3; readiness note ``subagent_tailchain_readiness_2026-07-17.md``
Step B).

⚠️ UNVALIDATED DRAFT — DO NOT CONSUME AS A CHECKED ACCOUNT. sol wave-review 2026-07-17b
 ruled the ten cross-category
invariants are DEFERRED here, so this builder does NOT prove the account is a total expected
account. It therefore emits the DRAFT schema ``lawvm.expected_transition_account_draft.v0``
(NOT the real ``lawvm.expected_transition_account.v1``) so dry-run v2 / permit v2 / VERIFIER_V0
structurally cannot bind it. A future validating builder will own the real v1 schema only
after it enforces every account-local invariant and returns no account on structural failure;
dry-run v2 separately owns cross-carrier compatibility with legacy predicted roots.

``UnvalidatedTransitionAccountDraft`` is an inert closed-shape precursor to the future
validated account that a later four-root ``ExecutionPermit`` v2 may bind. No permit binds
this draft. Its shape commits before/after state, every closed
operation subject, resolver binding, write receipt, observed write audit,
mutation-boundary proof, occupancy proof, migration event, finding, accepted
item, rejected item, residual, the coverage certificate, and every authorized
no-op — as a ``map_root`` over the exact closed 15-key vocabulary plus a
required ``__meta__`` key, so a missing/added/renamed category changes the
root rather than silently aliasing an empty category with an absent one.

EVIDENCE ONLY. ``authorizes_mutation`` is always ``False``: constructing this
account, however complete, grants no replay authority (sol §0 — "nothing
below permits the builder, dossier, dry-run, or permit constructor to
self-authorize"). This module is not imported by, and must not import, any
apply/replay/permit/mint code.

SKELETON SCOPE (this commit). This module builds:

  * the closed :class:`TransitionAccountLeafKind` enum (exactly the 15
    leaves of sol §3 lines 300-317);
  * the three genuinely-new nested records sol §2.3 names
    (:class:`OccupancyProofRecord`, :class:`AuthorizedNoOpDisposition`,
    :class:`MigrationAccountRecord`) plus the two account-side projections
    (:class:`ClosedOperationSubjectRecord`, :class:`AcceptedAccountItem`),
    each with its own recomputed leaf hash and no independent public schema
    (owned by ``SCHEMA_EXPECTED_TRANSITION_ACCOUNT``, sol §1 "no independent
    schema ID is to be minted for ... each transition-account leaf");
  * :class:`UnvalidatedTransitionAccountDraft` and
    :func:`build_transition_account_draft`,
    which assemble the closed, always-15-keys-present ``map_root`` from
    supplied typed inputs and validate each supplied record's OWN
    self-consistency (type, recomputed sub-identity, e.g. a
    :class:`~lawvm.core.resolver_binding.ResolverBinding`'s ``binding_id``).

NOT built here — the ten cross-category invariants sol §3 lines 343-354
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
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar

from lawvm.core.canonical_intent import (
    ExecutionContract,
    OccupancyPolicy,
)
from lawvm.core.filter_result import RejectedItem
from lawvm.core.mutation_boundary import TreePath, TreePaths
from lawvm.core.mutation_boundary_proof import MutationBoundaryProof
from lawvm.core.observation_registry import get_finding_spec
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.occupancy import (
    OccupancyAction,
    OccupancyTransition,
    SlotIdentity,
    SlotState,
)
from lawvm.core.phase_result import Finding
from lawvm.core.provenance import MigrationEvent
from lawvm.core.resolver_binding import ResolverBinding, binding_id_for
from lawvm.core.stage_result import EMPTY_COVERAGE, CoverageCertificate
from lawvm.core.totalization import NoopIdempotent
from lawvm.core.write_receipt import WriteReceipt
from lawvm.substrate.roots import leaf_hash, map_root, seq_root, set_root

from .commitments import TransitionContextDescriptor
from .execution_subject import ExecutionSubjectDescriptor, closed_address_projection
from .hashing import (
    JsonValue,
    _normalize_required,
    _require_enum,
    _require_hash,
    detail_commitment,
)
from .types import ProofCheckStatus, PromotionResidual

# ---------------------------------------------------------------------------
# Schema / domain constants — LOCAL to this file. Do NOT hoist into
# ``hashing.py`` here; the merge lane owns that consolidation (see the
# owning task brief). Naming mirrors the existing ``_DOMAIN_*`` convention in
# ``hashing.py`` so the eventual hoist is a pure move.
# ---------------------------------------------------------------------------

#: Public schema — DRAFT. sol wave-review 2026-07-17b (TA-01..05) ruled that emitting
#: the final ``lawvm.expected_transition_account.v1`` schema/root while the ten
#: cross-category invariants are DEFERRED is a false-completeness/laundering surface: a
#: consumer cannot distinguish a checked account from a checks-deferred one. Per sol's
#: required closure, this SKELETON emits an explicitly-unvalidated DRAFT schema that can
#: NEVER satisfy the permit contract. The FULL validating builder (which runs all ten
#: checks and returns no account on failure) will own the real
#: ``lawvm.expected_transition_account.v1``; dry-run v2 / permit v2 / VERIFIER_V0 must
#: require that v1 schema and reject this draft.
SCHEMA_EXPECTED_TRANSITION_ACCOUNT = "lawvm.expected_transition_account_draft.v0"

#: The ``map_root`` domain for the DRAFT account. Distinct from the future validated
#: ``promotion_expected_transition_account.v1`` domain so a draft root can never collide
#: with (be mistaken for) a validated account root over the same leaf material.
_DOMAIN_TRANSITION_ACCOUNT = "promotion_expected_transition_account_draft.v0"
_DOMAIN_TRANSITION_ACCOUNT_META = "promotion_expected_transition_account.meta"
_DOMAIN_TRANSITION_ACCOUNT_BEFORE_STATE = "promotion_expected_transition_account.before_state"
_DOMAIN_TRANSITION_ACCOUNT_AFTER_STATE = "promotion_expected_transition_account.after_state"
_DOMAIN_TRANSITION_ACCOUNT_COVERAGE = "promotion_expected_transition_account.coverage"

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
# ``SCHEMA_EXPECTED_TRANSITION_ACCOUNT`` (sol §1: "No independent schema ID
# is to be minted for ... each transition-account leaf").
_DOMAIN_OCCUPANCY_PROOF_RECORD = "promotion_occupancy_proof_record"
_DOMAIN_AUTHORIZED_NOOP_DISPOSITION = "promotion_authorized_noop_disposition"
_DOMAIN_MIGRATION_ACCOUNT_RECORD = "promotion_migration_account_record"
_DOMAIN_CLOSED_OPERATION_SUBJECT_RECORD = "promotion_closed_operation_subject_record"
_DOMAIN_ACCEPTED_ACCOUNT_ITEM = "promotion_accepted_account_item"


# ---------------------------------------------------------------------------
# The closed 15-leaf vocabulary (sol §3 lines 300-317, verbatim names/values)
# ---------------------------------------------------------------------------


class TransitionAccountLeafKind(StrEnum):
    """The exact closed 15-member leaf vocabulary of the expected-transition
    account (sol permit design 2026-07-16 §3). Every member here is a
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


#: The literal ``__meta__`` key alongside the 15 vocabulary keys (sol §3:
#: "The account root is a map_root(...) with exactly these fifteen keys plus a
#: required __meta__ key").
_META_KEY = "__meta__"


class DeferredCrossCategoryInvariant(StrEnum):
    """Typed marker for the ten sol §3 (lines 343-354) cross-category
    invariants this SKELETON's :func:`build_transition_account_draft` does NOT yet
    enforce.

    Full enforcement is GATED on the Step-A execution-subject member
    population inputs and the T3a dry-run's dynamic leaves (actual write
    receipts / observed audits / after-state) — see
    ``subagent_tailchain_readiness_2026-07-17.md`` Step B gap-list. This enum
    is a documentation/TODO marker only: nothing in this module reads it as a
    gate, and its presence must never be mistaken for the invariant itself
    being checked.
    """

    ALL_CATEGORIES_PRESENT_NO_EXTRA = "all_fifteen_categories_and_meta_present_no_extra_category"
    SUBJECT_CONTEXT_ROOTS_RECOMPUTE_EQUAL_META = (
        "subject_and_context_roots_recompute_and_equal_meta"
    )
    BEFORE_AFTER_ROOTS_MATCH_CONTEXT = (
        "before_root_equals_context_checkpoint_after_root_reproducible_tree_hash"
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


# ---------------------------------------------------------------------------
# Small canonical-projection helpers for REUSED existing carriers. Each
# enumerates every semantic field explicitly — no ``__dict__``/``repr``/
# ``getattr``-over-unknown-shape, per sol §2.3 "The builder accepts typed
# records only ... dynamic __dict__, repr, getattr, caller-provided leaf
# hashes, and projection-row IDs are forbidden."
# ---------------------------------------------------------------------------


def _path_pairs(path: TreePath | None) -> JsonValue:
    if path is None:
        return None
    return [[kind, label] for kind, label in path]


def _path_seq(paths: TreePaths) -> JsonValue:
    return [_path_pairs(path) for path in paths]


def _source_anchor_projection(anchor: object | None) -> JsonValue:
    if anchor is None:
        return None
    # ``WriteReceipt.source_anchor`` is a ``SourceAnchor | None``; its own
    # ``as_jsonable()`` is the existing stable projection (provenance.py),
    # reused rather than re-derived.
    as_jsonable = getattr(anchor, "as_jsonable", None)
    if as_jsonable is None:
        raise TypeError("source_anchor must be a SourceAnchor with as_jsonable()")
    return as_jsonable()


def _resolver_binding_leaf_hash(binding: ResolverBinding) -> str:
    if not isinstance(binding, ResolverBinding):
        raise TypeError("resolver_bindings entries must be ResolverBinding")
    # Structural self-consistency: the stored id must equal a live recompute
    # (sol §3 resolver_binding row: "recompute binding_id_for, then hash the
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
        "schema": SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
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
        "detail": dict(binding.detail),
    }
    return leaf_hash(_DOMAIN_RESOLVER_BINDING_ELEMENT, body)


def _write_receipt_leaf_hash(receipt: WriteReceipt, receipt_ordinal: int) -> str:
    if not isinstance(receipt, WriteReceipt):
        raise TypeError("write_receipts entries must be WriteReceipt")
    # ``receipt_ordinal`` is this receipt's position in the declared apply
    # order (sol §3 write_receipt row: "Each leaf includes member_ordinal and
    # receipt_ordinal, so two occurrence-distinct equal receipts do not
    # collapse."). True member correlation is one of the ten DEFERRED
    # cross-category invariants (see
    # ``DeferredCrossCategoryInvariant.CARDINALITY_ORDINAL_ALIGNED_WITH_SUBJECT``);
    # the sequence position alone already gives occurrence-distinctness.
    body: dict[str, JsonValue] = {
        "schema": SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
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
        "pre_hashes": dict(receipt.pre_hashes),
        "post_hashes": dict(receipt.post_hashes),
        "divergence_kind": (
            receipt.divergence_kind.value if receipt.divergence_kind is not None else None
        ),
        "source_anchor": _source_anchor_projection(receipt.source_anchor),
    }
    return leaf_hash(_DOMAIN_WRITE_RECEIPT_ELEMENT, body)


def _observed_write_audit_leaf_hash(audit: ObservedWriteAudit, audit_ordinal: int) -> str:
    if not isinstance(audit, ObservedWriteAudit):
        raise TypeError("observed_write_audits entries must be ObservedWriteAudit")
    body: dict[str, JsonValue] = {
        "schema": SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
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
    return leaf_hash(_DOMAIN_OBSERVED_WRITE_AUDIT_ELEMENT, body)


def _mutation_boundary_proof_leaf_hash(proof: MutationBoundaryProof) -> str:
    if not isinstance(proof, MutationBoundaryProof):
        raise TypeError("mutation_boundary_proofs entries must be MutationBoundaryProof")
    # Reuse the carrier's own full-field ``to_dict()`` rather than
    # re-deriving one, but swap the open ``detail: Mapping[str, Any]`` for a
    # domain-separated commitment so an unnormalized/non-canonical detail
    # value can never crash or silently fold `leaf_hash`'s canonical-JSON
    # guard (mirrors ``.hashing.detail_commitment``'s existing discipline).
    body: dict[str, JsonValue] = dict(proof.to_dict())
    body["detail"] = detail_commitment(_DOMAIN_MUTATION_BOUNDARY_PROOF_DETAIL, dict(proof.detail))
    body["schema"] = SCHEMA_EXPECTED_TRANSITION_ACCOUNT
    body["record"] = "mutation_boundary_proof"
    return leaf_hash(_DOMAIN_MUTATION_BOUNDARY_PROOF_ELEMENT, body)


def _finding_leaf_hash(finding: Finding) -> str:
    if not isinstance(finding, Finding):
        raise TypeError("findings entries must be Finding")
    spec = get_finding_spec(finding.kind)
    if spec is None:
        # sol §3 finding row: "Unknown/unregistered detail shape becomes a
        # blocking residual rather than open JSON at the account waist." This
        # skeleton fails loudly instead of auto-emitting that residual; wiring
        # the auto-residual behaviour is part of the deferred cross-category
        # work, not a silent accept.
        raise ValueError(
            f"Finding.kind {finding.kind!r} does not resolve in FINDING_REGISTRY; "
            "an unregistered kind must become a blocking residual, not an open "
            "account leaf (sol permit design 2026-07-16 §3)"
        )
    body: dict[str, JsonValue] = {
        "schema": SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
        "record": "finding",
        "kind": finding.kind,
        "role": finding.role,
        "stage": finding.stage,
        "source_statute": finding.source_statute,
        "blocking": finding.blocking,
        "detail_commitment": detail_commitment(_DOMAIN_FINDING_DETAIL, dict(finding.detail)),
        "registry_phase": spec.phase,
        "registry_family": spec.family,
        "registry_default_enforcement": spec.default_enforcement,
        "registry_owner": spec.owner,
        "registry_role": spec.role,
    }
    return leaf_hash(_DOMAIN_FINDING_ELEMENT, body)


def _coverage_certificate_leaf_hash(coverage: CoverageCertificate) -> str:
    if not isinstance(coverage, CoverageCertificate):
        raise TypeError("coverage must be CoverageCertificate")
    body: dict[str, JsonValue] = {
        "schema": SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
        "record": "coverage",
        "unit": coverage.unit,
        "total": coverage.total,
        "owned": coverage.owned,
        "benign": coverage.benign,
        "residual": coverage.residual,
        "violation": coverage.violation,
        "totality_claimed": coverage.totality_claimed,
    }
    return leaf_hash(_DOMAIN_TRANSITION_ACCOUNT_COVERAGE, body)


# ---------------------------------------------------------------------------
# Occupancy-contract sub-projections (canonical_intent.ExecutionContract and
# its nested OccupancyPolicy), for OccupancyProofRecord below.
# ---------------------------------------------------------------------------


def _occupancy_policy_dict(policy: OccupancyPolicy) -> dict[str, JsonValue]:
    return {
        "primary_expected_from": sorted(member.value for member in policy.primary_expected_from),
        "allowed_from": sorted(member.value for member in policy.allowed_from),
        "result": policy.result.value,
    }


def _execution_contract_dict(contract: ExecutionContract) -> dict[str, JsonValue]:
    return {
        "occupancy": _occupancy_policy_dict(contract.occupancy),
        "coverage": contract.coverage.value,
        "insert_order": contract.insert_order.value if contract.insert_order is not None else None,
        "placeholder": contract.placeholder.value if contract.placeholder is not None else None,
    }


def _slot_identity_dict(identity: SlotIdentity) -> dict[str, JsonValue]:
    return {
        "parent_path": list(identity.parent_path),
        "kind": identity.kind,
        "label": identity.label,
    }


def _slot_state_dict(state: SlotState) -> dict[str, JsonValue]:
    return {
        "identity": _slot_identity_dict(state.identity),
        "occupancy": state.occupancy.value,
        "last_modified_by": state.last_modified_by,
        "tombstone_text": state.tombstone_text,
    }


def _occupancy_transition_dict(transition: OccupancyTransition) -> dict[str, JsonValue]:
    return {
        "from_state": transition.from_state.value,
        "to_state": transition.to_state.value,
        "action": transition.action.value,
    }


def _migration_event_dict(event: MigrationEvent) -> dict[str, JsonValue]:
    # Deliberately does NOT touch ``event.witness`` (``object | None`` —
    # cannot cross this typed waist; sol §2.3: "must be normalized to that
    # source leaf by a named adapter or produces a blocking residual. It is
    # never serialized by repr or silently omitted."). The normalized witness
    # proxy is carried as :attr:`MigrationAccountRecord.source_witness_record_leaf_hash`
    # alongside this projection, not folded into it.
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


def _rejected_item_leaf_hash(rejected: RejectedItem) -> str:
    if not isinstance(rejected, RejectedItem):
        raise TypeError("rejected_items entries must be RejectedItem")
    item = rejected.item
    if not isinstance(item, ClosedOperationSubjectRecord):
        raise TypeError(
            "RejectedItem.item must be a ClosedOperationSubjectRecord in this "
            "v1 account waist"
        )
    body: dict[str, JsonValue] = {
        "schema": SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
        "record": "rejected_item",
        "item": item.to_canonical_dict(),
        "reason": rejected.reason,
        "reason_code": rejected.reason_code,
        "blocking": rejected.blocking,
    }
    return leaf_hash(_DOMAIN_REJECTED_ITEM_ELEMENT, body)


# ---------------------------------------------------------------------------
# The three genuinely-new nested records (sol §2.3) plus the two account-side
# projections. None mints an independent public schema; each is a closed
# nested projection owned by ``SCHEMA_EXPECTED_TRANSITION_ACCOUNT``.
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ClosedOperationSubjectRecord:
    """Account-side projection of an already-hashed execution-subject member.

    Not a new operation identity (sol §2.3): it cross-references the member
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
        object.__setattr__(
            self, "member_leaf_hash", _require_hash(self.member_leaf_hash, "member_leaf_hash")
        )
        for field_name in (
            "candidate_claim_id",
            "candidate_id",
            "op_id_trace",
            "resolver_binding_id",
        ):
            object.__setattr__(
                self, field_name, _normalize_required(getattr(self, field_name), field_name)
            )
        object.__setattr__(
            self,
            "closed_operation_subject_leaf_hash",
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

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **self._identity_body(),
            "closed_operation_subject_leaf_hash": self.closed_operation_subject_leaf_hash,
        }


@dataclass(frozen=True, slots=True)
class AcceptedAccountItem:
    """Small account projection binding an accepted member to its subject hash.

    No standalone schema/ID is minted (sol §2.3).
    """

    member_ordinal: int
    subject_leaf_hash: str
    accepted_account_item_leaf_hash: str = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.member_ordinal, int) or isinstance(self.member_ordinal, bool):
            raise TypeError("member_ordinal must be an int")
        if self.member_ordinal < 0:
            raise ValueError("member_ordinal must be non-negative")
        object.__setattr__(
            self, "subject_leaf_hash", _require_hash(self.subject_leaf_hash, "subject_leaf_hash")
        )
        object.__setattr__(
            self,
            "accepted_account_item_leaf_hash",
            leaf_hash(_DOMAIN_ACCEPTED_ACCOUNT_ITEM, self._identity_body()),
        )

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
            "record": "accepted_account_item",
            "member_ordinal": self.member_ordinal,
            "subject_leaf_hash": self.subject_leaf_hash,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **self._identity_body(),
            "accepted_account_item_leaf_hash": self.accepted_account_item_leaf_hash,
        }


@dataclass(frozen=True, slots=True)
class OccupancyProofRecord:
    """Per-member occupancy proof (sol §2.3). Non-applicable is an explicit
    typed disposition, never absence (sol §3 occupancy_proof row)."""

    member_ordinal: int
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
        object.__setattr__(
            self, "reason_code", _normalize_required(self.reason_code, "reason_code")
        )
        object.__setattr__(
            self,
            "occupancy_proof_leaf_hash",
            leaf_hash(_DOMAIN_OCCUPANCY_PROOF_RECORD, self._identity_body()),
        )

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
            "record": "occupancy_proof_record",
            "member_ordinal": self.member_ordinal,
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

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._identity_body(), "occupancy_proof_leaf_hash": self.occupancy_proof_leaf_hash}


@dataclass(frozen=True, slots=True)
class AuthorizedNoOpDisposition:
    """Wraps a bare ``NoopIdempotent`` code with the proof/subject bindings
    sol §2.3 requires: "a bare no-op code is not execution authorization."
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
        object.__setattr__(
            self, "subject_leaf_hash", _require_hash(self.subject_leaf_hash, "subject_leaf_hash")
        )
        if not isinstance(self.noop, NoopIdempotent):
            raise TypeError("noop must be NoopIdempotent")
        for field_name in (
            "authorization_rule_id",
            "resolver_binding_id",
            "mutation_boundary_proof_id",
            "occupancy_reason_code",
        ):
            object.__setattr__(
                self, field_name, _normalize_required(getattr(self, field_name), field_name)
            )
        object.__setattr__(
            self,
            "authorized_noop_leaf_hash",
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

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._identity_body(), "authorized_noop_leaf_hash": self.authorized_noop_leaf_hash}


@dataclass(frozen=True, slots=True)
class MigrationAccountRecord:
    """Wraps a ``MigrationEvent`` with its normalized source-witness leaf.

    Needed because ``MigrationEvent.witness`` is ``object | None`` and
    therefore cannot cross the account waist as a semantic carrier (sol
    §2.3); the caller must normalize a non-``None`` legacy witness to a
    source-witness-set leaf (or produce a blocking residual) before handing
    it here — this record never touches ``event.witness`` itself.
    """

    event: MigrationEvent
    source_witness_record_leaf_hash: str
    migration_account_leaf_hash: str = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.event, MigrationEvent):
            raise TypeError("MigrationAccountRecord.event must be a MigrationEvent")
        object.__setattr__(
            self,
            "source_witness_record_leaf_hash",
            _require_hash(
                self.source_witness_record_leaf_hash, "source_witness_record_leaf_hash"
            ),
        )
        object.__setattr__(
            self,
            "migration_account_leaf_hash",
            leaf_hash(_DOMAIN_MIGRATION_ACCOUNT_RECORD, self._identity_body()),
        )

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
            "record": "migration_account_record",
            "event": _migration_event_dict(self.event),
            "source_witness_record_leaf_hash": self.source_witness_record_leaf_hash,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **self._identity_body(),
            "migration_account_leaf_hash": self.migration_account_leaf_hash,
        }


def _typed_tuple(values: Sequence[object], expected_type: type, field_name: str) -> tuple:
    materialized = tuple(values)
    for index, value in enumerate(materialized):
        if not isinstance(value, expected_type):
            raise TypeError(f"{field_name}[{index}] must be {expected_type.__name__}")
    return materialized


# ---------------------------------------------------------------------------
# UnvalidatedTransitionAccountDraft
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class UnvalidatedTransitionAccountDraft:
    """Unvalidated closed-shape draft (sol permit design 2026-07-16 §2.3).

    EVIDENCE ONLY — ``authorizes_mutation`` is always ``False``. The identical
    shape/builder is used for both the dry-run's EXPECTED account and a later
    provisional-ACTUAL account; there is no expected/actual discriminator in
    the root (sol §3: "equivalent accounts must hash identically").

    See the module docstring and :data:`DeferredCrossCategoryInvariant` for
    exactly what this SKELETON does not yet cross-check.
    """

    execution_subject: ExecutionSubjectDescriptor
    transition_context: TransitionContextDescriptor
    before_state_root: str
    after_state_root: str
    closed_operation_subjects: tuple[ClosedOperationSubjectRecord, ...]
    resolver_bindings: tuple[ResolverBinding, ...]
    write_receipts: tuple[WriteReceipt, ...]
    observed_write_audits: tuple[ObservedWriteAudit, ...]
    mutation_boundary_proofs: tuple[MutationBoundaryProof, ...]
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
    # (candidate.py): mere construction never grants replay authority (sol §0).
    authorizes_mutation = False
    schema: ClassVar[str] = SCHEMA_EXPECTED_TRANSITION_ACCOUNT

    def __post_init__(self) -> None:
        if not isinstance(self.execution_subject, ExecutionSubjectDescriptor):
            raise TypeError("execution_subject must be ExecutionSubjectDescriptor")
        if not isinstance(self.transition_context, TransitionContextDescriptor):
            raise TypeError("transition_context must be TransitionContextDescriptor")
        object.__setattr__(
            self, "before_state_root", _require_hash(self.before_state_root, "before_state_root")
        )
        object.__setattr__(
            self, "after_state_root", _require_hash(self.after_state_root, "after_state_root")
        )
        object.__setattr__(
            self,
            "closed_operation_subjects",
            _typed_tuple(
                self.closed_operation_subjects,
                ClosedOperationSubjectRecord,
                "closed_operation_subjects",
            ),
        )
        object.__setattr__(
            self,
            "resolver_bindings",
            _typed_tuple(self.resolver_bindings, ResolverBinding, "resolver_bindings"),
        )
        object.__setattr__(
            self,
            "write_receipts",
            _typed_tuple(self.write_receipts, WriteReceipt, "write_receipts"),
        )
        object.__setattr__(
            self,
            "observed_write_audits",
            _typed_tuple(
                self.observed_write_audits, ObservedWriteAudit, "observed_write_audits"
            ),
        )
        object.__setattr__(
            self,
            "mutation_boundary_proofs",
            _typed_tuple(
                self.mutation_boundary_proofs, MutationBoundaryProof, "mutation_boundary_proofs"
            ),
        )
        object.__setattr__(
            self,
            "occupancy_proofs",
            _typed_tuple(self.occupancy_proofs, OccupancyProofRecord, "occupancy_proofs"),
        )
        object.__setattr__(
            self, "migrations", _typed_tuple(self.migrations, MigrationAccountRecord, "migrations")
        )
        object.__setattr__(self, "findings", _typed_tuple(self.findings, Finding, "findings"))
        object.__setattr__(
            self,
            "accepted_items",
            _typed_tuple(self.accepted_items, AcceptedAccountItem, "accepted_items"),
        )
        object.__setattr__(
            self,
            "rejected_items",
            _typed_tuple(self.rejected_items, RejectedItem, "rejected_items"),
        )
        object.__setattr__(
            self, "residuals", _typed_tuple(self.residuals, PromotionResidual, "residuals")
        )
        if not isinstance(self.coverage, CoverageCertificate):
            raise TypeError("coverage must be CoverageCertificate")
        object.__setattr__(
            self,
            "authorized_noops",
            _typed_tuple(self.authorized_noops, AuthorizedNoOpDisposition, "authorized_noops"),
        )
        object.__setattr__(self, "expected_transition_account_root", self._compute_root())

    def _leaves(self) -> dict[str, str]:
        before_state_leaf = leaf_hash(
            _DOMAIN_TRANSITION_ACCOUNT_BEFORE_STATE,
            {
                "schema": SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
                "record": "before_state",
                "before_state_root": self.before_state_root,
            },
        )
        after_state_leaf = leaf_hash(
            _DOMAIN_TRANSITION_ACCOUNT_AFTER_STATE,
            {
                "schema": SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
                "record": "after_state",
                "after_state_root": self.after_state_root,
            },
        )
        closed_operation_subject_root = seq_root(
            _DOMAIN_CLOSED_OPERATION_SUBJECT_SEQ,
            [record.closed_operation_subject_leaf_hash for record in self.closed_operation_subjects],
        )
        resolver_binding_root = seq_root(
            _DOMAIN_RESOLVER_BINDING_SEQ,
            [_resolver_binding_leaf_hash(binding) for binding in self.resolver_bindings],
        )
        write_receipt_root = seq_root(
            _DOMAIN_WRITE_RECEIPT_SEQ,
            [
                _write_receipt_leaf_hash(receipt, ordinal)
                for ordinal, receipt in enumerate(self.write_receipts)
            ],
        )
        observed_write_audit_root = seq_root(
            _DOMAIN_OBSERVED_WRITE_AUDIT_SEQ,
            [
                _observed_write_audit_leaf_hash(audit, ordinal)
                for ordinal, audit in enumerate(self.observed_write_audits)
            ],
        )
        mutation_boundary_proof_root = seq_root(
            _DOMAIN_MUTATION_BOUNDARY_PROOF_SEQ,
            [_mutation_boundary_proof_leaf_hash(proof) for proof in self.mutation_boundary_proofs],
        )
        occupancy_proof_root = seq_root(
            _DOMAIN_OCCUPANCY_PROOF_SEQ,
            [record.occupancy_proof_leaf_hash for record in self.occupancy_proofs],
        )
        migration_lineage_event_root = seq_root(
            _DOMAIN_MIGRATION_LINEAGE_EVENT_SEQ,
            [record.migration_account_leaf_hash for record in self.migrations],
        )
        finding_root = set_root(
            _DOMAIN_FINDING_SET,
            [_finding_leaf_hash(finding) for finding in self.findings],
        )
        accepted_item_root = seq_root(
            _DOMAIN_ACCEPTED_ITEM_SEQ,
            [record.accepted_account_item_leaf_hash for record in self.accepted_items],
        )
        rejected_item_root = set_root(
            _DOMAIN_REJECTED_ITEM_SET,
            [_rejected_item_leaf_hash(rejected) for rejected in self.rejected_items],
        )
        residual_item_root = set_root(
            _DOMAIN_RESIDUAL_ITEM_SET,
            [residual.recompute_id() for residual in self.residuals],
        )
        coverage_leaf = _coverage_certificate_leaf_hash(self.coverage)
        authorized_noop_disposition_root = seq_root(
            _DOMAIN_AUTHORIZED_NOOP_DISPOSITION_SEQ,
            [record.authorized_noop_leaf_hash for record in self.authorized_noops],
        )

        meta_leaf = leaf_hash(
            _DOMAIN_TRANSITION_ACCOUNT_META,
            {
                "schema": SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
                "record": _META_KEY,
                "leaf_vocabulary": [kind.value for kind in TransitionAccountLeafKind],
                "execution_subject_root": self.execution_subject.recompute_root(),
                "transition_context_root": self.transition_context.recompute_root(),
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
        present (sol §3), so a tamper that adds, removes, or renames a
        category — not just one that mutates a leaf value — changes this
        root.
        """

        return self._compute_root()

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._leaves(), "expected_transition_account_root": self.expected_transition_account_root}


def build_transition_account_draft(
    *,
    execution_subject: ExecutionSubjectDescriptor,
    transition_context: TransitionContextDescriptor,
    before_state_root: str,
    after_state_root: str,
    closed_operation_subjects: Sequence[ClosedOperationSubjectRecord] = (),
    resolver_bindings: Sequence[ResolverBinding] = (),
    write_receipts: Sequence[WriteReceipt] = (),
    observed_write_audits: Sequence[ObservedWriteAudit] = (),
    mutation_boundary_proofs: Sequence[MutationBoundaryProof] = (),
    occupancy_proofs: Sequence[OccupancyProofRecord] = (),
    migrations: Sequence[MigrationAccountRecord] = (),
    findings: Sequence[Finding] = (),
    accepted_items: Sequence[AcceptedAccountItem] = (),
    rejected_items: Sequence[RejectedItem] = (),
    residuals: Sequence[PromotionResidual] = (),
    coverage: CoverageCertificate = EMPTY_COVERAGE,
    authorized_noops: Sequence[AuthorizedNoOpDisposition] = (),
) -> UnvalidatedTransitionAccountDraft:
    """SKELETON builder (sol §3; readiness note Step B).

    Assembles the closed, always-15-keys-plus-``__meta__``-present
    ``map_root`` from supplied typed inputs, and validates each supplied
    record's OWN self-consistency (type; e.g. a
    :class:`~lawvm.core.resolver_binding.ResolverBinding`'s ``binding_id``
    recompute). The SAME builder is used for both the dry-run's EXPECTED
    account and a later provisional-ACTUAL account — there is no expected/
    actual discriminator in the shape or the root.

    NOT enforced here — the ten cross-category invariants of sol §3 lines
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
        before_state_root=before_state_root,
        after_state_root=after_state_root,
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


__all__ = [
    "SCHEMA_EXPECTED_TRANSITION_ACCOUNT",
    "TransitionAccountLeafKind",
    "DeferredCrossCategoryInvariant",
    "ClosedOperationSubjectRecord",
    "AcceptedAccountItem",
    "OccupancyProofRecord",
    "AuthorizedNoOpDisposition",
    "MigrationAccountRecord",
    "UnvalidatedTransitionAccountDraft",
    "build_transition_account_draft",
]
