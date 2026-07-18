"""Pins for the closed 15-leaf expected-transition-account SKELETON
(sol permit design 2026-07-16 §2.3/§3; readiness note
``subagent_tailchain_readiness_2026-07-17.md`` Step B).

These tests cover exactly the SKELETON surface this commit builds: the closed
enum, the new nested records' recomputed leaf hashes, the account's
deterministic root + every-key-present ``map_root``, and that nothing here
reads as replay authority. They do NOT exercise the ten cross-category
invariants sol §3 lines 343-354 require — those are explicitly deferred (see
``DeferredCrossCategoryInvariant`` in the module under test) pending Step-A
execution-subject member-population inputs and the T3a dry-run's dynamic
leaves.
"""

from __future__ import annotations

import pytest

from lawvm.core.promotion_chain_carriers import transition_account as transition_account_module
from lawvm.core.canonical_intent import ExecutionContract, OccupancyPolicy
from lawvm.core.filter_result import RejectedItem
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.occupancy import (
    OccupancyAction,
    OccupancyClass,
    OccupancyTransition,
    SlotIdentity,
    SlotState,
)
from lawvm.core.phase_result import Finding
from lawvm.core.provenance import MigrationEvent
from lawvm.core.resolver_binding import ResolverBinding
from lawvm.core.stage_result import CoverageCertificate
from lawvm.core.totalization import NoopIdempotent
from lawvm.core.write_receipt import WriteReceipt
from lawvm.core.ir import LegalAddress

from lawvm.core.promotion_chain_carriers.candidate import CandidateClaim
from lawvm.core.promotion_chain_carriers.commitments import (
    PinnedCheckpoint,
    TransitionContextDescriptor,
)
from lawvm.core.promotion_chain_carriers.execution_subject import (
    ExecutionSubjectDescriptor,
    ExecutionSubjectMember,
    SubjectKind,
    applicability_extent_commitment,
    elaborated_payload_commitment,
)
from lawvm.core.promotion_chain_carriers.hashing import canonical_json_hash
from lawvm.core.promotion_chain_carriers.types import (
    EffectiveTimeScope,
    PayloadMaterialityKind,
    ProofCheckStatus,
    PromotionResidual,
)
from lawvm.core.promotion_chain_carriers.transition_account import (
    SCHEMA_EXPECTED_TRANSITION_ACCOUNT,
    AcceptedAccountItem,
    AuthorizedNoOpDisposition,
    ClosedOperationSubjectRecord,
    DeferredCrossCategoryInvariant,
    UnvalidatedTransitionAccountDraft,
    MigrationAccountRecord,
    OccupancyProofRecord,
    TransitionAccountLeafKind,
    build_transition_account_draft,
)
from lawvm.substrate.selection import SelectionProfile

_ROOT = "sha256:" + "aa" * 32
_ROOT_B = "sha256:" + "dd" * 32
_FINGERPRINT = "sha256:" + "bb" * 32
_MEMBER_LEAF = "sha256:" + "cc" * 32


def _hash(label: str) -> str:
    return canonical_json_hash({"fixture": label})


def _profile() -> SelectionProfile:
    return SelectionProfile(
        profile_id="lawvm.selection.in_force.v1",
        effect_date_axis="effective",
        account_axis="in_force",
        branch_axis="main",
        scope_policy="explicit_then_confidence",
        contingency_policy="block_unknown",
        retroactivity_policy="honour_relates_back",
        ultra_activity_policy="none",
    )


def _checkpoint() -> PinnedCheckpoint:
    return PinnedCheckpoint(
        work_id="fi:act:301/2004", as_of="2020-01-01", before_state_root=_ROOT, node_count=12
    )


def _context() -> TransitionContextDescriptor:
    return TransitionContextDescriptor(
        checkpoint=_checkpoint(),
        deterministic_runner_id="lawvm.apply.v1",
        apply_code_id="code:abc",
        schema_ids=("lawvm.transition_context.v1",),
        policy_id="fi.strict.v1",
        profile_id="lawvm.selection.in_force.v1",
        policy_profile_fingerprint=_FINGERPRINT,
        checker_id="lawvm.checker.v0",
        temporal_selection_profile=_profile(),
    )


def _closed_op() -> dict:
    return {
        "projection_schema": {
            "adapter_id": "fi.execution_subject_adapter",
            "adapter_version": "v0",
            "read_set_manifest_id": "fi.read_set.v0",
        },
        "operation_identity": {"op_id": "op:fi:1"},
        "execution_action": {"action": "set_subtree"},
        "resolved_target": {
            "address": {
                "path": [["section", "1"]],
                "special": None,
                "ordinals": [],
                "root": None,
            },
            "target_unit_kind": "section",
            "effective_special_mode": None,
        },
        "resolved_relocation": {"destination_address": None, "move_destination": None},
        "routing_intent": {
            "kind": "Replace",
            "target_family": "node",
            "target_leaf_kind": "section",
            "target_facet": None,
            "relabel_source": None,
            "relabel_destination": None,
            "move_source": None,
            "move_destination_parent": None,
        },
        "elaboration_bundle": {
            "payload_materiality_kind": "payload",
            "primary_ir": {"kind": "section", "label": "1", "text": "x", "attrs": {}, "children": []},
            "cross_ir": None,
            "assigned_subsection_ir": None,
            "selected_slot_ir": None,
            "sparse_slot_bindings": [],
            "payload_completeness": None,
        },
        "source_execution_slice": {
            "source_statute": "1234/2020",
            "enacted": "2020-01-01",
            "effective": "2020-02-01",
            "expires": None,
            "source_anchor": None,
            "descendant_scope_result": None,
        },
        "scope_confidence": None,
        "execution_provenance": {"variant": "Parsed", "grammar_rule_id": "R1"},
        "applicability": [],
    }


def _claim(closed: dict, *, candidate_id: str = "candidate:fi:1") -> CandidateClaim:
    return CandidateClaim(
        source_witness_set_id=_hash("source-witness-set"),
        candidate_set_hash=_hash("candidate-set"),
        candidate_id=candidate_id,
        action_family="replace",
        target_address=(("section", "1"),),
        target_region=("section:1",),
        payload_materiality_kind=PayloadMaterialityKind.PAYLOAD,
        payload_materiality_commitment=elaborated_payload_commitment(closed["elaboration_bundle"]),
        effective_time_scope=EffectiveTimeScope(valid_from="2026-01-01"),
        extent_commitment=applicability_extent_commitment(closed["applicability"]),
        branch_id="actual",
        authority_regime="enacted",
        jurisdiction="fi",
        parser_lineage_id="parser:fi:v1",
        elaborator_lineage_id="elaborator:fi:v1",
        lowerer_lineage_id="lowerer:fi:v1",
    )


_RESOLVER_BINDING_ID = "rb:" + "a" * 24


def _member(ordinal: int = 0) -> ExecutionSubjectMember:
    closed = _closed_op()
    return ExecutionSubjectMember(
        member_ordinal=ordinal,
        candidate_claim=_claim(closed),
        resolver_binding_id=_RESOLVER_BINDING_ID,
        closed_executable_operation=closed,
    )


def _subject() -> ExecutionSubjectDescriptor:
    return ExecutionSubjectDescriptor(kind=SubjectKind.SINGLE, members=(_member(),))


def _closed_operation_subject_record(member: ExecutionSubjectMember, claim: CandidateClaim) -> ClosedOperationSubjectRecord:
    return ClosedOperationSubjectRecord(
        member_ordinal=member.member_ordinal,
        member_leaf_hash=member.member_leaf_hash,
        candidate_claim_id=claim.candidate_claim_id,
        candidate_id=claim.candidate_id,
        op_id_trace="op:fi:1",
        resolver_binding_id=_RESOLVER_BINDING_ID,
    )


def _account(**overrides) -> UnvalidatedTransitionAccountDraft:
    defaults: dict = dict(
        execution_subject=_subject(),
        transition_context=_context(),
        before_state_root=_ROOT,
        after_state_root=_ROOT,
    )
    defaults.update(overrides)
    return build_transition_account_draft(**defaults)


# --------------------------------------------------------------------------- enum


def test_leaf_kind_is_exactly_the_closed_15() -> None:
    values = [member.value for member in TransitionAccountLeafKind]
    assert values == [
        "before_state",
        "after_state",
        "closed_operation_subject",
        "resolver_binding",
        "write_receipt",
        "observed_write_audit",
        "mutation_boundary_proof",
        "occupancy_proof",
        "migration_lineage_event",
        "finding",
        "accepted_item",
        "rejected_item",
        "residual_item",
        "coverage",
        "authorized_noop_disposition",
    ]
    assert len(values) == 15


def test_deferred_invariant_marker_names_exactly_ten() -> None:
    assert len(list(DeferredCrossCategoryInvariant)) == 10


def test_draft_has_no_validated_account_public_name() -> None:
    assert UnvalidatedTransitionAccountDraft.schema.endswith("_draft.v0")
    assert not hasattr(transition_account_module, "ExpectedTransitionAccount")
    assert not hasattr(transition_account_module, "build_transition_account")


# --------------------------------------------------------------------- account root


def test_account_root_is_deterministic_and_recomputes() -> None:
    a = _account()
    b = _account()
    assert a.expected_transition_account_root.startswith("sha256:")
    assert a.expected_transition_account_root == b.expected_transition_account_root
    assert a.recompute_root() == a.expected_transition_account_root


def test_account_authorizes_nothing() -> None:
    account = _account()
    assert account.authorizes_mutation is False
    assert account.schema == SCHEMA_EXPECTED_TRANSITION_ACCOUNT


def test_every_vocabulary_key_present_even_when_empty() -> None:
    account = _account()
    body = account.to_canonical_dict()
    for kind in TransitionAccountLeafKind:
        assert kind.value in body, f"missing leaf key {kind.value!r}"
    assert "__meta__" in body
    # 15 vocabulary keys + __meta__ + the root itself.
    assert len(body) == 17


def test_before_state_root_change_changes_account_root() -> None:
    base = _account()
    changed = _account(after_state_root=_ROOT_B)
    assert base.expected_transition_account_root != changed.expected_transition_account_root


def test_execution_subject_change_changes_account_root() -> None:
    base = _account()
    other_subject = ExecutionSubjectDescriptor(kind=SubjectKind.SINGLE, members=(_member(ordinal=0),))
    # Same shape, but a different candidate_id changes the member leaf and
    # therefore the __meta__ execution_subject_root.
    member = ExecutionSubjectMember(
        member_ordinal=0,
        candidate_claim=_claim(_closed_op(), candidate_id="candidate:fi:2"),
        resolver_binding_id=_RESOLVER_BINDING_ID,
        closed_executable_operation=_closed_op(),
    )
    changed_subject = ExecutionSubjectDescriptor(kind=SubjectKind.SINGLE, members=(member,))
    changed = _account(execution_subject=changed_subject)
    assert base.expected_transition_account_root != changed.expected_transition_account_root
    assert other_subject.execution_subject_root == base.execution_subject.execution_subject_root


def test_adding_a_closed_operation_subject_changes_root() -> None:
    base = _account()
    member = _subject().members[0]
    claim = member.candidate_claim
    record = _closed_operation_subject_record(member, claim)
    changed = _account(closed_operation_subjects=(record,))
    assert base.expected_transition_account_root != changed.expected_transition_account_root


def test_typed_inputs_only_rejects_wrong_type() -> None:
    with pytest.raises(TypeError):
        _account(resolver_bindings=("not-a-resolver-binding",))
    with pytest.raises(TypeError):
        _account(coverage="not-a-coverage-certificate")


# ---------------------------------------------------------- nested record leaf hashes


def test_closed_operation_subject_record_leaf_hash_deterministic_and_tamper_evident() -> None:
    member = _subject().members[0]
    claim = member.candidate_claim
    a = _closed_operation_subject_record(member, claim)
    b = _closed_operation_subject_record(member, claim)
    assert a.closed_operation_subject_leaf_hash == b.closed_operation_subject_leaf_hash
    tampered = ClosedOperationSubjectRecord(
        member_ordinal=1,
        member_leaf_hash=member.member_leaf_hash,
        candidate_claim_id=claim.candidate_claim_id,
        candidate_id=claim.candidate_id,
        op_id_trace="op:fi:1",
        resolver_binding_id=_RESOLVER_BINDING_ID,
    )
    assert tampered.closed_operation_subject_leaf_hash != a.closed_operation_subject_leaf_hash


def test_accepted_account_item_leaf_hash_deterministic_and_tamper_evident() -> None:
    a = AcceptedAccountItem(member_ordinal=0, subject_leaf_hash=_MEMBER_LEAF)
    b = AcceptedAccountItem(member_ordinal=0, subject_leaf_hash=_MEMBER_LEAF)
    assert a.accepted_account_item_leaf_hash == b.accepted_account_item_leaf_hash
    other = AcceptedAccountItem(member_ordinal=1, subject_leaf_hash=_MEMBER_LEAF)
    assert other.accepted_account_item_leaf_hash != a.accepted_account_item_leaf_hash


def _occupancy_proof_record(**overrides) -> OccupancyProofRecord:
    defaults: dict = dict(
        member_ordinal=0,
        slot_identity=SlotIdentity(parent_path=(), kind="section", label="1"),
        observed_before=SlotState(
            identity=SlotIdentity(parent_path=(), kind="section", label="1"),
            occupancy=OccupancyClass.SUBSTANTIVE,
        ),
        intended_action=OccupancyAction.REPLACE,
        contract=ExecutionContract(
            occupancy=OccupancyPolicy(
                primary_expected_from=frozenset({OccupancyClass.SUBSTANTIVE}),
                allowed_from=frozenset({OccupancyClass.SUBSTANTIVE}),
                result=OccupancyClass.SUBSTANTIVE,
            )
        ),
        validated_transition=OccupancyTransition(
            from_state=OccupancyClass.SUBSTANTIVE,
            to_state=OccupancyClass.SUBSTANTIVE,
            action=OccupancyAction.REPLACE,
        ),
        disposition=ProofCheckStatus.CLEAN,
        reason_code="occupancy_ok",
    )
    defaults.update(overrides)
    return OccupancyProofRecord(**defaults)


def test_occupancy_proof_record_leaf_hash_deterministic_and_tamper_evident() -> None:
    a = _occupancy_proof_record()
    b = _occupancy_proof_record()
    assert a.occupancy_proof_leaf_hash == b.occupancy_proof_leaf_hash
    tampered = _occupancy_proof_record(reason_code="other_reason")
    assert tampered.occupancy_proof_leaf_hash != a.occupancy_proof_leaf_hash
    no_transition = _occupancy_proof_record(validated_transition=None)
    assert no_transition.occupancy_proof_leaf_hash != a.occupancy_proof_leaf_hash


def _authorized_noop(**overrides) -> AuthorizedNoOpDisposition:
    defaults: dict = dict(
        member_ordinal=0,
        subject_leaf_hash=_MEMBER_LEAF,
        noop=NoopIdempotent(code="repeal_already_tombstoned_noop"),
        authorization_rule_id="rule:noop:1",
        resolver_binding_id=_RESOLVER_BINDING_ID,
        mutation_boundary_proof_id="proof:1",
        occupancy_reason_code="already_tombstoned",
    )
    defaults.update(overrides)
    return AuthorizedNoOpDisposition(**defaults)


def test_authorized_noop_disposition_leaf_hash_deterministic_and_tamper_evident() -> None:
    a = _authorized_noop()
    b = _authorized_noop()
    assert a.authorized_noop_leaf_hash == b.authorized_noop_leaf_hash
    tampered = _authorized_noop(occupancy_reason_code="different_reason")
    assert tampered.authorized_noop_leaf_hash != a.authorized_noop_leaf_hash


def test_authorized_noop_requires_noop_idempotent_type() -> None:
    with pytest.raises(TypeError):
        _authorized_noop(noop="not-a-noop")


def _migration_account_record(**overrides) -> MigrationAccountRecord:
    event = MigrationEvent(
        event_id="mig:1",
        kind="renumber",
        from_address=LegalAddress(path=(("section", "1"),)),
        to_address=LegalAddress(path=(("section", "2"),)),
        effective="2020-01-01",
        source_statute="1234/2020",
    )
    defaults: dict = dict(event=event, source_witness_record_leaf_hash=_MEMBER_LEAF)
    defaults.update(overrides)
    return MigrationAccountRecord(**defaults)


def test_migration_account_record_leaf_hash_deterministic_and_tamper_evident() -> None:
    a = _migration_account_record()
    b = _migration_account_record()
    assert a.migration_account_leaf_hash == b.migration_account_leaf_hash
    tampered = _migration_account_record(source_witness_record_leaf_hash=_ROOT_B)
    assert tampered.migration_account_leaf_hash != a.migration_account_leaf_hash


def test_migration_account_record_rejects_non_migration_event() -> None:
    with pytest.raises(TypeError):
        MigrationAccountRecord(event="not-an-event", source_witness_record_leaf_hash=_MEMBER_LEAF)  # ty: ignore[invalid-argument-type]


# ------------------------------------------------------------ reused-carrier leaves


def test_resolver_binding_recompute_mismatch_rejected() -> None:
    tampered = ResolverBinding(
        binding_id="rb:" + "0" * 24,  # deliberately not the content-derived id
        op_label="14 a §",
        target_text="14 a §",
        target_path=(("section", "14a"),),
        binding_status="resolved",
        policy_id="fi.default.v1",
        rung_id="scoped_find",
    )
    with pytest.raises(ValueError):
        _account(resolver_bindings=(tampered,))


def test_finding_with_unregistered_kind_is_rejected_loudly() -> None:
    # ``Finding`` itself already gates on the governed registry at
    # construction (``validate_finding_projection``); the account builder's
    # own ``get_finding_spec`` check is defense-in-depth for a Finding that
    # somehow reaches the account with a kind the registry no longer knows
    # (e.g. a registry entry retired after the Finding was constructed).
    with pytest.raises(ValueError):
        Finding(kind="NOT.A.REGISTERED.KIND", role="observation", stage="test", detail={})


def test_finding_with_registered_kind_included() -> None:
    from lawvm.core.observation_registry import FINDING_REGISTRY

    registered_code = next(iter(FINDING_REGISTRY))
    spec = FINDING_REGISTRY[registered_code]
    finding = Finding(kind=registered_code, role=spec.role, stage="test", detail={})  # ty: ignore[invalid-argument-type]
    account = _account(findings=(finding,))
    assert account.expected_transition_account_root != _account().expected_transition_account_root


def test_write_receipt_and_observed_audit_ordinal_distinguishes_equal_content() -> None:
    receipt = WriteReceipt(
        op_id="op:1",
        helper="apply_resolved_op",
        action="replace",
        bound_target_path=(("section", "1"),),
        landed_primary_path=(("section", "1"),),
    )
    single = _account(write_receipts=(receipt,))
    doubled = _account(write_receipts=(receipt, receipt))
    assert single.expected_transition_account_root != doubled.expected_transition_account_root


def test_rejected_item_requires_closed_operation_subject_record_item() -> None:
    with pytest.raises(TypeError):
        _account(rejected_items=(RejectedItem(item="not-a-record", reason="bad"),))


def test_residual_included_in_root() -> None:
    residual = PromotionResidual(code="test.residual", blocking=False, open=True)
    base = _account()
    changed = _account(residuals=(residual,))
    assert base.expected_transition_account_root != changed.expected_transition_account_root


def test_coverage_included_in_root() -> None:
    base = _account()
    changed = _account(coverage=CoverageCertificate(unit="ops", total=1, owned=1))
    assert base.expected_transition_account_root != changed.expected_transition_account_root


def test_observed_write_audit_recomputed() -> None:
    audit = ObservedWriteAudit(
        op_id="op:1",
        observed_changed_paths=((("section", "1"),),),
        receipt_declared_paths=((("section", "1"),),),
        undeclared_paths=(),
        unobserved_declared_paths=(),
        audit_status="clean",
    )
    base = _account()
    changed = _account(observed_write_audits=(audit,))
    assert base.expected_transition_account_root != changed.expected_transition_account_root
