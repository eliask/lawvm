"""Pins for the closed 15-leaf expected-transition-account SKELETON
(transition-account design 2026-07-16 §2.3/§3; readiness note
the current transition-account readiness contract, Step B).

These tests cover the legacy SKELETON plus the private RC0 compact commitment:
the closed
enum, the new nested records' recomputed leaf hashes, the account's
deterministic root + every-key-present ``map_root``, and that nothing here
reads as replay authority. They do NOT exercise the ten cross-category
invariants transition-account specification §3 lines 343-354 require — those are explicitly deferred (see
``DeferredCrossCategoryInvariant`` in the module under test) pending Step-A
execution-subject member-population inputs and the T3a dry-run's dynamic
leaves. RC0 is not a self-contained proof and must be deleted or replaced when
heterogeneous qualification ratifies a final grammar.
"""

import sys
from copy import deepcopy
from dataclasses import replace as dc_replace
from functools import partial
from typing import Any, cast

import pytest

from lawvm.core.promotion_chain_carriers import transition_account as transition_account_module
from lawvm.core.promotion_chain_carriers import (
    transition_account_validation as transition_account_validation_module,
)
from lawvm.core.canonical_intent import ExecutionContract, OccupancyPolicy
from lawvm.core.execution_authorization import (
    AssessmentVerdict,
    ExecutionAuthorization,
)
from lawvm.core.filter_result import FilterResult, PendingItem, RejectedItem
from lawvm.core.mutation_boundary_proof import (
    MutationBoundaryProof,
    build_per_op_transition_boundary_proof,
)
from lawvm.core.observed_write_audit import (
    ObservedWriteAudit,
    build_observed_write_audit,
)
from lawvm.core.occupancy import (
    OccupancyAction,
    OccupancyClass,
    OccupancyTransition,
    SlotIdentity,
    SlotState,
)
from lawvm.core.phase_result import Finding
from lawvm.core.provenance import (
    ExpiryOverride,
    MigrationEvent,
    OperationSource,
    SourceAnchor,
)
from lawvm.core.resolver_binding import ResolverBinding, binding_id_for
from lawvm.core.stage_result import CoverageCertificate
from lawvm.substrate.canonical_json import canonical_json_bytes
from lawvm.core.totalization import NoopIdempotent
from lawvm.core.write_receipt import WriteReceipt
from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    LegalOperation,
    ParameterUpdateSpec,
    ScopePredicate,
    TargetVersionDependency,
    TextPatchSpec,
    TextSelector,
)
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum

from lawvm.core.promotion_chain_carriers.candidate import CandidateClaim
from lawvm.core.promotion_chain_carriers.candidate_set import CandidateRecord
from lawvm.core.promotion_chain_carriers.commitments import (
    PinnedCheckpoint,
    PinnedStateCheckpointV2,
    SemanticRegistrySnapshot,
    StableCaptureBoundary,
    TransitionContextDescriptor,
    TransitionContextDescriptorV2,
)
from lawvm.core.promotion_chain_carriers.execution_subject import (
    ExecutionSubjectDescriptor,
    ExecutionSubjectMember,
    SubjectKind,
    applicability_extent_commitment,
    closed_legal_operation_projection,
    elaborated_payload_commitment,
)
from lawvm.core.promotion_chain_carriers.hashing import (
    SCHEMA_PINNED_STATE_CHECKPOINT_V2,
    SCHEMA_SEMANTIC_REGISTRY_SNAPSHOT,
    SCHEMA_TRANSITION_CONTEXT_V2,
    canonical_json_hash,
)
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    IRStateSnapshotError,
    SCHEMA_IR_STATE_SNAPSHOT,
    ImmutableIRStateSnapshot,
)
from lawvm.core.promotion_chain_carriers.transition_account_validation import (
    AccountLocalLandedEvidence,
    AccountLocalMutationBoundaryEvidence,
    AccountLocalResolverEvidence,
    CoreTransitionAccountChecksPassed,
    MutationBoundaryValidationFrame,
    TransitionAccountPreflightRejection,
    TransitionAccountPreflightRejectionCode,
    TransitionAccountPreflightResult,
    TransitionAccountValidationIssueCodeRC0,
    TransitionAccountValidationIssueRC0,
    TransitionAccountValidationResultRC0,
    TransitionAccountValidationStatusRC0,
    AccountLocalSubjectPopulation,
    LandedWriteValidationFrame,
    TransitionSelectionCoordinates,
    occupancy_slot_identity_for_resolver_path,
    preflight_transition_account_inputs,
    transition_occurrence_pending_detail_hash,
    validate_transition_account_rc0,
)
from lawvm.core.provenance_graph import ArtifactRef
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
    FindingAccountProjection,
    LandedWriteAccountRecordIdentityStale,
    MigrationAccountRecord,
    MigrationWitnessDisposition,
    MutationBoundaryProofAccountRecord,
    ObservedWriteAuditAccountRecord,
    OccupancyProofRecord,
    ResolverBindingAccountRecord,
    TransitionAccountLeafKind,
    UnvalidatedTransitionAccountDraft,
    WriteReceiptAccountRecord,
    build_transition_account_draft,
    capture_finding_account_projection,
    capture_observed_write_audit_account_record,
    capture_write_receipt_account_record,
)
from lawvm.substrate.selection import SCHEMA_SELECTION_PROFILE, SelectionProfile
from lawvm.substrate.roots import seq_root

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


def _boundary_operation() -> LegalOperation:
    return LegalOperation(
        op_id="op:fi:1",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="after"),
    )


def _checkpoint() -> PinnedCheckpoint:
    return PinnedCheckpoint(
        work_id="fi:act:301/2004", as_of="2020-01-01", before_state_root=_ROOT, node_count=12
    )


def _state(*, text: str = "state", attrs: dict | None = None) -> ImmutableIRStateSnapshot:
    return ImmutableIRStateSnapshot(
        exclusively_owned_root=IRNode(kind=IRNodeKind.BODY, text=text, attrs=attrs or {})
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
        "operation_identity": {
            "op_id": "op:fi:1",
            "amendment_op_id": "op:fi:1",
            "legal_operation_id": "",
            "intrinsic_operation_id": "fi-op:v1:sha256:" + "1" * 64,
            "intrinsic_identity_schema": "lawvm.fi.legal_operation_intrinsic_id.v1",
            "intrinsic_identity_role": "source_local_evidence_not_replay_key",
            "qualification_residual_code": "SOURCE_ARTIFACT_DIGEST_UNBOUND",
        },
        "execution_action": {"action": "set_subtree"},
        "mutation_boundary_binding": {
            "legal_operation_projection_hash": canonical_json_hash(
                closed_legal_operation_projection(_boundary_operation())
            ),
            "strip_root_prefix": [],
            "recipe_id": "lawvm.mutation_boundary.verify_per_op.v1",
        },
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
            "operation_source_title": "",
            "resolved_source_issue_date": "",
            "resolved_source_title": "",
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
        candidate=CandidateRecord(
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
        ),
        parser_lineage_id="parser:fi:v1",
        elaborator_lineage_id="elaborator:fi:v1",
        lowerer_lineage_id="lowerer:fi:v1",
    )


_RESOLVER_BINDING_ID = binding_id_for(
    op_label="1 §",
    target_text="1 §",
    rung_id="scoped_find",
    target_path=(("section", "1"),),
)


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


def _subject_with_strip_root_prefix(
    strip_root_prefix: tuple[tuple[str, str], ...],
) -> ExecutionSubjectDescriptor:
    closed = deepcopy(_closed_op())
    closed["mutation_boundary_binding"]["strip_root_prefix"] = [
        list(step) for step in strip_root_prefix
    ]
    member = ExecutionSubjectMember(
        member_ordinal=0,
        candidate_claim=_claim(closed),
        resolver_binding_id=_RESOLVER_BINDING_ID,
        closed_executable_operation=closed,
    )
    return ExecutionSubjectDescriptor(kind=SubjectKind.SINGLE, members=(member,))


def _closed_operation_subject_record(member: ExecutionSubjectMember, claim: CandidateClaim) -> ClosedOperationSubjectRecord:
    return ClosedOperationSubjectRecord(
        member_ordinal=member.member_ordinal,
        member_leaf_hash=member.member_leaf_hash,
        candidate_claim_id=claim.candidate_claim_id,
        candidate_id=claim.candidate_id(),
        op_id_trace="op:fi:1",
        resolver_binding_id=_RESOLVER_BINDING_ID,
    )


def _occurrence_population(
    subject: ExecutionSubjectDescriptor,
    *,
    accepted: tuple[ClosedOperationSubjectRecord, ...] | None = None,
    rejected: tuple[RejectedItem[ClosedOperationSubjectRecord], ...] = (),
    pending: tuple[PendingItem[ClosedOperationSubjectRecord], ...] = (),
    residuals: tuple[PromotionResidual, ...] = (),
    coverage: CoverageCertificate | None = None,
) -> AccountLocalSubjectPopulation:
    if accepted is None:
        accepted = tuple(
            _closed_operation_subject_record(member, member.candidate_claim)
            for member in subject.members
        )
    return AccountLocalSubjectPopulation(
        dispositions=FilterResult(
            accepted_items=accepted,
            rejected_items=rejected,
            pending_items=pending,
        ),
        pending_residual_mirrors=residuals,
        coverage=coverage
        or CoverageCertificate(
            unit="account_local_execution_subject_members",
            total=len(subject.members),
            owned=len(accepted),
            benign=0,
            residual=len(pending),
            violation=len(rejected),
            totality_claimed=True,
        ),
    )


def _resolver_binding() -> ResolverBinding:
    target = (("section", "1"),)
    return ResolverBinding(
        binding_id=binding_id_for(
            op_label="1 §",
            target_text="1 §",
            rung_id="scoped_find",
            target_path=target,
        ),
        op_label="1 §",
        target_text="1 §",
        target_path=target,
        binding_status="resolved",
        policy_id="fi.default.v1",
        rung_id="scoped_find",
    )


def _receipt() -> WriteReceipt:
    return WriteReceipt(
        op_id="op:fi:1",
        helper="apply_resolved_op",
        action="replace",
        bound_target_path=(("section", "1"),),
        landed_primary_path=(("section", "1"),),
    )


def _audit() -> ObservedWriteAudit:
    path = (("section", "1"),)
    return ObservedWriteAudit(
        op_id="op:fi:1",
        observed_changed_paths=(path,),
        receipt_declared_paths=(path,),
        undeclared_paths=(),
        unobserved_declared_paths=(),
        audit_status="clean",
    )


def _boundary_proof() -> MutationBoundaryProof:
    path = (("section", "1"),)
    return MutationBoundaryProof(
        proof_id="proof:fi:1",
        jurisdiction="fi",
        materialization_surface="irnode",
        operation_id="op:fi:1",
        owner_phase="replay",
        rule_id="mutation_boundary_v1",
        boundary_proof_status="proved",
        selected_target_paths=(path,),
        allowed_mutation_regions=(path,),
        changed_paths=(path,),
        covered_changed_paths=(path,),
        safe_default="block",
        forbidden_shortcuts=("mutation_boundary_proof_as_replay_authorization",),
    )


def test_transition_boundary_proof_factory_is_typed_deterministic_and_nonpositional() -> None:
    before, after = _landed_states()
    operation = _boundary_operation()
    operation_hash = canonical_json_hash(
        closed_legal_operation_projection(operation)
    )
    inputs: dict[str, Any] = {
        "before": before.to_ir_node(),
        "after": after.to_ir_node(),
        "before_state_root": before.snapshot_root,
        "after_state_root": after.snapshot_root,
        "operation": operation,
        "operation_id": operation.op_id,
        "operation_projection_hash": operation_hash,
        "jurisdiction": "fi",
    }
    first = build_per_op_transition_boundary_proof(**inputs)
    second = build_per_op_transition_boundary_proof(**inputs)
    assert first == second
    assert first.boundary_proof_status == "proved"
    assert first.path_set_invariant_holds is True
    assert first.detail["operation_projection_hash"] == operation_hash
    assert first.detail["before_state_root"] == before.snapshot_root
    assert "member_ordinal" not in first.detail

    variants: tuple[dict[str, Any], ...] = (
        {**inputs, "before_state_root": _hash("other before")},
        {**inputs, "after_state_root": _hash("other after")},
        {**inputs, "operation_projection_hash": _hash("other operation")},
        {**inputs, "jurisdiction": "se"},
        {**inputs, "strip_root_prefix": (("wrapper", ""),)},
        {
            **inputs,
            "before": inputs["after"],
            "after": inputs["before"],
            "before_state_root": inputs["after_state_root"],
            "after_state_root": inputs["before_state_root"],
        },
    )
    assert all(
        build_per_op_transition_boundary_proof(**variant).proof_id
        != first.proof_id
        for variant in variants
    )


def test_transition_boundary_proof_factory_preserves_adversarial_typed_labels() -> None:
    path = (("section", "1/chapter:2"),)
    before = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(kind=IRNodeKind.SECTION, label="1/chapter:2", text="before"),
        ),
    )
    after = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(kind=IRNodeKind.SECTION, label="1/chapter:2", text="after"),
        ),
    )
    operation = dc_replace(
        _boundary_operation(),
        target=LegalAddress(path=path),
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="1/chapter:2",
            text="after",
        ),
    )
    proof = build_per_op_transition_boundary_proof(
        before=before,
        after=after,
        before_state_root=_hash("adversarial before"),
        after_state_root=_hash("adversarial after"),
        operation=operation,
        operation_id=operation.op_id,
        operation_projection_hash=canonical_json_hash(
            closed_legal_operation_projection(operation)
        ),
        jurisdiction="fi",
    )
    assert proof.selected_target_paths == (path,)
    assert proof.changed_paths == (path,)
    assert proof.unexplained_changed_paths == ()


def _account(**overrides) -> UnvalidatedTransitionAccountDraft:
    defaults: dict = dict(
        execution_subject=_subject(),
        transition_context=_context(),
        before_state=_state(),
        after_state=_state(),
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


def test_after_state_snapshot_change_changes_account_root() -> None:
    base = _account()
    changed = _account(after_state=_state(text="changed"))
    assert base.expected_transition_account_root != changed.expected_transition_account_root


def test_state_snapshot_is_attrs_complete_while_legacy_structural_hash_is_not() -> None:
    plain = IRNode(kind=IRNodeKind.SECTION, label="1", text="same")
    repealed = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        text="same",
        attrs={"Status": "Repealed"},
    )
    assert structural_subtree_hash(plain) == structural_subtree_hash(repealed)
    assert ImmutableIRStateSnapshot(
        exclusively_owned_root=plain
    ).snapshot_root != ImmutableIRStateSnapshot(exclusively_owned_root=repealed).snapshot_root


def test_state_snapshot_owns_deep_bytes_and_returns_fresh_projections() -> None:
    child = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        attrs={"nested": {"values": ["a", "b"]}},
    )
    root = IRNode(kind=IRNodeKind.BODY, children=(child,))
    snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=root)
    original_root = snapshot.snapshot_root

    object.__setattr__(child, "text", "caller-tamper")
    projection = snapshot.canonical_projection()
    projection["text"] = "projection-tamper"

    assert snapshot.recompute_root() == original_root
    rebuilt = snapshot.to_ir_node()
    assert rebuilt.children[0].text == ""
    assert rebuilt.children[0].attrs["nested"]["values"] == ("a", "b")


def test_state_snapshot_child_order_and_nested_attrs_are_committed() -> None:
    a = IRNode(kind=IRNodeKind.SECTION, label="a")
    b = IRNode(kind=IRNodeKind.SECTION, label="b")
    ab = ImmutableIRStateSnapshot(
        exclusively_owned_root=IRNode(kind=IRNodeKind.BODY, children=(a, b))
    )
    ba = ImmutableIRStateSnapshot(
        exclusively_owned_root=IRNode(kind=IRNodeKind.BODY, children=(b, a))
    )
    assert ab.snapshot_root != ba.snapshot_root

    left = _state(attrs={"nested": {"values": ("a", "b")}})
    right = _state(attrs={"nested": {"values": ("a", "c")}})
    assert left.snapshot_root != right.snapshot_root


def test_state_snapshot_rejects_noncanonical_attr_and_tree_shapes() -> None:
    with pytest.raises(TypeError, match="unsupported exact type float"):
        ImmutableIRStateSnapshot(
            exclusively_owned_root=IRNode(kind=IRNodeKind.BODY, attrs={"score": 0.5})
        )

    corrupt = IRNode(kind=IRNodeKind.BODY)
    object.__setattr__(corrupt, "children", [])
    with pytest.raises(TypeError, match="children must be exactly tuple"):
        ImmutableIRStateSnapshot(exclusively_owned_root=corrupt)

    cycle = IRNode(kind=IRNodeKind.BODY)
    object.__setattr__(cycle, "children", (cycle,))
    with pytest.raises(IRStateSnapshotError, match="cycle"):
        ImmutableIRStateSnapshot(exclusively_owned_root=cycle)


def test_state_snapshot_rejects_tuple_frozenset_identity_collision() -> None:
    tuple_state = _state(attrs={"values": ("a", "b")})
    assert tuple_state.recompute_root() == tuple_state.snapshot_root
    with pytest.raises(TypeError, match="frozenset is rejected"):
        _state(attrs={"values": frozenset(("a", "b"))})


def test_state_snapshot_rejects_forged_owned_bytes_and_cached_identity() -> None:
    snapshot = _state()
    object.__setattr__(snapshot, "_canonical_json", '{"attacker":true}')
    with pytest.raises(IRStateSnapshotError, match="closed grammar"):
        snapshot.recompute_root()

    snapshot = _state()
    object.__setattr__(snapshot, "_canonical_json", '{"kind":"body","kind":"section"}')
    with pytest.raises(IRStateSnapshotError, match="duplicate key"):
        snapshot.recompute_root()

    for bad_child in ("[]", '"not-an-object"'):
        snapshot = _state()
        object.__setattr__(
            snapshot,
            "_canonical_json",
            '{"attrs":{},"children":['
            + bad_child
            + '],"kind":"body","label":null,"text":""}',
        )
        with pytest.raises(IRStateSnapshotError, match="closed grammar"):
            snapshot.recompute_root()

    snapshot = _state()
    object.__setattr__(
        snapshot,
        "_canonical_json",
        '{"attrs":{"x":' + "9" * 5_000 + '},"children":[],"kind":"body","label":null,"text":""}',
    )
    with pytest.raises(IRStateSnapshotError, match="oversized numeric token"):
        snapshot.recompute_root()

    snapshot = _state()
    object.__setattr__(snapshot, "snapshot_root", _ROOT_B)
    with pytest.raises(IRStateSnapshotError, match="snapshot_root mismatch"):
        snapshot.recompute_root()

    snapshot = _state()
    object.__setattr__(snapshot, "node_count", True)
    with pytest.raises(IRStateSnapshotError, match="node_count must be a positive int"):
        snapshot.recompute_root()

    class StatefulEquality:
        def __ne__(self, _other: object) -> bool:
            return False

    snapshot = _state()
    object.__setattr__(snapshot, "snapshot_root", StatefulEquality())
    with pytest.raises(IRStateSnapshotError, match="exact canonical hash string"):
        snapshot.recompute_root()


def test_state_snapshot_bounds_strings_before_encoding(monkeypatch: pytest.MonkeyPatch) -> None:
    from lawvm.core.promotion_chain_carriers import state_snapshot as snapshot_module

    monkeypatch.setattr(snapshot_module, "_MAX_SINGLE_STRING_BYTES", 4)
    with pytest.raises(IRStateSnapshotError, match="string exceeds"):
        ImmutableIRStateSnapshot(
            exclusively_owned_root=IRNode(kind=IRNodeKind.BODY, text="abcde")
        )


def test_state_snapshot_preflights_forged_json_before_parser_allocation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.core.promotion_chain_carriers import state_snapshot as snapshot_module

    snapshot = _state()
    object.__setattr__(snapshot, "_canonical_json", "x" * 9)
    monkeypatch.setattr(snapshot_module, "_MAX_ESTIMATED_CANONICAL_BYTES", 8)

    def forbidden_loads(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("json.loads must not run before size preflight")

    monkeypatch.setattr(snapshot_module.json, "loads", forbidden_loads)
    with pytest.raises(IRStateSnapshotError, match="encoded-size bound"):
        snapshot.recompute_root()


def test_state_snapshot_preflights_structural_budget_before_json_loads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.core.promotion_chain_carriers import state_snapshot as snapshot_module

    snapshot = _state()
    object.__setattr__(
        snapshot,
        "_canonical_json",
        '{"attrs":{"x":[0,0,0]},"children":[],"kind":"body","label":null,"text":""}',
    )
    monkeypatch.setattr(snapshot_module, "_MAX_STRUCTURAL_TOKENS", 2)

    def forbidden_loads(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("json.loads must not run before structural preflight")

    monkeypatch.setattr(snapshot_module.json, "loads", forbidden_loads)
    with pytest.raises(IRStateSnapshotError, match="structural-token bound"):
        snapshot.recompute_root()


def test_state_snapshot_integer_grammar_is_process_limit_independent() -> None:
    previous = sys.get_int_max_str_digits()
    try:
        sys.set_int_max_str_digits(640)
        accepted = _state(attrs={"integer": 1 << 2_000})
        assert accepted.recompute_root() == accepted.snapshot_root
        with pytest.raises(IRStateSnapshotError, match="2048 bits"):
            _state(attrs={"integer": 1 << 2_100})
    finally:
        sys.set_int_max_str_digits(previous)


def test_state_snapshot_diagnostic_paths_bound_long_nested_keys() -> None:
    value: object = 0.5
    long_key = "k" * 10_000
    for _ in range(5):
        value = {long_key: value}
    with pytest.raises(TypeError) as caught:
        _state(attrs={"outer": value})
    assert len(str(caught.value)) < 1_000
    assert long_key not in str(caught.value)


def test_state_snapshot_maximum_tree_depth_round_trips_through_account() -> None:
    root = IRNode(kind=IRNodeKind.SECTION, label="leaf")
    for index in range(256):
        root = IRNode(kind=IRNodeKind.BODY, label=str(index), children=(root,))
    snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=root)
    assert snapshot.recompute_root() == snapshot.snapshot_root
    account = _account(before_state=snapshot, after_state=snapshot)
    assert account.recompute_root() == account.expected_transition_account_root

    too_deep = IRNode(kind=IRNodeKind.BODY, children=(root,))
    with pytest.raises(IRStateSnapshotError, match="exceeds 256 levels"):
        ImmutableIRStateSnapshot(exclusively_owned_root=too_deep)


def test_equal_legacy_checkpoint_hash_does_not_prove_snapshot_reconciliation() -> None:
    snapshot = _state()
    checkpoint = PinnedCheckpoint(
        work_id="fi:act:301/2004",
        as_of="2020-01-01",
        before_state_root=snapshot.snapshot_root,
        node_count=snapshot.node_count,
    )
    context = TransitionContextDescriptor(
        checkpoint=checkpoint,
        deterministic_runner_id="lawvm.apply.v1",
        apply_code_id="code:abc",
        schema_ids=("lawvm.transition_context.v1",),
        policy_id="fi.strict.v1",
        profile_id="lawvm.selection.in_force.v1",
        policy_profile_fingerprint=_FINGERPRINT,
        checker_id="lawvm.checker.v0",
        temporal_selection_profile=_profile(),
    )
    account = _account(transition_context=context, before_state=snapshot)
    assert account.checkpoint_reconciliation_proved is False
    assert account.authorizes_mutation is False
    assert "never_raw_hash_equality" in (
        DeferredCrossCategoryInvariant.BEFORE_AFTER_SNAPSHOT_RECIPE_AND_CHECKPOINT_RECONCILIATION.value
    )


def test_account_rejects_tampered_snapshot_cached_identity() -> None:
    account = _account()
    object.__setattr__(account.after_state, "snapshot_root", _ROOT_B)
    with pytest.raises(IRStateSnapshotError, match="snapshot_root mismatch"):
        account.recompute_root()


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


@pytest.mark.parametrize(
    ("field_name", "raw_carrier"),
    [
        ("resolver_bindings", _resolver_binding()),
        ("write_receipts", _receipt()),
        ("observed_write_audits", _audit()),
        ("mutation_boundary_proofs", _boundary_proof()),
    ],
)
def test_draft_production_path_requires_occurrence_envelopes(
    field_name: str, raw_carrier: object
) -> None:
    with pytest.raises(TypeError, match="must be exactly"):
        _account(**{field_name: (raw_carrier,)})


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
        candidate_id=claim.candidate_id(),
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
        subject_leaf_hash=_MEMBER_LEAF,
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
    no_transition = _occupancy_proof_record(
        validated_transition=None,
        disposition=ProofCheckStatus.UNRESOLVED,
        reason_code="occupancy_unresolved",
    )
    assert no_transition.occupancy_proof_leaf_hash != a.occupancy_proof_leaf_hash

    other_subject = _occupancy_proof_record(subject_leaf_hash=_hash("other-subject"))
    assert other_subject.occupancy_proof_leaf_hash != a.occupancy_proof_leaf_hash
    object.__setattr__(a, "subject_leaf_hash", _hash("post-construction-tamper"))
    assert a.recompute_leaf_hash() != a.occupancy_proof_leaf_hash


def test_occupancy_proof_record_rejects_string_coercible_subject_hash() -> None:
    class HashLike:
        def __str__(self) -> str:
            return _MEMBER_LEAF

    with pytest.raises(TypeError, match="subject_leaf_hash must be exactly"):
        _occupancy_proof_record(subject_leaf_hash=HashLike())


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
    defaults: dict = dict(
        event=event,
        source_witness_record_leaf_hash=_MEMBER_LEAF,
        member_ordinal=0,
        subject_leaf_hash=_MEMBER_LEAF,
        witness_disposition=MigrationWitnessDisposition.NO_LEGACY_WITNESS,
    )
    defaults.update(overrides)
    return MigrationAccountRecord(**defaults)


def test_migration_account_record_leaf_hash_deterministic_and_tamper_evident() -> None:
    a = _migration_account_record()
    b = _migration_account_record()
    assert a.migration_account_leaf_hash == b.migration_account_leaf_hash
    tampered = _migration_account_record(source_witness_record_leaf_hash=_ROOT_B)
    assert tampered.migration_account_leaf_hash != a.migration_account_leaf_hash
    normalized = _migration_account_record(
        witness_disposition=MigrationWitnessDisposition.NORMALIZED_BY_RULE,
        normalization_rule_id="migration_witness_to_source_leaf_v1",
    )
    assert normalized.migration_account_leaf_hash != a.migration_account_leaf_hash


def test_migration_account_record_rejects_non_migration_event() -> None:
    with pytest.raises(TypeError):
        _migration_account_record(event="not-an-event")


def test_migration_account_requires_owned_legacy_witness_disposition() -> None:
    with pytest.raises(ValueError, match="normalization_rule_id"):
        _migration_account_record(
            witness_disposition=MigrationWitnessDisposition.NORMALIZED_BY_RULE
        )
    with pytest.raises(ValueError, match="must not carry"):
        _migration_account_record(normalization_rule_id="unexpected_rule")
    event = MigrationEvent(
        event_id="mig:dynamic",
        kind="move",
        from_address=LegalAddress(path=(("section", "1"),)),
        to_address=LegalAddress(path=(("section", "2"),)),
        witness=object(),
    )
    with pytest.raises(ValueError, match="must be normalized"):
        _migration_account_record(event=event)


def test_member_occurrence_envelopes_bind_member_receipt_and_apply_ordinals() -> None:
    resolver = ResolverBindingAccountRecord(
        member_ordinal=0,
        subject_leaf_hash=_MEMBER_LEAF,
        binding=_resolver_binding(),
    )
    other_member = ResolverBindingAccountRecord(
        member_ordinal=1,
        subject_leaf_hash=_MEMBER_LEAF,
        binding=_resolver_binding(),
    )
    assert resolver.recompute_leaf_hash() != other_member.recompute_leaf_hash()

    receipt = WriteReceiptAccountRecord(
        member_ordinal=0,
        receipt_ordinal=0,
        subject_leaf_hash=_MEMBER_LEAF,
        receipt=_receipt(),
    )
    other_receipt = WriteReceiptAccountRecord(
        member_ordinal=0,
        receipt_ordinal=1,
        subject_leaf_hash=_MEMBER_LEAF,
        receipt=_receipt(),
    )
    assert receipt.recompute_leaf_hash() != other_receipt.recompute_leaf_hash()

    audit = ObservedWriteAuditAccountRecord(
        member_ordinal=0,
        receipt_ordinal=0,
        subject_leaf_hash=_MEMBER_LEAF,
        audit=_audit(),
    )
    proof = MutationBoundaryProofAccountRecord(
        member_ordinal=0,
        apply_sequence_ordinal=0,
        subject_leaf_hash=_MEMBER_LEAF,
        proof=_boundary_proof(),
    )
    later_proof = dc_replace(proof, apply_sequence_ordinal=1)
    assert proof.recompute_leaf_hash() != later_proof.recompute_leaf_hash()
    account = _account(
        resolver_bindings=(resolver,),
        write_receipts=(receipt,),
        observed_write_audits=(audit,),
        mutation_boundary_proofs=(proof,),
    )
    assert account.expected_transition_account_root != _account().expected_transition_account_root


@pytest.mark.parametrize(
    ("forged_ordinal", "expected_error"),
    [(True, TypeError), (-1, ValueError), ("0", TypeError)],
)
def test_boundary_proof_record_live_hash_rejects_forged_apply_ordinal(
    forged_ordinal: object,
    expected_error: type[Exception],
) -> None:
    record = MutationBoundaryProofAccountRecord(
        member_ordinal=0,
        apply_sequence_ordinal=0,
        subject_leaf_hash=_MEMBER_LEAF,
        proof=_boundary_proof(),
    )
    object.__setattr__(record, "apply_sequence_ordinal", forged_ordinal)

    with pytest.raises(expected_error, match="apply_sequence_ordinal"):
        record.recompute_leaf_hash()


def test_landed_write_account_capture_deeply_owns_receipt_and_audit() -> None:
    anchor = SourceAnchor(source_artifact_id="fi:source:1", byte_offset=0, byte_len=1, quote_hash=_hash("source quote"))
    receipt = dc_replace(
        _receipt(),
        pre_hashes={"section:1": "a" * 64},
        post_hashes={"section:1": "b" * 64},
        source_anchor=anchor,
    )
    audit = _audit()
    captured_receipt = capture_write_receipt_account_record(
        WriteReceiptAccountRecord(0, 0, _MEMBER_LEAF, receipt)
    )
    captured_audit = capture_observed_write_audit_account_record(
        ObservedWriteAuditAccountRecord(member_ordinal=0, receipt_ordinal=0, subject_leaf_hash=_MEMBER_LEAF, audit=audit)
    )

    object.__setattr__(receipt, "action", "insert")
    object.__setattr__(anchor, "byte_len", 2)
    object.__setattr__(audit, "audit_status", "violation")

    assert captured_receipt.receipt.action == "replace"
    assert captured_receipt.receipt.source_anchor is not anchor
    assert captured_receipt.receipt.source_anchor is not None
    assert captured_receipt.receipt.source_anchor.byte_len == 1
    assert dict(captured_receipt.receipt.pre_hashes) == {"section:1": "a" * 64}
    assert captured_audit.audit.audit_status == "clean"
    assert captured_audit.audit is not audit
    assert (
        captured_receipt.write_receipt_account_leaf_hash
        == captured_receipt.recompute_leaf_hash()
    )
    assert (
        captured_audit.observed_write_audit_account_leaf_hash
        == captured_audit.recompute_leaf_hash()
    )


@pytest.mark.parametrize(
    ("factory", "cached_field"),
    [
        (
            lambda: WriteReceiptAccountRecord(0, 0, _MEMBER_LEAF, _receipt()),
            "write_receipt_account_leaf_hash",
        ),
        (
            lambda: ObservedWriteAuditAccountRecord(member_ordinal=0, receipt_ordinal=0, subject_leaf_hash=_MEMBER_LEAF, audit=_audit()),
            "observed_write_audit_account_leaf_hash",
        ),
    ],
)
def test_landed_write_account_capture_rejects_stale_envelope_identity(
    factory,
    cached_field: str,
) -> None:
    record = factory()
    object.__setattr__(record, cached_field, _hash("stale landed envelope"))
    capture = (
        capture_write_receipt_account_record
        if type(record) is WriteReceiptAccountRecord
        else capture_observed_write_audit_account_record
    )
    with pytest.raises(ValueError, match="cached identity is stale"):
        capture(record)


def test_landed_write_account_capture_rejects_stale_nested_semantics() -> None:
    receipt = _receipt()
    receipt_record = WriteReceiptAccountRecord(0, 0, _MEMBER_LEAF, receipt)
    object.__setattr__(receipt, "action", "insert")
    with pytest.raises(LandedWriteAccountRecordIdentityStale):
        capture_write_receipt_account_record(receipt_record)

    audit = _audit()
    audit_record = ObservedWriteAuditAccountRecord(member_ordinal=0, receipt_ordinal=0, subject_leaf_hash=_MEMBER_LEAF, audit=audit)
    # Master now enforces the audit status/path invariants at construction
    # time.  Forge a *valid but different* nested state so capture reaches
    # the intended stale-envelope identity check rather than rejecting an
    # intrinsically malformed ``ObservedWriteAudit`` first.
    object.__setattr__(audit, "audit_status", "qualified")
    object.__setattr__(audit, "matched_rule_ids", ("rule:stale",))
    with pytest.raises(LandedWriteAccountRecordIdentityStale):
        capture_observed_write_audit_account_record(audit_record)


def test_landed_write_capture_checks_resource_bound_before_live_hash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    receipt = _receipt()
    record = WriteReceiptAccountRecord(0, 0, _MEMBER_LEAF, receipt)
    object.__setattr__(
        receipt,
        "created_paths",
        ((("section", "1"),),) * 100_001,
    )

    def should_not_hash(*_args, **_kwargs):
        raise AssertionError("live hash must not run before the resource preflight")

    monkeypatch.setattr(
        transition_account_module,
        "_write_receipt_leaf_hash",
        should_not_hash,
    )
    with pytest.raises(ValueError, match="path-count bound"):
        capture_write_receipt_account_record(record)


@pytest.mark.parametrize("carrier_kind", ["receipt", "audit"])
def test_landed_write_capture_checks_nested_depth_before_live_hash(
    monkeypatch: pytest.MonkeyPatch,
    carrier_kind: str,
) -> None:
    deep_path = (("section", "1"),) * 65
    if carrier_kind == "receipt":
        receipt = _receipt()
        record = WriteReceiptAccountRecord(0, 0, _MEMBER_LEAF, receipt)
        object.__setattr__(receipt, "created_paths", (deep_path,))
        capture = cast(Any, capture_write_receipt_account_record)
        hash_name = "_write_receipt_leaf_hash"
    else:
        audit = _audit()
        record = ObservedWriteAuditAccountRecord(member_ordinal=0, receipt_ordinal=0, subject_leaf_hash=_MEMBER_LEAF, audit=audit)
        object.__setattr__(audit, "observed_changed_paths", (deep_path,))
        capture = cast(Any, capture_observed_write_audit_account_record)
        hash_name = "_observed_write_audit_leaf_hash"

    def should_not_hash(*_args, **_kwargs):
        raise AssertionError("live hash must not run before the depth preflight")

    monkeypatch.setattr(transition_account_module, hash_name, should_not_hash)
    with pytest.raises(ValueError, match="path-depth bound"):
        capture(record)


def test_landed_write_capture_checks_text_budgets_before_live_hash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    receipt = _receipt()
    record = WriteReceiptAccountRecord(0, 0, _MEMBER_LEAF, receipt)
    object.__setattr__(receipt, "recovery_rule_ids", ("x" * 400,) * 2_501)

    def should_not_hash(*_args, **_kwargs):
        raise AssertionError("live hash must not run before the text-budget preflight")

    monkeypatch.setattr(
        transition_account_module,
        "_write_receipt_leaf_hash",
        should_not_hash,
    )
    with pytest.raises(ValueError, match="aggregate text budget"):
        capture_write_receipt_account_record(record)


def test_landed_write_capture_checks_anchor_integer_bound_before_live_hash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    anchor = SourceAnchor(source_artifact_id="fi:source:1", byte_offset=0, byte_len=1, quote_hash=_hash("source quote"))
    receipt = dc_replace(_receipt(), source_anchor=anchor)
    record = WriteReceiptAccountRecord(0, 0, _MEMBER_LEAF, receipt)
    object.__setattr__(anchor, "byte_offset", 2**64)

    def should_not_hash(*_args, **_kwargs):
        raise AssertionError("live hash must not run before the integer preflight")

    monkeypatch.setattr(
        transition_account_module,
        "_write_receipt_leaf_hash",
        should_not_hash,
    )
    with pytest.raises(ValueError, match="integer bound"):
        capture_write_receipt_account_record(record)


def test_draft_recomputes_every_nested_leaf_instead_of_trusting_cached_hash() -> None:
    member = _subject().members[0]
    subject = _closed_operation_subject_record(member, member.candidate_claim)
    rejected_subject = _closed_operation_subject_record(member, member.candidate_claim)
    cases = [
        (
            "closed_operation_subjects",
            subject,
            subject,
            "closed_operation_subject_leaf_hash",
        ),
        (
            "resolver_bindings",
            ResolverBindingAccountRecord(member_ordinal=0, subject_leaf_hash=_MEMBER_LEAF, binding=_resolver_binding()),
            None,
            "resolver_binding_account_leaf_hash",
        ),
        (
            "write_receipts",
            WriteReceiptAccountRecord(0, 0, _MEMBER_LEAF, _receipt()),
            None,
            "write_receipt_account_leaf_hash",
        ),
        (
            "observed_write_audits",
            ObservedWriteAuditAccountRecord(member_ordinal=0, receipt_ordinal=0, subject_leaf_hash=_MEMBER_LEAF, audit=_audit()),
            None,
            "observed_write_audit_account_leaf_hash",
        ),
        (
            "mutation_boundary_proofs",
            MutationBoundaryProofAccountRecord(member_ordinal=0, apply_sequence_ordinal=0, subject_leaf_hash=_MEMBER_LEAF, proof=_boundary_proof()),
            None,
            "mutation_boundary_proof_account_leaf_hash",
        ),
        (
            "occupancy_proofs",
            _occupancy_proof_record(),
            None,
            "occupancy_proof_leaf_hash",
        ),
        (
            "migrations",
            _migration_account_record(),
            None,
            "migration_account_leaf_hash",
        ),
        (
            "accepted_items",
            AcceptedAccountItem(member_ordinal=0, subject_leaf_hash=_MEMBER_LEAF),
            None,
            "accepted_account_item_leaf_hash",
        ),
        (
            "rejected_items",
            RejectedItem(item=rejected_subject, reason="rejected"),
            rejected_subject,
            "closed_operation_subject_leaf_hash",
        ),
        (
            "authorized_noops",
            _authorized_noop(),
            None,
            "authorized_noop_leaf_hash",
        ),
    ]
    for field_name, value, nested_target, cached_field in cases:
        expected = _account(**{field_name: (value,)}).expected_transition_account_root
        cache_owner = nested_target if nested_target is not None else value
        object.__setattr__(cache_owner, cached_field, _ROOT_B)
        cached_only = _account(**{field_name: (value,)}).expected_transition_account_root
        assert cached_only == expected, field_name
        semantic_owner = nested_target if nested_target is not None else value
        object.__setattr__(semantic_owner, "member_ordinal", 1)
        changed = _account(**{field_name: (value,)}).expected_transition_account_root
        assert changed != expected, field_name


def test_occurrence_ordinals_reject_bool_and_int_subclasses() -> None:
    class LyingInt(int):
        pass

    for value in (True, LyingInt(0)):
        with pytest.raises(TypeError, match="exactly an int"):
            WriteReceiptAccountRecord(
                member_ordinal=value,
                receipt_ordinal=0,
                subject_leaf_hash=_MEMBER_LEAF,
                receipt=_receipt(),
            )


def test_receipt_occurrence_rejects_dynamic_source_anchor_shape() -> None:
    receipt = WriteReceipt(
        op_id="op:fi:1",
        helper="apply_resolved_op",
        action="replace",
        bound_target_path=(("section", "1"),),
        landed_primary_path=(("section", "1"),),
        source_anchor=object(),  # ty: ignore[invalid-argument-type]
    )
    with pytest.raises(TypeError, match="exactly a SourceAnchor"):
        WriteReceiptAccountRecord(
            member_ordinal=0,
            receipt_ordinal=0,
            subject_leaf_hash=_MEMBER_LEAF,
            receipt=receipt,
        )


def test_draft_revalidates_envelopes_after_post_construction_tamper() -> None:
    records = [
        (
            "resolver_bindings",
            ResolverBindingAccountRecord(member_ordinal=0, subject_leaf_hash=_MEMBER_LEAF, binding=_resolver_binding()),
            "binding",
        ),
        (
            "write_receipts",
            WriteReceiptAccountRecord(0, 0, _MEMBER_LEAF, _receipt()),
            "receipt",
        ),
        (
            "observed_write_audits",
            ObservedWriteAuditAccountRecord(member_ordinal=0, receipt_ordinal=0, subject_leaf_hash=_MEMBER_LEAF, audit=_audit()),
            "audit",
        ),
        (
            "mutation_boundary_proofs",
            MutationBoundaryProofAccountRecord(member_ordinal=0, apply_sequence_ordinal=0, subject_leaf_hash=_MEMBER_LEAF, proof=_boundary_proof()),
            "proof",
        ),
        ("migrations", _migration_account_record(), "event"),
    ]
    for field_name, record, carrier_field in records:
        object.__setattr__(record, carrier_field, object())
        with pytest.raises(TypeError, match="exactly"):
            _account(**{field_name: (record,)})

    receipt_record = WriteReceiptAccountRecord(0, 0, _MEMBER_LEAF, _receipt())
    object.__setattr__(receipt_record, "receipt_ordinal", True)
    with pytest.raises(TypeError, match="exactly an int"):
        _account(write_receipts=(receipt_record,))

    no_witness = _migration_account_record()
    object.__setattr__(no_witness, "normalization_rule_id", "   ")
    with pytest.raises(ValueError, match="canonical trimmed"):
        _account(migrations=(no_witness,))

    normalized = _migration_account_record(
        witness_disposition=MigrationWitnessDisposition.NORMALIZED_BY_RULE,
        normalization_rule_id="migration_witness_to_source_leaf_v1",
    )
    object.__setattr__(
        normalized,
        "normalization_rule_id",
        " migration_witness_to_source_leaf_v1 ",
    )
    with pytest.raises(ValueError, match="canonical trimmed"):
        _account(migrations=(normalized,))


def test_draft_rejects_post_construction_invalid_reused_carrier_semantics() -> None:
    binding = _resolver_binding()
    binding_record = ResolverBindingAccountRecord(member_ordinal=0, subject_leaf_hash=_MEMBER_LEAF, binding=binding)
    object.__setattr__(binding, "binding_status", "invented")
    with pytest.raises(ValueError, match="closed vocabulary"):
        _account(resolver_bindings=(binding_record,))

    receipt = _receipt()
    receipt_record = WriteReceiptAccountRecord(0, 0, _MEMBER_LEAF, receipt)
    object.__setattr__(receipt, "recovery_rule_ids", (" padded-rule ",))
    with pytest.raises(ValueError, match="canonical trimmed"):
        _account(write_receipts=(receipt_record,))

    hashed_receipt = WriteReceipt(
        op_id="op:fi:1",
        helper="apply_resolved_op",
        action="replace",
        bound_target_path=(("section", "1"),),
        landed_primary_path=(("section", "1"),),
        pre_hashes={"section:1": "a" * 64},
        post_hashes={"section:1": "b" * 64},
    )
    hashed_record = WriteReceiptAccountRecord(0, 0, _MEMBER_LEAF, hashed_receipt)
    assert _account(write_receipts=(hashed_record,)).expected_transition_account_root
    from lawvm.core.frozen_values import FrozenDict

    object.__setattr__(
        hashed_receipt,
        "pre_hashes",
        FrozenDict({"section:1": _hash("wrong grammar")}),
    )
    with pytest.raises(ValueError, match="64-lower-hex structural hash"):
        _account(write_receipts=(hashed_record,))

    anchor = SourceAnchor(source_artifact_id="fi:source:1", byte_offset=0, byte_len=1, quote_hash=_hash("source quote"))
    anchored_receipt = WriteReceipt(
        op_id="op:fi:1",
        helper="apply_resolved_op",
        action="replace",
        bound_target_path=(("section", "1"),),
        landed_primary_path=(("section", "1"),),
        source_anchor=anchor,
    )
    anchored_record = WriteReceiptAccountRecord(0, 0, _MEMBER_LEAF, anchored_receipt)
    object.__setattr__(anchor, "byte_len", 0)
    with pytest.raises(ValueError, match="byte_len must be > 0"):
        _account(write_receipts=(anchored_record,))

    audit = _audit()
    audit_record = ObservedWriteAuditAccountRecord(member_ordinal=0, receipt_ordinal=0, subject_leaf_hash=_MEMBER_LEAF, audit=audit)
    object.__setattr__(audit, "audit_status", "invented")
    with pytest.raises(ValueError, match="closed vocabulary"):
        _account(observed_write_audits=(audit_record,))

    proof = _boundary_proof()
    proof_record = MutationBoundaryProofAccountRecord(member_ordinal=0, apply_sequence_ordinal=0, subject_leaf_hash=_MEMBER_LEAF, proof=proof)
    object.__setattr__(proof, "path_set_invariant_holds", 1)
    with pytest.raises(TypeError, match="exactly a bool"):
        _account(mutation_boundary_proofs=(proof_record,))

    migration = _migration_account_record()
    object.__setattr__(migration.event, "kind", "teleport")
    with pytest.raises(ValueError, match="closed vocabulary"):
        _account(migrations=(migration,))


def test_draft_rejects_post_construction_invalid_nested_address_semantics() -> None:
    migration = _migration_account_record()
    object.__setattr__(migration.event.from_address, "ordinals", ((0, True),))
    with pytest.raises(TypeError, match="contain exact ints"):
        _account(migrations=(migration,))


def test_draft_rejects_invalid_exact_legacy_category_carriers_after_tamper() -> None:
    from lawvm.core.observation_registry import FINDING_REGISTRY

    coverage = CoverageCertificate(total=0)
    object.__setattr__(coverage, "total", -1)
    with pytest.raises(ValueError, match="must be non-negative"):
        _account(coverage=coverage)

    residual = PromotionResidual(code="unresolved", blocking=True)
    object.__setattr__(residual, "blocking", 1)
    with pytest.raises(TypeError, match="exactly a bool"):
        _account(residuals=(residual,))

    member = _subject().members[0]
    rejected = RejectedItem(
        item=_closed_operation_subject_record(member, member.candidate_claim),
        reason="rejected",
    )
    object.__setattr__(rejected, "blocking", [])
    with pytest.raises(TypeError, match="exactly a bool"):
        _account(rejected_items=(rejected,))

    registered_code = next(iter(FINDING_REGISTRY))
    spec = FINDING_REGISTRY[registered_code]
    finding = Finding(
        kind=registered_code,
        role=spec.role,  # ty: ignore[invalid-argument-type]
        stage="test",
        detail={},
    )
    object.__setattr__(finding, "blocking", "not-bool")
    with pytest.raises(TypeError, match="exactly a bool"):
        _account(findings=(finding,))


def test_draft_revalidates_complete_occupancy_proof_semantics() -> None:
    invalid_nested = _occupancy_proof_record()
    object.__setattr__(invalid_nested.observed_before, "occupancy", object())
    with pytest.raises(TypeError, match="exactly OccupancyClass"):
        _account(occupancy_proofs=(invalid_nested,))

    broken_policy = _occupancy_proof_record()
    object.__setattr__(
        broken_policy.contract.occupancy,
        "primary_expected_from",
        frozenset({OccupancyClass.TOMBSTONE}),
    )
    with pytest.raises(ValueError, match="must be a subset"):
        _account(occupancy_proofs=(broken_policy,))

    inconsistent = _occupancy_proof_record()
    object.__setattr__(inconsistent.observed_before, "occupancy", OccupancyClass.ABSENT)
    with pytest.raises(ValueError, match="from_state must equal observed occupancy"):
        _account(occupancy_proofs=(inconsistent,))


def test_live_root_rejects_post_construction_category_subclass_replacement() -> None:
    class EvilResolverRecord(ResolverBindingAccountRecord):
        def recompute_leaf_hash(self) -> str:
            return "sha256:" + "11" * 32

    evil = EvilResolverRecord(member_ordinal=0, subject_leaf_hash=_MEMBER_LEAF, binding=_resolver_binding())
    account = _account()
    object.__setattr__(account, "resolver_bindings", (evil,))
    with pytest.raises(TypeError, match="must be exactly ResolverBindingAccountRecord"):
        account.recompute_root()


def test_live_root_rejects_non_exact_category_containers_before_iteration() -> None:
    record = ResolverBindingAccountRecord(member_ordinal=0, subject_leaf_hash=_MEMBER_LEAF, binding=_resolver_binding())
    account = _account()
    object.__setattr__(account, "resolver_bindings", [record])
    with pytest.raises(TypeError, match="must be exactly a tuple"):
        account.recompute_root()

    class StatefulTuple(tuple):
        def __iter__(self):
            raise AssertionError("a non-exact category container must not be iterated")

    object.__setattr__(account, "resolver_bindings", StatefulTuple((record,)))
    with pytest.raises(TypeError, match="must be exactly a tuple"):
        account.recompute_root()


def test_live_root_reruns_top_descriptor_local_grammar() -> None:
    empty_subject_account = _account()
    object.__setattr__(empty_subject_account.execution_subject, "members", ())
    with pytest.raises(ValueError, match="at least one member"):
        empty_subject_account.recompute_root()

    bool_ordinal_account = _account()
    object.__setattr__(bool_ordinal_account.execution_subject.members[0], "member_ordinal", True)
    with pytest.raises(TypeError, match="exactly an int"):
        bool_ordinal_account.recompute_root()

    empty_schema_account = _account()
    object.__setattr__(empty_schema_account.transition_context, "schema_ids", ())
    with pytest.raises(ValueError, match="must not be empty"):
        empty_schema_account.recompute_root()

    invalid_claim_account = _account()
    claim = invalid_claim_account.execution_subject.members[0].candidate_claim
    object.__setattr__(claim.candidate, "jurisdiction", 7)
    object.__setattr__(claim, "candidate_claim_id", claim.recompute_id())
    with pytest.raises(TypeError, match="jurisdiction must be exactly a string"):
        invalid_claim_account.recompute_root()


def test_live_root_rejects_dynamic_mapping_subclasses_before_iteration() -> None:
    from collections.abc import Mapping

    class StatefulDict(dict):
        def items(self):
            raise AssertionError("a mapping subclass must be rejected before iteration")

        def __iter__(self):
            raise AssertionError("a mapping subclass must be rejected before iteration")

    binding = _resolver_binding()
    binding_record = ResolverBindingAccountRecord(member_ordinal=0, subject_leaf_hash=_MEMBER_LEAF, binding=binding)
    object.__setattr__(binding, "detail", StatefulDict())
    with pytest.raises(TypeError, match="ResolverBinding.detail must be exactly FrozenDict"):
        _account(resolver_bindings=(binding_record,))

    receipt = _receipt()
    receipt_record = WriteReceiptAccountRecord(0, 0, _MEMBER_LEAF, receipt)
    object.__setattr__(receipt, "pre_hashes", StatefulDict())
    with pytest.raises(TypeError, match="WriteReceipt.pre_hashes must be exactly FrozenDict"):
        _account(write_receipts=(receipt_record,))

    proof = _boundary_proof()
    proof_record = MutationBoundaryProofAccountRecord(member_ordinal=0, apply_sequence_ordinal=0, subject_leaf_hash=_MEMBER_LEAF, proof=proof)
    object.__setattr__(proof, "detail", StatefulDict())
    with pytest.raises(TypeError, match="MutationBoundaryProof.detail must be exactly FrozenDict"):
        _account(mutation_boundary_proofs=(proof_record,))

    from lawvm.core.observation_registry import FINDING_REGISTRY

    registered_code = next(iter(FINDING_REGISTRY))
    spec = FINDING_REGISTRY[registered_code]
    finding = Finding(
        kind=registered_code,
        role=spec.role,  # ty: ignore[invalid-argument-type]
        stage="test",
        detail={},
    )
    object.__setattr__(finding, "detail", StatefulDict())
    with pytest.raises(TypeError, match="Finding.detail must be exactly FrozenDict"):
        _account(findings=(finding,))

    class NestedStatefulMapping(Mapping):
        def __iter__(self):
            raise AssertionError("a nested dynamic mapping must be rejected before iteration")

        def __len__(self):
            return 1

        def __getitem__(self, key):
            return key

    from lawvm.core.frozen_values import FrozenDict

    nested_proof = _boundary_proof()
    nested_proof_record = MutationBoundaryProofAccountRecord(
        member_ordinal=0, apply_sequence_ordinal=0, subject_leaf_hash=_MEMBER_LEAF, proof=nested_proof
    )
    object.__setattr__(
        nested_proof,
        "detail",
        FrozenDict({"nested": NestedStatefulMapping()}),
    )
    with pytest.raises(TypeError, match="contains a dynamic mapping"):
        _account(mutation_boundary_proofs=(nested_proof_record,))

    nested_finding = Finding(
        kind=registered_code,
        role=spec.role,  # ty: ignore[invalid-argument-type]
        stage="test",
        detail={},
    )
    object.__setattr__(
        nested_finding,
        "detail",
        FrozenDict({"nested": NestedStatefulMapping()}),
    )
    with pytest.raises(TypeError, match="contains a dynamic mapping"):
        _account(findings=(nested_finding,))


def test_canonical_projection_root_commits_its_live_projected_leaves() -> None:
    receipt = _receipt()
    record = WriteReceiptAccountRecord(0, 0, _MEMBER_LEAF, receipt)
    account = _account(write_receipts=(record,))
    stored_root = account.expected_transition_account_root
    object.__setattr__(receipt, "action", "insert")
    projection = account.to_canonical_dict()
    assert projection["expected_transition_account_root"] == account.recompute_root()
    assert projection["expected_transition_account_root"] != stored_root


def test_live_root_rejects_invalid_semantic_shapes_in_older_nested_records() -> None:
    member = _subject().members[0]
    closed = _closed_operation_subject_record(member, member.candidate_claim)
    accepted = AcceptedAccountItem(member_ordinal=0, subject_leaf_hash=_MEMBER_LEAF)
    occupancy = _occupancy_proof_record()
    noop = _authorized_noop()
    rejected_subject = _closed_operation_subject_record(member, member.candidate_claim)
    cases = [
        ("closed_operation_subjects", closed, closed),
        ("accepted_items", accepted, accepted),
        ("occupancy_proofs", occupancy, occupancy),
        ("authorized_noops", noop, noop),
        (
            "rejected_items",
            RejectedItem(item=rejected_subject, reason="bad"),
            rejected_subject,
        ),
    ]
    for field_name, value, semantic_owner in cases:
        object.__setattr__(semantic_owner, "member_ordinal", True)
        with pytest.raises(TypeError, match="exactly an int"):
            _account(**{field_name: (value,)})

    occupancy = _occupancy_proof_record()
    object.__setattr__(occupancy, "slot_identity", object())
    with pytest.raises(TypeError, match="exactly SlotIdentity"):
        _account(occupancy_proofs=(occupancy,))

    noop = _authorized_noop()
    object.__setattr__(noop, "noop", object())
    with pytest.raises(TypeError, match="exactly NoopIdempotent"):
        _account(authorized_noops=(noop,))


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
        ResolverBindingAccountRecord(
            member_ordinal=0,
            subject_leaf_hash=_MEMBER_LEAF,
            binding=tampered,
        )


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


def test_finding_account_projection_commits_enum_value_not_only_type() -> None:
    replace_finding = Finding(
        kind="APPLY.SCOPE_CONFIDENCE_EVIDENCE_AT_OP",
        role="observation",
        stage="apply",
        detail={"action": StructuralAction.REPLACE},
    )
    insert_finding = dc_replace(
        replace_finding,
        detail={"action": StructuralAction.INSERT},
    )

    replace_projection = capture_finding_account_projection(replace_finding)
    insert_projection = capture_finding_account_projection(insert_finding)

    assert replace_projection.finding_leaf_hash != insert_projection.finding_leaf_hash


def test_finding_account_projection_commits_all_governed_finding_fields() -> None:
    base = Finding(
        kind="APPLY.SCOPE_CONFIDENCE_EVIDENCE_AT_OP",
        role="observation",
        stage="apply",
        source_statute="1234/2020",
        blocking=False,
        detail={"marker": "base"},
    )
    alternatives = (
        dc_replace(base, stage="normalize"),
        dc_replace(base, source_statute="1235/2020"),
        dc_replace(base, detail={"marker": "changed"}),
        Finding(
            kind="APPLY.MUTATION_BOUNDARY_VIOLATION_AT_OP",
            role="violation",
            stage=base.stage,
            source_statute=base.source_statute,
            blocking=True,
            detail=base.detail,
        ),
    )
    hashes = {
        capture_finding_account_projection(finding).finding_leaf_hash
        for finding in (base, *alternatives)
    }

    assert len(hashes) == 1 + len(alternatives)


def test_finding_account_projection_identity_is_not_caller_supplied() -> None:
    finding = _account_observation("derived-identity")

    with pytest.raises(TypeError):
        FindingAccountProjection(
            finding=finding,
            finding_leaf_hash=_hash("forged"),  # ty: ignore[unknown-argument]
        )


def test_write_receipt_and_observed_audit_ordinal_distinguishes_equal_content() -> None:
    receipt = _receipt()
    first = WriteReceiptAccountRecord(
        member_ordinal=0,
        receipt_ordinal=0,
        subject_leaf_hash=_MEMBER_LEAF,
        receipt=receipt,
    )
    second = WriteReceiptAccountRecord(
        member_ordinal=0,
        receipt_ordinal=1,
        subject_leaf_hash=_MEMBER_LEAF,
        receipt=receipt,
    )
    single = _account(write_receipts=(first,))
    doubled = _account(write_receipts=(first, second))
    assert single.expected_transition_account_root != doubled.expected_transition_account_root


def test_rejected_item_requires_closed_operation_subject_record_item() -> None:
    with pytest.raises(TypeError):
        _account(rejected_items=(RejectedItem(item="not-a-record", reason="bad"),))


def test_rejected_item_rejects_subject_subclass_projection_override() -> None:
    class SubjectSubclass(ClosedOperationSubjectRecord):
        pass

    member = _subject().members[0]
    ordinary = _closed_operation_subject_record(member, member.candidate_claim)
    subclass = SubjectSubclass(
        member_ordinal=ordinary.member_ordinal,
        member_leaf_hash=ordinary.member_leaf_hash,
        candidate_claim_id=ordinary.candidate_claim_id,
        candidate_id=ordinary.candidate_id,
        op_id_trace=ordinary.op_id_trace,
        resolver_binding_id=ordinary.resolver_binding_id,
    )
    with pytest.raises(TypeError, match="exactly a ClosedOperationSubjectRecord"):
        _account(rejected_items=(RejectedItem(item=subclass, reason="bad"),))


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
    record = ObservedWriteAuditAccountRecord(
        member_ordinal=0,
        receipt_ordinal=0,
        subject_leaf_hash=_MEMBER_LEAF,
        audit=_audit(),
    )
    base = _account()
    changed = _account(observed_write_audits=(record,))
    assert base.expected_transition_account_root != changed.expected_transition_account_root


# --------------------------------------------------------------------------- rejection-only v2 input preflight


def _artifact_ref(artifact_type: str, artifact_id: str, digit: str) -> ArtifactRef:
    return ArtifactRef(
        artifact_type=artifact_type,
        artifact_id=artifact_id,
        content_hash="sha256:" + digit * 64,
    )


def _preflight_context(
    before_state: ImmutableIRStateSnapshot,
    *,
    branch_id: str = "actual",
    work_id: str = "fi:act:301/2004",
    as_of: str = "2020-01-01",
) -> TransitionContextDescriptorV2:
    boundary = StableCaptureBoundary()
    account_ref = _artifact_ref("account_version", "fi:corpus:2026-07-18", "1")
    scope_ref = _artifact_ref("scope_query", "lawvm.scope.all.v1", "2")
    checkpoint = PinnedStateCheckpointV2(
        before_state=before_state,
        state_namespace_id="fi:state:301/2004:actual",
        head_generation=0,
        work_id=work_id,
        branch_id=branch_id,
        account_version_ref=account_ref,
        scope_query_ref=scope_ref,
        capture_boundary=boundary,
        as_of=as_of,
    )
    runner_ref = _artifact_ref("deterministic_runner", "lawvm.apply.v2", "3")
    apply_ref = _artifact_ref("apply_code", "lawvm.apply.code.v2", "4")
    schema_refs = (
        _artifact_ref("schema", SCHEMA_TRANSITION_CONTEXT_V2, "5"),
        _artifact_ref("schema", SCHEMA_IR_STATE_SNAPSHOT, "6"),
        _artifact_ref("schema", SCHEMA_PINNED_STATE_CHECKPOINT_V2, "7"),
        _artifact_ref("schema", SCHEMA_SEMANTIC_REGISTRY_SNAPSHOT, "8"),
        _artifact_ref("schema", SCHEMA_SELECTION_PROFILE, "9"),
    )
    policy_ref = _artifact_ref("policy", "fi.strict.v2", "a")
    checker_ref = _artifact_ref("checker", "lawvm.transition-account-checker.v1", "b")
    registry = SemanticRegistrySnapshot(
        refs=(
            runner_ref,
            apply_ref,
            *schema_refs,
            policy_ref,
            checker_ref,
            account_ref,
            scope_ref,
        ),
        capture_boundary=boundary,
    )
    return TransitionContextDescriptorV2(
        checkpoint=checkpoint,
        deterministic_runner_ref=runner_ref,
        apply_code_ref=apply_ref,
        schema_refs=schema_refs,
        policy_ref=policy_ref,
        checker_ref=checker_ref,
        semantic_registry=registry,
        capture_boundary=boundary,
        temporal_selection_profile=_profile(),
    )


def _preflight_selection(
    context: TransitionContextDescriptorV2,
    **overrides: object,
) -> TransitionSelectionCoordinates:
    checkpoint = context.checkpoint
    values: dict[str, object] = {
        "work_id": checkpoint.work_id,
        "branch_id": checkpoint.branch_id,
        "as_of": checkpoint.as_of,
        "account_version_ref": checkpoint.account_version_ref,
        "scope_query_ref": checkpoint.scope_query_ref,
    }
    values.update(overrides)
    return TransitionSelectionCoordinates(**values)


def _resolver_evidence(subject: ExecutionSubjectDescriptor) -> AccountLocalResolverEvidence:
    return AccountLocalResolverEvidence(
        resolver_bindings=tuple(
            ResolverBindingAccountRecord(
                member_ordinal=member.member_ordinal,
                subject_leaf_hash=member.member_leaf_hash,
                binding=_resolver_binding(),
            )
            for member in subject.members
        )
    )


def _occupancy_proofs(
    subject: ExecutionSubjectDescriptor,
) -> tuple[OccupancyProofRecord, ...]:
    slot_identity = occupancy_slot_identity_for_resolver_path(
        _resolver_binding().target_path or ()
    )
    return tuple(
        _occupancy_proof_record(
            member_ordinal=member.member_ordinal,
            subject_leaf_hash=member.member_leaf_hash,
            slot_identity=slot_identity,
            observed_before=SlotState(
                identity=slot_identity,
                occupancy=OccupancyClass.SUBSTANTIVE,
            ),
        )
        for member in subject.members
    )


def _accepted_items(
    population: AccountLocalSubjectPopulation,
) -> tuple[AcceptedAccountItem, ...]:
    return tuple(
        AcceptedAccountItem(
            member_ordinal=record.member_ordinal,
            subject_leaf_hash=record.member_leaf_hash,
        )
        for record in population.dispositions.accepted_items
    )


def _mutation_boundary_evidence(
    subject: ExecutionSubjectDescriptor,
    before: ImmutableIRStateSnapshot,
    after: ImmutableIRStateSnapshot,
    *,
    strip_root_prefix: tuple[tuple[str, str], ...] = (),
) -> AccountLocalMutationBoundaryEvidence:
    frames: list[MutationBoundaryValidationFrame] = []
    for apply_sequence_ordinal, member in enumerate(subject.members):
        operation = _boundary_operation()
        frames.append(
            MutationBoundaryValidationFrame(
                member_ordinal=member.member_ordinal,
                apply_sequence_ordinal=apply_sequence_ordinal,
                subject_leaf_hash=member.member_leaf_hash,
                subject_operation_commitment=canonical_json_hash(
                    member._parsed_operation()
                ),
                operation=operation,
                operation_projection_hash=canonical_json_hash(
                    closed_legal_operation_projection(operation)
                ),
                before_state=before,
                after_state=after,
                strip_root_prefix=strip_root_prefix,
            )
        )
    return AccountLocalMutationBoundaryEvidence(frames=tuple(frames))


def _mutation_boundary_proofs(
    subject: ExecutionSubjectDescriptor,
    evidence: AccountLocalMutationBoundaryEvidence,
) -> tuple[MutationBoundaryProofAccountRecord, ...]:
    return tuple(
        MutationBoundaryProofAccountRecord(
            member_ordinal=frame.member_ordinal,
            apply_sequence_ordinal=frame.apply_sequence_ordinal,
            subject_leaf_hash=frame.subject_leaf_hash,
            proof=build_per_op_transition_boundary_proof(
                before=frame.before_state.to_ir_node(),
                after=frame.after_state.to_ir_node(),
                before_state_root=frame.before_state.snapshot_root,
                after_state_root=frame.after_state.snapshot_root,
                operation=frame.operation,
                operation_id=frame.operation.op_id,
                operation_projection_hash=frame.operation_projection_hash,
                jurisdiction=subject.members[
                    frame.member_ordinal
                ].candidate_claim.jurisdiction,
                strip_root_prefix=frame.strip_root_prefix,
            ),
        )
        for frame in evidence.frames
    )


def _preflight(
    *,
    before_state: ImmutableIRStateSnapshot | None = None,
    after_state: ImmutableIRStateSnapshot | None = None,
    context: object | None = None,
    selection: object | None = None,
    execution_subject: ExecutionSubjectDescriptor | None = None,
    occurrence_population: object | None = None,
    resolver_evidence: object | None = None,
    landed_evidence: object | None = None,
    write_receipts: object | None = None,
    write_audits: object | None = None,
    mutation_boundary_evidence: object | None = None,
    mutation_boundary_proofs: object | None = None,
    findings: object | None = None,
    migrations: object | None = None,
    authorized_noops: object | None = None,
    occupancy_proofs: object | None = None,
    accepted_items: object | None = None,
    coverage: object | None = None,
    rc0_validation: bool = False,
    rc0_validation_profile_id: str | None = None,
):
    before = before_state or _state(attrs={"marker": "before"})
    resolved_context = context or _preflight_context(before)
    resolved_selection = (
        selection
        if selection is not None
        else _preflight_selection(resolved_context)  # ty: ignore[invalid-argument-type]
    )
    subject = execution_subject or _subject()
    population = (
        occurrence_population
        if occurrence_population is not None
        else _occurrence_population(subject)
    )
    evidence = (
        resolver_evidence
        if resolver_evidence is not None
        else _resolver_evidence(subject)
    )
    landed = (
        landed_evidence
        if landed_evidence is not None
        else AccountLocalLandedEvidence(frames=())
    )
    after = after_state or before
    boundary = (
        mutation_boundary_evidence
        if mutation_boundary_evidence is not None
        else _mutation_boundary_evidence(subject, before, after)
    )
    if mutation_boundary_proofs is None and type(
        boundary
    ) is AccountLocalMutationBoundaryEvidence:
        try:
            resolved_boundary_proofs: object = _mutation_boundary_proofs(
                subject,
                boundary,
            )
        except (
            AttributeError,
            IRStateSnapshotError,
            RecursionError,
            TypeError,
            ValueError,
        ):
            resolved_boundary_proofs = ()
    else:
        resolved_boundary_proofs = (
            mutation_boundary_proofs
            if mutation_boundary_proofs is not None
            else ()
        )
    if rc0_validation and rc0_validation_profile_id is not None:
        validator = partial(
            validate_transition_account_rc0,
            validation_profile_id=rc0_validation_profile_id,
        )
    else:
        validator = (
            validate_transition_account_rc0
            if rc0_validation
            else preflight_transition_account_inputs
        )
    return validator(
        execution_subject=subject,
        transition_context=resolved_context,  # ty: ignore[invalid-argument-type]
        before_state=before,
        after_state=after,
        selection=resolved_selection,  # ty: ignore[invalid-argument-type]
        occurrence_population=population,  # ty: ignore[invalid-argument-type]
        resolver_evidence=evidence,  # ty: ignore[invalid-argument-type]
        landed_evidence=landed,  # ty: ignore[invalid-argument-type]
        write_receipts=(
            write_receipts
            if write_receipts is not None
            else (
                tuple(frame.receipt for frame in landed.frames)
                if type(landed) is AccountLocalLandedEvidence
                else ()
            )
        ),  # ty: ignore[invalid-argument-type]
        write_audits=(
            write_audits
            if write_audits is not None
            else (
                tuple(frame.audit for frame in landed.frames)
                if type(landed) is AccountLocalLandedEvidence
                else ()
            )
        ),  # ty: ignore[invalid-argument-type]
        mutation_boundary_evidence=boundary,  # ty: ignore[invalid-argument-type]
        mutation_boundary_proofs=resolved_boundary_proofs,  # ty: ignore[invalid-argument-type]
        findings=findings if findings is not None else (),  # ty: ignore[invalid-argument-type]
        migrations=migrations if migrations is not None else (),  # ty: ignore[invalid-argument-type]
        authorized_noops=(  # ty: ignore[invalid-argument-type]
            authorized_noops if authorized_noops is not None else ()
        ),
        occupancy_proofs=(
            occupancy_proofs
            if occupancy_proofs is not None
            else _occupancy_proofs(subject)
        ),  # ty: ignore[invalid-argument-type]
        accepted_items=(
            accepted_items
            if accepted_items is not None
            else (
                _accepted_items(population)
                if type(population) is AccountLocalSubjectPopulation
                else ()
            )
        ),  # ty: ignore[invalid-argument-type]
        coverage=(
            coverage
            if coverage is not None
            else (
                population.coverage
                if type(population) is AccountLocalSubjectPopulation
                else CoverageCertificate()
            )
        ),  # ty: ignore[invalid-argument-type]
    )


def _landed_states(
    before_text: str = "before",
    after_text: str = "after",
) -> tuple[ImmutableIRStateSnapshot, ImmutableIRStateSnapshot]:
    def snapshot(text: str) -> ImmutableIRStateSnapshot:
        return ImmutableIRStateSnapshot(
            exclusively_owned_root=IRNode(
                kind=IRNodeKind.BODY,
                children=(
                    IRNode(kind=IRNodeKind.SECTION, label="1", text=text),
                ),
            )
        )

    return snapshot(before_text), snapshot(after_text)


def _landed_frame(
    subject: ExecutionSubjectDescriptor,
    before: ImmutableIRStateSnapshot,
    after: ImmutableIRStateSnapshot,
    *,
    receipt_ordinal: int = 0,
    member_ordinal: int = 0,
    path: tuple[tuple[str, str], ...] = (("section", "1"),),
    audit_strip_root_prefix: tuple[tuple[str, str], ...] = (),
) -> LandedWriteValidationFrame:
    member = subject.members[member_ordinal]
    receipt = dc_replace(
        _receipt(),
        op_id=member.operation_id(),
        replaced_paths=(path,),
    )
    audit = build_observed_write_audit(
        before.to_ir_node(),
        after.to_ir_node(),
        receipt,
        strip_root_prefix=audit_strip_root_prefix,
    )
    return LandedWriteValidationFrame(
        receipt=WriteReceiptAccountRecord(
            member_ordinal=member_ordinal,
            receipt_ordinal=receipt_ordinal,
            subject_leaf_hash=member.member_leaf_hash,
            receipt=receipt,
        ),
        audit=ObservedWriteAuditAccountRecord(
            member_ordinal=member_ordinal,
            receipt_ordinal=receipt_ordinal,
            subject_leaf_hash=member.member_leaf_hash,
            audit=audit,
        ),
        before_state=before,
        after_state=after,
    )


def _two_member_landed_inputs():
    subject = _atomic_subject()
    before, middle = _landed_states("before", "middle")
    _, after = _landed_states("middle", "after")
    frames = (
        _landed_frame(subject, before, middle, member_ordinal=0, receipt_ordinal=0),
        _landed_frame(subject, middle, after, member_ordinal=1, receipt_ordinal=1),
    )
    first_boundary = _mutation_boundary_evidence(subject, before, middle).frames[0]
    second_boundary = _mutation_boundary_evidence(subject, middle, after).frames[1]
    return (
        subject,
        before,
        after,
        AccountLocalLandedEvidence(frames=frames),
        AccountLocalMutationBoundaryEvidence(
            frames=(first_boundary, second_boundary)
        ),
    )


def test_v2_preflight_rejects_zero_write_accepted_member_without_authorized_noop() -> None:
    result = _preflight()
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.ACCEPTED_MEMBER_OUTCOME_UNOWNED
    )
    assert result.authorizes_mutation is False
    assert result.rejection.authorizes_mutation is False
    assert not hasattr(result, "account")
    assert not hasattr(result, "account_root")
    assert not hasattr(result, "is_valid")


def test_occupancy_slot_parent_identity_is_typed_and_injective() -> None:
    first = occupancy_slot_identity_for_resolver_path(
        (("chapter", "1/section:2"), ("section", "3"))
    )
    second = occupancy_slot_identity_for_resolver_path(
        (("chapter:1", "section:2"), ("section", "3"))
    )
    assert first != second
    assert first.parent_path == ('["chapter","1/section:2"]',)


def test_v2_preflight_rejects_missing_duplicate_and_reordered_occupancy_proofs() -> None:
    subject = _atomic_subject()
    proofs = _occupancy_proofs(subject)
    for supplied in ((), (proofs[0], proofs[0]), tuple(reversed(proofs))):
        result = _preflight(
            execution_subject=subject,
            occupancy_proofs=supplied,
        )
        assert result.rejection.code is (
            TransitionAccountPreflightRejectionCode.OCCUPANCY_PROOF_POPULATION_MISMATCH
        )


def test_v2_preflight_rejects_stale_occupancy_proof_without_repair() -> None:
    proof = _occupancy_proofs(_subject())[0]
    cached_leaf = proof.occupancy_proof_leaf_hash
    object.__setattr__(
        proof,
        "occupancy_proof_leaf_hash",
        _hash("stale occupancy proof"),
    )
    result = _preflight(occupancy_proofs=(proof,))
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.OCCUPANCY_PROOF_IDENTITY_STALE
    )
    assert proof.occupancy_proof_leaf_hash != cached_leaf
    assert proof.occupancy_proof_leaf_hash == _hash("stale occupancy proof")


def test_v2_preflight_rejects_occupancy_member_and_slot_mismatches() -> None:
    subject = _subject()
    proof = _occupancy_proofs(subject)[0]
    wrong_member = _occupancy_proof_record(
        member_ordinal=1,
        subject_leaf_hash=proof.subject_leaf_hash,
    )
    result = _preflight(
        execution_subject=subject,
        occupancy_proofs=(wrong_member,),
    )
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.OCCUPANCY_PROOF_MEMBER_MISMATCH
    )

    wrong_slot = SlotIdentity(parent_path=(), kind="section", label="2")
    result = _preflight(
        execution_subject=subject,
        occupancy_proofs=(
            _occupancy_proof_record(
                subject_leaf_hash=proof.subject_leaf_hash,
                slot_identity=wrong_slot,
                observed_before=SlotState(
                    identity=wrong_slot,
                    occupancy=OccupancyClass.SUBSTANTIVE,
                ),
            ),
        ),
    )
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.OCCUPANCY_PROOF_SLOT_MISMATCH
    )


@pytest.mark.parametrize(
    "field_name",
    ("observed_before", "intended_action", "contract", "validated_transition"),
)
def test_v2_preflight_rejects_changed_occupancy_semantics(
    field_name: str,
) -> None:
    proof = _occupancy_proofs(_subject())[0]
    if field_name == "observed_before":
        value = dc_replace(
            proof.observed_before,
            occupancy=OccupancyClass.TOMBSTONE,
        )
    elif field_name == "intended_action":
        value = OccupancyAction.INSERT
    elif field_name == "contract":
        value = ExecutionContract(
            occupancy=OccupancyPolicy(
                primary_expected_from=frozenset(
                    {OccupancyClass.SUBSTANTIVE}
                ),
                allowed_from=frozenset({OccupancyClass.SUBSTANTIVE}),
                result=OccupancyClass.TOMBSTONE,
            )
        )
    else:
        value = None
    object.__setattr__(proof, field_name, value)
    result = _preflight(occupancy_proofs=(proof,))
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.OCCUPANCY_PROOF_SHAPE_INVALID
    )


@pytest.mark.parametrize(
    "malformed_shape",
    ("observed_before", "observed_after", "transition_carrier"),
)
def test_v2_preflight_rejects_malformed_occupancy_observation_shapes(
    malformed_shape: str,
) -> None:
    """Malformed before/after occupancy observations stay typed at preflight."""

    proof = _occupancy_proofs(_subject())[0]
    if malformed_shape == "observed_before":
        object.__setattr__(proof, "observed_before", object())
    elif malformed_shape == "observed_after":
        transition = proof.validated_transition
        assert transition is not None
        object.__setattr__(transition, "to_state", object())
    else:
        object.__setattr__(proof, "validated_transition", object())

    result = _preflight(occupancy_proofs=(proof,))
    assert type(result) is TransitionAccountPreflightResult
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.OCCUPANCY_PROOF_SHAPE_INVALID
    )
    assert result.rejection.carrier_path == "occupancy_proofs[0]"
    assert result.rejection.actual_commitment in {"TypeError", "AttributeError"}


def test_v2_preflight_rejects_occupancy_proof_subclass() -> None:
    class OccupancyProofSubclass(OccupancyProofRecord):
        pass

    proof = _occupancy_proofs(_subject())[0]
    subclass = OccupancyProofSubclass(
        member_ordinal=proof.member_ordinal,
        subject_leaf_hash=proof.subject_leaf_hash,
        slot_identity=proof.slot_identity,
        observed_before=proof.observed_before,
        intended_action=proof.intended_action,
        contract=proof.contract,
        validated_transition=proof.validated_transition,
        disposition=proof.disposition,
        reason_code=proof.reason_code,
    )
    result = _preflight(occupancy_proofs=(subclass,))
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.OCCUPANCY_PROOF_SHAPE_INVALID
    )


def test_v2_preflight_detects_occupancy_change_between_complete_captures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = transition_account_validation_module._capture_occupancy_proofs
    calls = 0

    def changed_second_capture(proofs):
        nonlocal calls
        calls += 1
        captured = original(proofs)
        if calls == 2:
            return (
                dc_replace(
                    captured[0],
                    occupancy_proof_leaf_hash=_hash("changed capture"),
                ),
            )
        return captured

    monkeypatch.setattr(
        transition_account_validation_module,
        "_capture_occupancy_proofs",
        changed_second_capture,
    )
    result = _preflight()
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.MIXED_ERA_INPUT
    )


def test_v2_preflight_rejects_missing_duplicate_and_reordered_accepted_items() -> None:
    subject = _atomic_subject()
    population = _occurrence_population(subject)
    items = _accepted_items(population)
    for supplied in ((), (items[0], items[0]), tuple(reversed(items))):
        result = _preflight(
            execution_subject=subject,
            occurrence_population=population,
            accepted_items=supplied,
        )
        assert result.rejection.code is (
            TransitionAccountPreflightRejectionCode.ACCEPTED_ITEM_POPULATION_MISMATCH
        )


def test_v2_preflight_rejects_nonaccepted_member_in_accepted_lane() -> None:
    subject = _atomic_subject()
    first, second = subject.members
    first_record = _closed_operation_subject_record(
        first, first.candidate_claim
    )
    second_record = _closed_operation_subject_record(
        second, second.candidate_claim
    )
    population = _occurrence_population(
        subject,
        accepted=(first_record,),
        rejected=(
            RejectedItem(
                item=second_record,
                reason="blocked",
                reason_code="test.blocked",
            ),
        ),
    )
    result = _preflight(
        execution_subject=subject,
        occurrence_population=population,
        accepted_items=(
            AcceptedAccountItem(
                member_ordinal=first.member_ordinal,
                subject_leaf_hash=first.member_leaf_hash,
            ),
            AcceptedAccountItem(
                member_ordinal=second.member_ordinal,
                subject_leaf_hash=second.member_leaf_hash,
            ),
        ),
    )
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.ACCEPTED_ITEM_POPULATION_MISMATCH
    )


def test_v2_preflight_rejects_stale_accepted_item_without_repair() -> None:
    item = _accepted_items(_occurrence_population(_subject()))[0]
    stale_leaf = _hash("stale accepted item")
    object.__setattr__(
        item,
        "accepted_account_item_leaf_hash",
        stale_leaf,
    )
    result = _preflight(accepted_items=(item,))
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.ACCEPTED_ITEM_IDENTITY_STALE
    )
    assert item.accepted_account_item_leaf_hash == stale_leaf


def test_v2_preflight_rejects_accepted_item_member_mismatch() -> None:
    subject = _subject()
    item = _accepted_items(_occurrence_population(subject))[0]
    wrong = AcceptedAccountItem(
        member_ordinal=item.member_ordinal + 1,
        subject_leaf_hash=item.subject_leaf_hash,
    )
    result = _preflight(
        execution_subject=subject,
        accepted_items=(wrong,),
    )
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.ACCEPTED_ITEM_MEMBER_MISMATCH
    )


def test_v2_preflight_rejects_accepted_item_subclass_and_wrong_container() -> None:
    class AcceptedItemSubclass(AcceptedAccountItem):
        pass

    item = _accepted_items(_occurrence_population(_subject()))[0]
    subclass = AcceptedItemSubclass(
        member_ordinal=item.member_ordinal,
        subject_leaf_hash=item.subject_leaf_hash,
    )
    for supplied in ((subclass,), [item]):
        result = _preflight(accepted_items=supplied)
        assert result.rejection.code is (
            TransitionAccountPreflightRejectionCode.ACCEPTED_ITEM_SHAPE_INVALID
        )


@pytest.mark.parametrize(
    ("field_name", "value"),
    (("member_ordinal", True), ("subject_leaf_hash", "not-a-hash")),
)
def test_v2_preflight_rejects_hostile_accepted_item_scalar_shape(
    field_name: str,
    value: object,
) -> None:
    item = _accepted_items(_occurrence_population(_subject()))[0]
    object.__setattr__(item, field_name, value)
    result = _preflight(accepted_items=(item,))
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.ACCEPTED_ITEM_SHAPE_INVALID
    )


def test_v2_preflight_rejects_accepted_item_resource_overflow() -> None:
    item = _accepted_items(_occurrence_population(_subject()))[0]
    result = _preflight(accepted_items=(item,) * 100_001)
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.ACCEPTED_ITEM_SHAPE_INVALID
    )


def test_v2_preflight_detects_accepted_item_change_between_complete_captures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = transition_account_validation_module._capture_accepted_items
    calls = 0

    def changed_second_capture(items):
        nonlocal calls
        calls += 1
        captured = original(items)
        if calls == 2:
            return (
                dc_replace(
                    captured[0],
                    accepted_item_leaf_hash=_hash("changed accepted capture"),
                ),
            )
        return captured

    monkeypatch.setattr(
        transition_account_validation_module,
        "_capture_accepted_items",
        changed_second_capture,
    )
    result = _preflight()
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.MIXED_ERA_INPUT
    )


@pytest.mark.parametrize(
    "coverage",
    (
        CoverageCertificate(
            unit="wrong_unit",
            total=1,
            owned=1,
        ),
        CoverageCertificate(
            unit="account_local_execution_subject_members",
            total=2,
            owned=1,
        ),
        CoverageCertificate(
            unit="account_local_execution_subject_members",
            total=1,
            owned=0,
        ),
        CoverageCertificate(
            unit="account_local_execution_subject_members",
            total=1,
            owned=1,
            benign=1,
        ),
        CoverageCertificate(
            unit="account_local_execution_subject_members",
            total=1,
            owned=1,
            residual=1,
        ),
        CoverageCertificate(
            unit="account_local_execution_subject_members",
            total=1,
            owned=1,
            violation=1,
        ),
        CoverageCertificate(
            unit="account_local_execution_subject_members",
            total=1,
            owned=1,
            totality_claimed=False,
        ),
        CoverageCertificate(
            unit="account_local_execution_subject_members",
            total=1,
            owned=0,
            benign=1,
        ),
    ),
)
def test_v2_preflight_rejects_each_changed_or_balanced_wrong_transition_coverage(
    coverage: CoverageCertificate,
) -> None:
    result = _preflight(coverage=coverage)
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.COVERAGE_POPULATION_MISMATCH
    )


def test_v2_preflight_rejects_hostile_transition_coverage_shape() -> None:
    class CoverageSubclass(CoverageCertificate):
        pass

    hostile_bool = CoverageCertificate(
        unit="account_local_execution_subject_members",
        total=1,
        owned=1,
    )
    object.__setattr__(hostile_bool, "total", True)
    hostile_overflow = CoverageCertificate(
        unit="account_local_execution_subject_members",
        total=1,
        owned=1,
    )
    object.__setattr__(hostile_overflow, "owned", 100_001)
    supplied = (
        hostile_bool,
        hostile_overflow,
        CoverageSubclass(
            unit="account_local_execution_subject_members",
            total=1,
            owned=1,
        ),
        "not-coverage",
    )
    for coverage in supplied:
        result = _preflight(coverage=coverage)
        assert result.rejection.code is (
            TransitionAccountPreflightRejectionCode.COVERAGE_SHAPE_INVALID
        )


def test_v2_preflight_detects_coverage_change_between_complete_captures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = transition_account_validation_module._capture_transition_coverage
    calls = 0

    def changed_second_capture(coverage):
        nonlocal calls
        calls += 1
        captured = original(coverage)
        if calls == 2:
            return dc_replace(captured, unit="changed_between_captures")
        return captured

    monkeypatch.setattr(
        transition_account_validation_module,
        "_capture_transition_coverage",
        changed_second_capture,
    )
    result = _preflight()
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.MIXED_ERA_INPUT
    )


def test_v2_preflight_reconstructs_one_landed_write_frame() -> None:
    subject = _subject()
    before, after = _landed_states()
    result = _preflight(
        before_state=before,
        after_state=after,
        execution_subject=subject,
        occurrence_population=_occurrence_population(subject),
        resolver_evidence=_resolver_evidence(subject),
        landed_evidence=AccountLocalLandedEvidence(
            frames=(_landed_frame(subject, before, after),)
        ),
    )
    assert type(result) is CoreTransitionAccountChecksPassed
    assert result.authorizes_mutation is False
    assert result.proves_adapter_reconstruction is False
    assert result.emits_transition_account is False


def test_rc0_validation_returns_neutral_account_only_for_verified_singleton() -> None:
    subject = _subject()
    before, after = _landed_states()
    result = _preflight(
        before_state=before,
        after_state=after,
        execution_subject=subject,
        occurrence_population=_occurrence_population(subject),
        resolver_evidence=_resolver_evidence(subject),
        landed_evidence=AccountLocalLandedEvidence(
            frames=(_landed_frame(subject, before, after),)
        ),
        rc0_validation=True,
    )
    assert type(result) is TransitionAccountValidationResultRC0
    assert (
        result.validation_status
        is TransitionAccountValidationStatusRC0.VERIFIED
    )
    assert result.account is not None
    assert result.account.recompute_root() == result.account.transition_account_root
    assert result.issues == ()
    assert result.authorizes_mutation is False
    assert result.proves_independent_reconstruction is False
    assert (
        result.validation_result_root
        == result.recompute_validation_result_root()
    )
    assert (
        result.to_canonical_dict()["transition_account_root"]
        == result.account.transition_account_root
    )


def test_rc0_validation_distinguishes_rejected_and_unsupported() -> None:
    rejected = _preflight(rc0_validation=True)
    assert type(rejected) is TransitionAccountValidationResultRC0
    assert (
        rejected.validation_status
        is TransitionAccountValidationStatusRC0.REJECTED
    )
    assert rejected.account is None
    assert rejected.issues[0].code is (
        TransitionAccountValidationIssueCodeRC0.PREFLIGHT_REJECTED
    )
    assert rejected.issues[0].preflight_rejection is not None
    assert dc_replace(rejected.issues[0].preflight_rejection) == (
        rejected.issues[0].preflight_rejection
    )

    subject, before, after, landed, boundary = _two_member_landed_inputs()
    unsupported = _preflight(
        before_state=before,
        after_state=after,
        execution_subject=subject,
        occurrence_population=_occurrence_population(subject),
        resolver_evidence=_resolver_evidence(subject),
        landed_evidence=landed,
        mutation_boundary_evidence=boundary,
        rc0_validation=True,
    )
    assert type(unsupported) is TransitionAccountValidationResultRC0
    assert (
        unsupported.validation_status
        is TransitionAccountValidationStatusRC0.UNSUPPORTED
    )
    assert unsupported.account is None
    assert unsupported.issues[0].code is (
        TransitionAccountValidationIssueCodeRC0.PROFILE_UNSUPPORTED
    )
    assert unsupported.validation_profile_id == (
        transition_account_validation_module
        .TRANSITION_ACCOUNT_VALIDATION_PROFILE_RC0
    )
    multi_member_checks = _preflight(
        before_state=before,
        after_state=after,
        execution_subject=subject,
        occurrence_population=_occurrence_population(subject),
        resolver_evidence=_resolver_evidence(subject),
        landed_evidence=landed,
        mutation_boundary_evidence=boundary,
    )
    assert type(multi_member_checks) is CoreTransitionAccountChecksPassed
    with pytest.raises(
        ValueError,
        match="violates the selected private RC0 profile",
    ):
        TransitionAccountValidationResultRC0(
            validation_status=TransitionAccountValidationStatusRC0.VERIFIED,
            validation_profile_id=(
                transition_account_validation_module
                .TRANSITION_ACCOUNT_VALIDATION_PROFILE_RC0
            ),
            account=multi_member_checks.provisional_account_value(),
            _core_checks=multi_member_checks,
            issues=(),
        )


def test_rc0_validation_requires_explicit_ordered_multi_member_profile() -> None:
    subject, before, after, landed, boundary = _two_member_landed_inputs()
    profile_id = (
        transition_account_validation_module
        .TRANSITION_ACCOUNT_VALIDATION_ORDERED_MULTI_MEMBER_ALL_WRITE_PROFILE_RC0
    )
    population = _occurrence_population(subject)
    resolver_evidence = _resolver_evidence(subject)
    default_result = _preflight(
        before_state=before,
        after_state=after,
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        landed_evidence=landed,
        mutation_boundary_evidence=boundary,
        rc0_validation=True,
    )
    assert type(default_result) is TransitionAccountValidationResultRC0
    assert (
        default_result.validation_status
        is TransitionAccountValidationStatusRC0.UNSUPPORTED
    )
    assert default_result.validation_profile_id == (
        transition_account_validation_module
        .TRANSITION_ACCOUNT_VALIDATION_PROFILE_RC0
    )

    selected_result = _preflight(
        before_state=before,
        after_state=after,
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        landed_evidence=landed,
        mutation_boundary_evidence=boundary,
        rc0_validation=True,
        rc0_validation_profile_id=profile_id,
    )
    assert type(selected_result) is TransitionAccountValidationResultRC0
    assert (
        selected_result.validation_status
        is TransitionAccountValidationStatusRC0.VERIFIED
    )
    assert selected_result.validation_profile_id == profile_id
    assert selected_result.account is not None
    assert (
        selected_result.account.recompute_root()
        == selected_result.account.transition_account_root
    )


def test_rc0_ordered_multi_member_profile_accepts_one_authorized_noop() -> None:
    subject = _atomic_subject()
    before, after = _landed_states("before", "after")
    first_boundary = _mutation_boundary_evidence(subject, before, after).frames[0]
    second_boundary = _mutation_boundary_evidence(subject, after, after).frames[1]
    boundary = AccountLocalMutationBoundaryEvidence(
        frames=(first_boundary, second_boundary)
    )
    proof_records = _mutation_boundary_proofs(subject, boundary)
    resolver_evidence = _resolver_evidence(subject)
    no_op_member = subject.members[1]
    no_op_resolver = resolver_evidence.resolver_bindings[1]
    no_op = _authorized_noop(
        member_ordinal=no_op_member.member_ordinal,
        subject_leaf_hash=no_op_member.member_leaf_hash,
        resolver_binding_id=no_op_resolver.binding.binding_id,
        mutation_boundary_proof_id=proof_records[1].proof.proof_id,
    )
    profile_id = (
        transition_account_validation_module
        .TRANSITION_ACCOUNT_VALIDATION_ORDERED_MULTI_MEMBER_ONE_AUTHORIZED_NOOP_PROFILE_RC0
    )

    result = _preflight(
        before_state=before,
        after_state=after,
        execution_subject=subject,
        occurrence_population=_occurrence_population(subject),
        resolver_evidence=resolver_evidence,
        landed_evidence=AccountLocalLandedEvidence(
            frames=(_landed_frame(subject, before, after),)
        ),
        mutation_boundary_evidence=boundary,
        authorized_noops=(no_op,),
        occupancy_proofs=_occupancy_proofs(subject)[:1],
        rc0_validation=True,
        rc0_validation_profile_id=profile_id,
    )

    assert type(result) is TransitionAccountValidationResultRC0
    assert result.validation_status is TransitionAccountValidationStatusRC0.VERIFIED
    assert result.validation_profile_id == profile_id
    assert result.account is not None
    assert result._core_checks is not None
    assert result._core_checks.retained_authorized_noops() == (no_op,)
    assert len(result._core_checks._captured_content.write_receipts) == 1


def test_rc0_ordered_multi_member_profile_rejects_singleton_without_fallback() -> None:
    subject = _subject()
    before, after = _landed_states()
    profile_id = (
        transition_account_validation_module
        .TRANSITION_ACCOUNT_VALIDATION_ORDERED_MULTI_MEMBER_ALL_WRITE_PROFILE_RC0
    )
    result = _preflight(
        before_state=before,
        after_state=after,
        execution_subject=subject,
        occurrence_population=_occurrence_population(subject),
        resolver_evidence=_resolver_evidence(subject),
        landed_evidence=AccountLocalLandedEvidence(
            frames=(_landed_frame(subject, before, after),)
        ),
        rc0_validation=True,
        rc0_validation_profile_id=profile_id,
    )

    assert type(result) is TransitionAccountValidationResultRC0
    assert (
        result.validation_status
        is TransitionAccountValidationStatusRC0.UNSUPPORTED
    )
    assert result.validation_profile_id == profile_id
    assert result.issues == (
        TransitionAccountValidationIssueRC0(
            code=TransitionAccountValidationIssueCodeRC0.PROFILE_UNSUPPORTED,
            carrier_path="execution_subject.kind",
            detail=(
                "ordered-multi-member RC0 requires an ATOMIC_GROUP subject"
            ),
        ),
    )


def test_rc0_validation_owns_unknown_and_rejects_malformed_profile_ids() -> None:
    unknown_profile_id = (
        "lawvm.transition_account_validation.unregistered.rc0"
    )
    result = _preflight(
        rc0_validation=True,
        rc0_validation_profile_id=unknown_profile_id,
    )
    assert type(result) is TransitionAccountValidationResultRC0
    assert (
        result.validation_status
        is TransitionAccountValidationStatusRC0.UNSUPPORTED
    )
    assert result.validation_profile_id == unknown_profile_id
    assert result.issues[0].code is (
        TransitionAccountValidationIssueCodeRC0.PROFILE_UNSUPPORTED
    )
    assert result.issues[0].carrier_path == "validation_profile_id"

    with pytest.raises(
        TypeError,
        match="validation_profile_id must be exactly str",
    ):
        _preflight(
            rc0_validation=True,
            rc0_validation_profile_id=cast(str, object()),
        )
    with pytest.raises(
        ValueError,
        match="bounded canonical NFC text",
    ):
        _preflight(
            rc0_validation=True,
            rc0_validation_profile_id=" malformed ",
        )


def test_rc0_validation_constructor_rechecks_the_selected_profile() -> None:
    singleton_subject = _subject()
    singleton_before, singleton_after = _landed_states()
    singleton_checks = _preflight(
        before_state=singleton_before,
        after_state=singleton_after,
        execution_subject=singleton_subject,
        occurrence_population=_occurrence_population(singleton_subject),
        resolver_evidence=_resolver_evidence(singleton_subject),
        landed_evidence=AccountLocalLandedEvidence(
            frames=(
                _landed_frame(
                    singleton_subject,
                    singleton_before,
                    singleton_after,
                ),
            )
        ),
    )
    assert type(singleton_checks) is CoreTransitionAccountChecksPassed
    multi_profile_id = (
        transition_account_validation_module
        .TRANSITION_ACCOUNT_VALIDATION_ORDERED_MULTI_MEMBER_ALL_WRITE_PROFILE_RC0
    )
    with pytest.raises(
        ValueError,
        match="violates the selected private RC0 profile",
    ):
        TransitionAccountValidationResultRC0.verified_from_core_checks(
            singleton_checks,
            validation_profile_id=multi_profile_id,
        )

    multi_subject, before, after, landed, boundary = _two_member_landed_inputs()
    multi_checks = _preflight(
        before_state=before,
        after_state=after,
        execution_subject=multi_subject,
        occurrence_population=_occurrence_population(multi_subject),
        resolver_evidence=_resolver_evidence(multi_subject),
        landed_evidence=landed,
        mutation_boundary_evidence=boundary,
    )
    assert type(multi_checks) is CoreTransitionAccountChecksPassed
    with pytest.raises(
        ValueError,
        match="violates the selected private RC0 profile",
    ):
        TransitionAccountValidationResultRC0(
            validation_status=TransitionAccountValidationStatusRC0.VERIFIED,
            validation_profile_id=(
                transition_account_validation_module
                .TRANSITION_ACCOUNT_VALIDATION_PROFILE_RC0
            ),
            account=multi_checks.provisional_account_value(),
            _core_checks=multi_checks,
            issues=(),
        )
    with pytest.raises(
        ValueError,
        match="unsupported RC0 profile",
    ):
        TransitionAccountValidationResultRC0(
            validation_status=TransitionAccountValidationStatusRC0.VERIFIED,
            validation_profile_id=(
                "lawvm.transition_account_validation.unregistered.rc0"
            ),
            account=multi_checks.provisional_account_value(),
            _core_checks=multi_checks,
            issues=(),
        )


@pytest.mark.parametrize(
    ("lane_name", "carrier_path"),
    (
        ("migrations", "migrations[0]"),
        ("authorized_noops", "authorized_noops[0]"),
    ),
)
def test_rc0_validation_rejects_malformed_records_before_profile_classification(
    lane_name: str,
    carrier_path: str,
) -> None:
    result = _preflight(
        migrations=(object(),) if lane_name == "migrations" else (),
        authorized_noops=(
            (object(),) if lane_name == "authorized_noops" else ()
        ),
        rc0_validation=True,
    )

    assert type(result) is TransitionAccountValidationResultRC0
    assert (
        result.validation_status
        is TransitionAccountValidationStatusRC0.REJECTED
    )
    assert result.issues[0].code is (
        TransitionAccountValidationIssueCodeRC0.PREFLIGHT_REJECTED
    )
    assert result.issues[0].carrier_path == carrier_path
    assert result.issues[0].preflight_rejection is not None
    assert result.issues[0].preflight_rejection.carrier_path == carrier_path


def test_rc0_validation_rejects_unstable_shared_capture_as_contradiction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    finding = _account_observation("stable")
    original = transition_account_validation_module._capture_finding_lane
    calls = 0

    def mutate_between_captures(findings):
        nonlocal calls
        captured = original(findings)
        calls += 1
        if calls == 1:
            object.__setattr__(finding, "stage", "changed-between-captures")
        return captured

    monkeypatch.setattr(
        transition_account_validation_module,
        "_capture_finding_lane",
        mutate_between_captures,
    )
    result = _preflight(
        findings=(finding,),
        rc0_validation=True,
    )

    assert type(result) is TransitionAccountValidationResultRC0
    assert (
        result.validation_status
        is TransitionAccountValidationStatusRC0.REJECTED
    )
    assert result.issues[0].code is (
        TransitionAccountValidationIssueCodeRC0.PREFLIGHT_REJECTED
    )
    assert result.issues[0].preflight_rejection is not None
    assert result.issues[0].preflight_rejection.code is (
        TransitionAccountPreflightRejectionCode.MIXED_ERA_INPUT
    )


def test_rc0_validation_result_enforces_total_status_shape() -> None:
    uncheckable = (
        TransitionAccountValidationResultRC0.uncheckable_required_primitive(
            carrier_path="primitive_manifest.before_state",
            detail="required primitive state bytes are unavailable",
        )
    )
    issue = uncheckable.issues[0]
    assert issue == TransitionAccountValidationIssueRC0(
        code=TransitionAccountValidationIssueCodeRC0.REQUIRED_PRIMITIVE_UNAVAILABLE,
        carrier_path="primitive_manifest.before_state",
        detail="required primitive state bytes are unavailable",
    )
    assert (
        uncheckable.validation_status
        is TransitionAccountValidationStatusRC0.UNCHECKABLE
    )
    changed_detail = (
        TransitionAccountValidationResultRC0.uncheckable_required_primitive(
            carrier_path="primitive_manifest.before_state",
            detail="a different required primitive is unavailable",
        )
    )
    assert (
        changed_detail.validation_result_root
        != uncheckable.validation_result_root
    )
    object.__setattr__(
        uncheckable,
        "validation_result_root",
        changed_detail.validation_result_root,
    )
    assert (
        uncheckable.validation_result_root
        != uncheckable.recompute_validation_result_root()
    )
    with pytest.raises(ValueError, match="status and issue"):
        dc_replace(
            uncheckable,
            validation_status=TransitionAccountValidationStatusRC0.REJECTED,
        )
    with pytest.raises(ValueError, match="at least one issue"):
        dc_replace(uncheckable, issues=())
    with pytest.raises(TypeError, match="validation_profile_id must be exactly str"):
        dc_replace(
            uncheckable,
            validation_profile_id=cast(str, object()),
        )
    with pytest.raises(ValueError, match="must not duplicate"):
        dc_replace(uncheckable, issues=(issue, issue))
    with pytest.raises(ValueError, match="carrier_path must be non-empty"):
        TransitionAccountValidationIssueRC0(
            code=(
                TransitionAccountValidationIssueCodeRC0
                .REQUIRED_PRIMITIVE_UNAVAILABLE
            ),
            carrier_path="",
            detail="required primitive state bytes are unavailable",
        )
    with pytest.raises(ValueError, match="requires the typed preflight"):
        TransitionAccountValidationIssueRC0(
            code=TransitionAccountValidationIssueCodeRC0.PREFLIGHT_REJECTED,
            carrier_path="before_state",
            detail="snapshot_root_stale: stale before state",
        )
    typed_rejection = TransitionAccountPreflightRejection(
        code=TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
        message="input has the wrong exact carrier type",
        carrier_path="execution_subject",
    )
    with pytest.raises(ValueError, match="misclassifies"):
        TransitionAccountValidationIssueRC0(
            code=(
                TransitionAccountValidationIssueCodeRC0
                .REQUIRED_PRIMITIVE_UNAVAILABLE
            ),
            carrier_path=typed_rejection.carrier_path,
            detail=(
                f"{typed_rejection.code.value}: {typed_rejection.message}"
            ),
            preflight_rejection=typed_rejection,
        )


def test_v2_preflight_conserves_ordered_receipt_and_audit_lanes() -> None:
    subject, before, after, landed, boundary = _two_member_landed_inputs()
    result = _preflight(
        before_state=before,
        after_state=after,
        execution_subject=subject,
        occurrence_population=_occurrence_population(subject),
        resolver_evidence=_resolver_evidence(subject),
        landed_evidence=landed,
        mutation_boundary_evidence=boundary,
    )
    assert type(result) is CoreTransitionAccountChecksPassed


def _account_observation(marker: str) -> Finding:
    return Finding(
        kind="APPLY.SCOPE_CONFIDENCE_EVIDENCE_AT_OP",
        role="observation",
        stage="apply",
        source_statute="1234/2020",
        blocking=False,
        detail={"marker": marker},
    )


def _canonical_findings(*findings: Finding) -> tuple[Finding, ...]:
    projections = [
        capture_finding_account_projection(finding) for finding in findings
    ]
    projections.sort(key=lambda projection: projection.finding_leaf_hash)
    return tuple(projection.finding for projection in projections)


def test_v2_preflight_conserves_canonical_nonblocking_finding_set() -> None:
    subject = _subject()
    before, after = _landed_states()
    findings = _canonical_findings(
        _account_observation("second"),
        _account_observation("first"),
    )
    result = _preflight(
        before_state=before,
        after_state=after,
        execution_subject=subject,
        occurrence_population=_occurrence_population(subject),
        resolver_evidence=_resolver_evidence(subject),
        landed_evidence=AccountLocalLandedEvidence(
            frames=(_landed_frame(subject, before, after),)
        ),
        findings=findings,
    )

    assert type(result) is CoreTransitionAccountChecksPassed
    assert result._captured_content.findings == findings
    assert result._captured_content.findings[0] is not findings[0]


def test_v2_preflight_rejects_duplicate_and_reordered_finding_sets() -> None:
    first, second = _canonical_findings(
        _account_observation("first"),
        _account_observation("second"),
    )
    duplicate = _preflight(findings=(first, first))
    reordered = _preflight(findings=(second, first))

    assert duplicate.rejection.code is (
        TransitionAccountPreflightRejectionCode.FINDING_LANE_DUPLICATE
    )
    assert reordered.rejection.code is (
        TransitionAccountPreflightRejectionCode.FINDING_LANE_ORDER_MISMATCH
    )


def test_v2_preflight_rejects_blocking_finding_before_account_frontier() -> None:
    finding = Finding(
        kind="APPLY.MUTATION_BOUNDARY_VIOLATION_AT_OP",
        role="violation",
        stage="apply",
        source_statute="1234/2020",
        blocking=True,
        detail={"marker": "blocking"},
    )
    result = _preflight(findings=(finding,))

    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.FINDING_BLOCKING_PRESENT
    )
    assert result.rejection.actual_commitment == finding.kind


def test_v2_preflight_rejects_malformed_and_oversized_finding_lanes() -> None:
    class FindingSubclass(Finding):
        pass

    base = _account_observation("base")
    subclass = FindingSubclass(
        kind=base.kind,
        role=base.role,
        stage=base.stage,
        source_statute=base.source_statute,
        blocking=base.blocking,
        detail=base.detail,
    )
    oversized = _account_observation("x" * 1_000_001)
    mutable_detail = _account_observation("mutable")
    object.__setattr__(mutable_detail, "detail", {"marker": "mutable"})

    for lane in ([base], (subclass,), (oversized,), (mutable_detail,)):
        result = _preflight(findings=lane)
        assert result.rejection.code is (
            TransitionAccountPreflightRejectionCode.FINDING_LANE_SHAPE_INVALID
        )


def test_v2_preflight_detects_finding_change_between_capture_passes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    finding = _account_observation("stable")
    original = transition_account_validation_module._capture_finding_lane
    calls = 0

    def mutate_between_captures(findings):
        nonlocal calls
        captured = original(findings)
        calls += 1
        if calls == 1:
            object.__setattr__(finding, "stage", "changed-between-captures")
        return captured

    monkeypatch.setattr(
        transition_account_validation_module,
        "_capture_finding_lane",
        mutate_between_captures,
    )
    result = _preflight(findings=(finding,))

    assert result.rejection.code is TransitionAccountPreflightRejectionCode.MIXED_ERA_INPUT


def test_v2_preflight_conserves_exact_empty_migration_account_lane() -> None:
    result = _preflight(migrations=())

    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.ACCEPTED_MEMBER_OUTCOME_UNOWNED
    )


def test_v2_preflight_rejects_unadmitted_and_malformed_migration_account_lanes() -> None:
    malformed_lane = _preflight(migrations=[])
    malformed_record = _preflight(migrations=(object(),))
    nonempty = _preflight(migrations=(_migration_account_record(),))

    assert malformed_lane.rejection.code is (
        TransitionAccountPreflightRejectionCode.MIGRATION_ACCOUNT_LANE_SHAPE_INVALID
    )
    assert malformed_record.rejection.code is (
        TransitionAccountPreflightRejectionCode.MIGRATION_ACCOUNT_RECORD_SHAPE_INVALID
    )
    assert nonempty.rejection.code is (
        TransitionAccountPreflightRejectionCode.MIGRATION_ACCOUNT_LANE_NOT_ADMITTED
    )


def test_v2_preflight_detects_migration_lane_change_between_capture_passes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = transition_account_validation_module._capture_migration_account_lane
    calls = 0

    def change_second_capture(migrations):
        nonlocal calls
        captured = original(migrations)
        calls += 1
        if calls == 2:
            return transition_account_validation_module._MigrationAccountLaneCapture(
                records=(_migration_account_record(),)
            )
        return captured

    monkeypatch.setattr(
        transition_account_validation_module,
        "_capture_migration_account_lane",
        change_second_capture,
    )
    result = _preflight(migrations=())

    assert result.rejection.code is TransitionAccountPreflightRejectionCode.MIXED_ERA_INPUT


def test_v2_preflight_conserves_exact_empty_authorized_noop_lane() -> None:
    result = _preflight(authorized_noops=())

    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.ACCEPTED_MEMBER_OUTCOME_UNOWNED
    )


def test_v2_preflight_rejects_unadmitted_and_malformed_authorized_noop_lanes() -> None:
    malformed_lane = _preflight(authorized_noops=[])
    malformed_record = _preflight(authorized_noops=(object(),))
    nonempty = _preflight(authorized_noops=(_authorized_noop(),))

    assert malformed_lane.rejection.code is (
        TransitionAccountPreflightRejectionCode.AUTHORIZED_NOOP_LANE_SHAPE_INVALID
    )
    assert malformed_record.rejection.code is (
        TransitionAccountPreflightRejectionCode.AUTHORIZED_NOOP_RECORD_SHAPE_INVALID
    )
    assert nonempty.rejection.code is (
        TransitionAccountPreflightRejectionCode.AUTHORIZED_NOOP_LANE_NOT_ADMITTED
    )


def test_v2_preflight_structurally_joins_noop_but_direct_core_cannot_verify_it() -> None:
    subject = _subject()
    before = _state(attrs={"marker": "before"})
    boundary = _mutation_boundary_evidence(subject, before, before)
    boundary_proofs = _mutation_boundary_proofs(subject, boundary)
    resolver = _resolver_evidence(subject)
    noop = _authorized_noop(
        subject_leaf_hash=subject.members[0].member_leaf_hash,
        resolver_binding_id=resolver.resolver_bindings[0].binding.binding_id,
        mutation_boundary_proof_id=boundary_proofs[0].proof.proof_id,
    )
    structural = _preflight(
        before_state=before,
        after_state=before,
        execution_subject=subject,
        resolver_evidence=resolver,
        mutation_boundary_evidence=boundary,
        mutation_boundary_proofs=boundary_proofs,
        authorized_noops=(noop,),
        occupancy_proofs=(),
    )

    assert type(structural) is CoreTransitionAccountChecksPassed
    assert structural.retained_authorized_noops() == (noop,)
    mismatches = (
        (
            dc_replace(noop, member_ordinal=1),
            TransitionAccountPreflightRejectionCode.AUTHORIZED_NOOP_MEMBER_MISMATCH,
        ),
        (
            dc_replace(noop, resolver_binding_id="binding:foreign"),
            TransitionAccountPreflightRejectionCode.AUTHORIZED_NOOP_RESOLVER_MISMATCH,
        ),
        (
            dc_replace(noop, mutation_boundary_proof_id="proof:foreign"),
            TransitionAccountPreflightRejectionCode.AUTHORIZED_NOOP_PROOF_MISMATCH,
        ),
    )
    for mismatched, expected_code in mismatches:
        rejected = _preflight(
            before_state=before,
            after_state=before,
            execution_subject=subject,
            resolver_evidence=resolver,
            mutation_boundary_evidence=boundary,
            mutation_boundary_proofs=boundary_proofs,
            authorized_noops=(mismatched,),
            occupancy_proofs=(),
        )
        assert type(rejected) is TransitionAccountPreflightResult
        assert rejected.rejection.code is expected_code
    stale = dc_replace(noop)
    object.__setattr__(
        stale,
        "authorized_noop_leaf_hash",
        _hash("stale authorized no-op"),
    )
    stale_result = _preflight(
        before_state=before,
        after_state=before,
        execution_subject=subject,
        resolver_evidence=resolver,
        mutation_boundary_evidence=boundary,
        mutation_boundary_proofs=boundary_proofs,
        authorized_noops=(stale,),
        occupancy_proofs=(),
    )
    assert type(stale_result) is TransitionAccountPreflightResult
    assert stale_result.rejection.code is (
        TransitionAccountPreflightRejectionCode.AUTHORIZED_NOOP_IDENTITY_STALE
    )
    profile_id = (
        "lawvm.finland.transition_account_validation."
        "singleton_repeal_target_absent_authorized_noop.rc0"
    )
    direct = _preflight(
        before_state=before,
        after_state=before,
        execution_subject=subject,
        resolver_evidence=resolver,
        mutation_boundary_evidence=boundary,
        mutation_boundary_proofs=boundary_proofs,
        authorized_noops=(noop,),
        occupancy_proofs=(),
        rc0_validation=True,
        rc0_validation_profile_id=profile_id,
    )
    assert type(direct) is TransitionAccountValidationResultRC0
    assert (
        direct.validation_status
        is TransitionAccountValidationStatusRC0.UNSUPPORTED
    )
    assert direct.account is None
    assert direct.issues[0].carrier_path == "validation_profile_id"
    with pytest.raises(
        ValueError,
        match="VERIFIED names an unsupported RC0 profile",
    ):
        TransitionAccountValidationResultRC0(
            validation_status=TransitionAccountValidationStatusRC0.VERIFIED,
            validation_profile_id=profile_id,
            account=structural.provisional_account_value(),
            _core_checks=structural,
            issues=(),
        )


def test_v2_preflight_detects_authorized_noop_change_between_capture_passes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = transition_account_validation_module._capture_authorized_noop_lane
    calls = 0

    def change_second_capture(authorized_noops):
        nonlocal calls
        captured = original(authorized_noops)
        calls += 1
        if calls == 2:
            return transition_account_validation_module._AuthorizedNoOpLaneCapture(
                records=(_authorized_noop(),)
            )
        return captured

    monkeypatch.setattr(
        transition_account_validation_module,
        "_capture_authorized_noop_lane",
        change_second_capture,
    )
    result = _preflight(authorized_noops=())

    assert result.rejection.code is TransitionAccountPreflightRejectionCode.MIXED_ERA_INPUT


def test_v2_preflight_rejects_reordered_duplicate_short_and_surplus_write_lanes() -> None:
    subject, before, after, landed, boundary = _two_member_landed_inputs()
    receipts = tuple(frame.receipt for frame in landed.frames)
    audits = tuple(frame.audit for frame in landed.frames)
    receipt_surplus = dc_replace(receipts[-1], receipt_ordinal=2)
    audit_surplus = dc_replace(audits[-1], receipt_ordinal=2)
    cases = (
        (tuple(reversed(receipts)), audits),
        ((receipts[0], receipts[0]), audits),
        (receipts[:1], audits),
        ((*receipts, receipt_surplus), audits),
        (receipts, tuple(reversed(audits))),
        (receipts, (audits[0], audits[0])),
        (receipts, audits[:1]),
        (receipts, (*audits, audit_surplus)),
    )
    for write_receipts, write_audits in cases:
        result = _preflight(
            before_state=before,
            after_state=after,
            execution_subject=subject,
            occurrence_population=_occurrence_population(subject),
            resolver_evidence=_resolver_evidence(subject),
            landed_evidence=landed,
            mutation_boundary_evidence=boundary,
            write_receipts=write_receipts,
            write_audits=write_audits,
        )
        assert result.rejection.code is (
            TransitionAccountPreflightRejectionCode.WRITE_ACCOUNT_LANES_MISMATCH
        )


def test_v2_preflight_rejects_valid_but_different_write_lane_records() -> None:
    subject = _subject()
    before, after = _landed_states()
    frame = _landed_frame(subject, before, after)
    changed_receipt = WriteReceiptAccountRecord(
        member_ordinal=frame.receipt.member_ordinal,
        receipt_ordinal=frame.receipt.receipt_ordinal,
        subject_leaf_hash=frame.receipt.subject_leaf_hash,
        receipt=dc_replace(frame.receipt.receipt, helper="different-helper"),
    )
    changed_audit = ObservedWriteAuditAccountRecord(
        member_ordinal=frame.audit.member_ordinal,
        receipt_ordinal=frame.audit.receipt_ordinal,
        subject_leaf_hash=frame.audit.subject_leaf_hash,
        audit=dc_replace(
            frame.audit.audit,
            observed_changed_paths=((('section', '2'),),),
            receipt_declared_paths=((('section', '2'),),),
        ),
    )
    wrong_header_receipt = dc_replace(
        frame.receipt,
        member_ordinal=frame.receipt.member_ordinal + 1,
    )
    wrong_operation_audit = ObservedWriteAuditAccountRecord(
        member_ordinal=frame.audit.member_ordinal,
        receipt_ordinal=frame.audit.receipt_ordinal,
        subject_leaf_hash=frame.audit.subject_leaf_hash,
        audit=dc_replace(frame.audit.audit, op_id="different-operation"),
    )
    landed = AccountLocalLandedEvidence(frames=(frame,))
    for receipts, audits in (
        ((changed_receipt,), (frame.audit,)),
        ((frame.receipt,), (changed_audit,)),
        ((wrong_header_receipt,), (frame.audit,)),
        ((frame.receipt,), (wrong_operation_audit,)),
    ):
        result = _preflight(
            before_state=before,
            after_state=after,
            execution_subject=subject,
            landed_evidence=landed,
            write_receipts=receipts,
            write_audits=audits,
        )
        assert result.rejection.code is (
            TransitionAccountPreflightRejectionCode.WRITE_ACCOUNT_LANES_MISMATCH
        )


def test_v2_preflight_rejects_stale_write_lane_identities_without_repair() -> None:
    subject = _subject()
    before, after = _landed_states()
    frame = _landed_frame(subject, before, after)
    stale_receipt = dc_replace(frame.receipt)
    stale_audit = dc_replace(frame.audit)
    stale_leaf = _hash("stale write lane")
    object.__setattr__(stale_receipt, "write_receipt_account_leaf_hash", stale_leaf)
    object.__setattr__(
        stale_audit,
        "observed_write_audit_account_leaf_hash",
        stale_leaf,
    )
    for receipts, audits, expected in (
        (
            (stale_receipt,),
            (frame.audit,),
            TransitionAccountPreflightRejectionCode.WRITE_RECEIPT_LANE_IDENTITY_STALE,
        ),
        (
            (frame.receipt,),
            (stale_audit,),
            TransitionAccountPreflightRejectionCode.WRITE_AUDIT_LANE_IDENTITY_STALE,
        ),
    ):
        result = _preflight(
            before_state=before,
            after_state=after,
            execution_subject=subject,
            landed_evidence=AccountLocalLandedEvidence(frames=(frame,)),
            write_receipts=receipts,
            write_audits=audits,
        )
        assert result.rejection.code is expected
    assert stale_receipt.write_receipt_account_leaf_hash == stale_leaf
    assert stale_audit.observed_write_audit_account_leaf_hash == stale_leaf


def test_v2_preflight_rejects_write_lane_subclasses_wrong_objects_and_lists() -> None:
    class ReceiptSubclass(WriteReceiptAccountRecord):
        pass

    class AuditSubclass(ObservedWriteAuditAccountRecord):
        pass

    subject = _subject()
    before, after = _landed_states()
    frame = _landed_frame(subject, before, after)
    receipt_subclass = ReceiptSubclass(
        member_ordinal=frame.receipt.member_ordinal,
        receipt_ordinal=frame.receipt.receipt_ordinal,
        subject_leaf_hash=frame.receipt.subject_leaf_hash,
        receipt=frame.receipt.receipt,
    )
    audit_subclass = AuditSubclass(
        member_ordinal=frame.audit.member_ordinal,
        receipt_ordinal=frame.audit.receipt_ordinal,
        subject_leaf_hash=frame.audit.subject_leaf_hash,
        audit=frame.audit.audit,
    )
    cases = (
        ([frame.receipt], (frame.audit,), TransitionAccountPreflightRejectionCode.WRITE_RECEIPT_LANE_SHAPE_INVALID),
        (("wrong",), (frame.audit,), TransitionAccountPreflightRejectionCode.WRITE_RECEIPT_LANE_SHAPE_INVALID),
        ((receipt_subclass,), (frame.audit,), TransitionAccountPreflightRejectionCode.WRITE_RECEIPT_LANE_SHAPE_INVALID),
        ((frame.receipt,), [frame.audit], TransitionAccountPreflightRejectionCode.WRITE_AUDIT_LANE_SHAPE_INVALID),
        ((frame.receipt,), ("wrong",), TransitionAccountPreflightRejectionCode.WRITE_AUDIT_LANE_SHAPE_INVALID),
        ((frame.receipt,), (audit_subclass,), TransitionAccountPreflightRejectionCode.WRITE_AUDIT_LANE_SHAPE_INVALID),
    )
    for receipts, audits, expected in cases:
        result = _preflight(write_receipts=receipts, write_audits=audits)
        assert result.rejection.code is expected


@pytest.mark.parametrize(
    ("capture_name", "leaf_field"),
    (
        ("_capture_write_receipt_lane", "receipt_leaf_hash"),
        ("_capture_write_audit_lane", "audit_leaf_hash"),
    ),
)
def test_v2_preflight_detects_write_lane_change_between_complete_captures(
    monkeypatch: pytest.MonkeyPatch,
    capture_name: str,
    leaf_field: str,
) -> None:
    original = getattr(transition_account_validation_module, capture_name)
    calls = 0

    def changed_second_capture(records):
        nonlocal calls
        calls += 1
        captured = original(records)
        if calls == 2:
            return (
                dc_replace(
                    captured[0],
                    **{leaf_field: _hash("changed write capture")},
                ),
            )
        return captured

    subject = _subject()
    before, after = _landed_states()
    frame = _landed_frame(subject, before, after)
    monkeypatch.setattr(
        transition_account_validation_module,
        capture_name,
        changed_second_capture,
    )
    result = _preflight(
        before_state=before,
        after_state=after,
        execution_subject=subject,
        landed_evidence=AccountLocalLandedEvidence(frames=(frame,)),
    )
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.MIXED_ERA_INPUT
    )


def test_v2_preflight_rejects_changed_state_without_landed_frame() -> None:
    before, after = _landed_states()
    result = _preflight(before_state=before, after_state=after)
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.LANDED_EVIDENCE_ENDPOINT_MISMATCH
    )


def test_v2_preflight_does_not_trust_substituted_operation_target() -> None:
    before = ImmutableIRStateSnapshot(
        exclusively_owned_root=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="unchanged"),
                IRNode(kind=IRNodeKind.SECTION, label="2", text="before"),
            ),
        )
    )
    after = ImmutableIRStateSnapshot(
        exclusively_owned_root=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="unchanged"),
                IRNode(kind=IRNodeKind.SECTION, label="2", text="after"),
            ),
        )
    )
    subject = _subject()
    evidence = _mutation_boundary_evidence(subject, before, after)
    substituted = LegalOperation(
        op_id=subject.members[0].operation_id(),
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "2"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="2", text="after"),
    )
    object.__setattr__(evidence.frames[0], "operation", substituted)
    object.__setattr__(
        evidence.frames[0],
        "operation_projection_hash",
        canonical_json_hash(closed_legal_operation_projection(substituted)),
    )
    result = _preflight(
        before_state=before,
        after_state=after,
        execution_subject=subject,
        landed_evidence=AccountLocalLandedEvidence(
            frames=(
                _landed_frame(
                    subject,
                    before,
                    after,
                    path=(("section", "2"),),
                ),
            )
        ),
        mutation_boundary_evidence=evidence,
    )
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_EVIDENCE_OPERATION_MISMATCH
    )


def test_boundary_capture_detaches_nested_operation_carriers() -> None:
    """The production capture owns every mutable operation witness it retains."""

    before, after = _landed_states()
    source = OperationSource(
        statute_id="act/2025",
        effective="2026-01-01",
        raw_text="replace old",
        expiry_chain=(
            ExpiryOverride(
                source_statute_id="act/2025",
                source_title="Original title",
                section_labels=frozenset({"1"}),
            ),
        ),
        source_anchor=SourceAnchor(
            source_artifact_id="artifact:act/2025",
            byte_offset=0,
            byte_len=1,
            quote_hash="sha256:" + "a" * 64,
        ),
    )
    parse_witness = transition_account_validation_module.ParseWitness(
        rule_id="parser.replace",
        source_span=(0, 2),
        resolution=transition_account_validation_module.ResolutionWitness(
            resolver_rule_id="resolver.scope",
            antecedent_span=(2, 4),
            context={"nested": {"label": "one"}},
        ),
    )
    operation = LegalOperation(
        op_id="op:fi:detach",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("section", "1"),),
            ordinals=((0, 1),),
            root="body",
        ),
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            text="after",
            attrs={"nested": {"values": [1, 2]}},
        ),
        source=source,
        applicability=(ScopePredicate(dimension="branch", includes=frozenset({"main"})),),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="old"),
            replacement="new",
        ),
        parse_witness=parse_witness,
        execution_authorization=ExecutionAuthorization(
            assessment_verdict=AssessmentVerdict.SATISFIED,
            authorization_status="assessment_satisfied",
            authorization_rule_id="rule:detach",
            owner_phase="capture",
            strict_disposition="record",
            safe_default="execute_only_after_authority_is_known",
            detail={"nested": {"label": "one"}},
        ),
        target_version_dependency=TargetVersionDependency(
            source_statute_id="base/2020",
            target=LegalAddress(path=(("section", "1"),)),
            rule_id="citation.target",
            source_span=(4, 6),
        ),
        parameter_update=ParameterUpdateSpec(
            rule_id="parameter.quantity",
            kind="quantity",
            before_value="one",
            after_value="two",
            source_clause_digest="sha256:" + "b" * 64,
        ),
        move_destination=LegalAddress(path=(("chapter", "2"),)),
    )
    operation_hash = canonical_json_hash(closed_legal_operation_projection(operation))
    frame = MutationBoundaryValidationFrame(
        member_ordinal=0,
        apply_sequence_ordinal=0,
        subject_leaf_hash=_hash("detach-member"),
        subject_operation_commitment=_hash("detach-subject"),
        operation=operation,
        operation_projection_hash=operation_hash,
        before_state=before,
        after_state=after,
    )
    captured = transition_account_validation_module._capture_mutation_boundary_evidence(
        AccountLocalMutationBoundaryEvidence(frames=(frame,))
    )
    owned = captured.frames[0].operation

    object.__setattr__(operation.payload, "text", "tampered payload")
    object.__setattr__(operation.target, "path", (("section", "99"),))
    object.__setattr__(source, "raw_text", "tampered source")
    object.__setattr__(source.expiry_chain[0], "source_title", "tampered title")
    object.__setattr__(parse_witness.resolution, "context", {"tampered": True})

    assert owned is not operation
    assert owned.payload is not operation.payload
    assert owned.target is not operation.target
    assert owned.source is not operation.source
    assert owned.parse_witness is not operation.parse_witness
    assert canonical_json_hash(closed_legal_operation_projection(owned)) == operation_hash


def test_v2_preflight_rejects_adapter_bound_operation_boundary_escape() -> None:
    before = ImmutableIRStateSnapshot(
        exclusively_owned_root=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="unchanged"),
                IRNode(kind=IRNodeKind.SECTION, label="2", text="before"),
            ),
        )
    )
    after = ImmutableIRStateSnapshot(
        exclusively_owned_root=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="unchanged"),
                IRNode(kind=IRNodeKind.SECTION, label="2", text="after"),
            ),
        )
    )
    subject = _subject()
    result = _preflight(
        before_state=before,
        after_state=after,
        execution_subject=subject,
        landed_evidence=AccountLocalLandedEvidence(
            frames=(
                _landed_frame(
                    subject,
                    before,
                    after,
                    path=(("section", "2"),),
                ),
            )
        ),
    )
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_VIOLATION
    )
    assert "section:2" in result.rejection.actual_commitment


def test_v2_preflight_rejects_unbound_root_prefix_recipe() -> None:
    before = _state(attrs={"marker": "before"})
    subject = _subject()
    evidence = _mutation_boundary_evidence(subject, before, before)
    object.__setattr__(
        evidence.frames[0],
        "strip_root_prefix",
        (("hcontainer", ""),),
    )
    result = _preflight(
        before_state=before,
        execution_subject=subject,
        mutation_boundary_evidence=evidence,
    )
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_EVIDENCE_RECIPE_MISMATCH
    )


def test_v2_preflight_blocks_string_form_declared_mutation_paths() -> None:
    before = _state(attrs={"marker": "before"})
    base_member = _subject().members[0]
    claim = dc_replace(
        base_member.candidate_claim,
        candidate=dc_replace(base_member.candidate_claim.candidate, expected_migration_paths=("section:1",)),
    )
    member = ExecutionSubjectMember(
        member_ordinal=0,
        candidate_claim=claim,
        resolver_binding_id=base_member.resolver_binding_id,
        closed_executable_operation=base_member._parsed_operation(),
    )
    subject = ExecutionSubjectDescriptor(
        kind=SubjectKind.SINGLE,
        members=(member,),
    )
    result = _preflight(
        before_state=before,
        execution_subject=subject,
    )
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_DECLARED_PATHS_UNTYPED
    )


def test_v2_preflight_rejects_boundary_frame_operation_commitment_mismatch() -> None:
    before = _state(attrs={"marker": "before"})
    subject = _subject()
    evidence = _mutation_boundary_evidence(subject, before, before)
    object.__setattr__(
        evidence.frames[0],
        "subject_operation_commitment",
        _hash("wrong-operation"),
    )
    result = _preflight(
        before_state=before,
        execution_subject=subject,
        mutation_boundary_evidence=evidence,
    )
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_EVIDENCE_OPERATION_MISMATCH
    )


def test_v2_preflight_totalizes_forged_boundary_operation_shape() -> None:
    before = _state(attrs={"marker": "before"})
    subject = _subject()
    evidence = _mutation_boundary_evidence(subject, before, before)
    object.__setattr__(evidence.frames[0].operation, "action", "replace")
    result = _preflight(
        before_state=before,
        execution_subject=subject,
        mutation_boundary_evidence=evidence,
    )
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_EVIDENCE_SHAPE_INVALID
    )


def test_v2_preflight_rejects_post_construction_boundary_apply_ordinal_tamper() -> None:
    before = _state(attrs={"marker": "before"})
    subject = _subject()
    evidence = _mutation_boundary_evidence(subject, before, before)
    object.__setattr__(evidence.frames[0], "apply_sequence_ordinal", True)

    result = _preflight(
        before_state=before,
        execution_subject=subject,
        mutation_boundary_evidence=evidence,
    )

    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_EVIDENCE_SHAPE_INVALID
    )
    assert result.rejection.carrier_path.endswith(".apply_sequence_ordinal")


def test_v2_preflight_conserves_apply_ordered_boundary_proof_lane() -> None:
    subject, before, after, landed, boundary = _two_member_landed_inputs()
    proofs = _mutation_boundary_proofs(subject, boundary)
    result = _preflight(
        before_state=before,
        after_state=after,
        execution_subject=subject,
        occurrence_population=_occurrence_population(subject),
        resolver_evidence=_resolver_evidence(subject),
        landed_evidence=landed,
        mutation_boundary_evidence=boundary,
        mutation_boundary_proofs=proofs,
    )
    assert type(result) is CoreTransitionAccountChecksPassed
    assert tuple(record.apply_sequence_ordinal for record in proofs) == (0, 1)
    assert tuple(record.member_ordinal for record in proofs) == (0, 1)


def test_v2_checked_content_is_detached_and_emits_rc_account_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture_all = transition_account_validation_module._capture_all_inputs
    captured_resolvers: list[ResolverBindingAccountRecord] = []
    captured_inputs: list = []

    def capture_twice_only(**kwargs):
        if len(captured_resolvers) == 2:
            raise AssertionError("checked content must not trigger a third capture")
        captured = capture_all(**kwargs)
        captured_inputs.append(captured)
        captured_resolvers.append(captured.resolver_evidence.records[0].record)
        return captured

    monkeypatch.setattr(
        transition_account_validation_module,
        "_capture_all_inputs",
        capture_twice_only,
    )
    subject, before, after, landed, boundary = _two_member_landed_inputs()
    context = _preflight_context(before)
    population = _occurrence_population(subject)
    resolver_evidence = _resolver_evidence(subject)
    occupancy_proofs = _occupancy_proofs(subject)
    accepted_items = _accepted_items(population)
    result = _preflight(
        before_state=before,
        after_state=after,
        context=context,
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        landed_evidence=landed,
        mutation_boundary_evidence=boundary,
        occupancy_proofs=occupancy_proofs,
        accepted_items=accepted_items,
    )

    assert type(result) is CoreTransitionAccountChecksPassed
    content = result._captured_content
    assert len(captured_resolvers) == 2
    assert content.resolver_bindings[0] is captured_resolvers[1]
    assert content.resolver_bindings[0] is not captured_resolvers[0]
    assert content.execution_subject is captured_inputs[1].subject.subject
    assert content.execution_subject is not captured_inputs[0].subject.subject
    assert content.execution_subject is not subject
    assert (
        content.transition_context_root()
        == captured_inputs[1].context.context_root
    )
    assert content.transition_context is not context
    assert content.before_state is captured_inputs[1].before_state.snapshot
    assert content.before_state is not captured_inputs[0].before_state.snapshot
    assert content.before_state is not before
    assert content.after_state is captured_inputs[1].after_state.snapshot
    assert content.after_state is not captured_inputs[0].after_state.snapshot
    assert content.after_state is not after
    assert content.execution_subject_root() == result.execution_subject_root
    assert content.transition_context_root() == result.transition_context_root
    assert content.before_state_root() == before.snapshot_root
    assert content.after_state_root() == after.snapshot_root
    assert len(content.closed_operation_subjects) == len(subject.members)
    assert len(content.resolver_bindings) == len(subject.members)
    assert len(content.write_receipts) == len(landed.frames)
    assert len(content.observed_write_audits) == len(landed.frames)
    assert len(content.mutation_boundary_proofs) == len(subject.members)
    assert len(content.occupancy_proofs) == len(subject.members)
    assert len(content.accepted_items) == len(subject.members)
    assert content.rejected_items == ()
    assert content.residuals == ()
    assert content.migrations == ()
    assert content.authorized_noops == ()
    assert content.coverage == population.coverage
    assert content.authorizes_mutation is False
    assert result.emits_transition_account is False
    assert result.emits_provisional_account_commitment is True
    value = content.account_value
    assert value.authorizes_mutation is False
    assert value.proves_validation is False
    assert value.recompute_root() == value.transition_account_root
    reconstructed_lanes = (
        transition_account_module._ReconstructedTransitionAccountLanesRC0(
            execution_subject_root=content.execution_subject_root(),
            transition_context_root=content.transition_context_root(),
            before_state_root=content.before_state_root(),
            after_state_root=content.after_state_root(),
            closed_operation_subjects=content.closed_operation_subjects,
            resolver_bindings=content.resolver_bindings,
            write_receipts=content.write_receipts,
            observed_write_audits=content.observed_write_audits,
            mutation_boundary_proofs=content.mutation_boundary_proofs,
            occupancy_proofs=content.occupancy_proofs,
            migrations=content.migrations,
            findings=content.findings,
            accepted_items=content.accepted_items,
            rejected_items=content.rejected_items,
            residuals=content.residuals,
            coverage=content.coverage,
            authorized_noops=content.authorized_noops,
        )
    )
    assert (
        transition_account_module._build_transition_account_rc0_from_reconstructed_lanes(
            reconstructed_lanes
        )
        == value
    )
    with pytest.raises(TypeError, match="exact tuple of Finding"):
        dc_replace(reconstructed_lanes, findings=(object(),))
    assert (
        value.to_canonical_dict()["before_state"]
        == before.snapshot_root
    )
    assert (
        value.to_canonical_dict()["after_state"]
        == after.snapshot_root
    )
    assert (
        type(value).from_canonical_bytes(value.to_canonical_bytes())
        == value
    )
    for forbidden in (
        "built",
        "status",
        "expected",
        "actual",
        "validation_profile_id",
        "replay_authorized",
        "publishes_state",
        "commits_state",
        "grants_execution_permit",
        "to_canonical_dict",
        "recompute_root",
    ):
        assert not hasattr(content, forbidden)

    original_context = content.transition_context

    def rebuilt_context():
        return transition_account_validation_module._rebuild_context_from_capture(
            captured_inputs[1].context,
            content.before_state,
        )

    forged_context = rebuilt_context()
    object.__setattr__(
        forged_context.deterministic_runner_ref,
        "artifact_id",
        "lawvm.apply.v2.changed",
    )
    with pytest.raises(
        ValueError,
        match="semantic_registry",
    ):
        dc_replace(
            content,
            transition_context=forged_context,
        )

    forged_context = rebuilt_context()
    object.__setattr__(
        forged_context.checkpoint,
        "before_state_snapshot_root",
        _hash("forged-retained-checkpoint-state"),
    )
    with pytest.raises(
        ValueError,
        match="before_state_snapshot_root",
    ):
        dc_replace(
            content,
            transition_context=forged_context,
        )

    forged_context = rebuilt_context()
    object.__setattr__(
        forged_context.checkpoint,
        "node_count",
        forged_context.checkpoint.node_count + 1,
    )
    with pytest.raises(
        ValueError,
        match="node_count",
    ):
        dc_replace(
            content,
            transition_context=forged_context,
        )

    forged_context = rebuilt_context()
    object.__setattr__(
        forged_context.checkpoint,
        "state_snapshot_schema",
        "lawvm.ir_state_snapshot.forged",
    )
    with pytest.raises(
        ValueError,
        match="state_snapshot_schema|unsupported state snapshot schema",
    ):
        dc_replace(
            content,
            transition_context=forged_context,
        )

    live_account_root = content.account_value.transition_account_root
    object.__setattr__(
        content.account_value,
        "transition_account_root",
        _hash("forged-live-provisional-account-root"),
    )
    with pytest.raises(
        ValueError,
        match="provisional account value disagrees",
    ):
        _ = result.provisional_account_value()
    object.__setattr__(
        content.account_value,
        "transition_account_root",
        live_account_root,
    )

    forged_content = dc_replace(content)
    object.__setattr__(
        forged_content.account_value,
        "transition_account_root",
        _hash("forged-provisional-account-root"),
    )
    with pytest.raises(
        ValueError,
        match="provisional account value disagrees",
    ):
        dc_replace(
            result,
            _captured_content=forged_content,
        )
    owned_resolver = content.resolver_bindings[0]
    caller_resolver = resolver_evidence.resolver_bindings[0]
    assert owned_resolver is not caller_resolver
    assert owned_resolver.binding is not caller_resolver.binding
    owned_resolver_leaf = owned_resolver.recompute_leaf_hash()
    object.__setattr__(caller_resolver.binding, "detail", {"caller": "tampered"})
    assert owned_resolver.recompute_leaf_hash() == owned_resolver_leaf

    owned_subject_root = content.execution_subject.recompute_root()
    object.__setattr__(subject.members[0].candidate_claim.candidate, "branch_id", "caller-tampered-branch")
    assert content.execution_subject.recompute_root() == owned_subject_root

    owned_before_root = content.before_state.recompute_root()
    object.__setattr__(before, "_canonical_json", "{}")
    assert content.before_state.recompute_root() == owned_before_root

    owned_runner_ref = content.transition_context.deterministic_runner_ref
    assert owned_runner_ref is not context.deterministic_runner_ref
    object.__setattr__(
        context.deterministic_runner_ref,
        "artifact_id",
        "caller-tampered-runner",
    )
    assert content.transition_context.deterministic_runner_ref == owned_runner_ref

    owned_occupancy = content.occupancy_proofs[0]
    caller_occupancy = occupancy_proofs[0]
    assert owned_occupancy is not caller_occupancy
    assert owned_occupancy.slot_identity is not caller_occupancy.slot_identity
    assert owned_occupancy.observed_before is not caller_occupancy.observed_before
    assert owned_occupancy.contract is not caller_occupancy.contract
    assert (
        owned_occupancy.validated_transition
        is not caller_occupancy.validated_transition
    )
    owned_occupancy_leaf = owned_occupancy.recompute_leaf_hash()
    object.__setattr__(
        caller_occupancy.observed_before,
        "tombstone_text",
        "caller tamper",
    )
    assert owned_occupancy.recompute_leaf_hash() == owned_occupancy_leaf

    owned_accepted = content.accepted_items[0]
    assert owned_accepted is not accepted_items[0]
    owned_accepted_leaf = owned_accepted.recompute_leaf_hash()
    object.__setattr__(accepted_items[0], "subject_leaf_hash", _ROOT_B)
    assert owned_accepted.recompute_leaf_hash() == owned_accepted_leaf

    owned_receipt = content.write_receipts[0]
    owned_audit = content.observed_write_audits[0]
    caller_receipt = landed.frames[0].receipt
    caller_audit = landed.frames[0].audit
    assert owned_receipt is not caller_receipt
    assert owned_audit is not caller_audit
    owned_receipt_leaf = owned_receipt.recompute_leaf_hash()
    owned_audit_leaf = owned_audit.recompute_leaf_hash()
    object.__setattr__(caller_receipt.receipt, "action", "insert")
    object.__setattr__(caller_audit.audit, "audit_status", "violation")
    assert owned_receipt.recompute_leaf_hash() == owned_receipt_leaf
    assert owned_audit.recompute_leaf_hash() == owned_audit_leaf


def test_rc_account_value_codec_is_exact_bounded_and_tamper_evident(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    subject, before, after, landed, boundary = _two_member_landed_inputs()
    result = _preflight(
        before_state=before,
        after_state=after,
        execution_subject=subject,
        occurrence_population=_occurrence_population(subject),
        resolver_evidence=_resolver_evidence(subject),
        landed_evidence=landed,
        mutation_boundary_evidence=boundary,
    )
    assert type(result) is CoreTransitionAccountChecksPassed
    content = result._captured_content
    value = content.account_value
    value_type = type(value)
    payload = value.to_canonical_bytes()

    assert value_type.from_canonical_bytes(payload) == value
    assert value_type.from_canonical_bytes(payload).to_canonical_bytes() == payload

    class LaunderedSchemaValue(value_type):
        schema = "lawvm.transition_account_content.v1"

    assert (
        LaunderedSchemaValue(
            execution_subject_root=value.execution_subject_root,
            transition_context_root=value.transition_context_root,
            category_roots=value.category_roots,
        ).to_canonical_dict()["schema"]
        == "lawvm.transition_account_content.rc0"
    )
    with pytest.raises(ValueError, match="exact RC0 value type"):
        LaunderedSchemaValue.from_canonical_bytes(payload)

    class HashSubclass(str):
        pass

    with pytest.raises(TypeError, match="execution_subject_root must be exactly str"):
        value_type(
            execution_subject_root=HashSubclass(value.execution_subject_root),
            transition_context_root=value.transition_context_root,
            category_roots=value.category_roots,
        )

    duplicate = payload.replace(
        b'"schema":',
        b'"schema":"lawvm.transition_account_content.rc0","schema":',
        1,
    )
    with pytest.raises(ValueError, match="duplicates field"):
        value_type.from_canonical_bytes(duplicate)

    missing = value.to_canonical_dict()
    del missing["finding"]
    with pytest.raises(ValueError, match="missing or unknown"):
        value_type.from_canonical_bytes(canonical_json_bytes(missing))

    unknown = value.to_canonical_dict()
    unknown["unknown"] = "sha256:" + "0" * 64
    with pytest.raises(ValueError, match="missing or unknown"):
        value_type.from_canonical_bytes(canonical_json_bytes(unknown))

    stale = value.to_canonical_dict()
    stale["write_receipt"] = _hash("different-write-receipt-root")
    with pytest.raises(ValueError, match="stale account root"):
        value_type.from_canonical_bytes(canonical_json_bytes(stale))

    with pytest.raises(ValueError, match="byte bound"):
        value_type.from_canonical_bytes(b"x" * 32_769)
    huge_integer = b'{"schema":' + b"9" * 5_000 + b',"leaf_vocabulary":[]}'
    assert len(huge_integer) < 32_768
    with pytest.raises(ValueError, match="not valid bounded JSON"):
        value_type.from_canonical_bytes(huge_integer)
    with pytest.raises(ValueError, match="not canonical"):
        value_type.from_canonical_bytes(b" " + payload)

    captured_domains: list[str] = []
    for function_name in (
        "leaf_hash",
        "detail_commitment",
        "seq_root",
        "set_root",
        "map_root",
    ):
        original = getattr(transition_account_module, function_name)

        def capture_domain(domain, *args, _original=original, **kwargs):
            captured_domains.append(domain)
            return _original(domain, *args, **kwargs)

        monkeypatch.setattr(
            transition_account_module,
            function_name,
            capture_domain,
        )
    captured_domains.clear()
    with_finding = dc_replace(
        content,
        findings=(_account_observation("rc-domain-capture"),),
    )
    assert with_finding.account_value.recompute_root() == (
        with_finding.account_value.transition_account_root
    )
    assert captured_domains
    assert all(
        domain.startswith("promotion_transition_account_content.rc0")
        for domain in captured_domains
    )
    assert all(
        "expected" not in domain and "draft" not in domain
        for domain in captured_domains
    )

    first_set_leaf = _hash("rc-set-first")
    second_set_leaf = _hash("rc-set-second")
    assert transition_account_module._rc0_set_root(
        TransitionAccountLeafKind.FINDING,
        (first_set_leaf, second_set_leaf),
    ) == transition_account_module._rc0_set_root(
        TransitionAccountLeafKind.FINDING,
        (second_set_leaf, first_set_leaf),
    )
    with pytest.raises(ValueError, match="duplicate leaf"):
        transition_account_module._rc0_set_root(
            TransitionAccountLeafKind.FINDING,
            (first_set_leaf, first_set_leaf),
        )

    reordered = dc_replace(
        content,
        write_receipts=tuple(reversed(content.write_receipts)),
        observed_write_audits=tuple(reversed(content.observed_write_audits)),
    )
    assert (
        reordered.account_value.transition_account_root
        != value.transition_account_root
    )
    with pytest.raises(ValueError, match="duplicate leaf"):
        dc_replace(
            content,
            write_receipts=content.write_receipts + (content.write_receipts[0],),
            observed_write_audits=(
                content.observed_write_audits
                + (content.observed_write_audits[0],)
            ),
        )


def test_v2_preflight_rejects_noncontiguous_boundary_apply_schedules() -> None:
    subject, before, after, landed, boundary = _two_member_landed_inputs()
    first, second = boundary.frames
    malformed_schedules = (
        (first, dc_replace(second, apply_sequence_ordinal=0)),
        (first, dc_replace(second, apply_sequence_ordinal=2)),
        (second, first),
    )

    for frames in malformed_schedules:
        result = _preflight(
            before_state=before,
            after_state=after,
            execution_subject=subject,
            occurrence_population=_occurrence_population(subject),
            resolver_evidence=_resolver_evidence(subject),
            landed_evidence=landed,
            mutation_boundary_evidence=AccountLocalMutationBoundaryEvidence(
                frames=frames
            ),
        )
        assert result.rejection.code is (
            TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_EVIDENCE_ORDER_MISMATCH
        )


def test_v2_preflight_rejects_duplicate_short_surplus_and_reordered_boundary_proofs() -> None:
    subject, before, after, landed, boundary = _two_member_landed_inputs()
    proofs = _mutation_boundary_proofs(subject, boundary)
    surplus = dc_replace(proofs[-1], member_ordinal=2)
    for supplied in (
        (proofs[0], proofs[0]),
        proofs[:1],
        (*proofs, surplus),
        tuple(reversed(proofs)),
    ):
        result = _preflight(
            before_state=before,
            after_state=after,
            execution_subject=subject,
            occurrence_population=_occurrence_population(subject),
            resolver_evidence=_resolver_evidence(subject),
            landed_evidence=landed,
            mutation_boundary_evidence=boundary,
            mutation_boundary_proofs=supplied,
        )
        assert result.rejection.code is (
            TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_PROOF_LANE_MISMATCH
        )


def test_v2_preflight_rejects_valid_but_wrong_boundary_proof_semantics() -> None:
    subject = _subject()
    before, after = _landed_states()
    boundary = _mutation_boundary_evidence(subject, before, after)
    record = _mutation_boundary_proofs(subject, boundary)[0]
    supplied_records = (
        MutationBoundaryProofAccountRecord(
            member_ordinal=record.member_ordinal,
            apply_sequence_ordinal=record.apply_sequence_ordinal,
            subject_leaf_hash=record.subject_leaf_hash,
            proof=dc_replace(record.proof, jurisdiction="se"),
        ),
        MutationBoundaryProofAccountRecord(
            member_ordinal=record.member_ordinal,
            apply_sequence_ordinal=record.apply_sequence_ordinal,
            subject_leaf_hash=record.subject_leaf_hash,
            proof=dc_replace(
                record.proof,
                changed_paths=(),
                covered_changed_paths=(),
            ),
        ),
        dc_replace(record, member_ordinal=1),
        dc_replace(record, apply_sequence_ordinal=1),
        MutationBoundaryProofAccountRecord(
            member_ordinal=record.member_ordinal,
            apply_sequence_ordinal=record.apply_sequence_ordinal,
            subject_leaf_hash=record.subject_leaf_hash,
            proof=dc_replace(record.proof, operation_id="different-operation"),
        ),
    )
    for supplied in supplied_records:
        result = _preflight(
            before_state=before,
            after_state=after,
            execution_subject=subject,
            landed_evidence=AccountLocalLandedEvidence(
                frames=(_landed_frame(subject, before, after),)
            ),
            mutation_boundary_evidence=boundary,
            mutation_boundary_proofs=(supplied,),
        )
        assert result.rejection.code is (
            TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_PROOF_LANE_MISMATCH
        )


def test_v2_preflight_rejects_stale_boundary_proof_identity_without_repair() -> None:
    subject = _subject()
    before, after = _landed_states()
    boundary = _mutation_boundary_evidence(subject, before, after)
    record, stale_proof_id, stale_detail = (
        _mutation_boundary_proofs(subject, boundary)[0]
        for _ in range(3)
    )
    stale_leaf = _hash("stale boundary proof record")
    object.__setattr__(
        record,
        "mutation_boundary_proof_account_leaf_hash",
        stale_leaf,
    )
    object.__setattr__(
        stale_proof_id,
        "proof",
        dc_replace(stale_proof_id.proof, proof_id=_hash("tampered proof id")),
    )
    object.__setattr__(
        stale_detail,
        "proof",
        dc_replace(stale_detail.proof, detail={"tampered": True}),
    )
    for supplied in (record, stale_proof_id, stale_detail):
        result = _preflight(
            before_state=before,
            after_state=after,
            execution_subject=subject,
            landed_evidence=AccountLocalLandedEvidence(
                frames=(_landed_frame(subject, before, after),)
            ),
            mutation_boundary_evidence=boundary,
            mutation_boundary_proofs=(supplied,),
        )
        assert result.rejection.code is (
            TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_PROOF_LANE_IDENTITY_STALE
        )
    assert record.mutation_boundary_proof_account_leaf_hash == stale_leaf


def test_v2_preflight_rejects_boundary_proof_lane_wrong_shapes() -> None:
    class ProofRecordSubclass(MutationBoundaryProofAccountRecord):
        pass

    subject = _subject()
    before, after = _landed_states()
    boundary = _mutation_boundary_evidence(subject, before, after)
    record = _mutation_boundary_proofs(subject, boundary)[0]
    subclass = ProofRecordSubclass(
        member_ordinal=record.member_ordinal,
        apply_sequence_ordinal=record.apply_sequence_ordinal,
        subject_leaf_hash=record.subject_leaf_hash,
        proof=record.proof,
    )
    for supplied in (
        [record],
        ("wrong",),
        (subclass,),
        (record,) * 100_001,
    ):
        result = _preflight(mutation_boundary_proofs=supplied)
        assert result.rejection.code is (
            TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_PROOF_LANE_SHAPE_INVALID
        )


def test_v2_preflight_detects_boundary_proof_change_between_complete_captures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = (
        transition_account_validation_module
        ._capture_mutation_boundary_proof_lane
    )
    calls = 0

    def changed_second_capture(records):
        nonlocal calls
        calls += 1
        captured = original(records)
        if calls == 2:
            return (
                dc_replace(
                    captured[0],
                    record_leaf_hash=_hash("changed proof capture"),
                ),
            )
        return captured

    monkeypatch.setattr(
        transition_account_validation_module,
        "_capture_mutation_boundary_proof_lane",
        changed_second_capture,
    )
    subject = _subject()
    before, after = _landed_states()
    boundary = _mutation_boundary_evidence(subject, before, after)
    result = _preflight(
        before_state=before,
        after_state=after,
        execution_subject=subject,
        landed_evidence=AccountLocalLandedEvidence(
            frames=(_landed_frame(subject, before, after),)
        ),
        mutation_boundary_evidence=boundary,
    )
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.MIXED_ERA_INPUT
    )


def test_v2_preflight_recomputes_audit_in_subject_bound_coordinates() -> None:
    prefix = (("hcontainer", ""),)

    def snapshot(text: str) -> ImmutableIRStateSnapshot:
        return ImmutableIRStateSnapshot(
            exclusively_owned_root=IRNode(
                kind=IRNodeKind.BODY,
                children=(
                    IRNode(
                        kind=IRNodeKind.HCONTAINER,
                        children=(
                            IRNode(
                                kind=IRNodeKind.SECTION,
                                label="1",
                                text=text,
                            ),
                        ),
                    ),
                ),
            )
        )

    subject = _subject_with_strip_root_prefix(prefix)
    before = snapshot("before")
    after = snapshot("after")
    boundary = _mutation_boundary_evidence(
        subject,
        before,
        after,
        strip_root_prefix=prefix,
    )
    result = _preflight(
        before_state=before,
        after_state=after,
        execution_subject=subject,
        landed_evidence=AccountLocalLandedEvidence(
            frames=(
                _landed_frame(
                    subject,
                    before,
                    after,
                    audit_strip_root_prefix=prefix,
                ),
            )
        ),
        mutation_boundary_evidence=boundary,
    )

    assert type(result) is CoreTransitionAccountChecksPassed
    assert result.authorizes_mutation is False
    assert result.emits_transition_account is False


def test_v2_preflight_rejects_direct_wrapped_prefix_alias_collision() -> None:
    prefix = (("hcontainer", ""),)

    def snapshot(direct_text: str, wrapped_text: str) -> ImmutableIRStateSnapshot:
        return ImmutableIRStateSnapshot(
            exclusively_owned_root=IRNode(
                kind=IRNodeKind.BODY,
                children=(
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="1",
                        text=direct_text,
                    ),
                    IRNode(
                        kind=IRNodeKind.HCONTAINER,
                        children=(
                            IRNode(
                                kind=IRNodeKind.SECTION,
                                label="1",
                                text=wrapped_text,
                            ),
                        ),
                    ),
                ),
            )
        )

    subject = _subject_with_strip_root_prefix(prefix)
    before = snapshot("direct before", "wrapped before")
    after = snapshot("direct after", "wrapped before")
    boundary = _mutation_boundary_evidence(
        subject,
        before,
        after,
        strip_root_prefix=prefix,
    )
    result = _preflight(
        before_state=before,
        after_state=after,
        execution_subject=subject,
        landed_evidence=AccountLocalLandedEvidence(
            frames=(
                _landed_frame(
                    subject,
                    before,
                    after,
                    audit_strip_root_prefix=prefix,
                ),
            )
        ),
        mutation_boundary_evidence=boundary,
    )

    assert type(result) is TransitionAccountPreflightResult
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_VIOLATION
    )
    assert "section:1" in result.rejection.actual_commitment


def test_v2_preflight_rejects_nonrecomputed_landed_audit() -> None:
    subject = _subject()
    before, after = _landed_states()
    frame = _landed_frame(subject, before, after)
    path = (("section", "1"),)
    wrong_audit = ObservedWriteAudit(
        op_id=frame.receipt.receipt.op_id,
        observed_changed_paths=(),
        receipt_declared_paths=(path,),
        undeclared_paths=(),
        unobserved_declared_paths=(path,),
        audit_status="violation",
    )
    result = _preflight(
        before_state=before,
        after_state=after,
        execution_subject=subject,
        occurrence_population=_occurrence_population(subject),
        resolver_evidence=_resolver_evidence(subject),
        landed_evidence=AccountLocalLandedEvidence(
            frames=(
                dc_replace(
                    frame,
                    audit=ObservedWriteAuditAccountRecord(
                        member_ordinal=0,
                        receipt_ordinal=0,
                        subject_leaf_hash=subject.members[0].member_leaf_hash,
                        audit=wrong_audit,
                    ),
                ),
            )
        ),
    )
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.LANDED_EVIDENCE_AUDIT_RECOMPUTATION_MISMATCH
    )


def test_v2_preflight_rejects_recomputed_landed_audit_violation() -> None:
    subject = _subject()
    before, after = _landed_states()
    member = subject.members[0]
    receipt = dc_replace(_receipt(), op_id=member.operation_id())
    audit = build_observed_write_audit(
        before.to_ir_node(),
        after.to_ir_node(),
        receipt,
    )
    assert audit.audit_status == "violation"
    frame = LandedWriteValidationFrame(
        receipt=WriteReceiptAccountRecord(
            0, 0, member.member_leaf_hash, receipt
        ),
        audit=ObservedWriteAuditAccountRecord(
            member_ordinal=0, receipt_ordinal=0, subject_leaf_hash=member.member_leaf_hash, audit=audit
        ),
        before_state=before,
        after_state=after,
    )
    result = _preflight(
        before_state=before,
        after_state=after,
        execution_subject=subject,
        occurrence_population=_occurrence_population(subject),
        resolver_evidence=_resolver_evidence(subject),
        landed_evidence=AccountLocalLandedEvidence(frames=(frame,)),
    )
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.LANDED_EVIDENCE_AUDIT_VIOLATION
    )


def test_v2_preflight_rejects_noncontiguous_landed_receipt_order() -> None:
    subject = _subject()
    before, after = _landed_states()
    result = _preflight(
        before_state=before,
        after_state=after,
        execution_subject=subject,
        occurrence_population=_occurrence_population(subject),
        resolver_evidence=_resolver_evidence(subject),
        landed_evidence=AccountLocalLandedEvidence(
            frames=(_landed_frame(subject, before, after, receipt_ordinal=1),)
        ),
    )
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.LANDED_EVIDENCE_RECEIPT_ORDER_INVALID
    )


def test_v2_preflight_rejects_landed_member_binding_mismatch() -> None:
    subject = _subject()
    before, after = _landed_states()
    frame = _landed_frame(subject, before, after)
    wrong_leaf = _hash("wrong landed member")
    result = _preflight(
        before_state=before,
        after_state=after,
        execution_subject=subject,
        occurrence_population=_occurrence_population(subject),
        resolver_evidence=_resolver_evidence(subject),
        landed_evidence=AccountLocalLandedEvidence(
            frames=(
                dc_replace(
                    frame,
                    receipt=WriteReceiptAccountRecord(
                        0, 0, wrong_leaf, frame.receipt.receipt
                    ),
                    audit=ObservedWriteAuditAccountRecord(
                        member_ordinal=0, receipt_ordinal=0, subject_leaf_hash=wrong_leaf, audit=frame.audit.audit
                    ),
                ),
            )
        ),
    )
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.LANDED_EVIDENCE_MEMBER_MISMATCH
    )


def test_v2_preflight_rejects_landed_operation_mismatch() -> None:
    subject = _subject()
    before, after = _landed_states()
    frame = _landed_frame(subject, before, after)
    wrong_receipt = dc_replace(frame.receipt.receipt, op_id="op:wrong")
    wrong_audit = build_observed_write_audit(
        before.to_ir_node(), after.to_ir_node(), wrong_receipt
    )
    result = _preflight(
        before_state=before,
        after_state=after,
        execution_subject=subject,
        occurrence_population=_occurrence_population(subject),
        resolver_evidence=_resolver_evidence(subject),
        landed_evidence=AccountLocalLandedEvidence(
            frames=(
                dc_replace(
                    frame,
                    receipt=WriteReceiptAccountRecord(
                        0, 0, subject.members[0].member_leaf_hash, wrong_receipt
                    ),
                    audit=ObservedWriteAuditAccountRecord(
                        member_ordinal=0, receipt_ordinal=0, subject_leaf_hash=subject.members[0].member_leaf_hash, audit=wrong_audit
                    ),
                ),
            )
        ),
    )
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.LANDED_EVIDENCE_OPERATION_MISMATCH
    )


def test_v2_preflight_rejects_discontinuous_landed_frame_chain() -> None:
    subject = _subject()
    before, middle = _landed_states("before", "middle")
    wrong_middle, after = _landed_states("other-middle", "after")
    result = _preflight(
        before_state=before,
        after_state=after,
        execution_subject=subject,
        occurrence_population=_occurrence_population(subject),
        resolver_evidence=_resolver_evidence(subject),
        landed_evidence=AccountLocalLandedEvidence(
            frames=(
                _landed_frame(subject, before, middle, receipt_ordinal=0),
                _landed_frame(subject, wrong_middle, after, receipt_ordinal=1),
            )
        ),
    )
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.LANDED_EVIDENCE_FRAME_CHAIN_MISMATCH
    )


def test_v2_preflight_rejects_wrong_landed_evidence_carrier_type() -> None:
    result = _preflight(landed_evidence=object())
    assert result.rejection.code is TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID
    assert result.rejection.carrier_path == "landed_evidence"


def test_v2_preflight_rejects_per_member_boundary_changes_without_receipts() -> None:
    subject = _atomic_subject()
    before, middle = _landed_states("before", "middle")
    operation = _boundary_operation()
    frames = tuple(
        MutationBoundaryValidationFrame(
            member_ordinal=member.member_ordinal,
            apply_sequence_ordinal=apply_sequence_ordinal,
            subject_leaf_hash=member.member_leaf_hash,
            subject_operation_commitment=canonical_json_hash(
                member._parsed_operation()
            ),
            operation=operation,
            operation_projection_hash=canonical_json_hash(
                closed_legal_operation_projection(operation)
            ),
            before_state=frame_before,
            after_state=frame_after,
        )
        for apply_sequence_ordinal, (
            member,
            frame_before,
            frame_after,
        ) in enumerate(
            (
                (subject.members[0], before, middle),
                (subject.members[1], middle, before),
            )
        )
    )

    result = _preflight(
        before_state=before,
        after_state=before,
        execution_subject=subject,
        occurrence_population=_occurrence_population(subject),
        resolver_evidence=_resolver_evidence(subject),
        landed_evidence=AccountLocalLandedEvidence(frames=()),
        mutation_boundary_evidence=AccountLocalMutationBoundaryEvidence(
            frames=frames
        ),
    )

    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.LANDED_BOUNDARY_FRAME_MISMATCH
    )


def test_v2_preflight_accepts_multiple_receipts_spanning_one_boundary_frame() -> None:
    subject = _subject()
    before, middle = _landed_states("before", "middle")
    _, after = _landed_states("middle", "after")

    result = _preflight(
        before_state=before,
        after_state=after,
        execution_subject=subject,
        occurrence_population=_occurrence_population(subject),
        resolver_evidence=_resolver_evidence(subject),
        landed_evidence=AccountLocalLandedEvidence(
            frames=(
                _landed_frame(subject, before, middle, receipt_ordinal=0),
                _landed_frame(subject, middle, after, receipt_ordinal=1),
            )
        ),
        mutation_boundary_evidence=_mutation_boundary_evidence(
            subject,
            before,
            after,
        ),
    )

    assert type(result) is CoreTransitionAccountChecksPassed


def test_v2_preflight_does_not_let_one_members_receipt_own_another_member() -> None:
    subject = _atomic_subject()
    before, after = _landed_states("before", "after")
    landed = _landed_frame(
        subject,
        before,
        after,
        member_ordinal=0,
        receipt_ordinal=0,
    )
    first_boundary = _mutation_boundary_evidence(subject, before, after).frames[0]
    second_boundary = _mutation_boundary_evidence(subject, after, after).frames[1]
    result = _preflight(
        before_state=before,
        after_state=after,
        execution_subject=subject,
        occurrence_population=_occurrence_population(subject),
        resolver_evidence=_resolver_evidence(subject),
        landed_evidence=AccountLocalLandedEvidence(frames=(landed,)),
        mutation_boundary_evidence=AccountLocalMutationBoundaryEvidence(
            frames=(first_boundary, second_boundary)
        ),
    )
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.ACCEPTED_MEMBER_OUTCOME_UNOWNED
    )
    assert result.rejection.carrier_path == "accepted_items[1]"


def test_v2_preflight_rejects_repeated_noncontiguous_member_receipt_run() -> None:
    subject = _atomic_subject()
    state_0, state_1 = _landed_states("state 0", "state 1")
    _, state_2 = _landed_states("state 1", "state 2")
    _, state_3 = _landed_states("state 2", "state 3")
    operation = _boundary_operation()
    boundary_frames = tuple(
        MutationBoundaryValidationFrame(
            member_ordinal=member.member_ordinal,
            apply_sequence_ordinal=apply_sequence_ordinal,
            subject_leaf_hash=member.member_leaf_hash,
            subject_operation_commitment=canonical_json_hash(
                member._parsed_operation()
            ),
            operation=operation,
            operation_projection_hash=canonical_json_hash(
                closed_legal_operation_projection(operation)
            ),
            before_state=frame_before,
            after_state=frame_after,
        )
        for apply_sequence_ordinal, (
            member,
            frame_before,
            frame_after,
        ) in enumerate(
            (
                (subject.members[0], state_0, state_1),
                (subject.members[1], state_1, state_2),
            )
        )
    )

    result = _preflight(
        before_state=state_0,
        after_state=state_2,
        execution_subject=subject,
        occurrence_population=_occurrence_population(subject),
        resolver_evidence=_resolver_evidence(subject),
        landed_evidence=AccountLocalLandedEvidence(
            frames=(
                _landed_frame(
                    subject,
                    state_0,
                    state_1,
                    receipt_ordinal=0,
                    member_ordinal=0,
                ),
                _landed_frame(
                    subject,
                    state_1,
                    state_2,
                    receipt_ordinal=1,
                    member_ordinal=1,
                ),
                _landed_frame(
                    subject,
                    state_2,
                    state_3,
                    receipt_ordinal=2,
                    member_ordinal=0,
                ),
            )
        ),
        mutation_boundary_evidence=AccountLocalMutationBoundaryEvidence(
            frames=boundary_frames
        ),
    )

    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.LANDED_BOUNDARY_FRAME_MISMATCH
    )
    assert "non-contiguous" in result.rejection.message


def _atomic_subject() -> ExecutionSubjectDescriptor:
    return ExecutionSubjectDescriptor(
        kind=SubjectKind.ATOMIC_GROUP,
        members=(_member(0), _member(1)),
        atomic_group_id="test:atomic:1",
    )


def test_v2_preflight_rejects_duplicate_resolver_member_evidence() -> None:
    subject = _atomic_subject()
    record = _resolver_evidence(subject).resolver_bindings[0]
    result = _preflight(
        execution_subject=subject,
        occurrence_population=_occurrence_population(subject),
        resolver_evidence=AccountLocalResolverEvidence(
            resolver_bindings=(record, record)
        ),
    )
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.RESOLVER_EVIDENCE_DUPLICATE
    )


def test_v2_preflight_rejects_resolver_evidence_shortfall() -> None:
    subject = _subject()
    result = _preflight(
        execution_subject=subject,
        resolver_evidence=AccountLocalResolverEvidence(resolver_bindings=()),
    )
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.RESOLVER_EVIDENCE_SHORTFALL
    )


def test_v2_preflight_validates_resolver_population_before_rejected_blocker() -> None:
    subject = _subject()
    member = subject.members[0]
    record = _closed_operation_subject_record(member, member.candidate_claim)
    rejected_population = _occurrence_population(
        subject,
        accepted=(),
        rejected=(RejectedItem(item=record, reason="blocked", reason_code="test.blocked"),),
    )
    result = _preflight(
        execution_subject=subject,
        occurrence_population=rejected_population,
        resolver_evidence=AccountLocalResolverEvidence(resolver_bindings=()),
    )
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.RESOLVER_EVIDENCE_SHORTFALL
    )


def test_v2_preflight_validates_resolver_population_before_pending_blocker() -> None:
    subject = _subject()
    result = _preflight(
        execution_subject=subject,
        occurrence_population=_pending_occurrence_population(
            subject, include_residual=True
        ),
        resolver_evidence=AccountLocalResolverEvidence(resolver_bindings=()),
    )
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.RESOLVER_EVIDENCE_SHORTFALL
    )


def test_v2_preflight_rejects_resolver_evidence_surplus() -> None:
    subject = _subject()
    extra = _member(1)
    evidence = _resolver_evidence(subject)
    extra_record = ResolverBindingAccountRecord(
        member_ordinal=extra.member_ordinal,
        subject_leaf_hash=extra.member_leaf_hash,
        binding=_resolver_binding(),
    )
    result = _preflight(
        execution_subject=subject,
        resolver_evidence=AccountLocalResolverEvidence(
            resolver_bindings=evidence.resolver_bindings + (extra_record,)
        ),
    )
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.RESOLVER_EVIDENCE_SURPLUS
    )


def test_v2_preflight_rejects_resolver_evidence_order_mismatch() -> None:
    subject = _atomic_subject()
    evidence = _resolver_evidence(subject)
    result = _preflight(
        execution_subject=subject,
        occurrence_population=_occurrence_population(subject),
        resolver_evidence=AccountLocalResolverEvidence(
            resolver_bindings=tuple(reversed(evidence.resolver_bindings))
        ),
    )
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.RESOLVER_EVIDENCE_ORDER_MISMATCH
    )


def test_v2_preflight_rejects_resolver_member_ordinal_mismatch() -> None:
    subject = _atomic_subject()
    records = list(_resolver_evidence(subject).resolver_bindings)
    first = records[0]
    records[0] = ResolverBindingAccountRecord(
        member_ordinal=1,
        subject_leaf_hash=first.subject_leaf_hash,
        binding=first.binding,
    )
    result = _preflight(
        execution_subject=subject,
        occurrence_population=_occurrence_population(subject),
        resolver_evidence=AccountLocalResolverEvidence(
            resolver_bindings=tuple(records)
        ),
    )
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.RESOLVER_EVIDENCE_MEMBER_MISMATCH
    )


def test_v2_preflight_rejects_resolver_binding_id_mismatch() -> None:
    subject = _subject()
    member = subject.members[0]
    target = (("section", "1"),)
    mismatched_binding = ResolverBinding(
        binding_id=binding_id_for(
            op_label="different label",
            target_text="1 §",
            rung_id="scoped_find",
            target_path=target,
        ),
        op_label="different label",
        target_text="1 §",
        target_path=target,
        binding_status="resolved",
        policy_id="fi.default.v1",
        rung_id="scoped_find",
    )
    evidence = AccountLocalResolverEvidence(
        resolver_bindings=(
            ResolverBindingAccountRecord(
                member_ordinal=member.member_ordinal,
                subject_leaf_hash=member.member_leaf_hash,
                binding=mismatched_binding,
            ),
        )
    )
    result = _preflight(execution_subject=subject, resolver_evidence=evidence)
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.RESOLVER_EVIDENCE_BINDING_ID_MISMATCH
    )


def test_v2_preflight_rejects_stale_resolver_evidence_identity() -> None:
    subject = _subject()
    evidence = _resolver_evidence(subject)
    object.__setattr__(
        evidence.resolver_bindings[0],
        "resolver_binding_account_leaf_hash",
        _hash("stale-resolver-record"),
    )
    result = _preflight(execution_subject=subject, resolver_evidence=evidence)
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.RESOLVER_EVIDENCE_IDENTITY_STALE
    )


def test_v2_preflight_rejects_nested_resolver_mutation_without_reachback() -> None:
    subject = _subject()
    evidence = _resolver_evidence(subject)
    binding = evidence.resolver_bindings[0].binding
    object.__setattr__(binding, "detail", {"mutated": "after construction"})
    result = _preflight(execution_subject=subject, resolver_evidence=evidence)
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.RESOLVER_EVIDENCE_IDENTITY_STALE
    )


@pytest.mark.parametrize(
    ("field_name", "value"),
    (("member_ordinal", 100_000), ("candidate_count", True)),
)
def test_v2_preflight_rejects_unbounded_or_nonexact_resolver_integers(
    field_name: str,
    value: object,
) -> None:
    subject = _subject()
    evidence = _resolver_evidence(subject)
    target = (
        evidence.resolver_bindings[0]
        if field_name == "member_ordinal"
        else evidence.resolver_bindings[0].binding
    )
    object.__setattr__(target, field_name, value)
    result = _preflight(execution_subject=subject, resolver_evidence=evidence)
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.RESOLVER_EVIDENCE_SHAPE_INVALID
    )


def test_v2_preflight_rejects_oversized_resolver_detail_before_hashing() -> None:
    subject = _subject()
    evidence = _resolver_evidence(subject)
    object.__setattr__(
        evidence.resolver_bindings[0].binding,
        "detail",
        {f"key-{index}": "value" for index in range(1_001)},
    )
    result = _preflight(execution_subject=subject, resolver_evidence=evidence)
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.RESOLVER_EVIDENCE_SHAPE_INVALID
    )


@pytest.mark.parametrize(
    ("field_name", "value"),
    (
        ("target_path", tuple(("section", str(index)) for index in range(65))),
        ("rejection_reasons", tuple(f"reason-{index}" for index in range(1_001))),
        ("op_label", "x" * 401),
        ("candidate_count", 10_000_001),
    ),
)
def test_v2_preflight_resolver_resource_guards_are_live(
    field_name: str,
    value: object,
) -> None:
    subject = _subject()
    evidence = _resolver_evidence(subject)
    object.__setattr__(evidence.resolver_bindings[0].binding, field_name, value)
    result = _preflight(execution_subject=subject, resolver_evidence=evidence)
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.RESOLVER_EVIDENCE_SHAPE_INVALID
    )


def test_v2_preflight_rejects_duplicate_occurrence_within_one_lane() -> None:
    subject = _subject()
    record = _closed_operation_subject_record(subject.members[0], subject.members[0].candidate_claim)
    population = _occurrence_population(subject, accepted=(record, record))
    result = _preflight(execution_subject=subject, occurrence_population=population)
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.OCCURRENCE_DUPLICATE_WITHIN_LANE
    )


def test_v2_preflight_rejects_occurrence_cross_lane_overlap() -> None:
    subject = _subject()
    record = _closed_operation_subject_record(subject.members[0], subject.members[0].candidate_claim)
    rejected = RejectedItem(item=record, reason="blocked", reason_code="test.blocked")
    population = _occurrence_population(
        subject,
        accepted=(record,),
        rejected=(rejected,),
    )
    result = _preflight(execution_subject=subject, occurrence_population=population)
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.OCCURRENCE_CROSS_LANE_OVERLAP
    )


def test_v2_preflight_rejects_occurrence_subject_shortfall() -> None:
    subject = _subject()
    population = _occurrence_population(subject, accepted=())
    result = _preflight(execution_subject=subject, occurrence_population=population)
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.OCCURRENCE_SUBJECT_SHORTFALL
    )


def test_v2_preflight_rejects_occurrence_subject_surplus() -> None:
    subject = _subject()
    member = subject.members[0]
    extra = _member(1)
    population = _occurrence_population(
        subject,
        accepted=(
            _closed_operation_subject_record(member, member.candidate_claim),
            _closed_operation_subject_record(extra, extra.candidate_claim),
        ),
    )
    result = _preflight(execution_subject=subject, occurrence_population=population)
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.OCCURRENCE_SUBJECT_SURPLUS
    )


def test_v2_preflight_rejects_reordered_clean_occurrence_population() -> None:
    subject = _atomic_subject()
    population = _occurrence_population(subject)
    reordered = _occurrence_population(
        subject,
        accepted=tuple(reversed(population.dispositions.accepted_items)),
    )

    result = _preflight(
        execution_subject=subject,
        occurrence_population=reordered,
    )

    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.OCCURRENCE_SUBJECT_ORDER_MISMATCH
    )
    assert result.rejection.carrier_path.endswith(".accepted_items")


def test_v2_preflight_rejects_occurrence_member_binding_mismatch() -> None:
    subject = _subject()
    member = subject.members[0]
    record = ClosedOperationSubjectRecord(
        member_ordinal=member.member_ordinal,
        member_leaf_hash=member.member_leaf_hash,
        candidate_claim_id=member.candidate_claim.candidate_claim_id,
        candidate_id="different-candidate",
        op_id_trace=member.operation_id(),
        resolver_binding_id=member.resolver_binding_id,
    )
    population = _occurrence_population(subject, accepted=(record,))
    result = _preflight(execution_subject=subject, occurrence_population=population)
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.OCCURRENCE_SUBJECT_BINDING_MISMATCH
    )
    assert result.rejection.carrier_path == "occurrence_population.candidate_id"


def test_v2_preflight_rejects_occurrence_coverage_mismatch() -> None:
    subject = _subject()
    population = _occurrence_population(
        subject,
        coverage=CoverageCertificate(
            unit="account_local_execution_subject_members",
            total=1,
            owned=0,
            residual=1,
        ),
    )
    result = _preflight(execution_subject=subject, occurrence_population=population)
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.OCCURRENCE_COVERAGE_MISMATCH
    )


def test_v2_preflight_rejects_integer_subclass_in_occurrence_coverage() -> None:
    class IntSubclass(int):
        pass

    subject = _subject()
    population = _occurrence_population(subject)
    object.__setattr__(population.coverage, "total", IntSubclass(1))
    result = _preflight(execution_subject=subject, occurrence_population=population)
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.OCCURRENCE_POPULATION_SHAPE_INVALID
    )


def test_v2_preflight_rejects_population_over_resource_bound_before_copying() -> None:
    subject = _subject()
    record = _closed_operation_subject_record(subject.members[0], subject.members[0].candidate_claim)
    population = _occurrence_population(subject, accepted=(record,) * 100_001)
    result = _preflight(execution_subject=subject, occurrence_population=population)
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.OCCURRENCE_POPULATION_SHAPE_INVALID
    )


def test_v2_preflight_rejects_oversized_occurrence_reason_as_typed_shape_error() -> None:
    subject = _subject()
    member = subject.members[0]
    record = _closed_operation_subject_record(member, member.candidate_claim)
    population = _occurrence_population(
        subject,
        accepted=(),
        rejected=(RejectedItem(item=record, reason="x" * 401),),
    )
    result = _preflight(execution_subject=subject, occurrence_population=population)
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.OCCURRENCE_POPULATION_SHAPE_INVALID
    )


def _pending_occurrence_population(
    subject: ExecutionSubjectDescriptor,
    *,
    include_residual: bool,
) -> AccountLocalSubjectPopulation:
    member = subject.members[0]
    record = _closed_operation_subject_record(member, member.candidate_claim)
    pending = PendingItem(
        item=record,
        reason="await commencement instrument",
        reason_code="test.await_commencement",
        condition="later_instrument",
    )
    residuals = ()
    if include_residual:
        residuals = (
            PromotionResidual(
                code="transition_occurrence_pending",
                blocking=True,
                open=True,
                subject_id=record.member_leaf_hash,
                detail_hash=transition_occurrence_pending_detail_hash(pending),
            ),
        )
    return _occurrence_population(
        subject,
        accepted=(),
        pending=(pending,),
        residuals=residuals,
    )


def test_v2_preflight_rejects_pending_occurrence_without_residual_mirror() -> None:
    subject = _subject()
    result = _preflight(
        execution_subject=subject,
        occurrence_population=_pending_occurrence_population(subject, include_residual=False),
    )
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.OCCURRENCE_PENDING_RESIDUAL_MISSING
    )


def test_v2_preflight_accounts_pending_occurrence_before_blocking_it() -> None:
    subject = _subject()
    result = _preflight(
        execution_subject=subject,
        occurrence_population=_pending_occurrence_population(subject, include_residual=True),
    )
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.OCCURRENCE_PENDING_PRESENT
    )


def test_v2_preflight_pending_mirror_equality_is_order_independent() -> None:
    subject = ExecutionSubjectDescriptor(
        kind=SubjectKind.ATOMIC_GROUP,
        members=(_member(0), _member(1)),
        atomic_group_id="test:atomic:1",
    )
    pending_items = tuple(
        PendingItem(
            item=_closed_operation_subject_record(member, member.candidate_claim),
            reason="await instrument",
            reason_code="test.await",
            condition="later_instrument",
        )
        for member in subject.members
    )
    mirrors = tuple(
        PromotionResidual(
            code="transition_occurrence_pending",
            blocking=True,
            subject_id=pending.item.member_leaf_hash,
            detail_hash=transition_occurrence_pending_detail_hash(pending),
        )
        for pending in pending_items
    )
    population = _occurrence_population(
        subject,
        accepted=(),
        pending=pending_items,
        residuals=tuple(reversed(mirrors)),
    )
    result = _preflight(execution_subject=subject, occurrence_population=population)
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.OCCURRENCE_PENDING_PRESENT
    )


def test_v2_preflight_rejects_duplicate_pending_residual_mirror() -> None:
    subject = _subject()
    population = _pending_occurrence_population(subject, include_residual=True)
    mirror = population.pending_residual_mirrors[0]
    population = AccountLocalSubjectPopulation(
        dispositions=population.dispositions,
        pending_residual_mirrors=(mirror, mirror),
        coverage=population.coverage,
    )
    result = _preflight(execution_subject=subject, occurrence_population=population)
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.OCCURRENCE_PENDING_RESIDUAL_DUPLICATE
    )


def test_v2_preflight_rejects_wrong_pending_occurrence_residual_as_missing() -> None:
    subject = _subject()
    population = _pending_occurrence_population(subject, include_residual=True)
    stale = PromotionResidual(
        code="transition_occurrence_pending",
        blocking=True,
        open=True,
        subject_id=population.pending_residual_mirrors[0].subject_id,
        detail_hash=_hash("wrong-pending-detail"),
    )
    population = AccountLocalSubjectPopulation(
        dispositions=population.dispositions,
        pending_residual_mirrors=(stale,),
        coverage=population.coverage,
    )
    result = _preflight(execution_subject=subject, occurrence_population=population)
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.OCCURRENCE_PENDING_RESIDUAL_MISSING
    )


def test_v2_preflight_rejects_surplus_occurrence_residual() -> None:
    subject = _subject()
    population = _occurrence_population(
        subject,
        residuals=(
            PromotionResidual(
                code="unowned-residual",
                blocking=True,
                subject_id="not-a-pending-occurrence",
            ),
        ),
    )
    result = _preflight(execution_subject=subject, occurrence_population=population)
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.OCCURRENCE_PENDING_RESIDUAL_SURPLUS
    )


def test_v2_preflight_accounts_rejected_occurrence_before_blocking_it() -> None:
    subject = _subject()
    member = subject.members[0]
    record = _closed_operation_subject_record(member, member.candidate_claim)
    population = _occurrence_population(
        subject,
        accepted=(),
        rejected=(RejectedItem(item=record, reason="invalid target", reason_code="test.target"),),
    )
    result = _preflight(execution_subject=subject, occurrence_population=population)
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.OCCURRENCE_REJECTED_PRESENT
    )


def test_v2_preflight_rejects_stale_occurrence_record_identity() -> None:
    subject = _subject()
    population = _occurrence_population(subject)
    record = population.dispositions.accepted_items[0]
    object.__setattr__(record, "closed_operation_subject_leaf_hash", _hash("stale-record"))
    result = _preflight(execution_subject=subject, occurrence_population=population)
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.OCCURRENCE_RECORD_IDENTITY_STALE
    )


def test_v2_preflight_rejects_legacy_context_before_any_state_join() -> None:
    result = _preflight(context=_context(), selection="not-used")
    assert result.rejection.code is TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID
    assert result.rejection.carrier_path == "transition_context"


def test_v2_preflight_rejects_attrs_complete_before_checkpoint_mismatch() -> None:
    pinned = _state(attrs={"marker": "pinned"})
    supplied = _state(attrs={"marker": "different"})
    context = _preflight_context(pinned)
    result = _preflight(
        before_state=supplied,
        context=context,
        selection=_preflight_selection(context),
    )
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.BEFORE_CHECKPOINT_ROOT_MISMATCH
    )


@pytest.mark.parametrize(
    ("field_name", "replacement"),
    (
        ("work_id", "fi:act:other"),
        ("branch_id", "other"),
        ("as_of", "2020-01-02"),
        (
            "account_version_ref",
            _artifact_ref("account_version", "fi:corpus:other", "c"),
        ),
        ("scope_query_ref", _artifact_ref("scope_query", "lawvm.scope.other.v1", "d")),
    ),
)
def test_v2_preflight_rejects_each_selection_checkpoint_mismatch(
    field_name: str,
    replacement: object,
) -> None:
    before = _state(attrs={"marker": "before"})
    context = _preflight_context(before)
    selection = _preflight_selection(context, **{field_name: replacement})
    result = _preflight(before_state=before, context=context, selection=selection)
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.SELECTION_CHECKPOINT_MISMATCH
    )
    assert result.rejection.carrier_path == f"selection.{field_name}"


def test_v2_preflight_rejects_subject_branch_checkpoint_mismatch() -> None:
    before = _state(attrs={"marker": "before"})
    context = _preflight_context(before, branch_id="main")
    result = _preflight(
        before_state=before,
        context=context,
        selection=_preflight_selection(context),
    )
    assert result.rejection.code is TransitionAccountPreflightRejectionCode.MEMBER_BRANCH_MISMATCH


def test_v2_preflight_rejects_stale_selection_identity() -> None:
    before = _state(attrs={"marker": "before"})
    context = _preflight_context(before)
    selection = _preflight_selection(context)
    object.__setattr__(selection, "selection_id", _hash("wrong-selection"))
    result = _preflight(before_state=before, context=context, selection=selection)
    assert result.rejection.code is TransitionAccountPreflightRejectionCode.SELECTION_ID_STALE


@pytest.mark.parametrize(
    ("field_name", "artifact_type", "artifact_id"),
    (
        ("account_version_ref", "account_version", "fi:corpus:same-bytes-other-locator"),
        ("scope_query_ref", "scope_query", "lawvm.scope.same-bytes-other-locator"),
    ),
)
def test_v2_preflight_rejects_same_content_at_different_selection_locator(
    field_name: str,
    artifact_type: str,
    artifact_id: str,
) -> None:
    before = _state(attrs={"marker": "before"})
    context = _preflight_context(before)
    pinned_ref = getattr(context.checkpoint, field_name)
    replacement = ArtifactRef(
        artifact_type=artifact_type,
        artifact_id=artifact_id,
        content_hash=pinned_ref.content_hash,
    )
    selection = _preflight_selection(context, **{field_name: replacement})
    result = _preflight(before_state=before, context=context, selection=selection)
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.SELECTION_CHECKPOINT_MISMATCH
    )
    assert result.rejection.carrier_path == f"selection.{field_name}"


def test_v2_preflight_rejects_stale_member_leaf_identity() -> None:
    before = _state(attrs={"marker": "before"})
    context = _preflight_context(before)
    subject = _subject()
    object.__setattr__(subject.members[0], "member_leaf_hash", _hash("wrong-member"))
    result = preflight_transition_account_inputs(
        execution_subject=subject,
        transition_context=context,
        before_state=before,
        after_state=before,
        selection=_preflight_selection(context),
        occurrence_population=_occurrence_population(_subject()),
        resolver_evidence=_resolver_evidence(_subject()),
        landed_evidence=AccountLocalLandedEvidence(frames=()),
        mutation_boundary_evidence=_mutation_boundary_evidence(
            _subject(), before, before
        ),
        mutation_boundary_proofs=(),
        findings=(),
        migrations=(),
        authorized_noops=(),
        occupancy_proofs=_occupancy_proofs(_subject()),
        accepted_items=_accepted_items(_occurrence_population(_subject())),
        coverage=_occurrence_population(_subject()).coverage,
        write_receipts=(),
        write_audits=(),
    )
    assert type(result) is TransitionAccountPreflightResult
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.SUBJECT_MEMBER_IDENTITY_STALE
    )


def test_v2_preflight_rejects_stale_subject_member_root() -> None:
    before = _state(attrs={"marker": "before"})
    context = _preflight_context(before)
    subject = _subject()
    object.__setattr__(subject, "member_root", _hash("wrong-member-root"))
    result = preflight_transition_account_inputs(
        execution_subject=subject,
        transition_context=context,
        before_state=before,
        after_state=before,
        selection=_preflight_selection(context),
        occurrence_population=_occurrence_population(_subject()),
        resolver_evidence=_resolver_evidence(_subject()),
        landed_evidence=AccountLocalLandedEvidence(frames=()),
        mutation_boundary_evidence=_mutation_boundary_evidence(
            _subject(), before, before
        ),
        mutation_boundary_proofs=(),
        findings=(),
        migrations=(),
        authorized_noops=(),
        occupancy_proofs=_occupancy_proofs(_subject()),
        accepted_items=_accepted_items(_occurrence_population(_subject())),
        coverage=_occurrence_population(_subject()).coverage,
        write_receipts=(),
        write_audits=(),
    )
    assert type(result) is TransitionAccountPreflightResult
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.SUBJECT_MEMBER_ROOT_STALE
    )


def test_v2_preflight_rejects_stale_nested_candidate_claim_identity() -> None:
    before = _state(attrs={"marker": "before"})
    context = _preflight_context(before)
    subject = _subject()
    object.__setattr__(
        subject.members[0].candidate_claim,
        "candidate_claim_id",
        _hash("wrong-claim"),
    )
    result = preflight_transition_account_inputs(
        execution_subject=subject,
        transition_context=context,
        before_state=before,
        after_state=before,
        selection=_preflight_selection(context),
        occurrence_population=_occurrence_population(_subject()),
        resolver_evidence=_resolver_evidence(_subject()),
        landed_evidence=AccountLocalLandedEvidence(frames=()),
        mutation_boundary_evidence=_mutation_boundary_evidence(
            _subject(), before, before
        ),
        mutation_boundary_proofs=(),
        findings=(),
        migrations=(),
        authorized_noops=(),
        occupancy_proofs=_occupancy_proofs(_subject()),
        accepted_items=_accepted_items(_occurrence_population(_subject())),
        coverage=_occurrence_population(_subject()).coverage,
        write_receipts=(),
        write_audits=(),
    )
    assert type(result) is TransitionAccountPreflightResult
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.SUBJECT_MEMBER_IDENTITY_STALE
    )


def test_v2_preflight_rejects_forged_single_subject_shape_before_outer_root() -> None:
    before = _state(attrs={"marker": "before"})
    context = _preflight_context(before)
    subject = _subject()
    object.__setattr__(subject, "members", (subject.members[0], _member(1)))
    result = preflight_transition_account_inputs(
        execution_subject=subject,
        transition_context=context,
        before_state=before,
        after_state=before,
        selection=_preflight_selection(context),
        occurrence_population=_occurrence_population(_subject()),
        resolver_evidence=_resolver_evidence(_subject()),
        landed_evidence=AccountLocalLandedEvidence(frames=()),
        mutation_boundary_evidence=_mutation_boundary_evidence(
            _subject(), before, before
        ),
        mutation_boundary_proofs=(),
        findings=(),
        migrations=(),
        authorized_noops=(),
        occupancy_proofs=_occupancy_proofs(_subject()),
        accepted_items=_accepted_items(_occurrence_population(_subject())),
        coverage=_occurrence_population(_subject()).coverage,
        write_receipts=(),
        write_audits=(),
    )
    assert type(result) is TransitionAccountPreflightResult
    assert result.rejection.code is TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID


def test_v2_preflight_returns_typed_context_rejection_for_forged_checkpoint() -> None:
    before = _state(attrs={"marker": "before"})
    context = _preflight_context(before)
    object.__setattr__(context.checkpoint, "state_snapshot_schema", "wrong.schema")
    result = _preflight(
        before_state=before,
        context=context,
        selection=_preflight_selection(context),
    )
    assert result.rejection.code is TransitionAccountPreflightRejectionCode.CONTEXT_ROOT_INVALID


@pytest.mark.parametrize("state_name", ("before", "after"))
def test_v2_preflight_returns_typed_rejection_for_malformed_snapshot(state_name: str) -> None:
    before = _state(attrs={"marker": "before"})
    after = _state(attrs={"marker": "after"})
    context = _preflight_context(before)
    boundary_evidence = _mutation_boundary_evidence(_subject(), before, after)
    malformed = before if state_name == "before" else after
    object.__setattr__(malformed, "_canonical_json", "{")
    result = _preflight(
        before_state=before,
        after_state=after,
        context=context,
        selection=_preflight_selection(context),
        mutation_boundary_evidence=boundary_evidence,
    )
    assert result.rejection.code is TransitionAccountPreflightRejectionCode.SNAPSHOT_ROOT_STALE
    assert result.rejection.carrier_path == f"{state_name}_state"


def test_v2_preflight_returns_typed_selection_rejection_for_malformed_nested_ref() -> None:
    before = _state(attrs={"marker": "before"})
    context = _preflight_context(before)
    selection = _preflight_selection(context)
    object.__setattr__(selection, "account_version_ref", "not-an-artifact-ref")
    result = _preflight(before_state=before, context=context, selection=selection)
    assert result.rejection.code is TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID
    assert result.rejection.carrier_path == "selection"


def test_v2_preflight_detects_external_input_change_between_complete_capture_passes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = _state(attrs={"marker": "before"})
    context = _preflight_context(before)
    selection = _preflight_selection(context)
    original_capture = transition_account_validation_module._capture_all_inputs
    calls = 0

    def interleaving_capture(**kwargs):
        nonlocal calls
        captured = original_capture(**kwargs)
        calls += 1
        if calls == 1:
            object.__setattr__(selection, "work_id", "fi:act:changed-between-passes")
            object.__setattr__(selection, "selection_id", selection.recompute_id())
        return captured

    monkeypatch.setattr(
        transition_account_validation_module,
        "_capture_all_inputs",
        interleaving_capture,
    )
    result = _preflight(before_state=before, context=context, selection=selection)
    assert result.rejection.code is TransitionAccountPreflightRejectionCode.MIXED_ERA_INPUT


def test_v2_preflight_rejection_is_detached_from_later_input_mutation() -> None:
    before = _state(attrs={"marker": "before"})
    context = _preflight_context(before)
    selection = _preflight_selection(context)
    result = _preflight(before_state=before, context=context, selection=selection)
    rejection_id = result.rejection.rejection_id
    object.__setattr__(selection, "work_id", "fi:act:changed-after-preflight")
    assert result.rejection.rejection_id == rejection_id


def test_transition_selection_coordinates_rejects_nonexistent_date() -> None:
    before = _state(attrs={"marker": "before"})
    context = _preflight_context(before)
    with pytest.raises(ValueError, match="canonical YYYY-MM-DD"):
        _preflight_selection(context, as_of="2020-02-31")


@pytest.mark.parametrize(
    "malformed_id",
    (" not-canonical ", "x" * 100_000),
)
def test_v2_preflight_stale_selection_diagnostic_cannot_break_rejection(
    malformed_id: str,
) -> None:
    before = _state(attrs={"marker": "before"})
    context = _preflight_context(before)
    selection = _preflight_selection(context)
    object.__setattr__(selection, "selection_id", malformed_id)
    result = _preflight(before_state=before, context=context, selection=selection)
    assert result.rejection.code is TransitionAccountPreflightRejectionCode.SELECTION_ID_STALE
    assert len(result.rejection.actual_commitment) <= 400


def test_v2_preflight_rejects_stale_claim_target_region_commitment() -> None:
    before = _state(attrs={"marker": "before"})
    context = _preflight_context(before)
    subject = _subject()
    object.__setattr__(
        subject.members[0].candidate_claim.candidate, "target_region_commitment", _hash("wrong-target-region")
    )
    result = preflight_transition_account_inputs(
        execution_subject=subject,
        transition_context=context,
        before_state=before,
        after_state=before,
        selection=_preflight_selection(context),
        occurrence_population=_occurrence_population(_subject()),
        resolver_evidence=_resolver_evidence(_subject()),
        landed_evidence=AccountLocalLandedEvidence(frames=()),
        mutation_boundary_evidence=_mutation_boundary_evidence(
            _subject(), before, before
        ),
        mutation_boundary_proofs=(),
        findings=(),
        migrations=(),
        authorized_noops=(),
        occupancy_proofs=_occupancy_proofs(_subject()),
        accepted_items=_accepted_items(_occurrence_population(_subject())),
        coverage=_occurrence_population(_subject()).coverage,
        write_receipts=(),
        write_audits=(),
    )
    assert type(result) is TransitionAccountPreflightResult
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.SUBJECT_MEMBER_IDENTITY_STALE
    )


def test_v2_preflight_reconstructs_member_and_rejects_invalid_resolver_text() -> None:
    before = _state(attrs={"marker": "before"})
    context = _preflight_context(before)
    subject = _subject()
    member = subject.members[0]
    object.__setattr__(member, "resolver_binding_id", " ")
    live_member_leaf = member.recompute_leaf_hash()
    object.__setattr__(member, "member_leaf_hash", live_member_leaf)
    member_root = seq_root("promotion_execution_subject_member", [live_member_leaf])
    object.__setattr__(subject, "member_root", member_root)
    object.__setattr__(subject, "execution_subject_root", subject.recompute_root())
    result = preflight_transition_account_inputs(
        execution_subject=subject,
        transition_context=context,
        before_state=before,
        after_state=before,
        selection=_preflight_selection(context),
        occurrence_population=_occurrence_population(_subject()),
        resolver_evidence=_resolver_evidence(_subject()),
        landed_evidence=AccountLocalLandedEvidence(frames=()),
        mutation_boundary_evidence=_mutation_boundary_evidence(
            _subject(), before, before
        ),
        mutation_boundary_proofs=(),
        findings=(),
        migrations=(),
        authorized_noops=(),
        occupancy_proofs=_occupancy_proofs(_subject()),
        accepted_items=_accepted_items(_occurrence_population(_subject())),
        coverage=_occurrence_population(_subject()).coverage,
        write_receipts=(),
        write_audits=(),
    )
    assert type(result) is TransitionAccountPreflightResult
    assert result.rejection.code is TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID


def test_v2_preflight_maps_shared_boundary_generation_change_to_mixed_era(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = _state(attrs={"marker": "before"})
    context = _preflight_context(before)
    selection = _preflight_selection(context)
    boundary = context._capture_boundary
    original_capture = transition_account_validation_module._capture_all_inputs
    calls = 0

    def capture_and_bump(**kwargs):
        nonlocal calls
        captured = original_capture(**kwargs)
        calls += 1
        if calls == 1:
            boundary.mutate(lambda: None)
        return captured

    monkeypatch.setattr(
        transition_account_validation_module,
        "_capture_all_inputs",
        capture_and_bump,
    )
    result = _preflight(before_state=before, context=context, selection=selection)
    assert result.rejection.code is TransitionAccountPreflightRejectionCode.MIXED_ERA_INPUT


def test_v2_preflight_detects_population_change_between_complete_captures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    subject = _subject()
    member = subject.members[0]
    population = _occurrence_population(subject)
    replacement = ClosedOperationSubjectRecord(
        member_ordinal=member.member_ordinal,
        member_leaf_hash=member.member_leaf_hash,
        candidate_claim_id=member.candidate_claim.candidate_claim_id,
        candidate_id="changed-between-captures",
        op_id_trace=member.operation_id(),
        resolver_binding_id=member.resolver_binding_id,
    )
    original_capture = transition_account_validation_module._capture_population
    calls = 0

    def capture_then_change(value):
        nonlocal calls
        captured = original_capture(value)
        calls += 1
        if calls == 1:
            object.__setattr__(value.dispositions, "accepted_items", (replacement,))
        return captured

    monkeypatch.setattr(
        transition_account_validation_module,
        "_capture_population",
        capture_then_change,
    )
    result = _preflight(
        execution_subject=subject,
        occurrence_population=population,
    )
    assert result.rejection.code is TransitionAccountPreflightRejectionCode.MIXED_ERA_INPUT


def test_v2_preflight_detects_resolver_change_between_complete_captures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    subject = _atomic_subject()
    evidence = _resolver_evidence(subject)
    original_capture = transition_account_validation_module._capture_resolver_evidence
    calls = 0

    def capture_then_reorder(value):
        nonlocal calls
        captured = original_capture(value)
        calls += 1
        if calls == 1:
            object.__setattr__(
                value,
                "resolver_bindings",
                tuple(reversed(value.resolver_bindings)),
            )
        return captured

    monkeypatch.setattr(
        transition_account_validation_module,
        "_capture_resolver_evidence",
        capture_then_reorder,
    )
    result = _preflight(
        execution_subject=subject,
        occurrence_population=_occurrence_population(subject),
        resolver_evidence=evidence,
    )
    assert result.rejection.code is TransitionAccountPreflightRejectionCode.MIXED_ERA_INPUT


def test_v2_preflight_detects_landed_change_between_complete_captures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    subject = _subject()
    before, after = _landed_states()
    evidence = AccountLocalLandedEvidence(
        frames=(_landed_frame(subject, before, after),)
    )
    original_capture = transition_account_validation_module._capture_landed_evidence
    calls = 0

    def capture_then_remove(value):
        nonlocal calls
        captured = original_capture(value)
        calls += 1
        if calls == 1:
            object.__setattr__(value, "frames", ())
        return captured

    monkeypatch.setattr(
        transition_account_validation_module,
        "_capture_landed_evidence",
        capture_then_remove,
    )
    result = _preflight(
        before_state=before,
        after_state=after,
        execution_subject=subject,
        occurrence_population=_occurrence_population(subject),
        resolver_evidence=_resolver_evidence(subject),
        landed_evidence=evidence,
    )
    assert result.rejection.code is TransitionAccountPreflightRejectionCode.MIXED_ERA_INPUT


def test_v2_preflight_rejects_same_locator_with_different_account_content() -> None:
    before = _state(attrs={"marker": "before"})
    context = _preflight_context(before)
    pinned = context.checkpoint.account_version_ref
    replacement = ArtifactRef(
        artifact_type=pinned.artifact_type,
        artifact_id=pinned.artifact_id,
        content_hash=_hash("different-account-content"),
    )
    result = _preflight(
        before_state=before,
        context=context,
        selection=_preflight_selection(context, account_version_ref=replacement),
    )
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.SELECTION_CHECKPOINT_MISMATCH
    )


def test_v2_preflight_maps_nested_context_generation_change_to_mixed_era(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = _state(attrs={"marker": "before"})
    context = _preflight_context(before)
    original_capture = TransitionContextDescriptorV2._capture_identity_body_once
    calls = 0

    def capture_and_bump(self):
        nonlocal calls
        calls += 1
        if calls == 1:
            self._capture_boundary.mutate(lambda: None)
        return original_capture(self)

    monkeypatch.setattr(
        TransitionContextDescriptorV2,
        "_capture_identity_body_once",
        capture_and_bump,
    )
    result = _preflight(
        before_state=before,
        context=context,
        selection=_preflight_selection(context),
    )
    assert result.rejection.code is TransitionAccountPreflightRejectionCode.MIXED_ERA_INPUT


@pytest.mark.parametrize(
    "field_name",
    ("carrier_path", "expected_commitment", "actual_commitment"),
)
def test_preflight_rejection_carrier_itself_bounds_every_diagnostic_field(
    field_name: str,
) -> None:
    values = {
        "code": TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
        "message": "bounded message",
        "carrier_path": "",
        "expected_commitment": "",
        "actual_commitment": "",
    }
    values[field_name] = "x" * 401
    with pytest.raises(ValueError, match="bounded diagnostic length"):
        TransitionAccountPreflightRejection(**values)


def test_both_claim_reconstruction_boundaries_detach_candidate_and_scope() -> None:
    from lawvm.core.promotion_chain_carriers.transition_account import _validated_candidate_claim
    from lawvm.core.promotion_chain_carriers.transition_account_validation import _owned_claim

    original = _subject().members[0].candidate_claim
    for reconstruct in (_validated_candidate_claim, _owned_claim):
        source = dc_replace(
            original,
            candidate=dc_replace(original.candidate, effective_time_scope=dc_replace(original.effective_time_scope())),
        )
        owned = reconstruct(source, "test.claim")
        assert owned.candidate is not source.candidate
        assert owned.effective_time_scope() is not source.effective_time_scope()
        expected = owned.to_canonical_dict()
        object.__setattr__(source.candidate, "branch_id", "foreign-external-branch")
        object.__setattr__(source.effective_time_scope(), "valid_from", "2099-01-01")
        assert owned.to_canonical_dict() == expected


@pytest.mark.parametrize(
    "field_name", ("target_region_commitment", "operation_materiality_commitment", "candidate_record_leaf_hash")
)
def test_both_claim_reconstruction_boundaries_check_nested_record_caches(field_name: str) -> None:
    from lawvm.core.promotion_chain_carriers.transition_account import _validated_candidate_claim
    from lawvm.core.promotion_chain_carriers.transition_account_validation import _owned_claim

    for reconstruct in (_validated_candidate_claim, _owned_claim):
        source = _subject().members[0].candidate_claim
        object.__setattr__(source.candidate, field_name, _hash(f"foreign-nested-{field_name}"))
        with pytest.raises((TypeError, ValueError), match="candidate|cached"):
            reconstruct(source, "test.claim")
