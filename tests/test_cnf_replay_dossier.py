"""Production-dossier qualification tests for the CNF selected-state seam."""

import os
from types import SimpleNamespace
from typing import cast

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.claim_surface_manifest import ClaimSpec, ClaimSurfaceManifest
from lawvm.core.cnf_foundation import CNFIntrinsicIdentity, CNFStatus
from lawvm.core.cnf_replay_dossier import (
    CNFReplayContextEvidence,
    CNFReplayDossier,
    CNFReplayDossierBlockerCode,
    CNFReplayDossierQualification,
    qualify_replay_dossier,
)
from lawvm.core.cnf_selected_state_adapter import CNFNodeIdentityBinding
from lawvm.core.cnf_selected_state_qualification import (
    CNFQualificationStatus,
    CNFSelectedStateOwnerEvidence,
)
from lawvm.core.ir import IRNode
from tests.fixtures.result_containment_model.result_containment import (
    BlockerEntry,
    BlockerLedger,
    CheckedReconstructionInput,
    ProvisionalReplay,
    ResultContainmentCode,
    ResultContainmentError,
    ResultContext,
    TransitionAccountReference,
    construct_checked_reconstruction,
)
from lawvm.core.public_claim_evaluation import (
    AtomicClaimKind,
    ClaimContext,
    ContextBinding,
    ContextKind,
    EvaluationVerdict,
    EvaluatorPolicyBinding,
    PublicClaimEvaluationError,
    PublicClaimPolicy,
    PublicClaimRule,
    evaluate_cnf_replay_dossier_fact,
    evaluate_claim,
)
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.cnf_replay_dossier import replay_result_to_cnf_dossier
from lawvm.substrate.roots import leaf_hash
from tests.corpus_pin_helpers import replay_xml_for_test

def _hash(seed: str) -> str:
    return leaf_hash("test.cnf.replay_dossier", {"seed": seed})


def _complete_context() -> CNFReplayContextEvidence:
    return CNFReplayContextEvidence(
        jurisdiction="zz",
        frontend_id="typed-replay",
        work_id="zz:work:1",
        as_of="2025-01-01",
        applicability_id="all",
        language="und",
        branch_id="actual",
        selected_source_id="source:owner",
        history_head=_hash("history"),
        source_account_head=_hash("source-account"),
        transition_account_head=_hash("transition-account"),
    )


def _owner() -> CNFSelectedStateOwnerEvidence:
    child = IRNode(kind=IRNodeKind.SECTION, label="1", text="Wording")
    root = IRNode(kind=IRNodeKind.BODY, children=(child,))
    return CNFSelectedStateOwnerEvidence(
        owner_name="typed-replay-owner",
        materialized_root=root,
        identity_bindings=(
            CNFNodeIdentityBinding(
                root,
                CNFIntrinsicIdentity("entity:body", "inc:1"),
                "live",
            ),
            CNFNodeIdentityBinding(
                child,
                CNFIntrinsicIdentity("entity:section", "inc:1"),
                "live",
            ),
        ),
    )


def _result_context() -> ResultContext:
    return ResultContext(
        jurisdiction="fi",
        work_id="fi:2021/978",
        as_of="legal_pit",
        source_bundle_root=_hash("result-containment-source"),
    )


def _provisional_replay(*, blockers: BlockerLedger | None = None) -> ProvisionalReplay:
    state = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Wording"),),
    )
    return ProvisionalReplay(
        context=_result_context(),
        state=state,
        transition_account=TransitionAccountReference(
            owner_id="test.transition-account-owner",
            account_root=_hash("result-containment-transition-account"),
        ),
        execution_policy_id="fi.replay.legal_pit.v1",
        assessment_profile_id="fi.assessment.provisional.v1",
        evidence_root=_hash("result-containment-evidence"),
        blockers=blockers or BlockerLedger(),
    )


def test_complete_typed_replay_dossier_reaches_cnf_projection() -> None:
    dossier = CNFReplayDossier(
        owner=_owner(),
        context_evidence=_complete_context(),
        selected_state_root=_hash("selected-state"),
    )

    result = qualify_replay_dossier(dossier)

    assert isinstance(result, CNFReplayDossierQualification)
    assert result.status is CNFQualificationStatus.QUALIFIED
    assert result.qualified()
    assert result.projection is not None
    assert result.projection.projection.status == CNFStatus.COMPLETE.value
    assert result.dossier.materialized_ir_shape_root.startswith("sha256:")
    assert result.replay_authorized is False


def test_missing_account_heads_are_typed_and_never_defaulted() -> None:
    partial_context = CNFReplayContextEvidence(
        jurisdiction="fi",
        frontend_id="finland-replay-products",
        work_id="fi:2009/953",
        as_of="2025-01-01",
    )
    result = qualify_replay_dossier(
        CNFReplayDossier(owner=_owner(), context_evidence=partial_context)
    )

    assert result.status is CNFQualificationStatus.BLOCKED
    assert result.projection is None
    blocker = next(
        item
        for item in result.blockers
        if item.code is CNFReplayDossierBlockerCode.MISSING_CONTEXT_BINDING
    )
    assert blocker.missing_fields == (
        "context.applicability_id",
        "context.language",
        "context.branch_id",
        "context.selected_source_id",
        "context.history_head",
        "context.source_account_head",
        "context.transition_account_head",
    )
    assert CNFReplayDossierBlockerCode.MISSING_SELECTED_STATE_ROOT in {
        item.code for item in result.blockers
    }


def test_public_dossier_adapter_rejects_stale_dossier_root() -> None:
    dossier = CNFReplayDossier(
        owner=_owner(),
        context_evidence=_complete_context(),
        selected_state_root=_hash("selected-state"),
    )
    qualified = qualify_replay_dossier(dossier)
    assert qualified.status is CNFQualificationStatus.QUALIFIED
    original_root = dossier.dossier_root
    object.__setattr__(dossier, "dossier_root", _hash("stale-dossier"))
    context = ClaimContext(
        ContextKind.WORK_TEXT_STATE,
        (
            ContextBinding("jurisdiction", "zz"),
            ContextBinding("work_id", "zz:work:1"),
            ContextBinding("projection_root", original_root),
        ),
    )
    evaluator = EvaluatorPolicyBinding(
        AtomicClaimKind.PROJECTION_DERIVATION_VERIFIED,
        "lawvm.test.cnf-dossier-evaluator:v0",
        _hash("cnf-dossier-evaluator"),
    )
    result = evaluate_cnf_replay_dossier_fact(context, evaluator, qualified)
    assert result.verdict is EvaluationVerdict.INVALID
    assert "cnf_dossier_root_mismatch" in result.reason_codes


def test_public_dossier_adapter_enforces_exact_context_and_evaluator_waists() -> None:
    dossier = CNFReplayDossier(
        owner=_owner(),
        context_evidence=_complete_context(),
        selected_state_root=_hash("selected-state"),
    )
    qualified = qualify_replay_dossier(dossier)
    context = ClaimContext(
        ContextKind.WORK_TEXT_STATE,
        (
            ContextBinding("jurisdiction", "zz"),
            ContextBinding("work_id", "zz:work:1"),
            ContextBinding("projection_root", dossier.dossier_root),
        ),
    )
    evaluator = EvaluatorPolicyBinding(
        AtomicClaimKind.PROJECTION_DERIVATION_VERIFIED,
        "lawvm.test.cnf-dossier-evaluator:v0",
        _hash("cnf-dossier-evaluator"),
    )

    with pytest.raises(PublicClaimEvaluationError, match="exactly ClaimContext"):
        evaluate_cnf_replay_dossier_fact(
            cast(ClaimContext, SimpleNamespace(context_id=context.context_id)),
            evaluator,
            qualified,
        )
    with pytest.raises(
        PublicClaimEvaluationError,
        match="exactly EvaluatorPolicyBinding",
    ):
        evaluate_cnf_replay_dossier_fact(
            context,
            cast(
                EvaluatorPolicyBinding,
                SimpleNamespace(atom=evaluator.atom),
            ),
            qualified,
        )


@pytest.mark.skipif(
    not resolve_farchive_path("finlex.farchive")[0].exists(),
    reason="data/finlex.farchive not present; skipping FI replay-dossier qualification",
)
def test_real_fi_replay_product_reports_exact_cnf_prerequisites() -> None:
    """A real FI dossier reaches the seam but remains honestly blocked."""

    from tests.corpus_pin_helpers import pinned_replay

    replay = pinned_replay("2009/953", mode="legal_pit", quiet=True)
    dossier = replay_result_to_cnf_dossier(replay)
    assert replay.cnf_replay_dossier == dossier

    result = qualify_replay_dossier(dossier)

    assert result.status is CNFQualificationStatus.BLOCKED
    assert result.projection is None
    assert result.dossier.materialized_ir_shape_root.startswith("sha256:")
    assert {
        item.code for item in result.blockers
    } == {
        CNFReplayDossierBlockerCode.MISSING_SELECTED_STATE_ROOT,
        CNFReplayDossierBlockerCode.MISSING_CONTEXT_BINDING,
    }
    context_blocker = next(
        item
        for item in result.blockers
        if item.code is CNFReplayDossierBlockerCode.MISSING_CONTEXT_BINDING
    )
    assert "context.history_head" in context_blocker.missing_fields
    assert "context.source_account_head" in context_blocker.missing_fields
    assert "context.transition_account_head" in context_blocker.missing_fields

    manifest = ClaimSurfaceManifest(
        (
            ClaimSpec(
                claim_id="lawvm.test.fi.cnf-dossier.v0",
                public_sentence="A CNF projection dependency is evaluated under an exact dossier context.",
            ),
        )
    )
    context = ClaimContext(
        ContextKind.WORK_TEXT_STATE,
        (
            ContextBinding("jurisdiction", "fi"),
            ContextBinding("work_id", replay.id),
            ContextBinding("projection_root", dossier.dossier_root),
        ),
    )
    evaluator = EvaluatorPolicyBinding(
        AtomicClaimKind.PROJECTION_DERIVATION_VERIFIED,
        "lawvm.test.fi.cnf-dossier-evaluator:v0",
        _hash("cnf-dossier-evaluator"),
    )
    atomic_result = evaluate_cnf_replay_dossier_fact(
        context,
        evaluator,
        result,
    )
    assert atomic_result.verdict is EvaluationVerdict.BLOCKED
    assert "cnf_replay_dossier_blocked" in atomic_result.reason_codes
    assert atomic_result.authorizes_mutation is False

    policy = PublicClaimPolicy(
        policy_id="lawvm.test.fi.cnf-dossier-policy:v0",
        trusted_evaluators=(evaluator,),
        rule_set_root=_hash("cnf-dossier-rules"),
        claim_surface_manifest_root=manifest.manifest_root(),
    )
    rule = PublicClaimRule(
        manifest_root=manifest.manifest_root(),
        claim_id=manifest.claims[0].claim_id,
        claim_body_hash=manifest.claims[0].claim_body_hash(),
        required_atoms=(AtomicClaimKind.PROJECTION_DERIVATION_VERIFIED,),
        required_context_bindings=("jurisdiction", "work_id", "projection_root"),
    )
    claim = evaluate_claim(
        manifest,
        context,
        policy,
        rule,
        (atomic_result,),
    )
    assert claim.evaluator_verdict is EvaluationVerdict.BLOCKED
    assert any(issue.code.value == "required_atom_blocked" for issue in claim.issues)

    wrong_context = ClaimContext(
        context.kind,
        tuple(
            ContextBinding(
                binding.key,
                _hash("wrong-dossier")
                if binding.key == "projection_root"
                else binding.value,
            )
            for binding in context.bindings
        ),
    )
    invalid = evaluate_cnf_replay_dossier_fact(wrong_context, evaluator, result)
    assert invalid.verdict is EvaluationVerdict.INVALID
    assert "cnf_dossier_projection_root_mismatch" in invalid.reason_codes


def test_result_containment_blocker_ledger_is_canonical_and_retains_bounded_evidence() -> None:
    later = BlockerEntry(
        code="TEST.PRE_OCCUPANCY_NOT_COMPUTED",
        stage="apply.pre_occupancy",
        subject_id="op_8",
        detail="apply-owned occupancy was not computed",
        source_excerpt="3 ja 4 §",
    )
    earlier = BlockerEntry(
        code="TEST.APPLY_TERMINAL_MISSING",
        stage="apply.terminal",
        subject_id="op_9",
        detail="no apply-owned terminal was emitted",
    )
    left = BlockerLedger((later, earlier))
    right = BlockerLedger((earlier, later))

    assert left.entries == right.entries
    assert left.ledger_root == right.ledger_root
    assert left.has_blockers is True
    assert left.to_canonical_dict()["entries"]
    assert {entry.source_excerpt for entry in left.entries} == {"", "3 ja 4 §"}


def test_result_containment_provisional_binds_state_policies_profiles_and_blockers() -> None:
    blocker = BlockerEntry(
        code="TEST.PRE_OCCUPANCY_NOT_COMPUTED",
        stage="apply.pre_occupancy",
        subject_id="op_7",
        detail="resolver occupancy owner is absent",
    )
    result = _provisional_replay(blockers=BlockerLedger((blocker,)))

    assert result.has_blockers is True
    assert result.replay_authorized is False
    assert result.authorizes_mutation is False
    assert result.state_root == result.recompute_state_root()
    assert result.execution_policy_root == result.recompute_execution_policy_root()
    assert result.assessment_profile_root == result.recompute_assessment_profile_root()
    assert result.artifact_root == result.recompute_artifact_root()
    assert result.is_self_consistent() is True


def test_result_containment_tampering_a_derived_root_is_detected_before_consumption() -> None:
    result = _provisional_replay()
    object.__setattr__(result, "execution_policy_id", "forged.policy")

    assert result.is_self_consistent() is False
    with pytest.raises(ResultContainmentError) as error:
        result.require_self_consistent()
    assert error.value.code is ResultContainmentCode.ROOT_MISMATCH


def test_result_containment_checked_constructor_is_explicitly_unavailable() -> None:
    result = _provisional_replay()
    with pytest.raises(ResultContainmentError) as error:
        construct_checked_reconstruction(result)
    assert error.value.code is ResultContainmentCode.PROVISIONAL_NOT_CHECKED

    checked_input = CheckedReconstructionInput(
        state_root=result.state_root,
        source_bundle_root=_hash("result-containment-source"),
        transition_account_root=result.transition_account.account_root,
        checker_result_root=_hash("result-containment-checker"),
        checker_level="operation-account",
        capability_profile_root=_hash("result-containment-capability"),
        residual_root=_hash("result-containment-residual"),
        coverage_root=_hash("result-containment-coverage"),
    )
    with pytest.raises(ResultContainmentError) as error:
        construct_checked_reconstruction(checked_input)
    assert error.value.code is ResultContainmentCode.CHECKED_CONSTRUCTOR_UNAVAILABLE


@pytest.mark.skipif(
    not os.environ.get("LAWVM_CANONICAL_DATA_ROOT"),
    reason="real FI archive path is required for the production replay witness",
)
def test_result_containment_real_fi_blocker_path_wraps_without_authority() -> None:
    groups = []
    replay = replay_xml_for_test(
        "2021/978",
        mode="legal_pit",
        quiet=True,
        fi_member_slot_group_apply_accounts_out=groups,
    )

    assert len(groups) == 1
    group = groups[0]
    blocker_entries = tuple(
        BlockerEntry(
            code=code,
            stage="fi.member_slot.group_apply",
            subject_id=row.operation_id,
            detail=";".join(row.residual_codes),
        )
        for row in group.member_observations
        for code in row.residual_codes
    )
    assert blocker_entries

    result = ProvisionalReplay(
        context=ResultContext(
            jurisdiction="fi",
            work_id=replay.id,
            as_of="legal_pit",
        ),
        state=replay.state.ir,
        transition_account=TransitionAccountReference(
            owner_id="fi.member_slot.group_apply",
            account_root=group.account_id,
        ),
        execution_policy_id="fi.replay.legal_pit.v1",
        assessment_profile_id="fi.assessment.provisional.v1",
        evidence_root=group.account_id,
        blockers=BlockerLedger(blocker_entries),
    )

    assert result.has_blockers is True
    assert result.replay_authorized is False
    assert result.authorizes_mutation is False
    assert result.is_self_consistent() is True
    assert result.state_root == result.recompute_state_root()
