"""Production-path pins for the FI 2000/1021 source-to-candidate link."""

import copy
import datetime as dt
import inspect
import json
import base64
from collections import Counter
from dataclasses import replace
from typing import cast

import pytest
import lxml.etree as etree
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import lawvm.finland.fi_candidate_account as draft_candidate_account_module
import lawvm.core.promotion_chain_carriers.transition_account as transition_account_module
import lawvm.finland.fi_candidate_qualification as qualification_module
import lawvm.finland.fi_dry_run_admission_assessment as assessment_module
import lawvm.finland.apply_typed_dispatch as apply_typed_dispatch_module
import lawvm.finland.fi_section_apply_capture as draft_apply_capture_module
import lawvm.finland.fi_dry_run_shadow as draft_repeated_shadow_module
import lawvm.finland.fi_local_execution_admission as admission_module
import lawvm.finland.apply_ops_executor as apply_ops_executor_module
import lawvm.finland.promotion_shadow_batch as promotion_shadow_batch_module
from lawvm.corpus_store import CorpusStore
from lawvm.core.source_read_result import SourceReadProduced
from lawvm.core.clause_ast import ClauseAST, MetaClause, RefAmend, ScopedBlock, VerbGroup
from lawvm.core.compile_result import StrictProfile
from lawvm.core.ir import LegalAddress
from lawvm.core.parse_witness import ParseWitness
from lawvm.core.phase_result import Finding, PhaseResult
from lawvm.core.promotion_chain_carriers.dossier import (
    PromotionDossier,
    validate_first_link_bindings,
)
from lawvm.core.promotion_chain_carriers.evidence import AuthorizationAssessment
from lawvm.core.promotion_chain_carriers.mint import mint_execution_permit
from lawvm.core.promotion_chain_carriers.hashing import (
    SCHEMA_PINNED_STATE_CHECKPOINT_V2,
    SCHEMA_SEMANTIC_REGISTRY_SNAPSHOT,
    SCHEMA_TRANSITION_CONTEXT_V2,
    canonical_json_hash,
    content_address,
)
from lawvm.core.promotion_chain_carriers.commitments import (
    PinnedStateCheckpointV2,
    SemanticRegistrySnapshot,
    StableCaptureBoundary,
    TransitionContextDescriptorV2,
)
from lawvm.core.promotion_chain_carriers.types import (
    AdjudicationStatus,
    AssessmentStatus,
    DependencyHead,
    DeterminismStatus,
    DryRunStatus,
    PermitMintRejectionCode,
    PermitMintStatus,
    ProofCheckStatus,
    PromotionResidual,
    PromotionResidualDisposition,
    ResidualDispositionStatus,
)
from lawvm.core.semantic_types import IRNodeKind, MetaClauseKind, StructuralAction
from lawvm.core.temporal import ActivationRule
from lawvm.core.timeline_temporal_events import (
    TemporalOperationSelectionInput,
    build_temporal_event_selection_account,
)
from lawvm.core import tree_ops as _tops
from lawvm.core.promotion_chain_carriers.execution_subject import (
    ExecutionSubjectDescriptor,
    ExecutionSubjectMember,
    SubjectKind,
    applicability_extent_commitment,
)
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    SCHEMA_IR_STATE_SNAPSHOT,
    ImmutableIRStateSnapshot,
)
from lawvm.core.promotion_chain_carriers.transition_account import (
    ResolverBindingAccountRecord,
    TransitionAccountLeafKind,
    capture_resolver_binding_account_record,
)
from lawvm.core.promotion_chain_carriers.transition_account_validation import (
    TransitionAccountPreflightRejection,
    TransitionAccountPreflightRejectionCode,
    TransitionAccountPreflightResult,
    TransitionSelectionCoordinates,
)
from lawvm.core.provenance_graph import ArtifactRef
from lawvm.core.replay_contracts import ReplayCheckpoint
from lawvm.finland.corpus import get_corpus_store
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.apply_policy import FiSectionResolverAttempt
from lawvm.finland.fi_candidate_account import (
    FI_DRAFT_ACCOUNT_V5_IDENTITY_MIGRATION_POLICY,
    FI_DRAFT_CANDIDATE_IDENTITY_SCHEMA_VERSION,
    FI_DRAFT_CANDIDATE_V3_IDENTITY_MIGRATION_POLICY,
    FI_DRAFT_V3_CANDIDATE_ID,
    FI_DRAFT_V4_CANDIDATE_ID,
    FI_DRAFT_CANDIDATE_V4_IDENTITY_MIGRATION_RULE_ID,
    FI_DRAFT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED,
    FI_DRAFT_PARSE_TOTALITY_UNCHECKED,
    FI_DRAFT_SOURCE_COORDINATE_TRACE_INCOMPLETE,
    FI_DRAFT_TEMPORAL_AUTHORITY_ESTIMATED,
    FiAccountV5ZeroPopulationMigration,
    FiCandidateIdentityV3ToV4Crosswalk,
    FiCandidateAccount,
    FiCandidateAccountRejection,
    FiClauseAstCandidate,
    FiOwnedFrontierResidual,
    FiPreloweringPopulation,
    FiResidualOwnerPhase,
    build_fi_2000_1021_candidate_account,
)
from lawvm.finland.fi_section_apply_capture import (
    FiSectionApplyCaptured,
    FiSectionApplyCaptureRejected,
    FiSectionApplyCaptureRejectionCode,
    FiSectionApplyExecutionInput,
    FiSectionApplyRecorder,
    capture_fi_draft_section_apply_input,
)
from lawvm.finland.fi_dry_run_shadow import (
    FI_DRAFT_APPLY_CODE_REF,
    FI_DRAFT_DETERMINISTIC_RUNNER_REF,
    FiDryRunTransitionVerified,
    project_fi_draft_promotion_dossier,
)
from lawvm.finland.fi_timeline_pit_inclusion import (
    FiReplayEntrypointInclusionRejected,
    FiReplayEntrypointInclusionRejectionCode,
    FiTimelinePitInclusionVerified,
)
from lawvm.finland.promotion_occupancy import FiPreApplyOccupancyAssessed
from lawvm.finland.fi_local_execution_admission import (
    FiAdmittedTransitionMatched,
    FiLocalAdmissionRejected,
    FiLocalAdmissionRejectionCode,
    FiLocalCommitRejected,
    FiLocalCommitRejectionCode,
    FiLocalNamespaceHeadOwner,
    FiLocalNamespaceHeadSwapReceipt,
    FiLocalNamespaceTransitionCommitted,
    FiMainFoldPublicationReceipt,
    try_admit_and_commit_fi_draft_transition,
    try_admit_fi_draft_transition,
)
from lawvm.finland.apply_resolved_op import (
    ApplyResolvedOpResult,
    ApplyResolvedOpRequest,
    ApplyResolvedOpSinks,
    apply_resolved_op_with_audit,
)
from lawvm.finland.fi_candidate_apply_join import FiCandidateApplyJoin
from lawvm.finland.fi_candidate_qualification import (
    FI_DRAFT_POLICY_ADMISSION_UNPROVED,
    FiCandidatePopulationQualification,
    FiCandidatePopulationQualificationRejection,
)
from lawvm.finland.fi_dry_run_admission_assessment import (
    FI_DRAFT_PROMOTION_POLICY_ID,
    FI_DRAFT_PROMOTION_POLICY_PROFILE_FINGERPRINT,
    FI_DRAFT_PROMOTION_PROFILE_ID,
    FiPromotionAssessmentPolicy,
)
from lawvm.finland.fi_closed_label_account import (
    FI_DRAFT_LABEL_ATTESTATION_STATEMENT,
    FiClosedLabelAccount,
    FiClosedLabelAttestation,
    FiLabelAttestationVerdict,
    FiLabelTrustPolicy,
)
from lawvm.finland.fi_dry_run_shadow import (
    FiClosedProjectionReconstruction,
    FiRepeatedShadowAgreed,
    FiRepeatedShadowRejected,
    FiRepeatedShadowRejectionCode,
    verify_fi_draft_dry_run_transition,
)
from lawvm.finland.promotion_shadow_batch import (
    FiPromotionShadowDisposition,
    FiPromotionShadowExecuted,
    FiPromotionShadowRejected,
    FiPromotionShadowRejectionCode,
    validate_fi_promotion_shadow_candidate,
)
from lawvm.finland.promotion_apply_batch import (
    FiPromotionApplyBatchClosed,
    FiPromotionApplyBatchRejected,
    FiPromotionBatchRejectionCode,
    FiPromotionBatchExecutionStatus,
    FiTransitionAccountPreflightChecked,
)
from lawvm.finland.promotion_apply_occurrence import (
    FiLandedPathState,
    FiPromotionApplyTerminalStatus,
)
from lawvm.finland.johtolause import ClauseParseResult, parse_clause
from lawvm.finland.fi_substitutions_occurrence import (
    FI_DRAFT_AMENDING_WORK_ID,
    FI_DRAFT_SOURCE_LOCATOR_IDENTITY_MIGRATION_POLICY,
    FI_DRAFT_TARGET_WORK_ID,
    FiOccurrenceScope,
    build_fi_2000_1021_occurrence_scope,
)
from lawvm.finland.process_pipeline import process_muutoslaki
import lawvm.finland.process_pipeline as process_pipeline_module
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_acquisition import ProcessAcquisitionContext
from lawvm.finland.process_findings import ProcessFindingRecorder
from lawvm.finland.process_result_builder import ProcessAmendmentSinks
from lawvm.finland.replay_entrypoint import replay_xml
from lawvm.finland.replay_request import (
    FiReplayEvidenceInputs,
    ReplayXmlRequest,
    ReplayXmlSinks,
)
from lawvm.finland.process_temporal_authority import (
    AmendmentTemporalAuthority,
    ConflictingEffectiveDateAuthority,
    UnresolvedAmendmentCommencementAuthority,
)
from lawvm.finland.process_compile_signals import (
    ProcessCompileSignalsContext,
    TypedAmendmentCommencementEventLoweringError,
    lower_typed_amendment_commencement_event,
)
from lawvm.finland.payload_normalize import SubsectionSlotAssignmentResult
from lawvm.finland.migration_ledger import MigrationLedger
import lawvm.finland.process_temporal_authority as temporal_authority_module
import lawvm.finland.johtolause.totality as totality_module
from lawvm.finland.effective_date_authority import (
    FI_TYPED_ENTRY_INTO_FORCE_STEP,
    qualify_fixed_entry_into_force_authority,
)
from lawvm.finland.johtolause.totality import (
    PARSE_TOTALITY_FULL,
    ParseTotalityCoverageStatus,
    ParseTotalityMode,
    ParseTotalityPolicy,
)
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.substrate.canonical_json import canonical_json_bytes
from lawvm.substrate.selection import SCHEMA_SELECTION_PROFILE, SelectionProfile

_ELIGIBLE_PILOT_INPUTS: tuple[
    FiLabelTrustPolicy,
    FiClosedLabelAttestation,
    FiPromotionAssessmentPolicy,
] | None = None

def _request(
    *,
    include_transition_context: bool = True,
    eligible_transition: bool = True,
) -> ProcessAmendmentRequest:
    store = get_corpus_store()
    parent_xml = store.read_source(FI_DRAFT_TARGET_WORK_ID)
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    state = ReplayState(ir=copy.deepcopy(context.base_ir))
    label_policy = None
    label_attestation = None
    promotion_policy = None
    if eligible_transition:
        assert _ELIGIBLE_PILOT_INPUTS is not None
        label_policy, label_attestation, promotion_policy = (
            _ELIGIBLE_PILOT_INPUTS
        )
    transition_context = None
    transition_selection = None
    if include_transition_context:
        transition_context, transition_selection = (
            _pilot_transition_context_from_snapshot(
                ImmutableIRStateSnapshot(exclusively_owned_root=state.ir),
                branch_id="actual",
                as_of="2000-12-07",
            )
        )
    return ProcessAmendmentRequest(
        amendment_id=FI_DRAFT_AMENDING_WORK_ID,
        state=state,
        ctx=context,
        replay_mode="legal_pit",
        parent_id=FI_DRAFT_TARGET_WORK_ID,
        corpus=store,
        draft_transition_context=transition_context,
        draft_transition_selection=transition_selection,
        draft_label_trust_policy=label_policy,
        draft_closed_label_attestation=label_attestation,
        draft_promotion_assessment_policy=promotion_policy,
    )


def _signed_pilot_label(
    account: FiClosedLabelAccount,
) -> tuple[FiLabelTrustPolicy, FiClosedLabelAttestation]:
    private_key = Ed25519PrivateKey.from_private_bytes(bytes(range(1, 33)))
    public_key = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    policy = FiLabelTrustPolicy(
        policy_id="fi.pilot.caller-supplied.transition-test",
        profile_id="fi.pilot.closed-label.transition-test",
        adjudicator_id="test:transition-reviewer",
        public_key_b64=base64.b64encode(public_key).decode("ascii"),
    )
    draft = FiClosedLabelAttestation(
        account_root=account.account_root,
        presentation_root=account.presentation_root,
        trust_policy_root=policy.policy_root,
        adjudicator_id=policy.adjudicator_id,
        verdict=FiLabelAttestationVerdict.LABEL_COMPLETE_HUMAN_ATTESTED,
        statement=FI_DRAFT_LABEL_ATTESTATION_STATEMENT,
        signed_at="2026-07-29T12:00:00Z",
        challenge="transition-verifier-test-session",
        review_conditions="unblinded exact source and machine account",
        signature_b64=base64.b64encode(bytes(64)).decode("ascii"),
    )
    return policy, replace(
        draft,
        signature_b64=base64.b64encode(
            private_key.sign(draft.signing_payload())
        ).decode("ascii"),
    )


@pytest.fixture(scope="module", autouse=True)
def _prepare_eligible_pilot_inputs() -> None:
    global _ELIGIBLE_PILOT_INPUTS

    request = _request(eligible_transition=False)
    labels: list = []
    process_muutoslaki(
        request,
        ProcessAmendmentSinks(draft_closed_label_accounts_out=labels),
    )
    assert len(labels) == 1
    label = labels[0]
    assert type(label) is FiClosedLabelAccount
    label_policy, label_attestation = _signed_pilot_label(label)
    qualifications: list = []
    process_muutoslaki(
        replace(
            request,
            state=ReplayState(ir=copy.deepcopy(request.ctx.base_ir)),
            draft_label_trust_policy=label_policy,
            draft_closed_label_attestation=label_attestation,
        ),
        ProcessAmendmentSinks(
            draft_candidate_population_qualifications_out=qualifications
        ),
    )
    assert len(qualifications) == 1
    qualification = qualifications[0]
    assert type(qualification) is FiCandidatePopulationQualification
    _ELIGIBLE_PILOT_INPUTS = (
        label_policy,
        label_attestation,
        FiPromotionAssessmentPolicy(
            qualification_root=qualification.qualification_root,
            candidate_claim_id=(
                qualification.candidate_account.selected_claim.candidate_claim_id
            ),
        ),
    )


def _pilot_transition_context_from_snapshot(
    before_state: ImmutableIRStateSnapshot,
    *,
    branch_id: str,
    as_of: str,
    work_id: str | None = None,
    runner_ref_override: ArtifactRef | None = None,
    apply_ref_override: ArtifactRef | None = None,
    policy_ref_override: ArtifactRef | None = None,
    profile_id: str = FI_DRAFT_PROMOTION_PROFILE_ID,
    dependency_heads: tuple[DependencyHead, ...] = (),
    revocation_heads: tuple[DependencyHead, ...] = (),
) -> tuple[TransitionContextDescriptorV2, TransitionSelectionCoordinates]:
    def ref(artifact_type: str, artifact_id: str, digit: str) -> ArtifactRef:
        return ArtifactRef(
            artifact_type=artifact_type,
            artifact_id=artifact_id,
            content_hash="sha256:" + digit * 64,
        )

    boundary = StableCaptureBoundary()
    account_ref = ref("account_version", "fi:pilot:account:pre-rc0", "1")
    scope_ref = ref("scope_query", "fi:pilot:2000-1021:section-2", "2")
    checkpoint = PinnedStateCheckpointV2(
        before_state=before_state,
        state_namespace_id="fi:pilot:1995-283:actual",
        head_generation=0,
        work_id=FI_DRAFT_TARGET_WORK_ID if work_id is None else work_id,
        branch_id=branch_id,
        account_version_ref=account_ref,
        scope_query_ref=scope_ref,
        capture_boundary=boundary,
        as_of=as_of,
    )
    runner_ref = runner_ref_override or FI_DRAFT_DETERMINISTIC_RUNNER_REF
    apply_ref = apply_ref_override or FI_DRAFT_APPLY_CODE_REF
    schema_refs = (
        ref("schema", SCHEMA_TRANSITION_CONTEXT_V2, "5"),
        ref("schema", SCHEMA_IR_STATE_SNAPSHOT, "6"),
        ref("schema", SCHEMA_PINNED_STATE_CHECKPOINT_V2, "7"),
        ref("schema", SCHEMA_SEMANTIC_REGISTRY_SNAPSHOT, "8"),
        ref("schema", SCHEMA_SELECTION_PROFILE, "9"),
    )
    policy_ref = policy_ref_override or ArtifactRef(
        artifact_type="policy",
        artifact_id=FI_DRAFT_PROMOTION_POLICY_ID,
        content_hash=FI_DRAFT_PROMOTION_POLICY_PROFILE_FINGERPRINT,
    )
    checker_ref = ref("checker", "lawvm.transition-account-checker.v0", "b")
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
    context = TransitionContextDescriptorV2(
        checkpoint=checkpoint,
        deterministic_runner_ref=runner_ref,
        apply_code_ref=apply_ref,
        schema_refs=schema_refs,
        policy_ref=policy_ref,
        checker_ref=checker_ref,
        semantic_registry=registry,
        capture_boundary=boundary,
        temporal_selection_profile=SelectionProfile(
            profile_id=profile_id,
            effect_date_axis="effective",
            account_axis="in_force",
            branch_axis="main",
            scope_policy="explicit_then_confidence",
            contingency_policy="block_unknown",
            retroactivity_policy="honour_relates_back",
            ultra_activity_policy="none",
        ),
        dependency_heads=dependency_heads,
        revocation_heads=revocation_heads,
    )
    return context, TransitionSelectionCoordinates(
        work_id=checkpoint.work_id,
        branch_id=checkpoint.branch_id,
        as_of=checkpoint.as_of,
        account_version_ref=checkpoint.account_version_ref,
        scope_query_ref=checkpoint.scope_query_ref,
    )


def _pilot_transition_context(
    agreement: FiRepeatedShadowAgreed,
    *,
    work_id: str | None = None,
    as_of: str | None = None,
    runner_ref_override: ArtifactRef | None = None,
    apply_ref_override: ArtifactRef | None = None,
    policy_ref_override: ArtifactRef | None = None,
    profile_id: str = FI_DRAFT_PROMOTION_PROFILE_ID,
) -> tuple[TransitionContextDescriptorV2, TransitionSelectionCoordinates]:
    batch = agreement.first_result.batch_result
    assert type(batch) is FiPromotionApplyBatchClosed
    member = agreement.reconstruction.execution_subject_member
    return _pilot_transition_context_from_snapshot(
        batch.batch_before,
        branch_id=member.candidate_claim.branch_id,
        as_of=(
            member.candidate_claim.effective_time_scope.valid_from
            if as_of is None
            else as_of
        ),
        work_id=work_id,
        runner_ref_override=runner_ref_override,
        apply_ref_override=apply_ref_override,
        policy_ref_override=policy_ref_override,
        profile_id=profile_id,
    )


def _rerun_pilot_verifier(
    request: ProcessAmendmentRequest,
    verification: FiDryRunTransitionVerified,
    *,
    transition_context: TransitionContextDescriptorV2 | None = None,
    selection: TransitionSelectionCoordinates | None = None,
):
    agreement = verification.agreement
    return verify_fi_draft_dry_run_transition(
        observed_input=verification.observed_input,
        join=agreement.upstream_join,
        authorization_assessment=agreement.authorization_assessment,
        assessment_policy=agreement.assessment_policy,
        context=request.ctx,
        amendment_id=request.amendment_id,
        replay_mode=request.replay_mode,
        strict_profile=request.strict_profile,
        transition_context=(
            verification.transition_context
            if transition_context is None
            else transition_context
        ),
        selection=verification.selection if selection is None else selection,
    )


def _pilot_namespace_owner(
    request: ProcessAmendmentRequest,
    *,
    before_state: ImmutableIRStateSnapshot | None = None,
    head_generation: int | None = None,
    parent_checkpoint_id: str | None = None,
    branch_id: str | None = None,
    as_of: str | None = None,
) -> FiLocalNamespaceHeadOwner:
    transition_context = request.draft_transition_context
    assert type(transition_context) is TransitionContextDescriptorV2
    checkpoint = transition_context.checkpoint
    generation = (
        checkpoint.head_generation
        if head_generation is None
        else head_generation
    )
    parent = (
        checkpoint.parent_checkpoint_id
        if parent_checkpoint_id is None
        else parent_checkpoint_id
    )
    return FiLocalNamespaceHeadOwner(
        before_state=(
            ImmutableIRStateSnapshot(exclusively_owned_root=request.state.ir)
            if before_state is None
            else before_state
        ),
        state_namespace_id=checkpoint.state_namespace_id,
        head_generation=generation,
        parent_checkpoint_id=parent,
        work_id=checkpoint.work_id,
        branch_id=checkpoint.branch_id if branch_id is None else branch_id,
        account_version_ref=checkpoint.account_version_ref,
        scope_query_ref=checkpoint.scope_query_ref,
        as_of=checkpoint.as_of if as_of is None else as_of,
    )


class _SingleAmendmentCorpus(CorpusStore):
    def __init__(self, amendment_id: str, source_bytes: bytes) -> None:
        self.amendment_id = amendment_id
        self.source_bytes = source_bytes

    def read_source(self, sid: str) -> bytes | None:
        return self.source_bytes if sid == self.amendment_id else None

    def read_oracle(self, sid: str) -> bytes | None:
        return None

    def read_media(self, sid: str, filename: str) -> bytes | None:
        return None

    def read_corrigendum_media(self, sid: str, filename: str) -> bytes | None:
        return None

    def read_attachment_media(self, sid: str, filename: str) -> bytes | None:
        return None

    def list_statute_ids(self) -> list[str]:
        return [self.amendment_id]

    def oracle_path_index(self, **kwargs: object) -> dict[str, str]:
        return {}

    def read_locator(self, locator: str) -> bytes | None:
        return None


def _drive():
    accounts: list = []
    stages: list = []
    result = process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(
            draft_candidate_accounts_out=accounts,
            canonical_op_stages=stages,
        ),
    )
    assert len(accounts) == 1
    assert len(stages) == 1
    account = accounts[0]
    assert type(account) is FiCandidateAccount
    return account, result


def test_process_sink_alone_joins_candidate_to_exact_live_resolver_attempt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request()
    expected_prefix = ImmutableIRStateSnapshot(
        exclusively_owned_root=request.state.ir
    )
    joins: list = []
    resolver_calls = 0
    original_resolver = (
        apply_typed_dispatch_module._resolve_section_path_with_fallbacks
    )

    def counted_resolver(*args, **kwargs):
        nonlocal resolver_calls
        resolver_calls += 1
        return original_resolver(*args, **kwargs)

    monkeypatch.setattr(
        apply_typed_dispatch_module,
        "_resolve_section_path_with_fallbacks",
        counted_resolver,
    )

    process_muutoslaki(
        request,
        ProcessAmendmentSinks(draft_candidate_apply_joins_out=joins),
    )

    # Shadow selected capture may resolve once for prefetch + once for apply.
    assert resolver_calls >= 1
    assert len(joins) == 1
    join = joins[0]
    assert type(join) is FiCandidateApplyJoin
    assert type(join.qualification) is FiCandidatePopulationQualification
    assert join.qualification_root == join.qualification.qualification_root
    assert join.candidate_resolution_proof_root == (
        join.recompute_candidate_resolution_proof_root()
    )
    assert join.candidate_account is join.qualification.candidate_account
    assert (
        join.closed_execution_subject_blocker.blocker_code
        == FI_DRAFT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED
    )
    assert type(join.capture) is FiSectionApplyCaptured
    assert join.capture.prefix_state.snapshot_root == expected_prefix.snapshot_root
    assert join.capture.resolution.path == (
        ("hcontainer", ""),
        ("section", "2"),
    )
    assert join.capture.binding.target_path == join.capture.resolution.path
    assert join.target_equivalence.normalization_applied is True
    assert join.target_equivalence.legal_target_path == (("section", "2"),)
    assert join.member.resolver_binding_id == join.capture.binding.binding_id
    assert (
        join.resolver_record.subject_leaf_hash
        == join.member.member_leaf_hash
    )
    assert all(
        type(value) is not draft_apply_capture_module.FiSectionApplyExecutionInput
        for value in joins
    )
    rebuilt_joins: list = []
    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(draft_candidate_apply_joins_out=rebuilt_joins),
    )
    assert type(rebuilt_joins[0]) is FiCandidateApplyJoin
    assert rebuilt_joins[0].candidate_resolution_proof_root == (
        join.candidate_resolution_proof_root
    )
    revised_capture = replace(
        join.capture,
        prefix_revision=join.capture.prefix_revision + 1,
    )
    revised_join = replace(join, capture=revised_capture)
    assert revised_join.candidate_resolution_proof_root != (
        join.candidate_resolution_proof_root
    )
    changed_binding = replace(
        join.capture.binding,
        candidate_count=(join.capture.binding.candidate_count or 0) + 1,
    )
    changed_capture = replace(join.capture, binding=changed_binding)
    changed_resolver = capture_resolver_binding_account_record(
        ResolverBindingAccountRecord(
            member_ordinal=join.member.member_ordinal,
            subject_leaf_hash=join.member.member_leaf_hash,
            binding=changed_binding,
        )
    )
    changed_join = replace(
        join,
        capture=changed_capture,
        resolver_record=changed_resolver,
    )
    assert changed_join.member.resolver_binding_id == join.member.resolver_binding_id
    assert changed_join.candidate_resolution_proof_root != (
        join.candidate_resolution_proof_root
    )
    projection = join.capture.closed_operation()
    assert type(projection) is dict
    projection["operation_identity"]["intrinsic_operation_id"] = (
        "synthetic-different-intrinsic-operation"
    )
    forged_member = ExecutionSubjectMember(
        member_ordinal=join.member.member_ordinal,
        candidate_claim=join.member.candidate_claim,
        resolver_binding_id=join.member.resolver_binding_id,
        closed_executable_operation=projection,
    )
    assert forged_member.operation_id == join.member.operation_id
    with pytest.raises(
        ValueError,
        match="member closed operation differs",
    ):
        replace(join, member=forged_member)
    stale_equivalence = replace(join.target_equivalence)
    object.__setattr__(
        stale_equivalence,
        "normalized_resolver_path",
        (("section", "synthetic"),),
    )
    with pytest.raises(
        ValueError,
        match="target equivalence differs",
    ):
        replace(join, target_equivalence=stale_equivalence)
    stale_blocker = replace(join.closed_execution_subject_blocker)
    object.__setattr__(
        stale_blocker,
        "blocker_root",
        "sha256:" + "0" * 64,
    )
    with pytest.raises(
        ValueError,
        match="exact execution-subject blocker",
    ):
        replace(join, closed_execution_subject_blocker=stale_blocker)
    stale_prefix_capture = copy.deepcopy(join.capture)
    object.__setattr__(
        stale_prefix_capture.prefix_state,
        "snapshot_root",
        "sha256:" + "0" * 64,
    )
    with pytest.raises(ValueError, match="snapshot_root mismatch"):
        replace(join, capture=stale_prefix_capture)
    stale_intrinsic_capture = replace(join.capture)
    object.__setattr__(
        stale_intrinsic_capture,
        "intrinsic_operation_id",
        "synthetic-stale-intrinsic-operation",
    )
    with pytest.raises(ValueError, match="intrinsic operation id differs"):
        replace(join, capture=stale_intrinsic_capture)
    stale_member = copy.deepcopy(join.member)
    object.__setattr__(stale_member, "member_leaf_hash", "sha256:" + "0" * 64)
    with pytest.raises(ValueError, match="member cached identity is stale"):
        replace(join, member=stale_member)
    stale_resolver = copy.deepcopy(join.resolver_record)
    object.__setattr__(
        stale_resolver,
        "resolver_binding_account_leaf_hash",
        "sha256:" + "0" * 64,
    )
    with pytest.raises(ValueError, match="resolver record cached identity is stale"):
        replace(join, resolver_record=stale_resolver)
    contradictory_member = copy.deepcopy(join.member)
    object.__setattr__(
        contradictory_member,
        "member_leaf_hash",
        "sha256:" + "1" * 64,
    )
    contradictory_resolver = replace(
        join.resolver_record,
        subject_leaf_hash=contradictory_member.member_leaf_hash,
    )
    with pytest.raises(ValueError, match="member cached identity is stale"):
        replace(
            join,
            member=contradictory_member,
            resolver_record=contradictory_resolver,
        )


def test_process_recorder_observes_temporally_enriched_scheduled_operation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scheduled_ops = []
    original_recorder = draft_apply_capture_module.FiSectionApplyRecorder

    class InspectingRecorder(original_recorder):
        def record(self, state, rop, attempt):
            scheduled_ops.append(rop)
            super().record(state, rop, attempt)

    monkeypatch.setattr(
        draft_apply_capture_module,
        "FiSectionApplyRecorder",
        InspectingRecorder,
    )
    joins: list = []
    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(draft_candidate_apply_joins_out=joins),
    )

    assert len(scheduled_ops) == 1
    source = scheduled_ops[0].resolved_op_source
    assert source is not None
    assert source.statute_id == FI_DRAFT_AMENDING_WORK_ID
    assert source.effective == "2000-12-07"
    assert len(joins) == 1
    assert type(joins[0]) is FiCandidateApplyJoin


def test_live_capture_projection_failure_is_typed_without_changing_replay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request()
    base_mut: list = []
    base_aud: list = []
    base_rec: list = []
    obs_mut: list = []
    obs_aud: list = []
    obs_rec: list = []
    baseline = process_muutoslaki(
        request,
        ProcessAmendmentSinks(
            mutation_events_out=base_mut,
            write_audits_out=base_aud,
            write_receipts_out=base_rec,
        ),
    )
    joins: list = []

    def reject_projection(_rop):
        raise ValueError("synthetic closed projection rejection")

    monkeypatch.setattr(
        draft_apply_capture_module,
        "extract_closed_executable_operation",
        reject_projection,
    )
    observed = process_muutoslaki(
        request,
        ProcessAmendmentSinks(
            draft_candidate_apply_joins_out=joins,
            mutation_events_out=obs_mut,
            write_audits_out=obs_aud,
            write_receipts_out=obs_rec,
        ),
    )

    assert ImmutableIRStateSnapshot(
        exclusively_owned_root=observed.output.ir
    ).snapshot_root == ImmutableIRStateSnapshot(
        exclusively_owned_root=baseline.output.ir
    ).snapshot_root
    assert observed.output.revision == baseline.output.revision
    assert obs_mut == base_mut
    assert obs_aud == base_aud
    assert obs_rec == base_rec
    assert observed.temporal_events == baseline.temporal_events
    assert observed.source_effects == baseline.source_effects
    assert observed.effect_lifecycle_events == baseline.effect_lifecycle_events
    assert observed.migration_events == baseline.migration_events
    # Observational capture refusal must not leave apply/coverage findings on
    # the ordinary ledger. Pre-apply draft-stage PARSE/PAYLOAD residuals are
    # tracked separately.
    assert not any(
        finding.kind.startswith("APPLY.")
        or finding.kind.startswith("COVERAGE.PAYLOAD")
        or finding.kind
        in {
            "TIME.TYPED_COMMENCEMENT_EVENT_PROMOTED",
            "TIME.TYPED_COMMENCEMENT_EVENT_DUPLICATE_EQUIVALENT",
            "PARSE.FRONTEND_DIAGNOSTIC",
            "ELAB.PAYLOAD_COMPLETENESS",
        }
        for finding in observed.findings()
    )
    # Draft sinks can arm uncovered-body recovery (selected ops retained in
    # ordinary). Refuse must not leave those extra REGISTRY rows vs no-sink.
    _registry_kinds = {"ELAB.REGISTRY_STAGE", "ELAB.REGISTRY_PIPELINE"}
    assert Counter(
        finding.kind
        for finding in observed.findings()
        if finding.kind in _registry_kinds
    ) == Counter(
        finding.kind
        for finding in baseline.findings()
        if finding.kind in _registry_kinds
    )
    assert len(joins) == 1
    rejection = joins[0]
    assert type(rejection) is FiSectionApplyCaptureRejected
    assert (
        rejection.code
        is FiSectionApplyCaptureRejectionCode.CLOSED_OPERATION_REJECTED
    )
    assert rejection.diagnostic == "synthetic closed projection rejection"


def test_live_execution_input_rejects_projection_drift_without_changing_replay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request()
    baseline = process_muutoslaki(request)
    joins: list = []
    original_projection = (
        draft_apply_capture_module.extract_closed_executable_operation
    )
    projection_calls = 0

    def drifting_projection(rop):
        nonlocal projection_calls
        projection_calls += 1
        projection = original_projection(rop)
        if projection_calls == 2:
            projection["operation_identity"]["op_id"] = "synthetic-drift"
        return projection

    monkeypatch.setattr(
        draft_apply_capture_module,
        "extract_closed_executable_operation",
        drifting_projection,
    )
    observed = process_muutoslaki(
        request,
        ProcessAmendmentSinks(draft_candidate_apply_joins_out=joins),
    )

    assert ImmutableIRStateSnapshot(
        exclusively_owned_root=observed.output.ir
    ).snapshot_root == ImmutableIRStateSnapshot(
        exclusively_owned_root=baseline.output.ir
    ).snapshot_root
    assert projection_calls == 2
    assert len(joins) == 1
    rejection = joins[0]
    assert type(rejection) is FiSectionApplyCaptureRejected
    assert (
        rejection.code
        is FiSectionApplyCaptureRejectionCode.CLOSED_OPERATION_REJECTED
    )
    assert rejection.diagnostic == (
        "scheduled operation differs from its detached capture"
    )


def test_candidate_apply_join_sink_accounts_nonpilot_request_as_out_of_scope() -> None:
    joins: list = []

    process_muutoslaki(
        replace(_request(), amendment_id="2000/1022"),
        ProcessAmendmentSinks(draft_candidate_apply_joins_out=joins),
    )

    assert len(joins) == 1
    rejection = joins[0]
    assert type(rejection) is FiSectionApplyCaptureRejected
    assert (
        rejection.code
        is FiSectionApplyCaptureRejectionCode.OUT_OF_SCOPE
    )


def test_repeated_shadow_sink_runs_real_pilot_from_two_reconstructed_prefixes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    baseline = process_muutoslaki(_request())
    shadow_calls = 0
    starting_roots = []
    original_shadow = (
        draft_repeated_shadow_module.run_fi_promotion_shadow_batch
    )
    def counted_shadow(request):
        nonlocal shadow_calls
        shadow_calls += 1
        starting_roots.append(request.starting_state.ir)
        return original_shadow(request)

    monkeypatch.setattr(
        draft_repeated_shadow_module,
        "run_fi_promotion_shadow_batch",
        counted_shadow,
    )
    repeated: list = []
    observed = process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(draft_repeated_shadows_out=repeated),
    )

    assert shadow_calls == 2
    assert len(repeated) == 1
    verification = repeated[0]
    assert type(verification) is FiDryRunTransitionVerified
    observed_input = verification.observed_input
    assert observed_input.path_hint is None
    assert observed_input.standalone_section_targets == frozenset()
    assert (
        observed_input.atomic_subsection_wave_authorization_present
        is False
    )
    assert observed_input.atomic_subsection_wave_block_present is False
    assert observed_input.migration_history_seed == ()
    assert observed_input.replay_history_seed == ()
    assert starting_roots[0] is not starting_roots[1]
    agreement = verification.agreement
    assert type(agreement.authorization_assessment) is AuthorizationAssessment
    assert (
        agreement.authorization_assessment.authorization_status
        is AssessmentStatus.ELIGIBLE_FOR_DRY_RUN
    )
    assert type(agreement.assessment_policy) is FiPromotionAssessmentPolicy
    assert agreement.authorization_assessment.authorizes_mutation is False
    assert agreement.authorization_assessment.grants_execution_permit is False
    assert agreement.upstream_join.qualification_root == (
        agreement.upstream_join.qualification.qualification_root
    )
    assert agreement.upstream_join.member == (
        agreement.reconstruction.execution_subject_member
    )
    assert agreement.upstream_join.resolver_record == (
        agreement.reconstruction.resolver_record
    )
    assert {
        blocker.blocker_code
        for blocker in agreement.upstream_join.qualification.blockers
    } == {
        FI_DRAFT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED,
        FI_DRAFT_POLICY_ADMISSION_UNPROVED,
    }
    assert agreement.upstream_join.authorizes_mutation is False
    assert agreement.upstream_join.replay_authorized is False
    assert agreement.upstream_join.grants_execution_permit is False
    assert type(agreement.first_result) is FiPromotionShadowExecuted
    assert (
        agreement.first_result.disposition
        is FiPromotionShadowDisposition.RESOLVED_OP_CANDIDATE_COMPLETE
    )
    assert agreement.first_result.candidate_snapshot is not None
    assert agreement.agreement_status == "MATCHED_WITH_OPEN_PREREQUISITES"
    assert agreement.proves_successful_result_repeatability is True
    assert (
        agreement.proves_closed_projection_denotation_reconstruction is True
    )
    assert (
        agreement.reconstruction.proves_closed_projection_denotation_reconstruction
        is True
    )
    assert (
        agreement.reconstruction.reconstruction_status
        == "RECONSTRUCTED_EVIDENCE_ONLY"
    )
    assert agreement.reconstruction.proves_dry_run_transition is False
    assert agreement.reconstruction.proves_independent_legal_verification is False
    assert agreement.reconstruction.proves_policy_admission is False
    assert agreement.reconstruction.proves_atomic_commit is False
    assert agreement.reconstruction.proves_timeline_or_pit is False
    assert (
        agreement.first_result.candidate_snapshot.snapshot_root
        == agreement.reconstruction.reconstructed_candidate_snapshot.snapshot_root
    )
    assert agreement.proves_dry_run_transition is False
    assert agreement.proves_independent_verification is False
    assert agreement.proves_atomic_commit is False
    assert agreement.first_result.starting_snapshot.snapshot_root == (
        agreement.prefix_snapshot_root
    )
    assert ImmutableIRStateSnapshot(
        exclusively_owned_root=observed.output.ir
    ).snapshot_root == ImmutableIRStateSnapshot(
        exclusively_owned_root=baseline.output.ir
    ).snapshot_root
    with pytest.raises(
        ValueError,
        match="differ from the live closed-projection derivation",
    ):
        replace(
            agreement.reconstruction,
            closed_operation_commitment="sha256:" + "0" * 64,
            reconstructed_payload_snapshot=(
                agreement.reconstruction.target_before_snapshot
            ),
        )
    projection = json.loads(
        agreement.reconstruction.closed_operation_canonical_json
    )
    projection["operation_identity"]["op_id"] = "forged-op"
    forged_canonical = canonical_json_bytes(projection).decode("utf-8")
    forged_derivation = (
        draft_repeated_shadow_module._derive_closed_projection_denotation(
            canonical=forged_canonical,
            prefix_snapshot=agreement.reconstruction.prefix_snapshot,
            target_path=agreement.reconstruction.target_path,
        )
    )
    original_member = agreement.reconstruction.execution_subject_member
    forged_member = ExecutionSubjectMember(
        member_ordinal=original_member.member_ordinal,
        candidate_claim=original_member.candidate_claim,
        resolver_binding_id=original_member.resolver_binding_id,
        closed_executable_operation=projection,
    )
    original_resolver = agreement.reconstruction.resolver_record
    forged_resolver = capture_resolver_binding_account_record(
        ResolverBindingAccountRecord(
            member_ordinal=forged_member.member_ordinal,
            subject_leaf_hash=forged_member.member_leaf_hash,
            binding=original_resolver.binding,
        )
    )
    forged_reconstruction = replace(
        agreement.reconstruction,
        closed_operation_canonical_json=forged_canonical,
        execution_subject_member=forged_member,
        resolver_record=forged_resolver,
        closed_operation_commitment=(
            forged_derivation.closed_operation_commitment
        ),
        target_before_snapshot=forged_derivation.target_before_snapshot,
        reconstructed_payload_snapshot=(
            forged_derivation.reconstructed_payload_snapshot
        ),
        reconstructed_candidate_snapshot=(
            forged_derivation.reconstructed_candidate_snapshot
        ),
    )
    forged_subject = ExecutionSubjectDescriptor(
        kind=SubjectKind.SINGLE,
        members=(forged_member,),
    )
    candidate = agreement.first_result.candidate_snapshot
    assert candidate is not None
    first_batch = agreement.first_result.batch_result
    assert type(first_batch) is FiPromotionApplyBatchClosed
    empty_ledger_batch = replace(
        first_batch,
        write_receipts=(),
        write_audits=(),
    )
    empty_ledger_artifacts = replace(
        agreement.first_result.artifacts,
        write_receipts=(),
        write_audits=(),
    )
    with pytest.raises(ValueError, match="not total"):
        replace(
            agreement,
            first_result=replace(
                agreement.first_result,
                batch_result=empty_ledger_batch,
                artifacts=empty_ledger_artifacts,
            ),
            second_result=replace(
                agreement.second_result,
                batch_result=empty_ledger_batch,
                artifacts=empty_ledger_artifacts,
            ),
        )
    empty_frame_batch = replace(
        first_batch,
        landed_evidence=replace(first_batch.landed_evidence, frames=()),
    )
    with pytest.raises(ValueError, match="not total"):
        replace(
            agreement,
            first_result=replace(
                agreement.first_result,
                batch_result=empty_frame_batch,
            ),
            second_result=replace(
                agreement.second_result,
                batch_result=empty_frame_batch,
            ),
        )
    empty_boundary_batch = replace(
        first_batch,
        mutation_boundary_evidence=replace(
            first_batch.mutation_boundary_evidence,
            frames=(),
        ),
    )
    with pytest.raises(ValueError, match="mutation-boundary evidence is not total"):
        replace(
            agreement,
            first_result=replace(
                agreement.first_result,
                batch_result=empty_boundary_batch,
            ),
            second_result=replace(
                agreement.second_result,
                batch_result=empty_boundary_batch,
            ),
        )
    wrong_prefix_frame = replace(
        first_batch.mutation_boundary_evidence.frames[0],
        strip_root_prefix=(),
    )
    wrong_prefix_batch = replace(
        first_batch,
        mutation_boundary_evidence=replace(
            first_batch.mutation_boundary_evidence,
            frames=(wrong_prefix_frame,),
        ),
    )
    with pytest.raises(ValueError, match="mutation-boundary frame differs"):
        replace(
            agreement,
            first_result=replace(
                agreement.first_result,
                batch_result=wrong_prefix_batch,
            ),
            second_result=replace(
                agreement.second_result,
                batch_result=wrong_prefix_batch,
            ),
        )
    substituted_batch = replace(
        first_batch,
        execution_subject_root=forged_subject.execution_subject_root,
    )
    substituted_first = replace(
        agreement.first_result,
        batch_result=substituted_batch,
    )
    substituted_second = replace(
        agreement.second_result,
        batch_result=substituted_batch,
    )
    with pytest.raises(ValueError, match="execution subject"):
        replace(
            agreement,
            first_result=substituted_first,
            second_result=substituted_second,
            reconstruction=forged_reconstruction,
        )
    non_applied_batch = replace(
        first_batch,
        execution_status=FiPromotionBatchExecutionStatus.CLEAN_TERMINALS_ACCOUNTED,
    )
    with pytest.raises(ValueError, match="clean-candidate predicate"):
        replace(
            agreement,
            first_result=replace(
                agreement.first_result,
                batch_result=non_applied_batch,
            ),
            second_result=replace(
                agreement.second_result,
                batch_result=non_applied_batch,
            ),
        )
    original_occurrence = first_batch.ordered_occurrences[0]
    assert original_occurrence.apply_audit is not None
    no_apply_occurrence = replace(
        original_occurrence,
        terminal_status=FiPromotionApplyTerminalStatus.NO_APPLY_PASS,
        apply_audit=replace(
            original_occurrence.apply_audit,
            disposition=FiPromotionApplyTerminalStatus.NO_APPLY_PASS,
        ),
        state_identity_changed=False,
        landed_write_evidence=None,
    )
    no_apply_batch = replace(
        first_batch,
        ordered_occurrences=(no_apply_occurrence,),
        execution_status=FiPromotionBatchExecutionStatus.CLEAN_TERMINALS_ACCOUNTED,
    )
    no_apply_artifacts = replace(
        agreement.first_result.artifacts,
        occurrences=(no_apply_occurrence,),
    )
    with pytest.raises(ValueError, match="clean-candidate predicate"):
        replace(
            agreement,
            first_result=replace(
                agreement.first_result,
                batch_result=no_apply_batch,
                artifacts=no_apply_artifacts,
            ),
            second_result=replace(
                agreement.second_result,
                batch_result=no_apply_batch,
                artifacts=no_apply_artifacts,
            ),
        )
    tampered_candidate = copy.deepcopy(candidate)
    object.__setattr__(tampered_candidate, "_canonical_json", "{}")
    forged_first = replace(
        agreement.first_result,
        candidate_snapshot=tampered_candidate,
        batch_result=replace(first_batch, batch_after=tampered_candidate),
    )
    forged_second = replace(
        agreement.second_result,
        candidate_snapshot=tampered_candidate,
        batch_result=replace(first_batch, batch_after=tampered_candidate),
    )
    with pytest.raises(ValueError, match="owned canonical IR state"):
        replace(
            agreement,
            first_result=forged_first,
            second_result=forged_second,
        )
    with pytest.raises(ValueError, match="two distinct execution results"):
        FiRepeatedShadowAgreed(
            first_result=agreement.first_result,
            second_result=agreement.first_result,
            prefix_snapshot_root=agreement.prefix_snapshot_root,
            upstream_join=agreement.upstream_join,
            authorization_assessment=agreement.authorization_assessment,
            assessment_policy=agreement.assessment_policy,
            reconstruction=agreement.reconstruction,
            expected_preapply_occupancy=agreement.expected_preapply_occupancy,
        )
    stale_qualification = replace(agreement.upstream_join.qualification)
    stale_join = replace(
        agreement.upstream_join,
        qualification=stale_qualification,
    )
    object.__setattr__(
        stale_join.qualification,
        "accepted_candidate_id",
        "synthetic-different-candidate",
    )
    with pytest.raises(
        ValueError,
        match="qualification",
    ):
        replace(agreement, upstream_join=stale_join)
    stale_assessment = replace(agreement.authorization_assessment)
    object.__setattr__(
        stale_assessment,
        "assessment_id",
        "sha256:" + "0" * 64,
    )
    stale_assessment_id = stale_assessment.assessment_id
    with pytest.raises(ValueError, match="assessment differs"):
        replace(
            agreement,
            authorization_assessment=stale_assessment,
        )
    assert stale_assessment.assessment_id == stale_assessment_id
    for root_field in (
        "candidate_account_root",
        "qualification_root",
        "candidate_resolution_proof_root",
    ):
        stale_root_join = replace(agreement.upstream_join)
        object.__setattr__(
            stale_root_join,
            root_field,
            "sha256:" + "0" * 64,
        )
        before = (
            stale_root_join.candidate_account_root,
            stale_root_join.qualification_root,
            stale_root_join.candidate_resolution_proof_root,
        )
        expected_message = (
            "candidate resolution proof root is stale"
            if root_field == "candidate_resolution_proof_root"
            else "qualification selection"
        )
        with pytest.raises(ValueError, match=expected_message):
            replace(agreement, upstream_join=stale_root_join)
        assert (
            stale_root_join.candidate_account_root,
            stale_root_join.qualification_root,
            stale_root_join.candidate_resolution_proof_root,
        ) == before
    shared_before = first_batch.landed_evidence.frames[0].before_state
    assert shared_before is first_batch.ordered_occurrences[0].before_state
    assert shared_before is not first_batch.batch_before
    object.__setattr__(
        shared_before,
        "snapshot_root",
        canonical_json_hash({"tampered": "shared-frame-before"}),
    )
    with pytest.raises(ValueError, match="landed frame"):
        validate_fi_promotion_shadow_candidate(agreement.first_result)


def test_real_pilot_agreement_passes_subject_bound_transition_preflight(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def reject_legacy_draft(*_args, **_kwargs):
        raise AssertionError("the V1 transition-account draft must not be reached")

    monkeypatch.setattr(
        transition_account_module,
        "build_transition_account_draft",
        reject_legacy_draft,
    )
    checked_batches: list[FiPromotionApplyBatchClosed] = []
    replaced_runner_calls = 0
    real_preflight = (
        draft_repeated_shadow_module.finalize_fi_promotion_transition_preflight
    )
    real_runner = draft_repeated_shadow_module._run_fi_draft_repeated_shadow

    def record_checked_batch(**kwargs):
        closed_batch = kwargs["closed_batch"]
        assert type(closed_batch) is FiPromotionApplyBatchClosed
        checked_batches.append(closed_batch)
        return real_preflight(**kwargs)

    def record_runner(**kwargs):
        nonlocal replaced_runner_calls
        replaced_runner_calls += 1
        return real_runner(**kwargs)

    monkeypatch.setattr(
        draft_repeated_shadow_module,
        "finalize_fi_promotion_transition_preflight",
        record_checked_batch,
    )
    monkeypatch.setattr(
        draft_repeated_shadow_module,
        "_run_fi_draft_repeated_shadow",
        record_runner,
    )
    request = _request()
    repeated: list = []
    process_muutoslaki(
        request,
        ProcessAmendmentSinks(draft_repeated_shadows_out=repeated),
    )

    assert len(repeated) == 1
    result = repeated[0]
    assert type(result) is FiDryRunTransitionVerified
    agreement = result.agreement
    assert result.transition_context is request.draft_transition_context
    assert result.selection is request.draft_transition_selection
    assert replaced_runner_calls == 0
    assert result.authorizes_mutation is False
    assert result.replay_authorized is False
    assert result.publishes_state is False
    assert result.commits_state is False
    assert result.grants_execution_permit is False
    assert result.proves_process_local_runner_resolution is True
    assert result.proves_runner_provenance is False
    assert result.proves_context_profile_compatibility is True
    assert result.proves_two_run_checked_content_repeatability is True
    assert result.proves_independently_reconstructed_transition is True
    assert result.proves_dry_run_transition is True
    assert result.proves_independent_verification is False
    assert result.proves_independent_legal_interpretation is False
    assert result.proves_target_work_selection is True
    assert result.proves_temporal_selection is True
    assert result.proves_full_runner_equivalence is False
    assert result.proves_atomic_commit is False
    assert result.proves_timeline is False
    assert result.proves_pit_materialization is False
    assert result.emits_transition_account is False
    assert result.emits_portable_dry_run_proof is False
    assert checked_batches == [
        agreement.first_result.batch_result,
        agreement.second_result.batch_result,
        agreement.first_result.batch_result,
        agreement.second_result.batch_result,
    ]
    assert checked_batches[0] is agreement.first_result.batch_result
    expected_occupancy = agreement.expected_preapply_occupancy
    assert type(expected_occupancy) is FiPreApplyOccupancyAssessed
    assert expected_occupancy.authorizes_mutation is False
    for shadow in (agreement.first_result, agreement.second_result):
        assert shadow.artifacts.assessments == (expected_occupancy,)
        assert shadow.artifacts.assessments[0] is not expected_occupancy
        assert (
            shadow.batch_result.ordered_occurrences[0].assessment
            == expected_occupancy
        )
    assert checked_batches[1] is agreement.second_result.batch_result
    assert checked_batches[0] is not checked_batches[1]
    assert result.first_checks is not result.second_checks
    assert result.first_checks == result.second_checks
    assert result.first_checks.core_checks is not result.second_checks.core_checks
    assert (
        result.first_checks.core_checks.provisional_account_value
        is not result.second_checks.core_checks.provisional_account_value
    )
    assert (
        result.first_checks.core_checks.provisional_account_value
        == result.second_checks.core_checks.provisional_account_value
    )
    first_value = (
        result.first_checks.core_checks.provisional_account_value
    )
    second_value = (
        result.second_checks.core_checks.provisional_account_value
    )
    assert first_value is not second_value
    assert first_value == second_value
    assert (
        first_value.to_canonical_bytes()
        == second_value.to_canonical_bytes()
    )
    assert first_value.recompute_root() == first_value.transition_account_root
    assert first_value.authorizes_mutation is False
    assert first_value.proves_validation is False
    assert result.first_checks.core_checks.emits_transition_account is False
    assert (
        result.first_checks.core_checks.emits_provisional_account_commitment
        is True
    )
    assert result.first_checks.proves_adapter_reconstruction is True
    assert result.second_checks.proves_adapter_reconstruction is True
    assert result.first_checks.proves_target_work_selection is False
    assert result.first_checks.proves_temporal_selection is False
    assert result.first_checks.core_checks.execution_subject_root == (
        agreement.first_result.batch_result.execution_subject_root
    )
    assert result.first_checks.core_checks.before_state_root == (
        agreement.first_result.batch_result.batch_before.snapshot_root
    )
    assert result.first_checks.core_checks.after_state_root == (
        agreement.first_result.batch_result.batch_after.snapshot_root
    )
    assert result.first_checks.core_checks.transition_context_root == (
        result.transition_context.recompute_root()
    )
    assert result.first_checks.core_checks.execution_subject_root == (
        agreement.reconstruction.recompute_validation().execution_subject_root
    )
    assert result.first_checks.core_checks.before_state_root == (
        agreement.prefix_snapshot_root
    )
    assert result.first_checks.core_checks.after_state_root == (
        agreement.reconstruction.reconstructed_candidate_snapshot.snapshot_root
    )
    captured_content = result.first_checks.core_checks._captured_content
    assert len(captured_content.closed_operation_subjects) == 1
    assert len(captured_content.resolver_bindings) == 1
    assert len(captured_content.write_receipts) == 1
    assert len(captured_content.observed_write_audits) == 1
    assert len(captured_content.mutation_boundary_proofs) == 1
    assert len(captured_content.occupancy_proofs) == 1
    assert len(captured_content.accepted_items) == 1
    assert captured_content.authorizes_mutation is False
    assert not hasattr(captured_content, "root")
    assert not hasattr(captured_content, "schema")
    assert not hasattr(captured_content, "portable")
    assert not hasattr(result, "account")
    assert not hasattr(result, "account_root")
    assert not hasattr(result, "dry_run_proof_id")
    assert not hasattr(
        draft_repeated_shadow_module,
        "finalize_fi_draft_transition_preflight",
    )
    assert not hasattr(
        draft_repeated_shadow_module,
        "FiTransitionPreflightChecked",
    )


def test_production_path_admits_one_exact_head_isolated_attempt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    baseline_request = _request()
    baseline = process_muutoslaki(baseline_request)
    request = _request()
    owner = _pilot_namespace_owner(request)
    head_before = owner.current_checkpoint_id
    calls = 0
    starting_trees = []
    real_invoke = admission_module._invoke_admitted_fi_draft_attempt

    def record_attempt(shadow_request):
        nonlocal calls
        calls += 1
        starting_trees.append(shadow_request.starting_state.ir)
        return real_invoke(shadow_request)

    monkeypatch.setattr(
        admission_module,
        "_invoke_admitted_fi_draft_attempt",
        record_attempt,
    )
    admitted: list = []
    verifications: list = []
    observed = process_muutoslaki(
        replace(request, draft_local_namespace_owner=owner),
        ProcessAmendmentSinks(
            draft_repeated_shadows_out=verifications,
            draft_admitted_attempts_out=admitted,
        ),
    )

    assert calls == 1
    assert len(verifications) == len(admitted) == 1
    verification = verifications[0]
    result = admitted[0]
    assert type(verification) is FiDryRunTransitionVerified
    assert type(result) is FiAdmittedTransitionMatched
    assert result.verification is verification
    assert type(result.promotion_dossier) is PromotionDossier
    assert result.promotion_dossier == project_fi_draft_promotion_dossier(
        verification
    )
    assert validate_first_link_bindings(result.promotion_dossier).valid
    assert result.promotion_dossier.missing_carriers() == ()
    assert result.promotion_dossier.grants_execution_permit is False
    assert result.promotion_dossier.authorizes_mutation is False
    assert result.promotion_dossier.adjudication_decision is not None
    assert (
        result.promotion_dossier.adjudication_decision.resolution_status
        is AdjudicationStatus.SOURCE_PROOF_SUFFICIENT
    )
    assert result.head_before_checkpoint_id == head_before
    assert result.head_after_checkpoint_id == head_before
    assert owner.current_checkpoint_id == head_before
    assert owner.current_state_root == (
        verification.transition_context.checkpoint.before_state_snapshot_root
    )
    assert result.actual_result is not verification.agreement.first_result
    assert result.actual_result is not verification.agreement.second_result
    assert result.actual_checks is not verification.first_checks
    assert result.actual_checks is not verification.second_checks
    assert result.actual_checks == verification.first_checks
    assert result.actual_checks == verification.second_checks
    assert starting_trees[0] is not request.state.ir
    assert result.authorizes_mutation is False
    assert result.replay_authorized is False
    assert result.publishes_state is False
    assert result.commits_state is False
    assert result.grants_execution_permit is False
    assert result.emits_portable_admission_proof is False
    assert result.proves_exact_head_admission is True
    assert result.proves_isolated_attempt is True
    assert result.proves_expected_actual_checked_content_equality is True
    assert result.proves_main_fold_authorized is False
    assert result.proves_atomic_commit is False
    assert result.proves_history_inclusion is False
    assert result.proves_timeline is False
    assert result.proves_pit_materialization is False
    assert result.proves_current_reliance is False
    with pytest.raises(TypeError, match="process-local namespace owner"):
        FiAdmittedTransitionMatched(
            verification=result.verification,
            promotion_dossier=result.promotion_dossier,
            head_before_checkpoint_id=result.head_before_checkpoint_id,
            head_after_checkpoint_id=result.head_after_checkpoint_id,
            head_generation=result.head_generation,
            parent_checkpoint_id=result.parent_checkpoint_id,
            actual_result=result.actual_result,
            actual_checks=result.actual_checks,
            _seal=object(),
        )
    candidate_snapshot = result.actual_result.candidate_snapshot
    object.__setattr__(
        result.actual_result,
        "candidate_snapshot",
        result.actual_result.starting_snapshot,
    )
    with pytest.raises(ValueError, match="snapshots are stale or internally divergent"):
        result.recompute_validation()
    object.__setattr__(
        result.actual_result,
        "candidate_snapshot",
        candidate_snapshot,
    )
    actual_batch = result.actual_result.batch_result
    object.__setattr__(
        result.actual_result,
        "batch_result",
        result.verification.agreement.first_result.batch_result,
    )
    with pytest.raises(ValueError, match="distinct complete execution"):
        result.recompute_validation()
    object.__setattr__(result.actual_result, "batch_result", actual_batch)
    actual_checks = result.actual_checks
    object.__setattr__(
        result,
        "actual_checks",
        replace(
            result.verification.first_checks,
            core_checks=replace(
                result.verification.first_checks.core_checks,
            ),
        ),
    )
    assert result.actual_checks is not result.verification.first_checks
    assert (
        result.actual_checks.core_checks
        is not result.verification.first_checks.core_checks
    )
    assert (
        result.actual_checks.core_checks.provisional_account_value
        is result.verification.first_checks.core_checks.provisional_account_value
    )
    with pytest.raises(ValueError, match="graph is aliased"):
        result.recompute_validation()
    object.__setattr__(result, "actual_checks", actual_checks)
    object.__setattr__(result, "head_before_checkpoint_id", "sha256:" + "f" * 64)
    object.__setattr__(result, "head_after_checkpoint_id", "sha256:" + "f" * 64)
    with pytest.raises(ValueError, match="verified checkpoint"):
        result.recompute_validation()
    assert ImmutableIRStateSnapshot(
        exclusively_owned_root=observed.output.ir
    ).snapshot_root == ImmutableIRStateSnapshot(
        exclusively_owned_root=baseline.output.ir
    ).snapshot_root


def test_exact_head_admission_rejects_blocked_dossier_before_third_execution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request()
    owner = _pilot_namespace_owner(request)
    calls = 0

    def reject_projection(_verification):
        return object()

    def forbidden_attempt(_request):
        nonlocal calls
        calls += 1
        raise AssertionError("blocked dossier reached the isolated runner")

    monkeypatch.setattr(
        admission_module,
        "project_fi_draft_promotion_dossier",
        reject_projection,
    )
    monkeypatch.setattr(
        admission_module,
        "_invoke_admitted_fi_draft_attempt",
        forbidden_attempt,
    )
    admitted: list = []

    process_muutoslaki(
        replace(request, draft_local_namespace_owner=owner),
        ProcessAmendmentSinks(draft_admitted_attempts_out=admitted),
    )

    assert calls == 0
    assert len(admitted) == 1
    rejection = admitted[0]
    assert type(rejection) is FiLocalAdmissionRejected
    assert (
        rejection.code
        is FiLocalAdmissionRejectionCode.PROMOTION_DOSSIER_REJECTED
    )
    assert rejection.authorizes_mutation is False
    assert rejection.replay_authorized is False


def test_exact_head_admission_rederives_new_dossier_proofs_before_executor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request()
    verifications: list = []
    process_muutoslaki(
        request,
        ProcessAmendmentSinks(draft_repeated_shadows_out=verifications),
    )
    verification = verifications[0]
    assert type(verification) is FiDryRunTransitionVerified
    owner = _pilot_namespace_owner(request)
    checkpoint_before = owner.current_checkpoint_id
    real_project = admission_module.project_fi_draft_promotion_dossier
    calls = 0

    def forbidden_attempt(_request):
        nonlocal calls
        calls += 1
        raise AssertionError("rebound dossier proof reached the executor")

    monkeypatch.setattr(
        admission_module,
        "_invoke_admitted_fi_draft_attempt",
        forbidden_attempt,
    )

    def forge_account_root(_verification):
        dossier = real_project(_verification)
        assert type(dossier) is PromotionDossier
        proof = dossier.dry_run_transition_proof
        assert proof is not None
        forged = replace(
            proof,
            transition_account_root="sha256:" + "f" * 64,
        )
        return replace(
            dossier,
            dry_run_transition_proof=forged,
            dry_run_proof_id=forged.dry_run_proof_id,
        )

    monkeypatch.setattr(
        admission_module,
        "project_fi_draft_promotion_dossier",
        forge_account_root,
    )
    rejected = try_admit_and_commit_fi_draft_transition(
        owner=owner,
        verification=verification,
        context=request.ctx,
        strict_profile=request.strict_profile,
    )
    assert type(rejected) is FiLocalAdmissionRejected
    assert rejected.code is (
        FiLocalAdmissionRejectionCode.PROMOTION_DOSSIER_REJECTED
    )
    assert calls == 0
    assert owner.current_checkpoint_id == checkpoint_before


def test_admission_requires_external_head_owner_before_third_execution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    def forbidden_attempt(_request):
        nonlocal calls
        calls += 1
        raise AssertionError("missing namespace owner reached the third executor")

    monkeypatch.setattr(
        admission_module,
        "_invoke_admitted_fi_draft_attempt",
        forbidden_attempt,
    )
    admitted: list = []
    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(draft_admitted_attempts_out=admitted),
    )

    assert calls == 0
    assert len(admitted) == 1
    rejection = admitted[0]
    assert type(rejection) is FiLocalAdmissionRejected
    assert rejection.code is FiLocalAdmissionRejectionCode.INPUT_INVALID
    assert rejection.proves_exact_head_admission is False


@pytest.mark.parametrize("mismatch", ("context", "strict_profile"))
def test_admission_rejects_unverified_environment_before_third_execution(
    monkeypatch: pytest.MonkeyPatch,
    mismatch: str,
) -> None:
    request = _request()
    verifications: list = []
    process_muutoslaki(
        request,
        ProcessAmendmentSinks(draft_repeated_shadows_out=verifications),
    )
    verification = verifications[0]
    assert type(verification) is FiDryRunTransitionVerified
    owner = _pilot_namespace_owner(request)
    calls = 0

    def forbidden_attempt(_request):
        nonlocal calls
        calls += 1
        raise AssertionError("unverified environment reached the third executor")

    monkeypatch.setattr(
        admission_module,
        "_invoke_admitted_fi_draft_attempt",
        forbidden_attempt,
    )
    result = try_admit_fi_draft_transition(
        owner=owner,
        verification=verification,
        context=(
            replace(request.ctx, title="synthetic mismatched context")
            if mismatch == "context"
            else request.ctx
        ),
        strict_profile=(
            StrictProfile(name="synthetic-mismatched-profile")
            if mismatch == "strict_profile"
            else request.strict_profile
        ),
    )

    assert calls == 0
    assert type(result) is FiLocalAdmissionRejected
    assert result.code is FiLocalAdmissionRejectionCode.INPUT_INVALID
    assert owner.current_checkpoint_id == (
        verification.transition_context.checkpoint.checkpoint_id
    )


@pytest.mark.parametrize("failure_mode", ("stale_state", "aba_same_bytes"))
def test_admission_rejects_stale_or_aba_head_before_third_execution(
    monkeypatch: pytest.MonkeyPatch,
    failure_mode: str,
) -> None:
    request = _request()
    if failure_mode == "stale_state":
        stale_ir = replace(request.state.ir, text="synthetic stale head")
        owner = _pilot_namespace_owner(
            request,
            before_state=ImmutableIRStateSnapshot(
                exclusively_owned_root=stale_ir
            ),
        )
    else:
        owner = _pilot_namespace_owner(
            request,
            head_generation=2,
            parent_checkpoint_id="sha256:" + "d" * 64,
        )
        assert type(request.draft_transition_context) is TransitionContextDescriptorV2
        assert owner.current_state_root == (
            request.draft_transition_context.checkpoint.before_state_snapshot_root
        )
    calls = 0

    def forbidden_attempt(_request):
        nonlocal calls
        calls += 1
        raise AssertionError("stale namespace head reached the third executor")

    monkeypatch.setattr(
        admission_module,
        "_invoke_admitted_fi_draft_attempt",
        forbidden_attempt,
    )
    admitted: list = []
    process_muutoslaki(
        replace(request, draft_local_namespace_owner=owner),
        ProcessAmendmentSinks(draft_admitted_attempts_out=admitted),
    )

    assert calls == 0
    assert len(admitted) == 1
    rejection = admitted[0]
    assert type(rejection) is FiLocalAdmissionRejected
    assert rejection.code is FiLocalAdmissionRejectionCode.HEAD_MISMATCH
    assert rejection.head_checkpoint_id == owner.current_checkpoint_id


@pytest.mark.parametrize(
    ("field_name", "field_value"),
    (
        ("branch_id", "draft"),
        ("as_of", "2000-12-08"),
    ),
)
def test_admission_rejects_branch_or_as_of_head_mismatch_before_third_execution(
    monkeypatch: pytest.MonkeyPatch,
    field_name: str,
    field_value: str,
) -> None:
    request = _request()
    verifications: list = []
    process_muutoslaki(
        request,
        ProcessAmendmentSinks(draft_repeated_shadows_out=verifications),
    )
    assert len(verifications) == 1
    verification = verifications[0]
    assert type(verification) is FiDryRunTransitionVerified
    owner = _pilot_namespace_owner(
        request,
        branch_id=field_value if field_name == "branch_id" else None,
        as_of=field_value if field_name == "as_of" else None,
    )
    original_checkpoint_id = owner.current_checkpoint_id
    calls = 0

    def forbidden_attempt(_request):
        nonlocal calls
        calls += 1
        raise AssertionError("mismatched namespace head reached the third executor")

    monkeypatch.setattr(
        admission_module,
        "_invoke_admitted_fi_draft_attempt",
        forbidden_attempt,
    )
    result = try_admit_fi_draft_transition(
        owner=owner,
        verification=verification,
        context=request.ctx,
        strict_profile=request.strict_profile,
    )

    assert calls == 0
    assert type(result) is FiLocalAdmissionRejected
    assert result.code is FiLocalAdmissionRejectionCode.HEAD_MISMATCH
    assert result.head_checkpoint_id == original_checkpoint_id
    assert owner.current_checkpoint_id == original_checkpoint_id


def test_competing_admission_is_rejected_while_exact_head_is_reserved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request()
    verifications: list = []
    process_muutoslaki(
        request,
        ProcessAmendmentSinks(draft_repeated_shadows_out=verifications),
    )
    verification = verifications[0]
    assert type(verification) is FiDryRunTransitionVerified
    owner = _pilot_namespace_owner(request)
    head_before = owner.current_checkpoint_id
    competing = []
    calls = 0
    real_invoke = admission_module._invoke_admitted_fi_draft_attempt

    def reenter_once(shadow_request):
        nonlocal calls
        calls += 1
        competing.append(
            try_admit_fi_draft_transition(
                owner=owner,
                verification=verification,
                context=request.ctx,
                strict_profile=request.strict_profile,
            )
        )
        return real_invoke(shadow_request)

    monkeypatch.setattr(
        admission_module,
        "_invoke_admitted_fi_draft_attempt",
        reenter_once,
    )
    result = try_admit_fi_draft_transition(
        owner=owner,
        verification=verification,
        context=request.ctx,
        strict_profile=request.strict_profile,
    )

    assert calls == 1
    assert type(result) is FiAdmittedTransitionMatched
    assert len(competing) == 1
    rejected = competing[0]
    assert type(rejected) is FiLocalAdmissionRejected
    assert rejected.code is FiLocalAdmissionRejectionCode.HEAD_BUSY
    assert owner.current_checkpoint_id == head_before


def test_executor_exception_releases_reservation_and_preserves_head(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request()
    verifications: list = []
    process_muutoslaki(
        request,
        ProcessAmendmentSinks(draft_repeated_shadows_out=verifications),
    )
    verification = verifications[0]
    assert type(verification) is FiDryRunTransitionVerified
    owner = _pilot_namespace_owner(request)
    head_before = owner.current_checkpoint_id
    real_invoke = admission_module._invoke_admitted_fi_draft_attempt

    def explode(_request):
        raise RuntimeError("synthetic admitted executor defect")

    monkeypatch.setattr(
        admission_module,
        "_invoke_admitted_fi_draft_attempt",
        explode,
    )
    with pytest.raises(RuntimeError, match="synthetic admitted executor defect"):
        try_admit_fi_draft_transition(
            owner=owner,
            verification=verification,
            context=request.ctx,
            strict_profile=request.strict_profile,
        )
    assert owner.current_checkpoint_id == head_before

    monkeypatch.setattr(
        admission_module,
        "_invoke_admitted_fi_draft_attempt",
        real_invoke,
    )
    retry = try_admit_fi_draft_transition(
        owner=owner,
        verification=verification,
        context=request.ctx,
        strict_profile=request.strict_profile,
    )
    assert type(retry) is FiAdmittedTransitionMatched
    assert owner.current_checkpoint_id == head_before


@pytest.mark.parametrize("combined_commit", (False, True))
def test_actual_checked_content_mismatch_rejects_without_head_change(
    monkeypatch: pytest.MonkeyPatch,
    combined_commit: bool,
) -> None:
    request = _request()
    verifications: list = []
    process_muutoslaki(
        request,
        ProcessAmendmentSinks(draft_repeated_shadows_out=verifications),
    )
    verification = verifications[0]
    assert type(verification) is FiDryRunTransitionVerified
    owner = _pilot_namespace_owner(request)
    head_before = owner.current_checkpoint_id
    real_preflight = admission_module.finalize_fi_promotion_transition_preflight

    def altered_preflight(**kwargs):
        checked = real_preflight(**kwargs)
        assert type(checked) is FiTransitionAccountPreflightChecked
        content = checked.core_checks._captured_content
        altered_content = replace(
            content,
            coverage=replace(
                content.coverage,
                unit="synthetic_actual_account_mismatch",
            ),
        )
        altered_core = replace(
            checked.core_checks,
            _captured_content=altered_content,
        )
        altered = replace(
            checked,
            core_checks=altered_core,
        )
        return altered

    monkeypatch.setattr(
        admission_module,
        "finalize_fi_promotion_transition_preflight",
        altered_preflight,
    )
    execute = (
        try_admit_and_commit_fi_draft_transition
        if combined_commit
        else try_admit_fi_draft_transition
    )
    result = execute(
        owner=owner,
        verification=verification,
        context=request.ctx,
        strict_profile=request.strict_profile,
    )

    assert type(result) is FiLocalAdmissionRejected
    assert (
        result.code
        is FiLocalAdmissionRejectionCode.EXPECTED_ACTUAL_MISMATCH
    )
    assert owner.current_checkpoint_id == head_before


def test_unverified_upstream_and_nonpilot_request_never_reach_admitted_executor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    def forbidden_attempt(_request):
        nonlocal calls
        calls += 1
        raise AssertionError("unverified or out-of-scope input reached executor")

    monkeypatch.setattr(
        admission_module,
        "_invoke_admitted_fi_draft_attempt",
        forbidden_attempt,
    )
    missing_context_request = replace(
        _request(),
        draft_transition_context=None,
    )
    missing_owner = _pilot_namespace_owner(_request())
    rejected: list = []
    publications: list = []
    process_muutoslaki(
        replace(
            missing_context_request,
            draft_local_namespace_owner=missing_owner,
        ),
        ProcessAmendmentSinks(
            draft_admitted_attempts_out=rejected,
            draft_main_fold_publications_out=publications,
        ),
    )
    out_of_scope: list = []
    process_muutoslaki(
        replace(
            _request(),
            amendment_id="2000/1022",
            draft_local_namespace_owner=_pilot_namespace_owner(_request()),
        ),
        ProcessAmendmentSinks(draft_admitted_attempts_out=out_of_scope),
    )

    assert calls == 0
    assert len(rejected) == len(out_of_scope) == 1
    assert type(rejected[0]) is FiLocalAdmissionRejected
    assert (
        rejected[0].code
        is FiLocalAdmissionRejectionCode.INPUT_INVALID
    )
    assert publications == [rejected[0]]
    assert type(out_of_scope[0]) is FiLocalAdmissionRejected
    assert (
        out_of_scope[0].code
        is FiLocalAdmissionRejectionCode.OUT_OF_SCOPE
    )


@pytest.mark.parametrize("with_admission_sink", (False, True))
def test_proved_dossier_commits_exact_head_and_retains_attempt(
    monkeypatch: pytest.MonkeyPatch,
    with_admission_sink: bool,
) -> None:
    baseline = process_muutoslaki(_request())
    request = _request()
    owner = _pilot_namespace_owner(request)
    before_checkpoint_id = owner.current_checkpoint_id
    before_state_root = owner.current_state_root
    calls = 0
    main_fold_calls = 0
    real_invoke = admission_module._invoke_admitted_fi_draft_attempt
    real_main_fold = apply_ops_executor_module.apply_resolved_op_with_audit

    def record_once(shadow_request):
        nonlocal calls
        calls += 1
        return real_invoke(shadow_request)

    def record_main_fold(*args, **kwargs):
        nonlocal main_fold_calls
        main_fold_calls += 1
        return real_main_fold(*args, **kwargs)

    monkeypatch.setattr(
        admission_module,
        "_invoke_admitted_fi_draft_attempt",
        record_once,
    )
    monkeypatch.setattr(
        apply_ops_executor_module,
        "apply_resolved_op_with_audit",
        record_main_fold,
    )
    admissions: list = []
    commits: list = []
    verifications: list = []
    observed = process_muutoslaki(
        replace(request, draft_local_namespace_owner=owner),
        ProcessAmendmentSinks(
            draft_repeated_shadows_out=verifications,
            draft_admitted_attempts_out=(
                admissions if with_admission_sink else None
            ),
            draft_local_transition_commits_out=commits,
        ),
    )

    assert calls == 1
    assert main_fold_calls == 1
    assert len(verifications) == len(commits) == 1
    assert len(admissions) == int(with_admission_sink)
    verification = verifications[0]
    committed = commits[0]
    assert type(verification) is FiDryRunTransitionVerified
    assert type(committed) is FiLocalNamespaceHeadSwapReceipt
    admission = committed.admitted_attempt
    assert admission is not None
    assert type(admission) is FiAdmittedTransitionMatched
    if with_admission_sink:
        assert admissions[0] is admission
    assert committed.before_checkpoint_id == before_checkpoint_id
    assert committed.before_state_root == before_state_root
    assert owner.current_checkpoint_id == committed.after_checkpoint_id
    assert owner.current_state_root == committed.after_state_root
    assert committed.authorizes_mutation is False
    assert committed.replay_authorized is False
    assert committed.publishes_state is False
    assert committed.commits_state is False
    assert ImmutableIRStateSnapshot(
        exclusively_owned_root=observed.output.ir
    ).snapshot_root == ImmutableIRStateSnapshot(
        exclusively_owned_root=baseline.output.ir
    ).snapshot_root
    assert observed.output.revision == baseline.output.revision


def _admission_from_commit(
    terminal: object,
) -> FiAdmittedTransitionMatched:
    assert type(terminal) is FiLocalNamespaceHeadSwapReceipt
    assert type(terminal.admitted_attempt) is FiAdmittedTransitionMatched
    return terminal.admitted_attempt


def test_phase_admission_publishes_exact_terminal_and_all_sink_items(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request()
    owner = _pilot_namespace_owner(request)
    before_checkpoint_id = owner.current_checkpoint_id
    before_state_root = owner.current_state_root
    shadow_calls = 0
    admitted_calls = 0
    main_fold_calls = 0
    original_shadow = (
        promotion_shadow_batch_module.apply_resolved_op_with_audit
    )
    original_admitted = admission_module._invoke_admitted_fi_draft_attempt
    original_main_fold = apply_ops_executor_module.apply_resolved_op_with_audit

    def count_shadow(*args, **kwargs):
        nonlocal shadow_calls
        shadow_calls += 1
        return original_shadow(*args, **kwargs)

    def count_admitted(shadow_request):
        nonlocal admitted_calls
        admitted_calls += 1
        return original_admitted(shadow_request)

    def count_main_fold(*args, **kwargs):
        nonlocal main_fold_calls
        main_fold_calls += 1
        return original_main_fold(*args, **kwargs)

    monkeypatch.setattr(
        promotion_shadow_batch_module,
        "apply_resolved_op_with_audit",
        count_shadow,
    )
    monkeypatch.setattr(
        admission_module,
        "_invoke_admitted_fi_draft_attempt",
        count_admitted,
    )
    monkeypatch.setattr(
        apply_ops_executor_module,
        "apply_resolved_op_with_audit",
        count_main_fold,
    )
    publications: list = []
    observed_lo: list = []
    observed_failed: list = []
    observed_pathologies: list = []
    observed_mutations: list = []
    observed_audits: list = []
    observed_receipts: list = []
    observed_migrations: list = []
    observed = process_muutoslaki(
        replace(request, draft_local_namespace_owner=owner),
        ProcessAmendmentSinks(
            lo_ops_out=observed_lo,
            failed_ops_out=observed_failed,
            source_pathologies_out=observed_pathologies,
            mutation_events_out=observed_mutations,
            write_audits_out=observed_audits,
            write_receipts_out=observed_receipts,
            migration_events_out=observed_migrations,
            draft_main_fold_publications_out=publications,
        ),
    )

    # Mode B: observation capture uses apply_ops_executor; prewrite/main-fold
    # re-feeds selected ops so promotion_shadow_batch still sees three applies
    # (two dry-run batch + one admitted main-fold apply).
    assert shadow_calls == 3
    assert admitted_calls == 1
    assert main_fold_calls == 1
    assert len(publications) == 1
    publication = publications[0]
    assert type(publication) is FiMainFoldPublicationReceipt
    assert type(publication.local_commit) is FiLocalNamespaceHeadSwapReceipt
    assert type(publication.local_commit.admitted_attempt) is (
        FiAdmittedTransitionMatched
    )
    assert publication.authorizes_mutation is False
    assert publication.replay_authorized is True
    assert publication.publishes_state is True
    assert publication.commits_state is False
    assert publication.owner_before_checkpoint_id == before_checkpoint_id
    assert publication.executor_before_state_root == before_state_root
    assert owner.current_checkpoint_id == publication.owner_after_checkpoint_id
    assert owner.current_state_root == publication.executor_after_state_root
    assert observed.output.revision == request.state.revision + 1
    assert ImmutableIRStateSnapshot(
        exclusively_owned_root=observed.output.ir
    ).snapshot_root == publication.executor_after_state_root
    assert len(observed_lo) == 1
    assert observed_failed == []
    assert observed_pathologies == []
    assert len(observed_mutations) == 1
    assert len(observed_audits) == 1
    assert len(observed_receipts) == 1
    assert observed_migrations == []


def test_publication_state_mismatch_is_conserved_as_typed_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The publication sink must not silently lose a mismatched terminal."""

    request = _request()
    owner = _pilot_namespace_owner(request)

    def forge_returned_fold(state, **_kwargs):
        return state.with_ir(
            replace(state.ir, text="synthetic post-publication fold drift")
        )

    monkeypatch.setattr(
        process_pipeline_module,
        "normalize_process_apply_fold",
        forge_returned_fold,
    )
    publications: list = []
    result = process_muutoslaki(
        replace(request, draft_local_namespace_owner=owner),
        ProcessAmendmentSinks(draft_main_fold_publications_out=publications),
    )

    assert len(publications) == 1
    rejection = publications[0]
    assert type(rejection) is FiLocalAdmissionRejected
    assert rejection.code is FiLocalAdmissionRejectionCode.EXPECTED_ACTUAL_MISMATCH
    assert rejection.head_checkpoint_id
    assert owner.current_state_root != ImmutableIRStateSnapshot(
        exclusively_owned_root=result.output.ir
    ).snapshot_root


@pytest.mark.parametrize("failure_mode", ("stale_state", "aba_same_bytes"))
def test_process_local_commit_rejects_stale_or_aba_head_before_execution(
    monkeypatch: pytest.MonkeyPatch,
    failure_mode: str,
) -> None:
    request = _request()
    if failure_mode == "stale_state":
        owner = _pilot_namespace_owner(
            request,
            before_state=ImmutableIRStateSnapshot(
                exclusively_owned_root=replace(
                    request.state.ir,
                    text="synthetic stale commit head",
                )
            ),
        )
    else:
        owner = _pilot_namespace_owner(
            request,
            head_generation=2,
            parent_checkpoint_id="sha256:" + "e" * 64,
        )
    before_checkpoint_id = owner.current_checkpoint_id
    before_state_root = owner.current_state_root
    calls = 0

    def forbidden_attempt(_request):
        nonlocal calls
        calls += 1
        raise AssertionError("stale commit head reached the third executor")

    monkeypatch.setattr(
        admission_module,
        "_invoke_admitted_fi_draft_attempt",
        forbidden_attempt,
    )
    commits: list = []
    publications: list = []
    result = process_muutoslaki(
        replace(request, draft_local_namespace_owner=owner),
        ProcessAmendmentSinks(
            draft_local_transition_commits_out=commits,
            draft_main_fold_publications_out=publications,
        ),
    )

    assert calls == 0
    assert len(commits) == 1
    rejected = commits[0]
    assert type(rejected) is FiLocalAdmissionRejected
    assert rejected.code is FiLocalAdmissionRejectionCode.HEAD_MISMATCH
    assert publications == [rejected]
    assert result.output is request.state
    assert result.output.revision == request.state.revision
    assert owner.current_checkpoint_id == before_checkpoint_id
    assert owner.current_state_root == before_state_root


def test_production_commit_rejects_divergent_live_head_before_execution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request()
    owner = _pilot_namespace_owner(request)
    head_before = owner._head
    object.__setattr__(
        head_before,
        "snapshot",
        ImmutableIRStateSnapshot(
            exclusively_owned_root=replace(
                request.state.ir,
                text="synthetic forged live-head snapshot",
            )
        ),
    )
    calls = 0

    def forbidden_attempt(_request):
        nonlocal calls
        calls += 1
        raise AssertionError("divergent live head reached the third executor")

    monkeypatch.setattr(
        admission_module,
        "_invoke_admitted_fi_draft_attempt",
        forbidden_attempt,
    )
    commits: list = []
    process_muutoslaki(
        replace(request, draft_local_namespace_owner=owner),
        ProcessAmendmentSinks(draft_local_transition_commits_out=commits),
    )

    assert calls == 0
    assert len(commits) == 1
    assert type(commits[0]) is FiLocalAdmissionRejected
    assert (
        commits[0].code
        is FiLocalAdmissionRejectionCode.HEAD_MISMATCH
    )
    assert owner._head is head_before


@pytest.mark.parametrize("forgery", ("checkpoint", "head"))
def test_production_commit_owns_wrong_typed_live_head_as_rejection(
    monkeypatch: pytest.MonkeyPatch,
    forgery: str,
) -> None:
    request = _request()
    owner = _pilot_namespace_owner(request)
    head_before = owner._head
    if forgery == "checkpoint":
        object.__setattr__(head_before, "checkpoint", object())
        forged_head = head_before
    else:
        forged_head = object()
        object.__setattr__(owner, "_head", forged_head)
    calls = 0

    def forbidden_attempt(_request):
        nonlocal calls
        calls += 1
        raise AssertionError("wrong-typed live checkpoint reached executor")

    monkeypatch.setattr(
        admission_module,
        "_invoke_admitted_fi_draft_attempt",
        forbidden_attempt,
    )
    commits: list = []
    process_muutoslaki(
        replace(request, draft_local_namespace_owner=owner),
        ProcessAmendmentSinks(draft_local_transition_commits_out=commits),
    )

    assert calls == 0
    assert len(commits) == 1
    assert type(commits[0]) is FiLocalAdmissionRejected
    assert (
        commits[0].code
        is FiLocalAdmissionRejectionCode.HEAD_MISMATCH
    )
    assert commits[0].head_checkpoint_id == ""
    assert owner._head is forged_head


def test_production_commit_rejects_live_head_tampering_during_execution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request()
    owner = _pilot_namespace_owner(request)
    head_before = owner._head
    real_invoke = admission_module._invoke_admitted_fi_draft_attempt

    def tamper_after_execution(shadow_request):
        result = real_invoke(shadow_request)
        object.__setattr__(
            head_before,
            "snapshot",
            ImmutableIRStateSnapshot(
                exclusively_owned_root=replace(
                    request.state.ir,
                    text="synthetic mid-attempt live-head tampering",
                )
            ),
        )
        return result

    monkeypatch.setattr(
        admission_module,
        "_invoke_admitted_fi_draft_attempt",
        tamper_after_execution,
    )
    commits: list = []
    process_muutoslaki(
        replace(request, draft_local_namespace_owner=owner),
        ProcessAmendmentSinks(draft_local_transition_commits_out=commits),
    )

    assert len(commits) == 1
    assert type(commits[0]) is FiLocalAdmissionRejected
    assert (
        commits[0].code
        is FiLocalAdmissionRejectionCode.HEAD_MISMATCH
    )
    assert owner._head is head_before


def test_dossier_proof_tamper_never_reaches_live_head_swap_preparation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request()
    owner = _pilot_namespace_owner(request)
    head_before = owner._head
    real_project = admission_module.project_fi_draft_promotion_dossier

    def forge_checkpoint_binding(verification):
        dossier = real_project(verification)
        assert type(dossier) is PromotionDossier
        proof = dossier.dry_run_transition_proof
        assert proof is not None
        forged_proof = replace(
            proof,
            checkpoint_id="sha256:" + "f" * 64,
        )
        return replace(
            dossier,
            dry_run_transition_proof=forged_proof,
            dry_run_proof_id=forged_proof.dry_run_proof_id,
        )

    def forbidden_prepare(**_kwargs):
        raise AssertionError("tampered dossier reached local successor preparation")

    monkeypatch.setattr(
        admission_module,
        "project_fi_draft_promotion_dossier",
        forge_checkpoint_binding,
    )
    monkeypatch.setattr(
        admission_module,
        "_prepare_fi_draft_local_commit",
        forbidden_prepare,
    )
    commits: list = []
    process_muutoslaki(
        replace(request, draft_local_namespace_owner=owner),
        ProcessAmendmentSinks(draft_local_transition_commits_out=commits),
    )

    assert len(commits) == 1
    assert type(commits[0]) is FiLocalAdmissionRejected
    assert (
        commits[0].code
        is FiLocalAdmissionRejectionCode.PROMOTION_DOSSIER_REJECTED
    )
    assert owner._head is head_before


def test_process_local_commit_missing_owner_and_out_of_scope_never_execute(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    def forbidden_attempt(_request):
        nonlocal calls
        calls += 1
        raise AssertionError("unowned or out-of-scope commit reached executor")

    monkeypatch.setattr(
        admission_module,
        "_invoke_admitted_fi_draft_attempt",
        forbidden_attempt,
    )
    missing_owner: list = []
    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(
            draft_local_transition_commits_out=missing_owner,
        ),
    )
    out_of_scope_request = replace(
        _request(),
        amendment_id="2000/1022",
    )
    out_of_scope: list = []
    process_muutoslaki(
        replace(
            out_of_scope_request,
            draft_local_namespace_owner=_pilot_namespace_owner(_request()),
        ),
        ProcessAmendmentSinks(
            draft_local_transition_commits_out=out_of_scope,
        ),
    )

    assert calls == 0
    assert len(missing_owner) == len(out_of_scope) == 1
    assert type(missing_owner[0]) is FiLocalAdmissionRejected
    assert (
        missing_owner[0].code
        is FiLocalAdmissionRejectionCode.INPUT_INVALID
    )
    assert type(out_of_scope[0]) is FiLocalAdmissionRejected
    assert (
        out_of_scope[0].code
        is FiLocalAdmissionRejectionCode.OUT_OF_SCOPE
    )


def test_competing_commit_is_busy_and_outer_attempt_swaps_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request()
    verifications: list = []
    process_muutoslaki(
        request,
        ProcessAmendmentSinks(draft_repeated_shadows_out=verifications),
    )
    verification = verifications[0]
    assert type(verification) is FiDryRunTransitionVerified
    owner = _pilot_namespace_owner(request)
    before_checkpoint_id = owner.current_checkpoint_id
    competing: list = []
    calls = 0
    real_invoke = admission_module._invoke_admitted_fi_draft_attempt

    def reenter_once(shadow_request):
        nonlocal calls
        calls += 1
        competing.append(
            try_admit_and_commit_fi_draft_transition(
                owner=owner,
                verification=verification,
                context=request.ctx,
                strict_profile=request.strict_profile,
            )
        )
        return real_invoke(shadow_request)

    monkeypatch.setattr(
        admission_module,
        "_invoke_admitted_fi_draft_attempt",
        reenter_once,
    )
    committed = try_admit_and_commit_fi_draft_transition(
        owner=owner,
        verification=verification,
        context=request.ctx,
        strict_profile=request.strict_profile,
    )

    assert calls == 1
    assert type(committed) is FiLocalNamespaceHeadSwapReceipt
    assert committed.before_checkpoint_id == before_checkpoint_id
    assert owner.current_checkpoint_id == committed.after_checkpoint_id
    assert len(competing) == 1
    rejected = competing[0]
    assert type(rejected) is FiLocalAdmissionRejected
    assert rejected.code is FiLocalAdmissionRejectionCode.HEAD_BUSY


def test_successor_rejection_preserves_head_releases_reservation_and_can_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request()
    verifications: list = []
    process_muutoslaki(
        request,
        ProcessAmendmentSinks(draft_repeated_shadows_out=verifications),
    )
    verification = verifications[0]
    assert type(verification) is FiDryRunTransitionVerified
    owner = _pilot_namespace_owner(request)
    before_checkpoint_id = owner.current_checkpoint_id
    before_state_root = owner.current_state_root
    real_prepare = admission_module._prepare_fi_draft_local_commit

    def reject_prepare(**_kwargs):
        raise ValueError("synthetic successor rejection")

    monkeypatch.setattr(
        admission_module,
        "_prepare_fi_draft_local_commit",
        reject_prepare,
    )
    first = try_admit_and_commit_fi_draft_transition(
        owner=owner,
        verification=verification,
        context=request.ctx,
        strict_profile=request.strict_profile,
    )
    assert type(first) is FiLocalCommitRejected
    assert first.code is FiLocalCommitRejectionCode.SUCCESSOR_REJECTED
    assert owner.current_checkpoint_id == before_checkpoint_id
    assert owner.current_state_root == before_state_root

    monkeypatch.setattr(
        admission_module,
        "_prepare_fi_draft_local_commit",
        real_prepare,
    )
    retry = try_admit_and_commit_fi_draft_transition(
        owner=owner,
        verification=verification,
        context=request.ctx,
        strict_profile=request.strict_profile,
    )
    assert type(retry) is FiLocalNamespaceHeadSwapReceipt
    assert owner.current_checkpoint_id == retry.after_checkpoint_id
    assert owner.current_state_root == retry.after_state_root


def test_successor_policy_rejection_retains_admission_without_swapping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request()
    owner = _pilot_namespace_owner(request)
    before_checkpoint_id = owner.current_checkpoint_id
    before_state_root = owner.current_state_root

    def reject_successor(**_kwargs):
        raise ValueError("synthetic successor policy rejection")

    monkeypatch.setattr(
        admission_module,
        "_prepare_fi_draft_local_commit",
        reject_successor,
    )
    admissions: list = []
    commits: list = []
    process_muutoslaki(
        replace(request, draft_local_namespace_owner=owner),
        ProcessAmendmentSinks(
            draft_admitted_attempts_out=admissions,
            draft_local_transition_commits_out=commits,
        ),
    )

    assert len(admissions) == len(commits) == 1
    rejected = commits[0]
    assert type(rejected) is FiLocalCommitRejected
    assert rejected.code is FiLocalCommitRejectionCode.SUCCESSOR_REJECTED
    assert type(rejected.admitted_attempt) is FiAdmittedTransitionMatched
    assert admissions[0] is rejected.admitted_attempt
    assert rejected.head_checkpoint_id == before_checkpoint_id
    assert owner.current_checkpoint_id == before_checkpoint_id
    assert owner.current_state_root == before_state_root


def test_consumed_verification_cannot_advance_successor_head_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request()
    verifications: list = []
    process_muutoslaki(
        request,
        ProcessAmendmentSinks(draft_repeated_shadows_out=verifications),
    )
    verification = verifications[0]
    assert type(verification) is FiDryRunTransitionVerified
    owner = _pilot_namespace_owner(request)
    first = try_admit_and_commit_fi_draft_transition(
        owner=owner,
        verification=verification,
        context=request.ctx,
        strict_profile=request.strict_profile,
    )
    assert type(first) is FiLocalNamespaceHeadSwapReceipt
    installed_checkpoint_id = owner.current_checkpoint_id
    installed_state_root = owner.current_state_root
    calls = 0
    real_invoke = admission_module._invoke_admitted_fi_draft_attempt

    def record_attempt(shadow_request):
        nonlocal calls
        calls += 1
        return real_invoke(shadow_request)

    monkeypatch.setattr(
        admission_module,
        "_invoke_admitted_fi_draft_attempt",
        record_attempt,
    )
    second = try_admit_and_commit_fi_draft_transition(
        owner=owner,
        verification=verification,
        context=request.ctx,
        strict_profile=request.strict_profile,
    )

    assert calls == 0
    assert type(second) is FiLocalAdmissionRejected
    assert second.code is FiLocalAdmissionRejectionCode.HEAD_MISMATCH
    assert owner.current_checkpoint_id == installed_checkpoint_id
    assert owner.current_state_root == installed_state_root


def test_commit_terminal_retains_exact_admission_and_installed_head() -> None:
    request = _request()
    verifications: list = []
    process_muutoslaki(
        request,
        ProcessAmendmentSinks(draft_repeated_shadows_out=verifications),
    )
    verification = verifications[0]
    assert type(verification) is FiDryRunTransitionVerified
    owner = _pilot_namespace_owner(request)
    before_checkpoint_id = owner.current_checkpoint_id
    before_state_root = owner.current_state_root
    committed = try_admit_and_commit_fi_draft_transition(
        owner=owner,
        verification=verification,
        context=request.ctx,
        strict_profile=request.strict_profile,
    )
    assert type(committed) is FiLocalNamespaceHeadSwapReceipt
    assert type(committed.admitted_attempt) is FiAdmittedTransitionMatched
    assert committed.before_checkpoint_id == before_checkpoint_id
    assert committed.before_state_root == before_state_root
    assert owner.current_checkpoint_id == committed.after_checkpoint_id
    assert owner.current_state_root == committed.after_state_root


def test_missing_source_conserves_requested_admission_and_commit_terminals() -> None:
    request = replace(
        _request(),
        corpus=_SingleAmendmentCorpus("synthetic/absent", b""),
    )
    admissions: list = []
    commits: list = []
    dossier_projection_results: list = []

    process_muutoslaki(
        request,
        ProcessAmendmentSinks(
            draft_admitted_attempts_out=admissions,
            draft_local_transition_commits_out=commits,
            promotion_dossier_projection_results_out=(
                dossier_projection_results
            ),
        ),
    )

    assert len(admissions) == len(commits) == 1
    assert admissions[0] is commits[0]
    assert type(commits[0]) is FiLocalAdmissionRejected
    assert (
        commits[0].code
        is FiLocalAdmissionRejectionCode.UPSTREAM_VERIFICATION_REJECTED
    )
    assert len(dossier_projection_results) == 1
    assert type(dossier_projection_results[0]) is FiRepeatedShadowRejected
    assert (
        dossier_projection_results[0].code
        is FiRepeatedShadowRejectionCode.INPUT_MISMATCH
    )

    shared: list = []
    process_muutoslaki(
        request,
        ProcessAmendmentSinks(
            draft_admitted_attempts_out=shared,
            draft_local_transition_commits_out=shared,
        ),
    )
    assert len(shared) == 2
    assert shared[0] is shared[1]

    candidate_and_commit: list = []
    process_muutoslaki(
        request,
        ProcessAmendmentSinks(
            draft_candidate_accounts_out=candidate_and_commit,
            draft_local_transition_commits_out=candidate_and_commit,
        ),
    )
    assert len(candidate_and_commit) == 2
    assert type(candidate_and_commit[0]) is FiCandidateAccountRejection
    assert type(candidate_and_commit[1]) is FiLocalAdmissionRejected
    assert (
        candidate_and_commit[1].code
        is FiLocalAdmissionRejectionCode.UPSTREAM_VERIFICATION_REJECTED
    )


def test_real_pilot_phase_dossier_drives_exact_main_fold_publication() -> None:
    request = _request()
    owner = _pilot_namespace_owner(request)
    before_checkpoint_id = owner.current_checkpoint_id
    before_state_root = owner.current_state_root
    publications: list = []
    canonical_operations: list = []
    migration_events: list = []

    result = process_muutoslaki(
        replace(request, draft_local_namespace_owner=owner),
        ProcessAmendmentSinks(
            lo_ops_out=canonical_operations,
            migration_events_out=migration_events,
            draft_main_fold_publications_out=publications,
        ),
    )

    assert len(publications) == 1
    publication = publications[0]
    assert type(publication) is FiMainFoldPublicationReceipt
    admitted = publication.local_commit.admitted_attempt
    dossier = admitted.promotion_dossier
    assert type(dossier) is PromotionDossier
    assert validate_first_link_bindings(dossier).valid
    assert dossier.missing_carriers() == ()
    assert dossier.grants_execution_permit is False
    assert dossier.authorizes_mutation is False
    assert (
        dossier.adjudication_decision is not None
        and dossier.adjudication_decision.resolution_status
        is AdjudicationStatus.SOURCE_PROOF_SUFFICIENT
    )
    fixed_authority = (
        admitted.verification.agreement.upstream_join.qualification
        .candidate_account.temporal_authority.fixed_entry_into_force_authority
    )
    assert fixed_authority is not None
    assert fixed_authority.effective_date == dt.date(2000, 12, 7)
    assert fixed_authority.clause_text == (
        "Tämä asetus tulee voimaan 7 päivänä joulukuuta 2000."
    )
    assert fixed_authority.source_anchor is not None
    assert publication.authorizes_mutation is False
    assert publication.replay_authorized is True
    assert publication.publishes_state is True
    assert publication.commits_state is False
    assert publication.owner_before_checkpoint_id == before_checkpoint_id
    assert publication.executor_before_state_root == before_state_root
    assert owner.current_checkpoint_id == publication.owner_after_checkpoint_id
    assert owner.current_state_root == publication.executor_after_state_root
    assert result.output.revision == request.state.revision + 1
    assert len(canonical_operations) == 1
    assert migration_events == []
    assert ImmutableIRStateSnapshot(
        exclusively_owned_root=result.output.ir
    ).snapshot_root == publication.executor_after_state_root


def test_real_replay_entrypoint_emits_one_evidence_only_pilot_terminal() -> None:
    store = get_corpus_store()
    snapshots: dict[str, ImmutableIRStateSnapshot] = {}

    def capture(checkpoint: ReplayCheckpoint) -> None:
        assert checkpoint.ir_snapshot is not None
        snapshots[checkpoint.amendment_id] = ImmutableIRStateSnapshot(
            exclusively_owned_root=copy.deepcopy(checkpoint.ir_snapshot())
        )

    baseline = replay_xml(
        request=ReplayXmlRequest(
            parent_id=FI_DRAFT_TARGET_WORK_ID,
            mode="legal_pit",
            corpus=store,
            quiet=True,
            as_of="2000-12-08",
            checkpoint_callback=capture,
        )
    )
    prefix = snapshots["1999/1088"]
    transition_context, transition_selection = (
        _pilot_transition_context_from_snapshot(
            prefix,
            branch_id="actual",
            as_of="2000-12-07",
        )
    )
    process_request = replace(
        _request(),
        state=ReplayState(ir=prefix.to_ir_node()),
        draft_transition_context=transition_context,
        draft_transition_selection=transition_selection,
    )
    policy = process_request.draft_label_trust_policy
    attestation = process_request.draft_closed_label_attestation
    assessment_policy = process_request.draft_promotion_assessment_policy
    assert type(policy) is FiLabelTrustPolicy
    assert type(attestation) is FiClosedLabelAttestation
    assert type(assessment_policy) is FiPromotionAssessmentPolicy
    inputs = FiReplayEvidenceInputs(
        label_trust_policy=policy,
        closed_label_attestation=attestation,
        promotion_assessment_policy=assessment_policy,
        transition_context=transition_context,
        transition_selection=transition_selection,
        local_namespace_owner=_pilot_namespace_owner(process_request),
    )
    ordinary_operations: list = []
    ordinary_failed: list = []
    ordinary_temporal_events: list = []
    ordinary = replay_xml(
        request=ReplayXmlRequest(
            parent_id=FI_DRAFT_TARGET_WORK_ID,
            mode="legal_pit",
            corpus=store,
            quiet=True,
            as_of="2000-12-08",
        ),
        sinks=ReplayXmlSinks(
            lo_ops_out=ordinary_operations,
            failed_ops_out=ordinary_failed,
            temporal_events_out=ordinary_temporal_events,
        ),
    )
    terminals: list = []
    configured_operations: list = []
    configured_failed: list = []
    configured_temporal_events: list = []
    configured = replay_xml(
        request=ReplayXmlRequest(
            parent_id=FI_DRAFT_TARGET_WORK_ID,
            mode="legal_pit",
            corpus=store,
            quiet=True,
            as_of="2000-12-08",
            draft_evidence_inputs=inputs,
        ),
        sinks=ReplayXmlSinks(
            lo_ops_out=configured_operations,
            failed_ops_out=configured_failed,
            temporal_events_out=configured_temporal_events,
            draft_timeline_pit_inclusions_out=terminals,
        ),
    )

    assert len(terminals) == 1
    terminal = terminals[0]
    assert type(terminal) is FiTimelinePitInclusionVerified
    terminal.recompute_validation()
    assert terminal.proves_timeline_inclusion is True
    assert terminal.proves_pit_target_inclusion is True
    assert terminal.proves_pit_materialization is False
    assert type(terminal.publication) is FiMainFoldPublicationReceipt
    assert len(configured.products.temporal_events) == 3
    assert configured.products.materialization_issues == ()
    assert configured.products.materialization_stage is not None
    assert configured.products.materialization_stage.residuals == ()
    assert not any(
        finding.blocking
        for finding in configured.products.materialization_stage.findings
    )
    assert ordinary == baseline
    assert configured.products == ordinary.products
    history_op = next(
        operation
        for operation in configured_operations
        if (
            operation.source is not None
            and operation.source.statute_id == "1999/1088"
        )
    )
    assert history_op.action is StructuralAction.REPLACE
    assert history_op.target is not None
    assert history_op.target.path == (
        ("section", "6"),
        ("subsection", "1"),
    )
    before_1999_ir = snapshots["1997/771"].to_ir_node()
    after_section_6_path = _tops.find(
        configured.ir,
        "section",
        "6",
    )
    before_section_6_path = _tops.find(
        before_1999_ir,
        "section",
        "6",
    )
    assert after_section_6_path is not None
    assert before_section_6_path is not None
    after_section_6 = _tops.resolve(
        configured.ir,
        after_section_6_path,
    )
    before_section_6 = _tops.resolve(
        before_1999_ir,
        before_section_6_path,
    )
    assert after_section_6 is not None
    assert before_section_6 is not None
    after_subsections = {
        child.label: child
        for child in after_section_6.children
        if child.kind is IRNodeKind.SUBSECTION
    }
    before_subsections = {
        child.label: child
        for child in before_section_6.children
        if child.kind is IRNodeKind.SUBSECTION
    }
    assert history_op.payload == after_subsections["1"]
    assert after_subsections["1"].children[0].text == (
        "Ylijohtajan nimittää valtioneuvosto."
    )
    assert after_subsections["2"] == before_subsections["2"]
    section_6_receipts = tuple(
        receipt
        for receipt in configured.write_receipts
        if receipt.bound_target_path
        == (("section", "6"), ("subsection", "1"))
    )
    assert len(section_6_receipts) == 1
    assert section_6_receipts[0].recovery_rule_ids == ()
    assert terminal.proves_full_runner_equivalence is False
    assert terminal.authorizes_mutation is False
    assert configured.write_receipts == ordinary.write_receipts
    assert configured_operations == ordinary_operations
    draft_operation = next(
        operation
        for operation in configured_operations
        if (
            operation.source is not None
            and operation.source.statute_id == FI_DRAFT_AMENDING_WORK_ID
        )
    )
    assert draft_operation.action is StructuralAction.REPLACE
    assert draft_operation.target is not None
    assert draft_operation.target.path == (("section", "2"),)
    assert configured_failed == ordinary_failed
    assert configured_temporal_events == ordinary_temporal_events
    missing_from_configured = [
        (
            finding.kind,
            finding.stage,
            finding.source_statute,
            finding.detail.get("rule_id"),
            finding.detail.get("op_id"),
        )
        for finding in ordinary.findings
        if finding not in configured.findings
    ]
    added_to_configured = [
        (
            finding.kind,
            finding.stage,
            finding.source_statute,
            finding.detail.get("rule_id"),
            finding.detail.get("op_id"),
        )
        for finding in configured.findings
        if finding not in ordinary.findings
    ]
    assert missing_from_configured == []
    assert added_to_configured == [
        (
            "PARSE.FRONTEND_DIAGNOSTIC",
            "parse_totality",
            "2000/1021",
            "fi.johtolause.parse_totality_coverage.v1",
            None,
        ),
    ]

    alias_inputs = replace(
        inputs,
        local_namespace_owner=_pilot_namespace_owner(process_request),
    )
    alias_terminals: list = []
    alias_configured = replay_xml(
        request=ReplayXmlRequest(
            parent_id="283/1995",
            mode="legal_pit",
            corpus=store,
            quiet=True,
            as_of="2000-12-08",
            draft_evidence_inputs=alias_inputs,
        ),
        sinks=ReplayXmlSinks(
            draft_timeline_pit_inclusions_out=alias_terminals,
        ),
    )
    assert alias_configured.products == configured.products
    assert len(alias_terminals) == 1
    alias_terminal = alias_terminals[0]
    assert type(alias_terminal) is FiTimelinePitInclusionVerified
    alias_terminal.recompute_validation()
    assert alias_terminal.proves_timeline_inclusion is True
    assert alias_terminal.proves_pit_target_inclusion is True
    assert alias_terminal.proves_pit_materialization is False

    owner_checkpoint_before_preflight = (
        inputs.local_namespace_owner.current_checkpoint_id
    )
    ordinary_lightweight = replay_xml(
        request=ReplayXmlRequest(
            parent_id=FI_DRAFT_TARGET_WORK_ID,
            mode="legal_pit",
            corpus=store,
            quiet=True,
            as_of="2000-12-08",
            build_full_products=False,
        ),
    )
    preflight_terminals: list = []
    configured_lightweight = replay_xml(
        request=ReplayXmlRequest(
            parent_id=FI_DRAFT_TARGET_WORK_ID,
            mode="legal_pit",
            corpus=store,
            quiet=True,
            as_of="2000-12-08",
            build_full_products=False,
            draft_evidence_inputs=inputs,
        ),
        sinks=ReplayXmlSinks(
            draft_timeline_pit_inclusions_out=preflight_terminals,
        ),
    )
    assert configured_lightweight == ordinary_lightweight
    assert len(preflight_terminals) == 1
    preflight_terminal = preflight_terminals[0]
    assert type(preflight_terminal) is FiReplayEntrypointInclusionRejected
    assert (
        preflight_terminal.code
        is FiReplayEntrypointInclusionRejectionCode
        .FULL_PRODUCTS_REQUIRED
    )
    assert preflight_terminal.execution_terminal is None
    assert preflight_terminal.publication is None
    assert (
        inputs.local_namespace_owner.current_checkpoint_id
        == owner_checkpoint_before_preflight
    )

    stale_terminals: list = []
    stale_inputs = replace(
        inputs,
        local_namespace_owner=_pilot_namespace_owner(
            process_request,
            head_generation=1,
            parent_checkpoint_id=(
                transition_context.checkpoint.checkpoint_id
            ),
        ),
    )
    replay_xml(
        request=ReplayXmlRequest(
            parent_id=FI_DRAFT_TARGET_WORK_ID,
            mode="legal_pit",
            corpus=store,
            quiet=True,
            as_of="2000-12-08",
            draft_evidence_inputs=stale_inputs,
        ),
        sinks=ReplayXmlSinks(
            draft_timeline_pit_inclusions_out=stale_terminals,
        ),
    )
    assert len(stale_terminals) == 1
    stale_terminal = stale_terminals[0]
    assert type(stale_terminal) is FiReplayEntrypointInclusionRejected
    assert (
        stale_terminal.code
        is FiReplayEntrypointInclusionRejectionCode.EXECUTION_REJECTED
    )
    assert type(stale_terminal.execution_terminal) in (
        FiLocalAdmissionRejected,
        FiLocalCommitRejected,
    )
    assert stale_terminal.publication is None


def test_real_historical_prefix_matches_state_receipt_and_audit_evidence() -> None:
    """Bank the real pre-2000/1021 state without promoting the debug callback.

    ``ReplayCheckpoint`` is test evidence only here.  Production ownership
    remains the replay loop's local ``ReplayState``; this regression proves the
    existing detached amendment transaction agrees with the main attempt's state
    root, receipt, and write audit on that real head before a later transaction
    gate is allowed to consume it.  This does not compare complete transition
    accounts or promote either observation into main-fold authority.
    """

    store = get_corpus_store()
    snapshots: dict[str, ImmutableIRStateSnapshot] = {}

    def capture(checkpoint: ReplayCheckpoint) -> None:
        assert checkpoint.ir_snapshot is not None
        snapshots[checkpoint.amendment_id] = ImmutableIRStateSnapshot(
            exclusively_owned_root=copy.deepcopy(checkpoint.ir_snapshot())
        )

    replay_xml(
        request=ReplayXmlRequest(
            parent_id=FI_DRAFT_TARGET_WORK_ID,
            mode="legal_pit",
            corpus=store,
            quiet=True,
            checkpoint_callback=capture,
        )
    )
    stopped = replay_xml(
        request=ReplayXmlRequest(
            parent_id=FI_DRAFT_TARGET_WORK_ID,
            mode="legal_pit",
            stop_before=FI_DRAFT_AMENDING_WORK_ID,
            corpus=store,
            quiet=True,
        )
    )

    parent_xml = store.read_source(FI_DRAFT_TARGET_WORK_ID)
    assert parent_xml is not None
    base_context = StatuteContext.from_xml(
        parent_xml,
        _fi_label_postprocessor,
    )
    base = ImmutableIRStateSnapshot(
        exclusively_owned_root=copy.deepcopy(base_context.base_ir)
    )
    after_1997 = snapshots["1997/771"]
    prefix = snapshots["1999/1088"]
    replay_successor = snapshots[FI_DRAFT_AMENDING_WORK_ID]
    stopped_projection = ImmutableIRStateSnapshot(
        exclusively_owned_root=stopped.replay_fold_state.ir
    )

    assert base.snapshot_root == (
        "sha256:0a51985496ad4bd762865ac2ceb9ba0b5edba6250e7d5936f931a6d0b2adbb41"
    )
    assert after_1997.snapshot_root == (
        "sha256:7abcd4be50d8aea47eeb5925ab6c055bc1c8d261d07d64f1e3573c9ab226c2b7"
    )
    assert prefix.snapshot_root == (
        "sha256:34a3603b9b0e44f0f49b7db9f9856bd106527c9e46589b2f023f109d59b7cc79"
    )
    assert replay_successor.snapshot_root == (
        "sha256:8cf1d13e9553584757c82c63e02435b3ad1c01f9e5f7b0415bb5b079b7a1c82c"
    )
    assert stopped_projection.snapshot_root == (
        "sha256:bd2a07f9ad2e6dc55d0318f98704931efba20644efcd467eca95172316f6ce44"
    )
    assert len(
        {
            base.snapshot_root,
            prefix.snapshot_root,
            stopped_projection.snapshot_root,
        }
    ) == 3

    arbitrary_ambient_revision = 2
    prefix_state = ReplayState(
        ir=prefix.to_ir_node(),
        revision=arbitrary_ambient_revision,
    )
    transition_context, transition_selection = (
        _pilot_transition_context_from_snapshot(
            prefix,
            branch_id="actual",
            as_of="2000-12-07",
        )
    )
    request = replace(
        _request(),
        state=prefix_state,
        draft_transition_context=transition_context,
        draft_transition_selection=transition_selection,
    )
    owner = _pilot_namespace_owner(request)
    commits: list = []
    main_receipts: list = []
    main_audits: list = []
    main_migrations: list = []
    main_operations: list = []
    result = process_muutoslaki(
        replace(request, draft_local_namespace_owner=owner),
        ProcessAmendmentSinks(
            lo_ops_out=main_operations,
            write_receipts_out=main_receipts,
            write_audits_out=main_audits,
            migration_events_out=main_migrations,
            draft_local_transition_commits_out=commits,
        ),
    )

    assert len(commits) == 1
    committed = commits[0]
    admitted = _admission_from_commit(committed)
    batch = admitted.actual_result.batch_result
    assert type(batch) is FiPromotionApplyBatchClosed
    assert committed.commits_state is False
    assert committed.publishes_state is False
    observed_input = admitted.verification.observed_input
    assert type(observed_input) is FiSectionApplyExecutionInput
    actual_terminal = observed_input.apply_result
    assert type(actual_terminal) is ApplyResolvedOpResult
    result_snapshot = ImmutableIRStateSnapshot(
        exclusively_owned_root=result.output.ir
    )
    assert prefix_state.revision == arbitrary_ambient_revision
    assert ImmutableIRStateSnapshot(
        exclusively_owned_root=prefix_state.ir
    ).snapshot_root == prefix.snapshot_root
    assert result.output is not prefix_state
    assert result_snapshot.snapshot_root == replay_successor.snapshot_root
    assert owner.current_state_root == replay_successor.snapshot_root
    assert committed.after_checkpoint_id == owner.current_checkpoint_id
    assert ImmutableIRStateSnapshot(
        exclusively_owned_root=actual_terminal.state.ir
    ).snapshot_root == replay_successor.snapshot_root
    assert actual_terminal.state.revision == result.output.revision
    assert actual_terminal.disposition == "APPLIED"
    assert actual_terminal.migration_events == ()
    assert actual_terminal.landed_evidence is not None
    assert actual_terminal.landed_evidence.receipt == main_receipts[0]
    assert actual_terminal.landed_evidence.audit == main_audits[0]
    assert tuple(main_receipts) == tuple(
        record.receipt for record in batch.write_receipts
    )
    assert tuple(main_audits) == tuple(
        record.audit for record in batch.write_audits
    )
    assert len(main_receipts) == len(main_audits) == len(main_operations) == 1
    assert main_migrations == []


def test_typed_commencement_rejects_foreign_group_member() -> None:
    request = _request()
    owner = _pilot_namespace_owner(request)
    commits: list = []
    canonical_operations: list = []
    process_muutoslaki(
        replace(request, draft_local_namespace_owner=owner),
        ProcessAmendmentSinks(
            lo_ops_out=canonical_operations,
            draft_local_transition_commits_out=commits,
        ),
    )
    assert len(commits) == 1
    committed = commits[0]
    admitted = _admission_from_commit(committed)
    authority = (
        admitted.verification.agreement.upstream_join
        .qualification.candidate_account.temporal_authority
    )
    resolved = (
        admitted.verification.agreement.upstream_join
        .qualification.candidate_account.canonical_stages[0].value[0]
    )
    operation = canonical_operations[0]
    assert operation.source is not None
    assert resolved.op.lo is not None
    assert resolved.op.lo.source is not None
    assert resolved.resolved_op_source is not None
    nested_source_foreign = replace(
        resolved,
        op=replace(
            resolved.op,
            lo=replace(
                resolved.op.lo,
                source=replace(
                    resolved.op.lo.source,
                    statute_id="synthetic/foreign",
                ),
            ),
        ),
    )
    source_only_foreign = replace(
        resolved,
        _op_source_override=replace(
            resolved.resolved_op_source,
            statute_id="synthetic/foreign",
        ),
    )
    legacy_string_foreign = replace(
        resolved,
        op=replace(
            resolved.op,
            source_statute="synthetic/foreign",
        ),
    )
    canonical_source_foreign = replace(
        resolved,
        _source_statute_override="synthetic/foreign",
    )
    nested_source_absent = replace(
        resolved,
        op=replace(
            resolved.op,
            lo=replace(resolved.op.lo, source=None),
        )
    )
    canonical_source_absent_with_lo = replace(
        resolved,
        _op_source_override=None,
    )
    for foreign_or_unstamped in (
        nested_source_foreign,
        source_only_foreign,
        legacy_string_foreign,
        canonical_source_foreign,
        nested_source_absent,
        canonical_source_absent_with_lo,
    ):
        with pytest.raises(
            TypedAmendmentCommencementEventLoweringError,
            match="foreign or unstamped",
        ):
            lower_typed_amendment_commencement_event(
                authority,
                amendment_id=FI_DRAFT_AMENDING_WORK_ID,
                target_statute=FI_DRAFT_TARGET_WORK_ID,
                resolved=(foreign_or_unstamped,),
            )
    source_optional = replace(
        resolved,
        _op_source_override=None,
        op=replace(resolved.op, lo=None),
    )
    source_optional_event = lower_typed_amendment_commencement_event(
        authority,
        amendment_id=FI_DRAFT_AMENDING_WORK_ID,
        target_statute=FI_DRAFT_TARGET_WORK_ID,
        resolved=(source_optional,),
    )
    assert source_optional_event is not None
    assert source_optional_event.group_id == (
        f"finland-johto:{FI_DRAFT_AMENDING_WORK_ID}"
    )
    assert (
        lower_typed_amendment_commencement_event(
            authority,
            amendment_id=FI_DRAFT_AMENDING_WORK_ID,
            target_statute=FI_DRAFT_TARGET_WORK_ID,
            resolved=(),
        )
        is None
    )
    deferred = replace(
        authority,
        effective_step="metadata",
        fixed_entry_into_force_authority=None,
    )
    assert (
        lower_typed_amendment_commencement_event(
            deferred,
            amendment_id=FI_DRAFT_AMENDING_WORK_ID,
            target_statute=FI_DRAFT_TARGET_WORK_ID,
            resolved=(resolved,),
        )
        is None
    )
    contingent = AmendmentTemporalAuthority(
        effective_date=None,
        expiry_date=None,
        issue_date=None,
        effective_step="contingent_text",
        primary_activation_rule=ActivationRule(
            kind="pending_decree",
            raw_text="synthetic contingent commencement",
        ),
        typed_contingent=True,
    )
    assert (
        lower_typed_amendment_commencement_event(
            contingent,
            amendment_id=FI_DRAFT_AMENDING_WORK_ID,
            target_statute=FI_DRAFT_TARGET_WORK_ID,
            resolved=(resolved,),
        )
        is None
    )


def test_typed_law_wide_commencement_selects_every_base_group_member() -> None:
    request = _request()
    owner = _pilot_namespace_owner(request)
    commits: list = []
    canonical_operations: list = []
    process_muutoslaki(
        replace(request, draft_local_namespace_owner=owner),
        ProcessAmendmentSinks(
            lo_ops_out=canonical_operations,
            draft_local_transition_commits_out=commits,
        ),
    )
    committed = commits[0]
    admitted = _admission_from_commit(committed)
    account = (
        admitted.verification.agreement.upstream_join
        .qualification.candidate_account
    )
    resolved = account.canonical_stages[0].value[0]
    event = lower_typed_amendment_commencement_event(
        account.temporal_authority,
        amendment_id=FI_DRAFT_AMENDING_WORK_ID,
        target_statute=FI_DRAFT_TARGET_WORK_ID,
        resolved=(resolved,),
    )
    assert event is not None
    first = canonical_operations[0]
    second = replace(
        first,
        op_id="synthetic-second-landed-operation",
        sequence=2,
        target=LegalAddress(path=(("section", "3"),)),
    )
    scoped_group = "finland-johto:2000/1021:effective:2000-12-08"
    scoped = replace(
        first,
        op_id="synthetic-scoped-landed-operation",
        sequence=3,
        target=LegalAddress(path=(("section", "4"),)),
        group_id=scoped_group,
    )
    assert event.source is not None
    assert event.activation_rule is not None
    scoped_event = replace(
        event,
        event_id=f"fi-temporal:{scoped_group}",
        effective="2000-12-08",
        source=replace(event.source, effective="2000-12-08"),
        activation_rule=replace(
            event.activation_rule,
            effective_date="2000-12-08",
        ),
        group_id=scoped_group,
    )
    selection = build_temporal_event_selection_account(
        (
            TemporalOperationSelectionInput(
                operation=first,
                touched_addresses=(first.target,),
            ),
            TemporalOperationSelectionInput(
                operation=second,
                touched_addresses=(second.target,),
            ),
            TemporalOperationSelectionInput(
                operation=scoped,
                touched_addresses=(scoped.target,),
            ),
        ),
        (event, scoped_event),
        target_statute=FI_DRAFT_TARGET_WORK_ID,
    )
    assert selection.diagnostics == ()
    assert len(selection.operation_rows) == 3
    selected_by_operation = {
        row.operation.op_id: (
            row.selected_event_ids,
            row.resolution.effective,
        )
        for row in selection.operation_rows
    }
    assert selected_by_operation[first.op_id] == (
        (event.event_id,),
        "2000-12-07",
    )
    assert selected_by_operation[second.op_id] == (
        (event.event_id,),
        "2000-12-07",
    )
    assert selected_by_operation[scoped.op_id] == (
        (scoped_event.event_id,),
        "2000-12-08",
    )
    for rejected_target in ("283/1995", "synthetic/foreign"):
        rejected_event = replace(
            event,
            event_id=f"synthetic-rejected-scope:{rejected_target}",
            scope=replace(
                event.scope,
                target_statute=rejected_target,
            ),
        )
        rejected_selection = build_temporal_event_selection_account(
            (
                TemporalOperationSelectionInput(
                    operation=first,
                    touched_addresses=(first.target,),
                ),
            ),
            (rejected_event,),
            target_statute=FI_DRAFT_TARGET_WORK_ID,
        )
        assert tuple(
            diagnostic.kind
            for diagnostic in rejected_selection.selection_diagnostics
        ) == ("temporal_group_event_unmatched",)
        assert "was withheld and was not widened" in (
            rejected_selection.selection_diagnostics[0].message
        )
        assert (
            rejected_selection.operation_rows[0].selected_event_ids == ()
        )


def test_typed_commencement_preserves_equivalent_and_conflicting_events() -> None:
    request = _request()
    owner = _pilot_namespace_owner(request)
    commits: list = []
    process_muutoslaki(
        replace(request, draft_local_namespace_owner=owner),
        ProcessAmendmentSinks(
            draft_local_transition_commits_out=commits,
        ),
    )
    committed = commits[0]
    admitted = _admission_from_commit(committed)
    account = (
        admitted.verification.agreement.upstream_join
        .qualification.candidate_account
    )
    resolved = account.canonical_stages[0].value[0]
    event = lower_typed_amendment_commencement_event(
        account.temporal_authority,
        amendment_id=FI_DRAFT_AMENDING_WORK_ID,
        target_statute=FI_DRAFT_TARGET_WORK_ID,
        resolved=(resolved,),
    )
    assert event is not None

    def project_with(
        existing_event,
    ) -> tuple[list, list[Finding]]:
        events: list = []
        findings: list[Finding] = []

        def record_finding(**kwargs: object) -> Finding:
            kind = str(kwargs["kind"])
            finding = Finding(
                kind=kind,
                role=(
                    "obligation"
                    if kind == "TIME.CONFLICTING_EFFECTIVE_DATE_AUTHORITY"
                    else "observation"
                ),
                stage="timeline",
                source_statute=str(kwargs["source_statute"]),
                detail=cast(dict, kwargs["detail"]),
                blocking=bool(kwargs["blocking"]),
            )
            findings.append(finding)
            return finding

        ProcessCompileSignalsContext(
            amendment_id=FI_DRAFT_AMENDING_WORK_ID,
            parent_id=FI_DRAFT_TARGET_WORK_ID,
            resolved=[resolved],
            compile_result=PhaseResult(
                output=[resolved],
                temporal_events=(existing_event,),
            ),
            temporal_authority=account.temporal_authority,
            amendment_temporal_events=events,
            source_effects=[],
            effect_relations=[],
            effect_lifecycle_events=[],
            source_pathologies=[],
            elaboration_observations=[],
            sparse_slot_bindings=[],
            sparse_leftovers=[],
            process_findings=findings,
            record_finding=record_finding,
        ).project()
        return events, findings

    assert event.source is not None
    equivalent_different_carrier = replace(
        event,
        event_id="synthetic-equivalent-commencement",
        scope=replace(event.scope, target_statute="283/1995"),
        source=replace(
            event.source,
            raw_text="synthetic alternate provenance",
        ),
        derived_from_effect_intent="synthetic-effect-intent",
    )
    equivalent_events, equivalent_findings = project_with(
        equivalent_different_carrier
    )
    assert equivalent_events == [event]
    assert tuple(finding.kind for finding in equivalent_findings) == (
        "TIME.TYPED_COMMENCEMENT_EVENT_DUPLICATE_EQUIVALENT",
    )
    assert equivalent_events[0].scope.target_statute == FI_DRAFT_TARGET_WORK_ID
    assert (
        equivalent_findings[0].detail["target_statute"]
        == FI_DRAFT_TARGET_WORK_ID
    )
    assert event.source is not None
    assert event.activation_rule is not None
    conflicting_event = replace(
        event,
        event_id="synthetic-conflicting-fixed-commencement",
        effective="2000-12-08",
        source=replace(event.source, effective="2000-12-08"),
        activation_rule=replace(
            event.activation_rule,
            effective_date="2000-12-08",
        ),
    )
    conflicting_events, conflicting_findings = project_with(conflicting_event)
    assert conflicting_events == [conflicting_event, event]
    conflicts = tuple(
        finding
        for finding in conflicting_findings
        if finding.kind == "TIME.CONFLICTING_EFFECTIVE_DATE_AUTHORITY"
    )
    assert len(conflicts) == 1
    assert conflicts[0].blocking is True
    assert conflicts[0].detail["conflicting_event_ids"] == (
        conflicting_event.event_id,
    )


def test_wrong_kind_and_target_do_not_cover_typed_commencement_group() -> None:
    request = _request()
    owner = _pilot_namespace_owner(request)
    commits: list = []
    process_muutoslaki(
        replace(request, draft_local_namespace_owner=owner),
        ProcessAmendmentSinks(
            draft_local_transition_commits_out=commits,
        ),
    )
    committed = commits[0]
    admitted = _admission_from_commit(committed)
    account = (
        admitted.verification.agreement.upstream_join
        .qualification.candidate_account
    )
    resolved = account.canonical_stages[0].value[0]
    event = lower_typed_amendment_commencement_event(
        account.temporal_authority,
        amendment_id=FI_DRAFT_AMENDING_WORK_ID,
        target_statute=FI_DRAFT_TARGET_WORK_ID,
        resolved=(resolved,),
    )
    assert event is not None
    wrong_kind = replace(
        event,
        event_id="synthetic-wrong-kind",
        kind="expire",
        effective="",
        expires=event.effective,
    )
    wrong_target = replace(
        event,
        event_id="synthetic-wrong-target",
        scope=replace(event.scope, target_statute="synthetic/foreign"),
    )
    findings: list[Finding] = []

    def record_finding(**kwargs: object) -> Finding:
        finding = Finding(
            kind=str(kwargs["kind"]),
            role="obligation",
            stage="timeline",
            source_statute=str(kwargs["source_statute"]),
            detail=cast(dict, kwargs["detail"]),
            blocking=bool(kwargs["blocking"]),
        )
        findings.append(finding)
        return finding

    context = ProcessCompileSignalsContext(
        amendment_id=FI_DRAFT_AMENDING_WORK_ID,
        parent_id=FI_DRAFT_TARGET_WORK_ID,
        resolved=[resolved],
        compile_result=PhaseResult(output=[resolved]),
        temporal_authority=replace(
            account.temporal_authority,
            effective_step="test_no_fixed_authority",
            fixed_entry_into_force_authority=None,
        ),
        amendment_temporal_events=[wrong_kind, wrong_target],
        source_effects=[],
        effect_relations=[],
        effect_lifecycle_events=[],
        source_pathologies=[],
        elaboration_observations=[],
        sparse_slot_bindings=[],
        sparse_leftovers=[],
        process_findings=findings,
        record_finding=record_finding,
    )
    with pytest.raises(
        TypedAmendmentCommencementEventLoweringError,
        match="canonical non-empty engine year/num work identity",
    ):
        replace(context, parent_id="283/1995")
    context._cover_temporal_coverage()
    missing = tuple(
        finding
        for finding in findings
        if finding.kind == "TIME.TRIGGER_COVERAGE_INCOMPLETE"
    )
    assert len(missing) == 1
    assert missing[0].blocking is True
    assert missing[0].detail["missing_group_ids"] == (
        f"finland-johto:{FI_DRAFT_AMENDING_WORK_ID}",
    )


def test_real_pilot_preflight_rejects_aliased_shadow_batches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request()
    repeated: list = []
    process_muutoslaki(
        request,
        ProcessAmendmentSinks(draft_repeated_shadows_out=repeated),
    )
    verification = repeated[0]
    assert type(verification) is FiDryRunTransitionVerified
    agreement = verification.agreement
    aliased_second = replace(
        agreement.second_result,
        batch_result=agreement.first_result.batch_result,
    )
    aliased_agreement = replace(agreement, second_result=aliased_second)
    result = draft_repeated_shadow_module._check_fi_draft_transition_results(
        agreement=aliased_agreement,
        transition_context=verification.transition_context,
        selection=verification.selection,
    )

    assert type(result) is TransitionAccountPreflightResult
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.FRONTEND_CHECKED_CONTENT_REPEATABILITY_UNPROVEN
    )
    assert result.rejection.carrier_path == "agreement.second_result.batch_result"


def test_real_pilot_preflight_rejects_shared_rc_commitment_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request()
    repeated: list = []
    process_muutoslaki(
        request,
        ProcessAmendmentSinks(draft_repeated_shadows_out=repeated),
    )
    verification = repeated[0]
    assert type(verification) is FiDryRunTransitionVerified
    first = verification.first_checks
    forged_second = replace(
        verification.second_checks,
        core_checks=replace(first.core_checks),
    )
    assert forged_second is not first
    assert forged_second.core_checks is not first.core_checks
    assert (
        forged_second.core_checks.provisional_account_value
        is first.core_checks.provisional_account_value
    )
    with pytest.raises(ValueError, match="distinct checked objects"):
        replace(verification, second_checks=forged_second)
    checked = iter((first, forged_second))
    monkeypatch.setattr(
        draft_repeated_shadow_module,
        "finalize_fi_promotion_transition_preflight",
        lambda **_kwargs: next(checked),
    )

    result = draft_repeated_shadow_module._check_fi_draft_transition_results(
        agreement=verification.agreement,
        transition_context=verification.transition_context,
        selection=verification.selection,
    )

    assert type(result) is TransitionAccountPreflightResult
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.FRONTEND_CHECKED_CONTENT_REPEATABILITY_UNPROVEN
    )


@pytest.mark.parametrize(
    ("failure_mode", "expected_code", "expected_path", "expected_calls"),
    (
        (
            "same_checked_object",
            TransitionAccountPreflightRejectionCode.FRONTEND_CHECKED_CONTENT_REPEATABILITY_UNPROVEN,
            "agreement.first_result/second_result.batch_result",
            2,
        ),
        (
            "same_roots_different_accounting",
            TransitionAccountPreflightRejectionCode.FRONTEND_CHECKED_CONTENT_REPEATABILITY_UNPROVEN,
            "agreement.first_result/second_result.batch_result",
            2,
        ),
        (
            "first_lane_rejected",
            TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
            "agreement.first_result.batch_result/closed_batch.synthetic",
            1,
        ),
        (
            "second_lane_rejected",
            TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
            "agreement.second_result.batch_result/closed_batch.synthetic",
            2,
        ),
    ),
)
def test_real_pilot_preflight_rejects_unproved_two_run_content(
    monkeypatch: pytest.MonkeyPatch,
    failure_mode: str,
    expected_code: TransitionAccountPreflightRejectionCode,
    expected_path: str,
    expected_calls: int,
) -> None:
    request = _request()
    repeated: list = []
    process_muutoslaki(
        request,
        ProcessAmendmentSinks(draft_repeated_shadows_out=repeated),
    )
    verification = repeated[0]
    assert type(verification) is FiDryRunTransitionVerified
    agreement = verification.agreement
    context, selection = _pilot_transition_context(agreement)
    real_preflight = (
        draft_repeated_shadow_module.finalize_fi_promotion_transition_preflight
    )
    first_checked = None
    calls = 0

    def manipulate_second_lane(**kwargs):
        nonlocal calls, first_checked
        calls += 1
        if failure_mode == "first_lane_rejected" and calls == 1:
            return TransitionAccountPreflightResult(
                rejection=TransitionAccountPreflightRejection(
                    code=TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
                    message="synthetic first-lane rejection",
                    carrier_path="closed_batch.synthetic",
                )
            )
        checked = real_preflight(**kwargs)
        if calls == 1:
            first_checked = checked
            return checked
        assert calls == 2
        if failure_mode == "second_lane_rejected":
            return TransitionAccountPreflightResult(
                rejection=TransitionAccountPreflightRejection(
                    code=TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
                    message="synthetic second-lane rejection",
                    carrier_path="closed_batch.synthetic",
                )
            )
        assert type(first_checked) is FiTransitionAccountPreflightChecked
        if failure_mode == "same_checked_object":
            return first_checked
        assert type(checked) is FiTransitionAccountPreflightChecked
        content = checked.core_checks._captured_content
        altered_content = replace(
            content,
            coverage=replace(
                content.coverage,
                unit="synthetic_different_accounting",
            ),
        )
        altered_core = replace(
            checked.core_checks,
            _captured_content=altered_content,
        )
        altered = replace(
            checked,
            core_checks=altered_core,
        )
        assert altered.core_checks.after_state_root == (
            first_checked.core_checks.after_state_root
        )
        return altered

    monkeypatch.setattr(
        draft_repeated_shadow_module,
        "finalize_fi_promotion_transition_preflight",
        manipulate_second_lane,
    )
    result = draft_repeated_shadow_module._check_fi_draft_transition_results(
        agreement=agreement,
        transition_context=context,
        selection=selection,
    )

    assert calls == expected_calls
    assert type(result) is TransitionAccountPreflightResult
    assert result.rejection.code is expected_code
    assert result.rejection.carrier_path == expected_path


def test_real_pilot_preflight_rejects_wrong_target_or_date(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request()
    repeated: list = []
    process_muutoslaki(
        request,
        ProcessAmendmentSinks(draft_repeated_shadows_out=repeated),
    )
    verification = repeated[0]
    assert type(verification) is FiDryRunTransitionVerified
    agreement = verification.agreement

    wrong_work_context, wrong_work_selection = _pilot_transition_context(
        agreement,
        work_id=FI_DRAFT_AMENDING_WORK_ID,
    )
    runner_calls = 0

    def forbidden_runner(**_kwargs):
        nonlocal runner_calls
        runner_calls += 1
        raise AssertionError("invalid invocation context reached the runner")

    monkeypatch.setattr(
        draft_repeated_shadow_module,
        "_invoke_registered_fi_draft_runner",
        forbidden_runner,
    )
    wrong_work = _rerun_pilot_verifier(
        request,
        verification,
        transition_context=wrong_work_context,
        selection=wrong_work_selection,
    )
    assert type(wrong_work) is TransitionAccountPreflightResult
    assert (
        wrong_work.rejection.code
        is TransitionAccountPreflightRejectionCode.FRONTEND_TARGET_WORK_MISMATCH
    )

    wrong_date_context, wrong_date_selection = _pilot_transition_context(
        agreement,
        as_of="2000-01-02",
    )
    wrong_date = _rerun_pilot_verifier(
        request,
        verification,
        transition_context=wrong_date_context,
        selection=wrong_date_selection,
    )
    assert type(wrong_date) is TransitionAccountPreflightResult
    assert (
        wrong_date.rejection.code
        is TransitionAccountPreflightRejectionCode.FRONTEND_EFFECTIVE_TIME_MISMATCH
    )
    assert runner_calls == 0


@pytest.mark.parametrize(
    ("runner_ref_override", "apply_ref_override", "carrier_path"),
    (
        (
            ArtifactRef(
                artifact_type="deterministic_runner",
                artifact_id=FI_DRAFT_DETERMINISTIC_RUNNER_REF.artifact_id,
                content_hash="sha256:" + "c" * 64,
            ),
            None,
            "transition_context.deterministic_runner_ref",
        ),
        (
            None,
            ArtifactRef(
                artifact_type="apply_code",
                artifact_id=FI_DRAFT_APPLY_CODE_REF.artifact_id,
                content_hash="sha256:" + "d" * 64,
            ),
            "transition_context.apply_code_ref",
        ),
    ),
)
def test_real_pilot_preflight_rejects_wrong_execution_profile_content(
    monkeypatch: pytest.MonkeyPatch,
    runner_ref_override: ArtifactRef | None,
    apply_ref_override: ArtifactRef | None,
    carrier_path: str,
) -> None:
    request = _request()
    repeated: list = []
    process_muutoslaki(
        request,
        ProcessAmendmentSinks(draft_repeated_shadows_out=repeated),
    )
    verification = repeated[0]
    assert type(verification) is FiDryRunTransitionVerified
    agreement = verification.agreement
    context, selection = _pilot_transition_context(
        agreement,
        runner_ref_override=runner_ref_override,
        apply_ref_override=apply_ref_override,
    )
    runner_calls = 0

    def forbidden_runner(**_kwargs):
        nonlocal runner_calls
        runner_calls += 1
        raise AssertionError("unresolved execution profile reached the runner")

    monkeypatch.setattr(
        draft_repeated_shadow_module,
        "_invoke_registered_fi_draft_runner",
        forbidden_runner,
    )
    result = _rerun_pilot_verifier(
        request,
        verification,
        transition_context=context,
        selection=selection,
    )

    assert type(result) is TransitionAccountPreflightResult
    assert (
        result.rejection.code
        is TransitionAccountPreflightRejectionCode.FRONTEND_EXECUTION_PROFILE_MISMATCH
    )
    assert result.rejection.carrier_path == carrier_path
    assert runner_calls == 0


@pytest.mark.parametrize("mismatch", ("policy", "profile"))
def test_dry_run_verifier_rejects_unadmitted_policy_profile_before_runner(
    monkeypatch: pytest.MonkeyPatch,
    mismatch: str,
) -> None:
    request = _request()
    repeated: list = []
    process_muutoslaki(
        request,
        ProcessAmendmentSinks(draft_repeated_shadows_out=repeated),
    )
    verification = repeated[0]
    assert type(verification) is FiDryRunTransitionVerified
    wrong_policy = ArtifactRef(
        artifact_type="policy",
        artifact_id="fi.pilot.synthetic-wrong-policy",
        content_hash="sha256:" + "e" * 64,
    )
    context, selection = _pilot_transition_context(
        verification.agreement,
        policy_ref_override=wrong_policy if mismatch == "policy" else None,
        profile_id=(
            "fi.pilot.synthetic-wrong-profile"
            if mismatch == "profile"
            else FI_DRAFT_PROMOTION_PROFILE_ID
        ),
    )
    shadow_calls = 0

    def forbidden_shadow(_request):
        nonlocal shadow_calls
        shadow_calls += 1
        raise AssertionError("unadmitted policy/profile reached the runner")

    monkeypatch.setattr(
        draft_repeated_shadow_module,
        "run_fi_promotion_shadow_batch",
        forbidden_shadow,
    )
    result = _rerun_pilot_verifier(
        request,
        verification,
        transition_context=context,
        selection=selection,
    )

    assert shadow_calls == 0
    assert type(result) is TransitionAccountPreflightResult
    assert (
        result.rejection.code
        is TransitionAccountPreflightRejectionCode.FRONTEND_EXECUTION_PROFILE_MISMATCH
    )
    assert result.rejection.carrier_path == "transition_context.policy_ref"


@pytest.mark.parametrize(
    ("missing_field", "carrier_path"),
    (
        ("context", "transition_context"),
        ("selection", "selection"),
    ),
)
def test_production_dry_run_verifier_requires_invocation_context_before_runner(
    monkeypatch: pytest.MonkeyPatch,
    missing_field: str,
    carrier_path: str,
) -> None:
    request = _request()
    request = replace(
        request,
        draft_transition_context=(
            None
            if missing_field == "context"
            else request.draft_transition_context
        ),
        draft_transition_selection=(
            None
            if missing_field == "selection"
            else request.draft_transition_selection
        ),
    )
    runner_calls = 0

    def forbidden_runner(**_kwargs):
        nonlocal runner_calls
        runner_calls += 1
        raise AssertionError("missing invocation input reached the runner")

    monkeypatch.setattr(
        draft_repeated_shadow_module,
        "_invoke_registered_fi_draft_runner",
        forbidden_runner,
    )
    repeated: list = []
    process_muutoslaki(
        request,
        ProcessAmendmentSinks(draft_repeated_shadows_out=repeated),
    )

    assert runner_calls == 0
    assert len(repeated) == 1
    rejection = repeated[0]
    assert type(rejection) is TransitionAccountPreflightResult
    assert (
        rejection.rejection.code
        is TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID
    )
    assert rejection.rejection.carrier_path == carrier_path


def test_blocked_authorization_assessment_rejects_before_runner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request(eligible_transition=False)
    qualifications: list = []
    process_muutoslaki(
        request,
        ProcessAmendmentSinks(
            draft_candidate_population_qualifications_out=qualifications
        ),
    )
    assert len(qualifications) == 1
    qualification = qualifications[0]
    assert type(qualification) is FiCandidatePopulationQualification
    promotion_policy = FiPromotionAssessmentPolicy(
        qualification_root=qualification.qualification_root,
        candidate_claim_id=(
            qualification.candidate_account.selected_claim.candidate_claim_id
        ),
    )
    shadow_calls = 0

    def forbidden_shadow(_request):
        nonlocal shadow_calls
        shadow_calls += 1
        raise AssertionError("blocked assessment reached the shadow runner")

    monkeypatch.setattr(
        draft_repeated_shadow_module,
        "run_fi_promotion_shadow_batch",
        forbidden_shadow,
    )
    repeated: list = []
    process_muutoslaki(
        replace(
            request,
            draft_promotion_assessment_policy=promotion_policy,
        ),
        ProcessAmendmentSinks(draft_repeated_shadows_out=repeated),
    )

    assert shadow_calls == 0
    assert len(repeated) == 1
    rejection = repeated[0]
    assert type(rejection) is TransitionAccountPreflightResult
    assert (
        rejection.rejection.code
        is TransitionAccountPreflightRejectionCode.FRONTEND_EXECUTION_PROFILE_MISMATCH
    )
    assert (
        rejection.rejection.carrier_path
        == "authorization_assessment.authorization_status"
    )


def test_verified_terminal_reconstructs_and_rejects_forged_checked_content() -> None:
    repeated: list = []
    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(draft_repeated_shadows_out=repeated),
    )
    verification = repeated[0]
    assert type(verification) is FiDryRunTransitionVerified
    forged_checks: list[FiTransitionAccountPreflightChecked] = []
    for checked in (verification.first_checks, verification.second_checks):
        content = checked.core_checks._captured_content
        forged_content = replace(
            content,
            coverage=replace(
                content.coverage,
                unit="synthetic_forged_checked_content",
            ),
        )
        forged_core = replace(
            checked.core_checks,
            _captured_content=forged_content,
        )
        forged_checks.append(
            replace(
                checked,
                core_checks=forged_core,
            )
        )
    first, second = forged_checks
    assert first == second
    assert first.core_checks.before_state_root == (
        verification.first_checks.core_checks.before_state_root
    )
    assert first.core_checks.after_state_root == (
        verification.first_checks.core_checks.after_state_root
    )

    with pytest.raises(ValueError, match="retains forged checked contents"):
        replace(
            verification,
            first_checks=first,
            second_checks=second,
        )


@pytest.mark.parametrize(
    ("failure_mode", "expected_code", "expected_path"),
    (
        (
            "stale_prefix",
            TransitionAccountPreflightRejectionCode.BEFORE_CHECKPOINT_ROOT_MISMATCH,
            "transition_context.checkpoint.before_state",
        ),
        (
            "wrong_branch",
            TransitionAccountPreflightRejectionCode.MEMBER_BRANCH_MISMATCH,
            "transition_context.checkpoint.branch_id",
        ),
        (
            "selection_mismatch",
            TransitionAccountPreflightRejectionCode.SELECTION_CHECKPOINT_MISMATCH,
            "selection.branch_id",
        ),
    ),
)
def test_dry_run_verifier_rejects_coordinate_mismatch_before_runner(
    monkeypatch: pytest.MonkeyPatch,
    failure_mode: str,
    expected_code: TransitionAccountPreflightRejectionCode,
    expected_path: str,
) -> None:
    request = _request()
    repeated: list = []
    process_muutoslaki(
        request,
        ProcessAmendmentSinks(draft_repeated_shadows_out=repeated),
    )
    verification = repeated[0]
    assert type(verification) is FiDryRunTransitionVerified
    agreement = verification.agreement
    batch = agreement.first_result.batch_result
    assert type(batch) is FiPromotionApplyBatchClosed
    context = verification.transition_context
    selection = verification.selection
    if failure_mode == "stale_prefix":
        wrong_ir = batch.batch_before.to_ir_node()
        wrong_ir = replace(wrong_ir, text="synthetic wrong checkpoint state")
        context, selection = _pilot_transition_context_from_snapshot(
            ImmutableIRStateSnapshot(exclusively_owned_root=wrong_ir),
            branch_id="actual",
            as_of="2000-12-07",
        )
    elif failure_mode == "wrong_branch":
        context, selection = _pilot_transition_context_from_snapshot(
            batch.batch_before,
            branch_id="draft",
            as_of="2000-12-07",
        )
    else:
        selection = replace(selection, branch_id="draft")
    runner_calls = 0

    def forbidden_runner(**_kwargs):
        nonlocal runner_calls
        runner_calls += 1
        raise AssertionError("mismatched coordinates reached the runner")

    monkeypatch.setattr(
        draft_repeated_shadow_module,
        "_invoke_registered_fi_draft_runner",
        forbidden_runner,
    )
    result = _rerun_pilot_verifier(
        request,
        verification,
        transition_context=context,
        selection=selection,
    )

    assert runner_calls == 0
    assert type(result) is TransitionAccountPreflightResult
    assert result.rejection.code is expected_code
    assert result.rejection.carrier_path == expected_path


def test_positive_repeated_shadow_carrier_rejects_matching_rejections() -> None:
    rejected = FiPromotionShadowRejected(
        code=FiPromotionShadowRejectionCode.INPUT_SHAPE_INVALID,
        diagnostic="synthetic matching rejection",
    )

    with pytest.raises(TypeError, match="exact executed shadow results"):
        FiRepeatedShadowAgreed(
            first_result=cast(FiPromotionShadowExecuted, rejected),
            second_result=cast(FiPromotionShadowExecuted, rejected),
            prefix_snapshot_root="sha256:" + "0" * 64,
            upstream_join=cast(FiCandidateApplyJoin, None),
            authorization_assessment=cast(AuthorizationAssessment, None),
            assessment_policy=None,
            reconstruction=cast(FiClosedProjectionReconstruction, None),
            expected_preapply_occupancy=cast(FiPreApplyOccupancyAssessed, None),
        )


def test_candidate_apply_join_requires_fresh_production_qualification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def reject_qualification(*_args, **_kwargs):
        return FiCandidatePopulationQualificationRejection(
            rejection_code="synthetic_missing_fresh_qualification",
            reason="synthetic qualification guard-liveness witness",
        )

    monkeypatch.setattr(
        qualification_module,
        "qualify_fi_2000_1021_candidate_population",
        reject_qualification,
    )
    joins: list = []

    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(draft_candidate_apply_joins_out=joins),
    )

    assert len(joins) == 1
    rejection = joins[0]
    assert type(rejection) is FiSectionApplyCaptureRejected
    assert (
        rejection.code
        is FiSectionApplyCaptureRejectionCode.CANDIDATE_JOIN_REJECTED
    )
    assert "exactly one fresh" in rejection.diagnostic


def test_aliased_qualification_and_join_sinks_emit_both_owned_results() -> None:
    aliased: list = []

    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(
            draft_candidate_population_qualifications_out=aliased,
            draft_candidate_apply_joins_out=aliased,
        ),
    )

    assert len(aliased) == 2
    assert type(aliased[0]) is FiCandidatePopulationQualification
    assert type(aliased[1]) is FiCandidateApplyJoin
    assert aliased[1].qualification == aliased[0]


def test_repeated_shadow_rejects_assessment_changed_during_live_recomputation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = assessment_module.assess_fi_draft_dry_run_eligibility
    calls = 0

    def drifting_assessment(qualification, policy):
        nonlocal calls
        calls += 1
        result = original(qualification, policy)
        if calls > 1 and type(result) is AuthorizationAssessment:
            return replace(
                result,
                safe_default="synthetic_changed_assessment",
            )
        return result

    monkeypatch.setattr(
        assessment_module,
        "assess_fi_draft_dry_run_eligibility",
        drifting_assessment,
    )
    repeated: list = []

    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(draft_repeated_shadows_out=repeated),
    )

    assert calls == 2
    assert len(repeated) == 1
    rejection = repeated[0]
    assert type(rejection) is TransitionAccountPreflightResult
    assert (
        rejection.rejection.code
        is TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID
    )
    assert "assessment differs" in rejection.rejection.message
    assert rejection.rejection.carrier_path == "invocation_context"


@pytest.mark.parametrize(
    "requested_lanes",
    [
        ("qualification", "repeated"),
        ("assessment", "repeated"),
        ("join", "repeated"),
        ("assessment", "join", "repeated"),
        ("qualification", "assessment", "join", "repeated"),
    ],
)
def test_repeated_shadow_is_not_suppressed_by_aliased_output_sinks(
    requested_lanes: tuple[str, ...],
) -> None:
    aliased: list = []
    sinks = ProcessAmendmentSinks(
        draft_candidate_population_qualifications_out=(
            aliased if "qualification" in requested_lanes else None
        ),
        draft_candidate_apply_joins_out=(
            aliased if "join" in requested_lanes else None
        ),
        draft_authorization_assessments_out=(
            aliased if "assessment" in requested_lanes else None
        ),
        draft_repeated_shadows_out=aliased,
    )

    process_muutoslaki(_request(), sinks)

    expected_types = []
    if "qualification" in requested_lanes:
        expected_types.append(FiCandidatePopulationQualification)
    if "assessment" in requested_lanes:
        expected_types.append(AuthorizationAssessment)
    if "join" in requested_lanes:
        expected_types.append(FiCandidateApplyJoin)
    expected_types.append(FiDryRunTransitionVerified)
    assert [type(item) for item in aliased] == expected_types
    verification = aliased[-1]
    assert type(verification) is FiDryRunTransitionVerified
    agreement = verification.agreement
    if "qualification" in requested_lanes:
        assert agreement.upstream_join.qualification == aliased[0]
    if "assessment" in requested_lanes:
        assessment_index = requested_lanes.index("assessment")
        assert agreement.authorization_assessment is aliased[assessment_index]
    if "join" in requested_lanes:
        join_index = requested_lanes.index("join")
        assert agreement.upstream_join == aliased[join_index]


def test_repeated_shadow_captures_replay_seed_at_exact_apply_request() -> None:
    # Mode B observation capture binds the caller's lo_ops_out prefix as
    # FiSectionApplyExecutionInput.replay_history_seed at the exact apply
    # request (seed lives on the execution input, not FiSectionApplyCaptured).
    replay_history: list = []
    repeated: list = []
    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(
            lo_ops_out=replay_history,
            draft_repeated_shadows_out=repeated,
        ),
    )

    assert len(repeated) == 1
    verification = repeated[0]
    assert type(verification) is FiDryRunTransitionVerified
    assert type(verification.observed_input) is FiSectionApplyExecutionInput
    assert verification.observed_input.replay_history_seed == tuple(
        replay_history
    )


def test_apply_recorder_captures_effective_sink_replay_history_fallback() -> None:
    replay_history = []
    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(lo_ops_out=replay_history),
    )
    seed = tuple(replay_history)
    repeated: list = []
    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(draft_repeated_shadows_out=repeated),
    )
    assert len(repeated) == 1
    verification = repeated[0]
    assert type(verification) is FiDryRunTransitionVerified
    source_input = verification.observed_input
    assert type(source_input) is FiSectionApplyExecutionInput
    recorder_values = []
    recorder = FiSectionApplyRecorder(recorder_values)
    request = _request()
    apply_result = apply_resolved_op_with_audit(
        ApplyResolvedOpRequest(
            state=ReplayState(
                ir=source_input.capture.prefix_state.to_ir_node(),
                revision=source_input.capture.prefix_revision,
            ),
            ctx=request.ctx,
            rop=source_input.resolved_op,
            amendment_id=FI_DRAFT_AMENDING_WORK_ID,
            replay_mode="legal_pit",
            path_hint=source_input.path_hint,
            standalone_section_targets=source_input.standalone_section_targets,
            migration_ledger=MigrationLedger(),
            replay_history_ops=None,
        ),
        ApplyResolvedOpSinks(
            lo_ops_out=list(seed),
            section_attempt_recorder=recorder,
        ),
    )

    assert len(recorder_values) == 1
    recorded = recorder_values[0]
    assert type(recorded) is FiSectionApplyExecutionInput
    assert recorded.replay_history_seed == seed
    assert recorded.apply_result == apply_result
    assert recorded.apply_result is not apply_result
    assert recorded.apply_result.state is not apply_result.state
    assert recorded.apply_result.state.ir is not apply_result.state.ir


def test_prewrite_capture_builder_matches_the_live_recorder_input() -> None:
    repeated: list = []
    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(draft_repeated_shadows_out=repeated),
    )
    assert len(repeated) == 1
    verification = repeated[0]
    assert type(verification) is FiDryRunTransitionVerified
    source_input = verification.observed_input
    attempt = FiSectionResolverAttempt(
        resolution=source_input.capture.resolution,
        binding=source_input.capture.binding,
    )

    rebuilt = capture_fi_draft_section_apply_input(
        state=ReplayState(
            ir=source_input.capture.prefix_state.to_ir_node(),
            revision=source_input.capture.prefix_revision,
        ),
        rop=source_input.resolved_op,
        attempt=attempt,
        path_hint=source_input.path_hint,
        standalone_section_targets=source_input.standalone_section_targets,
        atomic_subsection_wave_authorization_present=(
            source_input.atomic_subsection_wave_authorization_present
        ),
        atomic_subsection_wave_block_present=(
            source_input.atomic_subsection_wave_block_present
        ),
        migration_history_seed=source_input.migration_history_seed,
        replay_history_seed=source_input.replay_history_seed,
    )

    assert type(rebuilt) is FiSectionApplyExecutionInput
    assert rebuilt == replace(source_input, apply_result=None)
    assert rebuilt.apply_result is None
    assert rebuilt.authorizes_mutation is False
    assert rebuilt.replay_authorized is False


def test_apply_recorder_accounts_malformed_private_environment() -> None:
    repeated: list = []
    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(draft_repeated_shadows_out=repeated),
    )
    assert len(repeated) == 1
    verification = repeated[0]
    assert type(verification) is FiDryRunTransitionVerified
    source_input = verification.observed_input
    values = []
    recorder = FiSectionApplyRecorder(values)
    recorder._environment = ()  # ty: ignore[invalid-assignment]

    recorder.record(
        ReplayState(
            ir=source_input.capture.prefix_state.to_ir_node(),
            revision=source_input.capture.prefix_revision,
        ),
        source_input.resolved_op,
        FiSectionResolverAttempt(
            resolution=source_input.capture.resolution,
            binding=source_input.capture.binding,
        ),
    )

    assert len(values) == 1
    rejection = values[0]
    assert type(rejection) is FiSectionApplyCaptureRejected
    assert (
        rejection.code
        is FiSectionApplyCaptureRejectionCode.CLOSED_OPERATION_REJECTED
    )


def test_process_rejects_missing_apply_terminal_before_shadow_verification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request()
    baseline = process_muutoslaki(request)

    def suppress_terminal(_self, _result) -> None:
        return None

    monkeypatch.setattr(
        FiSectionApplyRecorder,
        "record_terminal",
        suppress_terminal,
    )
    joins: list = []
    repeated: list = []
    observed = process_muutoslaki(
        request,
        ProcessAmendmentSinks(
            draft_candidate_apply_joins_out=joins,
            draft_repeated_shadows_out=repeated,
        ),
    )

    assert len(joins) == 1
    rejection = joins[0]
    assert type(rejection) is FiSectionApplyCaptureRejected
    assert (
        rejection.code
        is FiSectionApplyCaptureRejectionCode.TERMINAL_RESULT_REJECTED
    )
    assert rejection.diagnostic == (
        "canonical section apply returned without one correlated typed terminal"
    )
    assert len(repeated) == 1
    assert type(repeated[0]) is FiRepeatedShadowRejected
    assert ImmutableIRStateSnapshot(
        exclusively_owned_root=observed.output.ir
    ).snapshot_root == ImmutableIRStateSnapshot(
        exclusively_owned_root=baseline.output.ir
    ).snapshot_root


def test_repeated_shadow_disagreement_is_typed_without_changing_replay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    baseline = process_muutoslaki(_request())
    original_shadow = (
        draft_repeated_shadow_module.run_fi_promotion_shadow_batch
    )
    shadow_calls = 0

    def disagreeing_shadow(request):
        nonlocal shadow_calls
        shadow_calls += 1
        if shadow_calls == 1:
            return original_shadow(request)
        return FiPromotionShadowRejected(
            code=FiPromotionShadowRejectionCode.INPUT_SHAPE_INVALID,
            diagnostic="synthetic second-run disagreement",
        )

    monkeypatch.setattr(
        draft_repeated_shadow_module,
        "run_fi_promotion_shadow_batch",
        disagreeing_shadow,
    )
    repeated: list = []
    observed = process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(draft_repeated_shadows_out=repeated),
    )

    assert shadow_calls == 2
    assert len(repeated) == 1
    rejection = repeated[0]
    assert type(rejection) is FiRepeatedShadowRejected
    assert (
        rejection.code
        is FiRepeatedShadowRejectionCode.EXECUTION_DISAGREEMENT
    )
    assert ImmutableIRStateSnapshot(
        exclusively_owned_root=observed.output.ir
    ).snapshot_root == ImmutableIRStateSnapshot(
        exclusively_owned_root=baseline.output.ir
    ).snapshot_root


def test_repeated_shadow_reconstructs_before_running_on_unsupported_action(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_extract = draft_apply_capture_module.extract_closed_executable_operation
    shadow_calls = 0

    def relabel_closed_action(rop):
        projection = cast(
            dict[str, object],
            copy.deepcopy(original_extract(rop)),
        )
        execution_action = cast(
            dict[str, object],
            projection["execution_action"],
        )
        execution_action["action"] = "INSERT"
        return projection

    def count_shadow(_request):
        nonlocal shadow_calls
        shadow_calls += 1
        raise AssertionError("unsupported reconstruction must stop before shadow execution")

    monkeypatch.setattr(
        draft_apply_capture_module,
        "extract_closed_executable_operation",
        relabel_closed_action,
    )
    monkeypatch.setattr(
        draft_repeated_shadow_module,
        "run_fi_promotion_shadow_batch",
        count_shadow,
    )
    repeated: list = []

    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(draft_repeated_shadows_out=repeated),
    )

    assert shadow_calls == 0
    assert len(repeated) == 1
    rejection = repeated[0]
    assert type(rejection) is FiRepeatedShadowRejected
    assert (
        rejection.code
        is FiRepeatedShadowRejectionCode.RECONSTRUCTION_REJECTED
    )
    assert "exact REPLACE action" in rejection.diagnostic


def test_repeated_shadow_rejects_equal_runs_with_wrong_denotation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_shadow = draft_repeated_shadow_module.run_fi_promotion_shadow_batch

    def wrong_but_repeatable_shadow(request):
        executed = original_shadow(request)
        assert type(executed) is FiPromotionShadowExecuted
        return replace(
            executed,
            candidate_snapshot=executed.starting_snapshot,
        )

    monkeypatch.setattr(
        draft_repeated_shadow_module,
        "run_fi_promotion_shadow_batch",
        wrong_but_repeatable_shadow,
    )
    repeated: list = []

    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(draft_repeated_shadows_out=repeated),
    )

    assert len(repeated) == 1
    rejection = repeated[0]
    assert type(rejection) is FiRepeatedShadowRejected
    assert (
        rejection.code
        is FiRepeatedShadowRejectionCode.RECONSTRUCTED_ROOT_MISMATCH
    )


def test_repeated_shadow_rejects_forged_exact_target_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_apply = promotion_shadow_batch_module.apply_resolved_op_with_audit

    def forge_exact_target_path(request, sinks):
        applied = original_apply(request, sinks)
        occurrence = sinks.promotion_apply_occurrences_out[-1]
        evidence = occurrence.landed_write_evidence
        assert evidence is not None
        exact = evidence.exact_target_state
        assert exact is not None
        forged_evidence = replace(
            evidence,
            exact_target_state=FiLandedPathState(
                path=(("section", "3"),),
                before_node=exact.before_node,
                after_node=exact.after_node,
            ),
        )
        sinks.promotion_apply_occurrences_out[-1] = replace(
            occurrence,
            landed_write_evidence=forged_evidence,
        )
        return applied

    monkeypatch.setattr(
        promotion_shadow_batch_module,
        "apply_resolved_op_with_audit",
        forge_exact_target_path,
    )
    repeated: list = []
    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(draft_repeated_shadows_out=repeated),
    )

    assert len(repeated) == 1
    rejection = repeated[0]
    assert type(rejection) is FiRepeatedShadowRejected
    assert (
        rejection.code
        is FiRepeatedShadowRejectionCode.SHADOW_NOT_CANDIDATE
    )
    first = rejection.first_result
    assert type(first) is FiPromotionShadowExecuted
    assert type(first.batch_result) is FiPromotionApplyBatchRejected
    assert (
        first.batch_result.code
        is FiPromotionBatchRejectionCode.LANDED_EVIDENCE_CONTRADICTION
    )
    assert first.candidate_snapshot is None


def test_repeated_shadow_rejects_forged_receipt_hashes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_apply = promotion_shadow_batch_module.apply_resolved_op_with_audit

    def forge_receipt_hashes(request, sinks):
        applied = original_apply(request, sinks)
        occurrence = sinks.promotion_apply_occurrences_out[-1]
        evidence = occurrence.landed_write_evidence
        assert evidence is not None
        forged_evidence = replace(
            evidence,
            receipt=replace(
                evidence.receipt,
                pre_hashes={"section:2": "0" * 64},
                post_hashes={"section:2": "f" * 64},
            ),
        )
        sinks.promotion_apply_occurrences_out[-1] = replace(
            occurrence,
            landed_write_evidence=forged_evidence,
        )
        return applied

    monkeypatch.setattr(
        promotion_shadow_batch_module,
        "apply_resolved_op_with_audit",
        forge_receipt_hashes,
    )
    repeated: list = []
    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(draft_repeated_shadows_out=repeated),
    )

    assert len(repeated) == 1
    rejection = repeated[0]
    assert type(rejection) is FiRepeatedShadowRejected
    assert (
        rejection.code
        is FiRepeatedShadowRejectionCode.SHADOW_NOT_CANDIDATE
    )
    first = rejection.first_result
    assert type(first) is FiPromotionShadowExecuted
    # The forged receipt is rejected by the landed-evidence carrier before a
    # closed batch can be minted.  The apply-owned occurrence remains visible
    # through the typed batch rejection and cannot publish a candidate.
    assert type(first.batch_result) is FiPromotionApplyBatchRejected
    assert (
        first.batch_result.code
        is FiPromotionBatchRejectionCode.LANDED_EVIDENCE_CONTRADICTION
    )
    assert first.candidate_snapshot is None


def test_repeated_shadow_rejects_replace_relabelled_as_create(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_apply = promotion_shadow_batch_module.apply_resolved_op_with_audit

    def forge_receipt_category(request, sinks):
        applied = original_apply(request, sinks)
        occurrence = sinks.promotion_apply_occurrences_out[-1]
        evidence = occurrence.landed_write_evidence
        assert evidence is not None
        replaced_path = evidence.receipt.replaced_paths
        assert len(replaced_path) == 1
        forged_evidence = replace(
            evidence,
            receipt=replace(
                evidence.receipt,
                created_paths=replaced_path,
                replaced_paths=(),
            ),
        )
        sinks.promotion_apply_occurrences_out[-1] = replace(
            occurrence,
            landed_write_evidence=forged_evidence,
        )
        return applied

    monkeypatch.setattr(
        promotion_shadow_batch_module,
        "apply_resolved_op_with_audit",
        forge_receipt_category,
    )
    repeated: list = []
    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(draft_repeated_shadows_out=repeated),
    )

    rejection = repeated[0]
    assert type(rejection) is FiRepeatedShadowRejected
    assert (
        rejection.code
        is FiRepeatedShadowRejectionCode.SHADOW_NOT_CANDIDATE
    )
    first = rejection.first_result
    assert type(first) is FiPromotionShadowExecuted
    assert type(first.batch_result) is FiPromotionApplyBatchRejected
    assert (
        first.batch_result.code
        is FiPromotionBatchRejectionCode.LANDED_EVIDENCE_CONTRADICTION
    )


def test_repeated_shadow_preserves_precise_upstream_capture_rejection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def reject_projection(_rop):
        raise ValueError("synthetic repeated-shadow projection rejection")

    monkeypatch.setattr(
        draft_apply_capture_module,
        "extract_closed_executable_operation",
        reject_projection,
    )
    repeated: list = []
    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(draft_repeated_shadows_out=repeated),
    )

    assert len(repeated) == 1
    rejection = repeated[0]
    assert type(rejection) is FiRepeatedShadowRejected
    assert rejection.code is FiRepeatedShadowRejectionCode.INPUT_MISMATCH
    upstream = rejection.upstream_join_result
    assert type(upstream) is FiSectionApplyCaptureRejected
    assert (
        upstream.code
        is FiSectionApplyCaptureRejectionCode.CLOSED_OPERATION_REJECTED
    )
    assert upstream.diagnostic == "synthetic repeated-shadow projection rejection"


def test_repeated_shadow_sink_accounts_nonpilot_request_as_out_of_scope() -> None:
    repeated: list = []

    process_muutoslaki(
        replace(_request(), amendment_id="2000/1022"),
        ProcessAmendmentSinks(draft_repeated_shadows_out=repeated),
    )

    assert len(repeated) == 1
    rejection = repeated[0]
    assert type(rejection) is FiRepeatedShadowRejected
    assert rejection.code is FiRepeatedShadowRejectionCode.OUT_OF_SCOPE


def test_repeated_shadow_consumes_only_current_append_from_reused_join_sink() -> None:
    joins: list = []
    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(draft_candidate_apply_joins_out=joins),
    )
    repeated: list = []

    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(
            draft_candidate_apply_joins_out=joins,
            draft_repeated_shadows_out=repeated,
        ),
    )

    assert len(joins) == 2
    assert len(repeated) == 1
    assert type(repeated[0]) is FiDryRunTransitionVerified


def _temporal() -> AmendmentTemporalAuthority:
    source_bytes = get_corpus_store().read_source(FI_DRAFT_AMENDING_WORK_ID)
    assert source_bytes is not None
    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref=FI_DRAFT_AMENDING_WORK_ID,
        source_bytes=source_bytes,
    )
    fixed = qualification.authority
    assert fixed is not None
    return AmendmentTemporalAuthority(
        effective_date=fixed.effective_date,
        expiry_date=None,
        issue_date=dt.date(2000, 11, 30),
        effective_step=FI_TYPED_ENTRY_INTO_FORCE_STEP,
        primary_activation_rule=fixed.activation_rule,
        typed_contingent=False,
        fixed_entry_into_force_authority=fixed,
    )


def _direct_inputs():
    store = get_corpus_store()
    staged = store.read_source_staged(FI_DRAFT_AMENDING_WORK_ID)
    assert staged is not None
    assert isinstance(staged.value, SourceReadProduced)
    admission = staged.authority.source_admission
    assert admission is not None
    occurrence = build_fi_2000_1021_occurrence_scope(
        staged.value.data,
        staged_source_witness=staged.evidence.witnesses[0],
        source_admission=admission,
    )
    assert type(occurrence) is FiOccurrenceScope
    parse_result = parse_clause(
        occurrence.extraction.canonical_text.strip(),
        statute_id=FI_DRAFT_AMENDING_WORK_ID,
        totality_policy=PARSE_TOTALITY_FULL,
    )
    stages: list = []
    accounts: list = []
    # Mode B strips selected from ordinary compile; observer stages populate only
    # when a draft sink arms dual-compile capture (then published onto stages).
    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(
            draft_candidate_accounts_out=accounts,
            canonical_op_stages=stages,
        ),
    )
    assert len(accounts) == 1
    assert len(stages) == 1
    assert stages[0].value
    return occurrence, parse_result, tuple(stages), _temporal()


def _pilot_totality_findings(result):
    return tuple(
        finding
        for finding in result.findings()
        if finding.kind == "PARSE.FRONTEND_DIAGNOSTIC"
        and finding.detail.get("diagnostic_id")
        == "fi-johtolause-parse-totality-coverage"
    )


def test_real_production_path_emits_closed_non_authorizing_candidate_account() -> None:
    account, _state = _drive()
    assert account.supplied_account_reconciled
    assert account.source_witness_set.is_complete
    assert account.candidate_set.is_mintable
    assert account.candidate_set.coverage.completeness_status == "complete"
    assert account.candidate_set.coverage.selected_candidate_ids == (
        account.selected_claim.candidate_id,
    )
    assert not account.authorizes_mutation
    assert not account.grants_execution_permit
    assert not account.effect_execution_authorization
    assert account.proves_declared_compiler_candidate_population_complete
    assert not account.proves_legal_interpretation_exhaustiveness
    assert not account.reliance_denominator_eligible
    assert (
        account.candidate_set.coverage.candidate_set_kind
        == "compiler_emitted_interpretations"
    )


def test_legacy_local_namespace_commit_name_is_same_receipt_type() -> None:
    assert (
        FiLocalNamespaceTransitionCommitted
        is FiLocalNamespaceHeadSwapReceipt
    )


def test_real_production_path_closes_the_bounded_compiler_population() -> None:
    account, _state = _drive()
    population = account.prelowering_population
    assert type(population) is FiPreloweringPopulation
    assert population.population_root == population.recompute_population_root()
    assert population.verb_group_count == 1
    assert population.scoped_block_count == 0
    assert population.coverage.unit == "clause_ast_leaf_nodes"
    assert population.coverage.total == population.coverage.owned == 1
    assert population.coverage.is_partition()
    assert population.coverage.is_clean
    assert len(population.candidates) == 1
    precursor = population.candidates[0]
    assert type(precursor) is FiClauseAstCandidate
    assert precursor.precursor_id == precursor.recompute_precursor_id()
    assert precursor.verb_action is StructuralAction.REPLACE
    assert precursor.node_action is StructuralAction.REPLACE
    assert precursor.target_address == (("section", "2"),)
    assert precursor.parse_witness.rule_id == "fi.section_ref"
    assert precursor.precursor_id != account.selected_claim.candidate_id
    assert not population.proves_source_to_ast_complete
    assert not precursor.proves_source_to_ast_complete
    assert not population.authorizes_mutation
    assert not precursor.authorizes_mutation
    assert account.candidate_set.coverage.completeness_status == "complete"
    assert account.candidate_set.all_residuals == ()
    assert account.candidate_set.coverage.candidate_set_kind == (
        "compiler_emitted_interpretations"
    )
    assert not account.proves_legal_interpretation_exhaustiveness
    assert FI_DRAFT_CANDIDATE_IDENTITY_SCHEMA_VERSION == "v4"
    assert (
        FI_DRAFT_CANDIDATE_V3_IDENTITY_MIGRATION_POLICY
        == "v2_was_process_local_observation_only;"
        "no_known_persisted_v2_artifact_population_exists_to_crosswalk"
    )
    assert FI_DRAFT_ACCOUNT_V5_IDENTITY_MIGRATION_POLICY == (
        "v4_account_candidate_set_and_claim_were_process_local_observation_only;"
        "v5_embeds_the_explicit_candidate_v3_to_v4_three_field_absent_to_null_crosswalk;"
        "no_known_persisted_v4_account_or_derived_carrier_population_exists_to_crosswalk"
    )
    migration = account.identity_migration
    assert type(migration) is FiAccountV5ZeroPopulationMigration
    assert migration.migration_root == migration.recompute_migration_root()
    assert migration.prior_persisted_population_count == 0
    assert migration.crosswalk_rows == ()
    crosswalk = migration.candidate_identity_crosswalk
    assert type(crosswalk) is FiCandidateIdentityV3ToV4Crosswalk
    assert crosswalk.crosswalk_root == crosswalk.recompute_crosswalk_root()
    assert crosswalk.candidate_id_before == FI_DRAFT_V3_CANDIDATE_ID
    assert crosswalk.candidate_id_after == account.selected_claim.candidate_id
    assert crosswalk.candidate_id_after == FI_DRAFT_V4_CANDIDATE_ID
    assert crosswalk.changed_paths == (
        ("legal_operation", "target_version_dependency"),
        ("legal_operation", "text_split"),
        ("legal_operation", "parameter_update"),
        ("legal_operation", "snapshot_ownership"),
    )
    assert crosswalk.rule_id == FI_DRAFT_CANDIDATE_V4_IDENTITY_MIGRATION_RULE_ID
    assert FI_DRAFT_V3_CANDIDATE_ID == (
        "sha256:e49c9eca3d6000218403345c1f1a5ff2f006da19fcaf0d76c01f1a52c4731d33"
    )
    assert FI_DRAFT_V4_CANDIDATE_ID == (
        "sha256:f8f18973b75d3c8ea719e040d6bdffcf8fbd8a7c5449273b6ea5a3860d5fbeb2"
    )


def test_real_account_first_link_is_structurally_valid_without_granting_authority() -> None:

    account, _state = _drive()
    dossier = PromotionDossier(
        policy_id="fi.pilot.promotion.v1",
        profile_id="fi.legal_pit.v1",
        policy_profile_fingerprint=content_address(
            "lawvm.fi.pilot.policy_profile.v1",
            {
                "policy": "fi.pilot.promotion.v1",
                "profile": "fi.legal_pit.v1",
            },
        ),
        checker_id="lawvm.promotion.first_link.v1",
        code_id="test-working-tree",
        authority_regime=account.selected_claim.authority_regime,
        jurisdiction=account.selected_claim.jurisdiction,
        source_witness_set=account.source_witness_set,
        candidate_set=account.candidate_set,
        candidate_claim=account.selected_claim,
        residuals=tuple(
            item.residual for item in account.frontier_residuals
        ),
    )

    assert (
        account.source_witness_set.records[0].manifestation.locator.scheme
        == "farchive"
    )
    assert FI_DRAFT_SOURCE_LOCATOR_IDENTITY_MIGRATION_POLICY == (
        "legacy_finlex_scheme_was_process_local_observation_only;"
        "corrected_to_registered_farchive_transport_without_changing_locator_value;"
        "no_known_persisted_legacy_occurrence_population_exists_to_crosswalk"
    )
    validation = validate_first_link_bindings(dossier)
    assert validation.valid
    assert validation.rejection_code is None
    omitted = replace(dossier, residuals=())
    omitted_validation = validate_first_link_bindings(omitted)
    assert not omitted_validation.valid
    assert omitted_validation.rejection_code is not None
    assert omitted_validation.rejection_code.value == "carrier_binding_mismatch"
    assert omitted_validation.carrier == "residuals"


def test_production_chain_cannot_silently_discharge_pilot_claim_residuals() -> None:
    accounts: list = []
    qualifications: list = []
    assessments: list = []
    joins: list = []
    verifications: list = []
    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(
            draft_candidate_accounts_out=accounts,
            draft_candidate_population_qualifications_out=qualifications,
            draft_authorization_assessments_out=assessments,
            draft_candidate_apply_joins_out=joins,
            draft_repeated_shadows_out=verifications,
        ),
    )

    assert len(accounts) == len(qualifications) == len(assessments) == 1
    assert len(joins) == len(verifications) == 1
    account = cast(FiCandidateAccount, accounts[0])
    qualification = cast(
        FiCandidatePopulationQualification, qualifications[0]
    )
    assessment = cast(AuthorizationAssessment, assessments[0])
    join = cast(FiCandidateApplyJoin, joins[0])
    verification = cast(FiDryRunTransitionVerified, verifications[0])
    claim = account.selected_claim
    residuals = tuple(item.residual for item in account.frontier_residuals)
    assert tuple(residual.code for residual in residuals) == (
        FI_DRAFT_SOURCE_COORDINATE_TRACE_INCOMPLETE,
        FI_DRAFT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED,
    )
    assert all(residual.is_open_blocking for residual in residuals)

    dossier = PromotionDossier(
        policy_id=assessment.policy_id,
        profile_id=assessment.profile_id,
        policy_profile_fingerprint=assessment.policy_profile_fingerprint,
        checker_id=verification.transition_context.checker_ref.artifact_id,
        code_id=verification.transition_context.apply_code_ref.artifact_id,
        authority_regime=claim.authority_regime,
        jurisdiction=claim.jurisdiction,
        source_witness_set=account.source_witness_set,
        candidate_set=account.candidate_set,
        candidate_claim=claim,
        authorization_assessment=assessment,
        residuals=residuals,
    )
    validation = validate_first_link_bindings(dossier)
    assert validation.valid
    assert dossier.missing_carriers() == (
        "dry_run_transition_proof",
        "adjudication_decision",
    )
    mint = mint_execution_permit(
        dossier,
        issued_at="2026-07-29T12:00:00Z",
    )
    assert mint.status is PermitMintStatus.REJECTED
    assert mint.permit is None
    assert mint.rejection is not None
    assert mint.rejection.code is PermitMintRejectionCode.MISSING_CARRIER

    cleared_claim = replace(claim, residual_ids=())
    assert cleared_claim.candidate_claim_id != claim.candidate_claim_id
    assert assessment.candidate_claim_id == claim.candidate_claim_id
    assert join.member.candidate_claim == claim
    cleared_validation = validate_first_link_bindings(
        replace(dossier, candidate_claim=cleared_claim)
    )
    assert not cleared_validation.valid
    assert (
        cleared_validation.rejection_code
        is PermitMintRejectionCode.CARRIER_HASH_MISMATCH
    )

    replacement = replace(residuals[0], open=False)
    assert replacement.residual_id != residuals[0].residual_id
    replaced_validation = validate_first_link_bindings(
        replace(dossier, residuals=(replacement, residuals[1]))
    )
    assert not replaced_validation.valid
    assert (
        replaced_validation.rejection_code
        is PermitMintRejectionCode.CARRIER_BINDING_MISMATCH
    )
    assert qualification.residual_resolutions[0].original_residual_id == (
        residuals[0].residual_id
    )
    assert not qualification.residual_resolutions[0].authorizes_mutation
    assert join.closed_execution_subject_blocker.original_residual_id == (
        residuals[1].residual_id
    )
    assert not join.closed_execution_subject_blocker.authorizes_mutation
    assert set(claim.residual_ids) == {
        residual.residual_id for residual in residuals
    }


def test_production_chain_projects_complete_phase_admission_dossier() -> None:
    verifications: list = []
    dossiers: list = []
    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(
            draft_repeated_shadows_out=verifications,
            promotion_dossier_projection_results_out=dossiers,
        ),
    )

    assert len(verifications) == len(dossiers) == 1
    assert type(verifications[0]) is FiDryRunTransitionVerified
    assert type(dossiers[0]) is PromotionDossier
    verification = cast(FiDryRunTransitionVerified, verifications[0])
    dossier = cast(PromotionDossier, dossiers[0])
    batch = verification.agreement.first_result.batch_result
    assert type(batch) is FiPromotionApplyBatchClosed
    assert len(batch.ordered_occurrences) == 1
    assert len(batch.write_receipts) == 1
    assert len(batch.write_audits) == 1
    assert dossier == project_fi_draft_promotion_dossier(verification)
    assert dossier.missing_carriers() == ()
    assert validate_first_link_bindings(dossier).valid
    assert dossier.grants_execution_permit is False
    assert dossier.authorizes_mutation is False

    proof = dossier.dry_run_transition_proof
    decision = dossier.adjudication_decision
    assert proof is not None
    assert decision is not None
    assert proof.phase_status is DryRunStatus.PROVED
    assert proof.determinism_status is DeterminismStatus.UNRESOLVED
    assert proof.determinism_execution_count == 2
    assert proof.checker_equivalent_proof is False
    assert proof.mutation_boundary_status is ProofCheckStatus.CLEAN
    assert proof.occupancy_status is ProofCheckStatus.CLEAN
    assert proof.conservation_status is ProofCheckStatus.CLEAN
    assert proof.predicted_write_receipt_ids == (
        batch.write_receipts[0].write_receipt_account_leaf_hash,
    )
    validated_account = verification.transition_account_validation.account
    assert validated_account is not None
    assert proof.observed_write_audit_root == dict(validated_account.category_roots)[
        TransitionAccountLeafKind.OBSERVED_WRITE_AUDIT.value
    ]
    assert proof.observed_write_audit_root != (
        batch.write_audits[0].observed_write_audit_account_leaf_hash
    )
    assert proof.predicted_migration_ids == ()
    assert proof.rejected_item_ids == ()
    assert proof.transition_account_validation_status is ProofCheckStatus.CLEAN
    assert proof.reconstruction_status is ProofCheckStatus.CLEAN
    assert proof.transition_account_root == validated_account.recompute_root()
    assert proof.transition_account_validation_root == (
        verification.transition_account_validation
        .recompute_validation_result_root()
    )
    assert proof.transition_account_validation_profile_id == (
        verification.transition_account_validation.validation_profile_id
    )
    assert proof.primitive_manifest_hash == (
        verification.transition_account_reconstruction.primitive_manifest_hash
    )
    assert proof.reconstruction_verification_root == (
        verification.transition_account_reconstruction
        .recompute_reconstruction_verification_root()
    )
    assert proof.reconstruction_profile_id == (
        verification.transition_account_reconstruction.reconstruction_profile_id
    )
    assert proof.transition_context_root == (
        verification.transition_context.recompute_root()
    )
    assert proof.transition_selection_id == verification.selection.recompute_id()
    assert proof.checkpoint_id == (
        verification.transition_context.checkpoint.recompute_id()
    )
    assert proof.target_selection_proof_root == (
        verification.agreement.upstream_join
        .recompute_candidate_resolution_proof_root()
    )
    assert decision.resolution_status is (
        AdjudicationStatus.SOURCE_PROOF_SUFFICIENT
    )
    assert decision.dependency_heads == verification.transition_context.dependency_heads
    assert dossier.dependencies == verification.transition_context.dependency_heads
    assert decision.revocation_heads == (
        verification.transition_context.revocation_heads
    )
    assert dossier.revocation_heads == verification.transition_context.revocation_heads
    assert dossier.candidate_claim is not None
    assert tuple(
        residual.residual_id for residual in dossier.residuals
    ) == dossier.candidate_claim.residual_ids
    assert len(dossier.residual_dispositions) == len(dossier.residuals) == 2
    assert all(
        type(disposition) is PromotionResidualDisposition
        and disposition.disposition_status is ResidualDispositionStatus.RESOLVED
        and disposition.disposition_id == disposition.recompute_id()
        for disposition in dossier.residual_dispositions
    )
    assert {
        disposition.original_residual_id
        for disposition in dossier.residual_dispositions
    } == {residual.residual_id for residual in dossier.residuals}
    assert set(decision.residual_disposition_ids) == {
        disposition.disposition_id
        for disposition in dossier.residual_dispositions
    }

    mint = mint_execution_permit(
        dossier,
        issued_at="2026-07-30T12:00:00Z",
    )
    assert mint.status is PermitMintStatus.REJECTED
    assert mint.permit is None
    assert mint.rejection is not None
    # The legacy portable permit lane deliberately does not understand this
    # evolved process-local dossier and remains rejection-only.
    assert mint.rejection.code in {
        PermitMintRejectionCode.CARRIER_FIELD_INVALID,
        PermitMintRejectionCode.CARRIER_HASH_MISMATCH,
    }
    assert all(residual.is_open_blocking for residual in dossier.residuals)
    assert mint.rejection.rejection_id == mint.rejection.recompute_id()
    assert mint.permit_mint_result_id == mint.recompute_id()
    assert "_captured_content" not in inspect.getsource(
        project_fi_draft_promotion_dossier
    )


def test_dossier_projection_binds_verified_revocation_context() -> None:
    request = _request(include_transition_context=False)
    before_state = ImmutableIRStateSnapshot(
        exclusively_owned_root=request.state.ir
    )
    revocation = DependencyHead(
        dependency_id="fi.pilot.revocation-test",
        head_hash=content_address(
            "lawvm.fi.pilot.revocation-test.v1",
            {"status": "present"},
        ),
    )
    context, selection = _pilot_transition_context_from_snapshot(
        before_state,
        branch_id="actual",
        as_of="2000-12-07",
        revocation_heads=(revocation,),
    )
    verifications: list = []
    projection_results: list = []
    process_muutoslaki(
        replace(
            request,
            draft_transition_context=context,
            draft_transition_selection=selection,
        ),
        ProcessAmendmentSinks(
            draft_repeated_shadows_out=verifications,
            promotion_dossier_projection_results_out=projection_results
        ),
    )

    assert len(verifications) == 1
    assert type(verifications[0]) is FiDryRunTransitionVerified
    verification = cast(FiDryRunTransitionVerified, verifications[0])
    assert verification.transition_context.revocation_heads == (revocation,)
    assert len(projection_results) == 1
    assert type(projection_results[0]) is PromotionDossier
    dossier = cast(PromotionDossier, projection_results[0])
    assert dossier.revocation_heads == (revocation,)
    assert dossier.adjudication_decision is not None
    assert dossier.adjudication_decision.revocation_heads == (revocation,)
    assert validate_first_link_bindings(dossier).valid
    rebound = replace(dossier, revocation_heads=())
    validation = validate_first_link_bindings(rebound)
    assert not validation.valid
    assert (
        validation.rejection_code
        is PermitMintRejectionCode.CARRIER_BINDING_MISMATCH
    )
    assert validation.carrier == "revocation_heads"


def test_projected_dossier_preserves_dependencies_and_rejects_rebinding() -> None:
    request = _request(include_transition_context=False)
    dependency = DependencyHead(
        dependency_id="fi.pilot.source-register",
        head_hash=content_address(
            "lawvm.fi.pilot.source-register-head.v1",
            {"generation": 1},
        ),
    )
    context, selection = _pilot_transition_context_from_snapshot(
        ImmutableIRStateSnapshot(exclusively_owned_root=request.state.ir),
        branch_id="actual",
        as_of="2000-12-07",
        dependency_heads=(dependency,),
    )
    dossiers: list = []
    process_muutoslaki(
        replace(
            request,
            draft_transition_context=context,
            draft_transition_selection=selection,
        ),
        ProcessAmendmentSinks(
            promotion_dossier_projection_results_out=dossiers
        ),
    )

    assert len(dossiers) == 1
    assert type(dossiers[0]) is PromotionDossier
    dossier = cast(PromotionDossier, dossiers[0])
    assert dossier.dependencies == (dependency,)
    assert dossier.adjudication_decision is not None
    assert dossier.adjudication_decision.dependency_heads == (dependency,)
    rebound = replace(dossier, dependencies=())
    validation = validate_first_link_bindings(rebound)
    assert not validation.valid
    assert (
        validation.rejection_code
        is PermitMintRejectionCode.CARRIER_BINDING_MISMATCH
    )
    assert validation.carrier == "dependencies"
    assert validation.expected == canonical_json_hash(
        [dependency.to_canonical_dict()]
    )
    assert validation.actual == canonical_json_hash([])
    assert validation.authorizes_mutation is False
    assert validation.grants_execution_permit is False


@pytest.mark.parametrize("field_name", ["target_address", "anchor_address"])
def test_clause_ast_candidate_rejects_dynamic_address_rows(field_name: str) -> None:
    account, _state = _drive()
    precursor = account.prelowering_population.candidates[0]
    with pytest.raises(
        ValueError,
        match="rows must be exact non-empty stripped text pairs",
    ):
        replace(precursor, **{field_name: ((1, 2),)})


@pytest.mark.parametrize(
    "field_name",
    [
        "occurrence_account_root",
        "parser_output_root",
        "canonical_stage_root",
    ],
)
def test_candidate_account_rejects_non_content_address_roots(field_name: str) -> None:
    account, _state = _drive()
    with pytest.raises(ValueError, match="must be a canonical content address"):
        replace(account, **{field_name: "not-a-content-address"})


def test_candidate_account_sink_is_observation_only_for_replay_products() -> None:
    candidate_accounts: list = []
    candidate_receipts: list = []
    candidate_audits: list = []
    candidate_mutations: list = []
    observed = process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(
            draft_candidate_accounts_out=candidate_accounts,
            write_receipts_out=candidate_receipts,
            write_audits_out=candidate_audits,
            mutation_events_out=candidate_mutations,
        ),
    )
    baseline_receipts: list = []
    baseline_audits: list = []
    baseline_mutations: list = []
    baseline = process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(
            write_receipts_out=baseline_receipts,
            write_audits_out=baseline_audits,
            mutation_events_out=baseline_mutations,
        ),
    )

    assert len(candidate_accounts) == 1
    assert observed.output == baseline.output
    totality_findings = _pilot_totality_findings(observed)
    assert len(totality_findings) == 1
    assert (
        totality_findings[0].detail["diagnostic_detail"]["coverage_status"]
        == "checked_clean"
    )
    assert totality_findings[0].stage == "parse_totality"
    assert totality_findings[0].source_statute == FI_DRAFT_AMENDING_WORK_ID
    assert tuple(
        finding
        for finding in observed.findings()
        if finding not in totality_findings
    ) == baseline.findings()
    assert observed.temporal_events == baseline.temporal_events
    assert observed.migration_events == baseline.migration_events
    assert observed.source_effects == baseline.source_effects
    assert observed.effect_relations == baseline.effect_relations
    assert observed.effect_lifecycle_events == baseline.effect_lifecycle_events
    assert candidate_receipts == baseline_receipts
    assert candidate_audits == baseline_audits
    assert candidate_mutations == baseline_mutations


def test_process_muutoslaki_marks_complex_source_compatibility_handoff() -> None:
    store = get_corpus_store()
    amendment_bytes = store.read_source(FI_DRAFT_AMENDING_WORK_ID)
    parent_bytes = store.read_source(FI_DRAFT_TARGET_WORK_ID)
    assert amendment_bytes is not None
    assert parent_bytes is not None
    fixed_clause = "Tämä asetus tulee voimaan 7 päivänä joulukuuta 2000."
    complex_clause = fixed_clause + " Sen 2 § tulee kuitenkin voimaan myöhemmin."
    assert fixed_clause.encode() in amendment_bytes
    complex_bytes = amendment_bytes.replace(
        fixed_clause.encode(),
        complex_clause.encode(),
        1,
    )
    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(complex_bytes),
        source_ref=FI_DRAFT_AMENDING_WORK_ID,
        source_bytes=complex_bytes,
    )
    assert qualification.qualification_status.value == "deferred_to_legacy_compatibility"

    context = StatuteContext.from_xml(parent_bytes, _fi_label_postprocessor)
    request = ProcessAmendmentRequest(
        amendment_id=FI_DRAFT_AMENDING_WORK_ID,
        state=ReplayState(ir=copy.deepcopy(context.base_ir)),
        ctx=context,
        replay_mode="legal_pit",
        parent_id=FI_DRAFT_TARGET_WORK_ID,
        corpus=_SingleAmendmentCorpus(FI_DRAFT_AMENDING_WORK_ID, complex_bytes),
    )
    result = process_muutoslaki(request, ProcessAmendmentSinks())
    assert any(
        finding.kind == "TIME.ENTRY_INTO_FORCE_LEGACY_COMPATIBILITY_DEFERRED"
        and finding.source_statute == FI_DRAFT_AMENDING_WORK_ID
        for finding in result.findings()
    )
    assert not any(
        finding.kind == "TIME.TYPED_EFFECTIVE_DATE_AUTHORITY"
        for finding in result.findings()
    )


def test_process_muutoslaki_blocks_attachment_metadata_before_replay() -> None:
    store = get_corpus_store()
    amendment_bytes = store.read_source(FI_DRAFT_AMENDING_WORK_ID)
    parent_bytes = store.read_source(FI_DRAFT_TARGET_WORK_ID)
    assert amendment_bytes is not None
    assert parent_bytes is not None
    attachment = (
        b"<attachments><attachment><meta>"
        b'<dateEntryIntoForce date="2099-01-01"/>'
        b"</meta></attachment></attachments>"
    )
    assert b"</act>" in amendment_bytes
    modified_bytes = amendment_bytes.replace(b"</act>", attachment + b"</act>", 1)

    context = StatuteContext.from_xml(parent_bytes, _fi_label_postprocessor)
    request = ProcessAmendmentRequest(
        amendment_id=FI_DRAFT_AMENDING_WORK_ID,
        state=ReplayState(ir=copy.deepcopy(context.base_ir)),
        ctx=context,
        replay_mode="legal_pit",
        parent_id=FI_DRAFT_TARGET_WORK_ID,
        corpus=_SingleAmendmentCorpus(FI_DRAFT_AMENDING_WORK_ID, modified_bytes),
    )
    with pytest.raises(
        UnresolvedAmendmentCommencementAuthority,
        match="TIME.ENTRY_INTO_FORCE_AUTHORITY_UNRESOLVED",
    ):
        process_muutoslaki(request, ProcessAmendmentSinks())


def test_process_muutoslaki_blocks_direct_plus_attachment_commencement() -> None:
    store = get_corpus_store()
    amendment_bytes = store.read_source(FI_DRAFT_AMENDING_WORK_ID)
    parent_bytes = store.read_source(FI_DRAFT_TARGET_WORK_ID)
    assert amendment_bytes is not None
    assert parent_bytes is not None
    attachment = (
        b"<attachments><attachment>"
        b'<hcontainer name="entryIntoForce"><content>'
        b"<p>T\xc3\xa4m\xc3\xa4 asetus tulee voimaan 8 p\xc3\xa4iv\xc3\xa4n\xc3\xa4 joulukuuta 2000.</p>"
        b"</content></hcontainer></attachment></attachments>"
    )
    modified_bytes = amendment_bytes.replace(b"</act>", attachment + b"</act>", 1)
    context = StatuteContext.from_xml(parent_bytes, _fi_label_postprocessor)
    request = ProcessAmendmentRequest(
        amendment_id=FI_DRAFT_AMENDING_WORK_ID,
        state=ReplayState(ir=copy.deepcopy(context.base_ir)),
        ctx=context,
        replay_mode="legal_pit",
        parent_id=FI_DRAFT_TARGET_WORK_ID,
        corpus=_SingleAmendmentCorpus(FI_DRAFT_AMENDING_WORK_ID, modified_bytes),
    )
    with pytest.raises(
        UnresolvedAmendmentCommencementAuthority,
        match="TIME.ENTRY_INTO_FORCE_AUTHORITY_UNRESOLVED",
    ):
        process_muutoslaki(request, ProcessAmendmentSinks())


def test_process_muutoslaki_blocks_two_dates_in_one_source_paragraph() -> None:
    store = get_corpus_store()
    amendment_bytes = store.read_source(FI_DRAFT_AMENDING_WORK_ID)
    parent_bytes = store.read_source(FI_DRAFT_TARGET_WORK_ID)
    assert amendment_bytes is not None
    assert parent_bytes is not None
    fixed_clause = b"T\xc3\xa4m\xc3\xa4 asetus tulee voimaan 7 p\xc3\xa4iv\xc3\xa4n\xc3\xa4 joulukuuta 2000."
    conflicting_clause = (
        fixed_clause
        + b" T\xc3\xa4m\xc3\xa4 asetus tulee voimaan 8 p\xc3\xa4iv\xc3\xa4n\xc3\xa4 joulukuuta 2000."
    )
    assert amendment_bytes.count(fixed_clause) == 1
    modified_bytes = amendment_bytes.replace(
        fixed_clause,
        conflicting_clause,
        1,
    )
    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(modified_bytes),
        source_ref=FI_DRAFT_AMENDING_WORK_ID,
        source_bytes=modified_bytes,
    )
    assert qualification.reason_code == "fi_entry_into_force_legacy_family_conflict"

    context = StatuteContext.from_xml(parent_bytes, _fi_label_postprocessor)
    request = ProcessAmendmentRequest(
        amendment_id=FI_DRAFT_AMENDING_WORK_ID,
        state=ReplayState(ir=copy.deepcopy(context.base_ir)),
        ctx=context,
        replay_mode="legal_pit",
        parent_id=FI_DRAFT_TARGET_WORK_ID,
        corpus=_SingleAmendmentCorpus(FI_DRAFT_AMENDING_WORK_ID, modified_bytes),
    )
    with pytest.raises(
        UnresolvedAmendmentCommencementAuthority,
        match="TIME.ENTRY_INTO_FORCE_AUTHORITY_UNRESOLVED",
    ):
        process_muutoslaki(request, ProcessAmendmentSinks())


def test_only_the_live_compiler_interpretation_is_captured() -> None:
    account, _state = _drive()
    accepted = account.candidate_set.candidates.accepted_items
    assert tuple(item.action_family for item in accepted) == ("fi.replace",)
    assert account.candidate_set.candidates.rejected_items == ()
    assert account.candidate_set.candidates.pending_items == ()
    assert account.candidate_set.coverage.candidate_count == 1


def test_selected_claim_exactly_matches_the_canonical_whole_section_record() -> None:
    account, _state = _drive()
    selected = next(
        item
        for item in account.candidate_set.candidates.accepted_items
        if item.candidate_id == account.selected_claim.candidate_id
    )
    assert selected.action_family == "fi.replace"
    assert selected.target_address == (("section", "2"),)
    assert selected.target_region == ("section:2",)
    assert selected.payload_materiality_kind.value == "payload"
    assert selected.effective_time_scope.valid_from == "2000-12-07"
    assert selected.effective_time_scope.valid_to == ""
    assert selected.branch_id == "actual"
    assert selected.authority_regime == "enacted"
    assert selected.extent_commitment == applicability_extent_commitment([])
    assert (
        selected.operation_materiality_commitment
        == account.selected_claim.operation_materiality_commitment
    )
    assert account.selected_claim.source_witness_set_id == (
        account.source_witness_set.source_witness_set_id
    )
    assert account.selected_claim.candidate_set_hash == (
        account.candidate_set.candidate_set_hash
    )


def test_real_pilot_source_metadata_and_hash_bound_clause_project() -> None:
    _occurrence, _parse_result, stages, _temporal_input = _direct_inputs()
    rop = stages[0].value[0]
    from lawvm.finland.execution_subject_adapter import (
        _project_source_slice,
        extract_closed_executable_operation,
    )
    source_slice = _project_source_slice(rop)
    assert source_slice["operation_source_title"] == (
        "Valtioneuvoston asetus Ratahallintokeskuksesta annetun asetuksen "
        "2 §:n muuttamisesta"
    )
    assert source_slice["resolved_source_issue_date"] == "2000-11-30"
    assert source_slice["resolved_source_title"] == source_slice["operation_source_title"]

    # The real pilot has no cross-heading payload, so its legacy raw-text
    # mutation predicate is unreachable. The lowering-owned descendant result
    # commits the operative clause hash in the closed projection.
    assert rop.cross_ir is None
    closed = extract_closed_executable_operation(rop)
    closed_source = cast("dict[str, object]", closed["source_execution_slice"])
    descendant = cast("dict[str, object]", closed_source["descendant_scope_result"])
    assert descendant["source_text_hash"]


def test_later_blockers_are_open_typed_and_rephased_outside_candidate_set() -> None:
    account, _state = _drive()
    expected = {
        FI_DRAFT_SOURCE_COORDINATE_TRACE_INCOMPLETE,
        FI_DRAFT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED,
    }
    assert account.candidate_set.all_residuals == ()
    residuals = tuple(item.residual for item in account.frontier_residuals)
    assert {item.code for item in residuals} == expected
    assert all(type(item) is PromotionResidual for item in residuals)
    assert all(item.is_open_blocking for item in residuals)
    assert set(account.selected_claim.residual_ids) == {
        item.residual_id for item in residuals
    }
    assert all(
        type(item) is FiOwnedFrontierResidual
        and item.ownership_root == item.recompute_ownership_root()
        for item in account.frontier_residuals
    )
    assert {
        item.residual.code: item.owner_phase
        for item in account.frontier_residuals
    } == {
        FI_DRAFT_SOURCE_COORDINATE_TRACE_INCOMPLETE: (
            FiResidualOwnerPhase.SOURCE_QUALIFICATION
        ),
        FI_DRAFT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED: (
            FiResidualOwnerPhase.EXECUTION_SUBJECT_PREPARATION
        ),
    }


def test_production_temporal_authority_is_typed_fixed_and_not_estimated(
    monkeypatch,
) -> None:
    original = temporal_authority_module.ProcessTemporalAuthorityContext.derive
    observed: list[AmendmentTemporalAuthority] = []

    def capture(
        context: temporal_authority_module.ProcessTemporalAuthorityContext,
    ) -> AmendmentTemporalAuthority:
        authority = original(context)
        observed.append(authority)
        return authority

    monkeypatch.setattr(
        temporal_authority_module.ProcessTemporalAuthorityContext,
        "derive",
        capture,
    )
    account, result = _drive()
    assert len(observed) == 1
    authority = observed[0]
    assert authority.effective_step == FI_TYPED_ENTRY_INTO_FORCE_STEP
    assert authority.effective_date == dt.date(2000, 12, 7)
    assert authority.primary_activation_rule.kind == "fixed_date"
    assert authority.primary_activation_rule.effective_date == "2000-12-07"
    fixed_authority = authority.fixed_entry_into_force_authority
    assert fixed_authority is not None
    assert fixed_authority.source_ref == FI_DRAFT_AMENDING_WORK_ID
    assert fixed_authority.source_anchor.byte_offset == 5792
    assert (
        account.temporal_authority.fixed_entry_into_force_authority
        == fixed_authority
    )
    assert FI_DRAFT_TEMPORAL_AUTHORITY_ESTIMATED not in {
        residual.code for residual in account.candidate_set.all_residuals
    }
    finding_kinds = {finding.kind for finding in result.findings()}
    assert "TIME.TYPED_EFFECTIVE_DATE_AUTHORITY" in finding_kinds
    assert "TIME.ESTIMATED_EFFECTIVE_DATE" not in finding_kinds


def test_typed_temporal_step_without_source_authority_stays_rejected() -> None:
    with pytest.raises(
        ValueError,
        match="typed temporal step requires admitted authority",
    ):
        AmendmentTemporalAuthority(
            effective_date=dt.date(2000, 12, 7),
            expiry_date=None,
            issue_date=dt.date(2000, 11, 30),
            effective_step=FI_TYPED_ENTRY_INTO_FORCE_STEP,
            primary_activation_rule=ActivationRule(
                kind="fixed_date",
                effective_date="2000-12-07",
            ),
            typed_contingent=False,
        )


def test_typed_source_carrier_cannot_disagree_with_temporal_rule() -> None:
    occurrence, parse_result, stages, _temporal_input = _direct_inputs()
    source_bytes = get_corpus_store().read_source(FI_DRAFT_AMENDING_WORK_ID)
    assert source_bytes is not None
    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref=FI_DRAFT_AMENDING_WORK_ID,
        source_bytes=source_bytes,
    )
    fixed = qualification.authority
    assert fixed is not None
    temporal = AmendmentTemporalAuthority(
        effective_date=fixed.effective_date,
        expiry_date=None,
        issue_date=dt.date(2000, 11, 30),
        effective_step=FI_TYPED_ENTRY_INTO_FORCE_STEP,
        primary_activation_rule=fixed.activation_rule,
        typed_contingent=False,
        fixed_entry_into_force_authority=fixed,
    )
    object.__setattr__(
        temporal,
        "primary_activation_rule",
        replace(fixed.activation_rule, raw_text="tampered"),
    )
    result = build_fi_2000_1021_candidate_account(
        occurrence,
        parse_result,
        stages,
        temporal,
    )
    assert type(result) is FiCandidateAccountRejection
    assert "activation rule disagrees" in result.message


def test_conflicting_typed_commencement_fails_on_the_full_production_path(
    monkeypatch,
) -> None:
    original_acquire = ProcessAcquisitionContext.acquire
    original_record = ProcessFindingRecorder.record
    observed_kinds: list[str] = []

    def acquire_with_conflict(context: ProcessAcquisitionContext):
        acquired = original_acquire(context)
        return replace(
            acquired,
            johto=(
                acquired.johto
                + ". Tämä asetus tulee voimaan 8 päivänä joulukuuta 2000."
            ),
        )

    def capture_record(recorder, **kwargs):
        kind = kwargs["kind"]
        assert type(kind) is str
        observed_kinds.append(kind)
        return original_record(recorder, **kwargs)

    monkeypatch.setattr(ProcessAcquisitionContext, "acquire", acquire_with_conflict)
    monkeypatch.setattr(ProcessFindingRecorder, "record", capture_record)

    with pytest.raises(ConflictingEffectiveDateAuthority):
        process_muutoslaki(_request())
    assert "TIME.CONFLICTING_EFFECTIVE_DATE_AUTHORITY" in observed_kinds


def _source_with_operative_temporal_clause(
    clause: str,
    *,
    remove_entry_into_force: bool = False,
    remove_issue_date: bool = False,
) -> bytes:
    source_bytes = get_corpus_store().read_source(FI_DRAFT_AMENDING_WORK_ID)
    assert source_bytes is not None
    root = etree.fromstring(source_bytes)
    substitutions = root.findall('.//{*}block[@name="substitutions"]')
    assert len(substitutions) == 1
    if clause:
        marker = etree.SubElement(substitutions[0], "i")
        marker.tail = ". " + clause
    if remove_entry_into_force:
        commencement = root.findall('.//{*}hcontainer[@name="entryIntoForce"]')
        assert len(commencement) == 1
        parent = commencement[0].getparent()
        assert parent is not None
        parent.remove(commencement[0])
    if remove_issue_date:
        for issued in root.findall('.//{*}FRBRdate[@name="dateIssued"]'):
            parent = issued.getparent()
            assert parent is not None
            parent.remove(issued)
    return etree.tostring(root, encoding="utf-8", xml_declaration=True)


def _assert_temporal_guard_reachable_through_process(
    monkeypatch: pytest.MonkeyPatch,
    *,
    clause: str,
    expected_code: str,
    remove_entry_into_force: bool = False,
) -> None:
    source_bytes = _source_with_operative_temporal_clause(
        "",
        remove_entry_into_force=remove_entry_into_force,
    )
    observed_kinds: list[str] = []
    original_acquire = ProcessAcquisitionContext.acquire
    original_record = ProcessFindingRecorder.record

    def acquire_with_guard_clause(context: ProcessAcquisitionContext):
        acquired = original_acquire(context)
        return replace(acquired, johto=acquired.johto + ". " + clause)

    def capture_record(recorder, **kwargs):
        kind = kwargs["kind"]
        assert type(kind) is str
        observed_kinds.append(kind)
        return original_record(recorder, **kwargs)

    monkeypatch.setattr(
        ProcessAcquisitionContext,
        "acquire",
        acquire_with_guard_clause,
    )
    monkeypatch.setattr(ProcessFindingRecorder, "record", capture_record)
    request = replace(
        _request(),
        corpus=_SingleAmendmentCorpus(FI_DRAFT_AMENDING_WORK_ID, source_bytes),
    )
    with pytest.raises(
        UnresolvedAmendmentCommencementAuthority,
        match=expected_code,
    ):
        process_muutoslaki(request, ProcessAmendmentSinks())
    assert expected_code in observed_kinds


def test_unresolved_commencement_scope_guard_is_live_on_full_process_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _assert_temporal_guard_reachable_through_process(
        monkeypatch,
        clause="Lain 5 § tulee voimaan 1 päivänä tammikuuta 2025.",
        expected_code="TIME.AMENDMENT_COMMENCEMENT_SCOPE_UNRESOLVED",
    )


def test_complex_commencement_guard_is_live_on_full_process_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _assert_temporal_guard_reachable_through_process(
        monkeypatch,
        clause=(
            "Tämä laki tulee voimaan 5 §:n osalta 1 päivänä tammikuuta 2025 "
            "ja muilta osin 1 päivänä maaliskuuta 2025."
        ),
        expected_code="TIME.COMPLEX_AMENDMENT_COMMENCEMENT_UNRESOLVED",
    )


def test_unowned_fixed_date_guard_is_live_on_full_process_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clause = "Tämä laki tulee voimaan 7 päivänä joulukuuta 2000."
    source_bytes = _source_with_operative_temporal_clause(
        "",
        remove_entry_into_force=True,
        remove_issue_date=True,
    )
    original_acquire = ProcessAcquisitionContext.acquire
    original_record = ProcessFindingRecorder.record
    observed_kinds: list[str] = []

    def acquire_with_unowned_clause(context: ProcessAcquisitionContext):
        acquired = original_acquire(context)
        return replace(acquired, johto=acquired.johto + ". " + clause)

    def capture_record(recorder, **kwargs):
        kind = kwargs["kind"]
        assert type(kind) is str
        observed_kinds.append(kind)
        return original_record(recorder, **kwargs)

    monkeypatch.setattr(
        ProcessAcquisitionContext,
        "acquire",
        acquire_with_unowned_clause,
    )
    monkeypatch.setattr(ProcessFindingRecorder, "record", capture_record)
    request = replace(
        _request(),
        corpus=_SingleAmendmentCorpus(FI_DRAFT_AMENDING_WORK_ID, source_bytes),
    )
    with pytest.raises(
        UnresolvedAmendmentCommencementAuthority,
        match="TIME.AMENDMENT_EFFECTIVE_DATE_UNRESOLVED",
    ):
        process_muutoslaki(request, ProcessAmendmentSinks())
    assert "TIME.AMENDMENT_EFFECTIVE_DATE_UNRESOLVED" in observed_kinds


def test_candidate_observer_does_not_change_the_real_replay_result() -> None:
    baseline = process_muutoslaki(_request())
    _account, observed = _drive()
    assert observed.output == baseline.output
    assert len(_pilot_totality_findings(observed)) == 1
    assert _pilot_totality_findings(baseline) == ()


def test_real_process_exact_empty_slot_assignment_equals_absence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    baseline_receipts: list = []
    baseline_audits: list = []
    baseline_mutations: list = []
    baseline_history: list = []
    baseline = process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(
            lo_ops_out=baseline_history,
            write_receipts_out=baseline_receipts,
            write_audits_out=baseline_audits,
            mutation_events_out=baseline_mutations,
        ),
    )
    original = process_pipeline_module.compile_amendment_ops
    erased_op_ids: list[str] = []

    def erase_exact_empty_after_compile(*args, **kwargs):
        compile_result = original(*args, **kwargs)
        for rop in compile_result.output:
            assignment = rop.slot_assignment
            if (
                assignment is not None
                and SubsectionSlotAssignmentResult.is_exactly_empty(assignment)
            ):
                erased_op_ids.append(rop.op_id)
                rop.slot_assignment = None
        return compile_result

    monkeypatch.setattr(
        process_pipeline_module,
        "compile_amendment_ops",
        erase_exact_empty_after_compile,
    )
    absent_receipts: list = []
    absent_audits: list = []
    absent_mutations: list = []
    absent_history: list = []
    absent = process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(
            lo_ops_out=absent_history,
            write_receipts_out=absent_receipts,
            write_audits_out=absent_audits,
            mutation_events_out=absent_mutations,
        ),
    )
    assert erased_op_ids
    assert baseline == absent
    assert baseline_receipts and baseline_receipts == absent_receipts
    assert baseline_audits and baseline_audits == absent_audits
    assert baseline_mutations and baseline_mutations == absent_mutations
    assert baseline_history and baseline_history == absent_history


def test_full_production_totality_check_error_is_conserved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_totality(_text: str, _parsed_ops: object):
        raise RuntimeError("forced pilot totality failure")

    # Production carries the parser-owned typed ops into this seam; the
    # standalone ``predicate`` wrapper is only used for callers without ops.
    monkeypatch.setattr(totality_module, "_predicate_with_parsed_ops", fail_totality)
    accounts: list = []
    result = process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(draft_candidate_accounts_out=accounts),
    )
    findings = _pilot_totality_findings(result)
    assert len(findings) == 1
    diagnostic = findings[0].detail["diagnostic_detail"]
    assert diagnostic["coverage_status"] == "check_error"
    assert diagnostic["residual_count"] == 1
    assert diagnostic["residual_rows"][0]["residual_kind"] == "totality_check_error"
    assert "forced pilot totality failure" in diagnostic["residual_rows"][0]["error"]
    assert findings[0].stage == "parse_totality"
    assert findings[0].source_statute == FI_DRAFT_AMENDING_WORK_ID
    assert len(accounts) == 1
    assert type(accounts[0]) is FiCandidateAccountRejection
    assert "unowned parser residuals" in accounts[0].message


def test_direct_join_rejects_parser_source_mismatch_instead_of_reparsing() -> None:
    occurrence, _parse_result, stages, temporal = _direct_inputs()
    wrong_parse = parse_clause("muutetaan 3 § seuraavasti:")
    result = build_fi_2000_1021_candidate_account(
        occurrence,
        wrong_parse,
        stages,
        temporal,
    )
    assert type(result) is FiCandidateAccountRejection
    assert result.code == "fi_pilot_candidate_join_rejected"
    assert "source text differs" in result.message
    assert not result.authorizes_mutation


def _with_clause_ast(
    parse_result: ClauseParseResult,
    clause_ast: ClauseAST,
) -> ClauseParseResult:
    return replace(parse_result, clause_ast=clause_ast)


@pytest.mark.parametrize("leaf_count", [0, 2])
def test_direct_join_rejects_missing_or_extra_supported_ast_leaves(
    leaf_count: int,
) -> None:
    occurrence, parse_result, stages, temporal = _direct_inputs()
    ast = parse_result.clause_ast
    group = ast.verb_groups[0]
    node = group.nodes[0]
    changed_ast = replace(
        ast,
        verb_groups=(replace(group, nodes=tuple(node for _ in range(leaf_count))),),
    )
    result = build_fi_2000_1021_candidate_account(
        occurrence,
        _with_clause_ast(parse_result, changed_ast),
        stages,
        temporal,
    )
    assert type(result) is FiCandidateAccountRejection
    assert result.code == "fi_pilot_clause_ast_population_rejected"
    assert f"observed {leaf_count} leaves" in result.message
    assert result.evidence_root.startswith("sha256:")
    assert result.prelowering_population is not None
    assert len(result.prelowering_population.candidates) == leaf_count
    assert (
        result.evidence_root
        == result.prelowering_population.recompute_population_root()
    )
    if leaf_count == 2:
        assert "2 violations" in result.message


def test_population_rejection_root_must_bind_its_exact_population() -> None:
    occurrence, parse_result, stages, temporal = _direct_inputs()
    ast = parse_result.clause_ast
    group = ast.verb_groups[0]
    node = group.nodes[0]
    duplicate_ast = replace(
        ast,
        verb_groups=(replace(group, nodes=(node, node)),),
    )
    result = build_fi_2000_1021_candidate_account(
        occurrence,
        _with_clause_ast(parse_result, duplicate_ast),
        stages,
        temporal,
    )
    assert type(result) is FiCandidateAccountRejection
    assert result.prelowering_population is not None

    with pytest.raises(
        ValueError,
        match="evidence_root must bind the supplied prelowering_population",
    ):
        replace(result, evidence_root="")
    with pytest.raises(
        ValueError,
        match="evidence_root must bind the supplied prelowering_population",
    ):
        replace(result, evidence_root="sha256:" + "0" * 64)


def test_direct_join_rejects_distinct_extra_ast_leaf_without_deduplication() -> None:
    occurrence, parse_result, stages, temporal = _direct_inputs()
    ast = parse_result.clause_ast
    group = ast.verb_groups[0]
    node = group.nodes[0]
    assert type(node) is RefAmend
    witness = node.parse_witness
    assert type(witness) is ParseWitness
    distinct = replace(
        node,
        source_tokens=(3, 6),
        parse_witness=replace(witness, source_span=(3, 6)),
    )
    changed_ast = replace(
        ast,
        verb_groups=(replace(group, nodes=(node, distinct)),),
    )
    result = build_fi_2000_1021_candidate_account(
        occurrence,
        _with_clause_ast(parse_result, changed_ast),
        stages,
        temporal,
    )
    assert type(result) is FiCandidateAccountRejection
    assert "observed 2 leaves and 0 violations" in result.message
    assert result.evidence_root.startswith("sha256:")
    assert result.prelowering_population is not None
    assert result.prelowering_population.coverage.owned == 2


def test_direct_join_rejects_unsupported_ast_leaf_with_bound_evidence() -> None:
    occurrence, parse_result, stages, temporal = _direct_inputs()
    ast = parse_result.clause_ast
    changed_ast = replace(
        ast,
        verb_groups=(
            VerbGroup(
                verb=StructuralAction.REPLACE,
                nodes=(
                    MetaClause(
                        kind=MetaClauseKind.OTHER,
                        raw_text="typed unsupported pilot witness",
                    ),
                ),
            ),
        ),
    )
    result = build_fi_2000_1021_candidate_account(
        occurrence,
        _with_clause_ast(parse_result, changed_ast),
        stages,
        temporal,
    )
    assert type(result) is FiCandidateAccountRejection
    assert result.code == "fi_pilot_clause_ast_population_rejected"
    assert "unsupported_semantic_leaf" in result.message
    assert result.supplied_clause_ast is changed_ast
    assert len(result.rejected_ast_leaves) == 1
    assert result.rejected_ast_leaves[0].node is changed_ast.verb_groups[0].nodes[0]
    assert result.rejected_ast_leaves[0].reason_code == "unsupported_semantic_leaf"


def test_rejected_ast_account_retains_full_leaf_semantics_and_later_rows() -> None:
    occurrence, parse_result, stages, temporal = _direct_inputs()
    ast = parse_result.clause_ast
    original = ast.verb_groups[0].nodes[0]

    def rejection(meta: MetaClause, later: RefAmend) -> FiCandidateAccountRejection:
        changed_ast = replace(
            ast,
            verb_groups=(
                VerbGroup(
                    verb=StructuralAction.REPLACE,
                    nodes=(meta, later),
                ),
            ),
        )
        result = build_fi_2000_1021_candidate_account(
            occurrence,
            _with_clause_ast(parse_result, changed_ast),
            stages,
            temporal,
        )
        assert type(result) is FiCandidateAccountRejection
        assert "accepted=1 rejected=1" in result.message
        assert result.supplied_clause_ast is changed_ast
        assert result.rejected_ast_leaves[0].node is meta
        assert result.supplied_clause_ast.verb_groups[0].nodes[1] is later
        return result

    alpha = rejection(
        MetaClause(kind=MetaClauseKind.OTHER, raw_text="alpha"),
        original,
    )
    beta = rejection(
        MetaClause(kind=MetaClauseKind.COMMENCEMENT, raw_text="beta"),
        original,
    )
    changed_later = rejection(
        MetaClause(kind=MetaClauseKind.OTHER, raw_text="alpha"),
        replace(original, target=LegalAddress(path=(("section", "3"),))),
    )
    alpha_node = alpha.rejected_ast_leaves[0].node
    beta_node = beta.rejected_ast_leaves[0].node
    retained_changed_ast = changed_later.supplied_clause_ast
    assert retained_changed_ast is not None
    changed_node = retained_changed_ast.verb_groups[0].nodes[1]
    assert type(alpha_node) is MetaClause and alpha_node.raw_text == "alpha"
    assert (
        type(beta_node) is MetaClause
        and beta_node.kind is MetaClauseKind.COMMENCEMENT
    )
    assert type(changed_node) is RefAmend
    assert changed_node.target.path == (("section", "3"),)


def test_direct_join_rejects_scoped_ast_instead_of_losing_scope() -> None:
    occurrence, parse_result, stages, temporal = _direct_inputs()
    ast = parse_result.clause_ast
    group = ast.verb_groups[0]
    node = group.nodes[0]
    changed_ast = replace(
        ast,
        verb_groups=(
            replace(
                group,
                nodes=(
                    ScopedBlock(
                        scope=LegalAddress(path=(("chapter", "1"),)),
                        children=(node,),
                    ),
                ),
            ),
        ),
    )
    result = build_fi_2000_1021_candidate_account(
        occurrence,
        _with_clause_ast(parse_result, changed_ast),
        stages,
        temporal,
    )
    assert type(result) is FiCandidateAccountRejection
    assert "scoped_block_not_admitted_for_exact_pilot" in result.message
    assert result.supplied_clause_ast is changed_ast
    assert result.rejected_ast_leaves[0].node is node
    assert (
        result.rejected_ast_leaves[0].enclosing_scope
        == LegalAddress(path=(("chapter", "1"),))
    )


def test_direct_join_conserves_malformed_scoped_block_scope() -> None:
    occurrence, parse_result, stages, temporal = _direct_inputs()
    ast = parse_result.clause_ast
    group = ast.verb_groups[0]
    node = group.nodes[0]
    block = ScopedBlock(
        scope=LegalAddress(path=(("chapter", "1"),)),
        children=(node,),
    )
    object.__setattr__(block, "scope", object())
    changed_ast = replace(
        ast,
        verb_groups=(replace(group, nodes=(block,)),),
    )
    result = build_fi_2000_1021_candidate_account(
        occurrence,
        _with_clause_ast(parse_result, changed_ast),
        stages,
        temporal,
    )
    assert type(result) is FiCandidateAccountRejection
    assert result.code == "fi_pilot_clause_ast_population_rejected"
    assert result.supplied_clause_ast is changed_ast
    assert "malformed_scoped_block_scope" in result.ast_structural_reasons


def test_direct_join_rejects_empty_scoped_container_and_keeps_other_leaf() -> None:
    occurrence, parse_result, stages, temporal = _direct_inputs()
    ast = parse_result.clause_ast
    group = ast.verb_groups[0]
    node = group.nodes[0]
    empty_block = ScopedBlock(
        scope=LegalAddress(path=(("chapter", "1"),)),
        children=(node,),
    )
    object.__setattr__(empty_block, "children", ())
    changed_ast = replace(
        ast,
        verb_groups=(replace(group, nodes=(node, empty_block)),),
    )
    result = build_fi_2000_1021_candidate_account(
        occurrence,
        _with_clause_ast(parse_result, changed_ast),
        stages,
        temporal,
    )
    assert type(result) is FiCandidateAccountRejection
    assert "accepted=1 rejected=0 structural=1" in result.message
    assert result.supplied_clause_ast is changed_ast
    assert result.ast_structural_reasons == (
        "scoped_block_not_admitted_for_exact_pilot",
    )


def test_invalid_group_verb_rejection_still_commits_every_leaf() -> None:
    occurrence, parse_result, stages, temporal = _direct_inputs()
    ast = parse_result.clause_ast
    group = ast.verb_groups[0]
    node = group.nodes[0]

    def rejected(target: str) -> FiCandidateAccountRejection:
        changed_group = replace(
            group,
            nodes=(
                replace(
                    node,
                    target=LegalAddress(path=(("section", target),)),
                ),
            ),
        )
        object.__setattr__(changed_group, "verb", "replace")
        result = build_fi_2000_1021_candidate_account(
            occurrence,
            _with_clause_ast(
                parse_result,
                replace(ast, verb_groups=(changed_group,)),
            ),
            stages,
            temporal,
        )
        assert type(result) is FiCandidateAccountRejection
        assert "invalid_group_verb" in result.message
        assert result.supplied_clause_ast is not None
        assert result.rejected_ast_leaves[0].node is changed_group.nodes[0]
        return result

    two = rejected("2")
    three = rejected("3")
    two_node = two.rejected_ast_leaves[0].node
    three_node = three.rejected_ast_leaves[0].node
    assert type(two_node) is RefAmend
    assert type(three_node) is RefAmend
    assert two_node.target.path == (("section", "2"),)
    assert three_node.target.path == (("section", "3"),)


def test_direct_join_rejects_exception_semantics_lost_by_canonical_lowerer() -> None:
    occurrence, parse_result, stages, temporal = _direct_inputs()
    ast = parse_result.clause_ast
    group = ast.verb_groups[0]
    node = group.nodes[0]
    assert type(node) is RefAmend
    changed_ast = replace(
        ast,
        verb_groups=(replace(group, nodes=(replace(node, is_exception=True),)),),
    )
    result = build_fi_2000_1021_candidate_account(
        occurrence,
        _with_clause_ast(parse_result, changed_ast),
        stages,
        temporal,
    )
    assert type(result) is FiCandidateAccountRejection
    assert "exception_semantics_not_carried_downstream" in result.message
    assert result.supplied_clause_ast is changed_ast
    rejected_node = result.rejected_ast_leaves[0].node
    assert isinstance(rejected_node, RefAmend)
    assert rejected_node.is_exception


def test_direct_join_rejects_missing_parse_and_malformed_ast_container() -> None:
    occurrence, parse_result, stages, temporal = _direct_inputs()
    missing = build_fi_2000_1021_candidate_account(
        occurrence,
        None,
        stages,
        temporal,
    )
    assert type(missing) is FiCandidateAccountRejection
    assert "parse_result must be exactly ClauseParseResult" in missing.message

    object.__setattr__(
        parse_result.clause_ast,
        "verb_groups",
        list(parse_result.clause_ast.verb_groups),
    )
    malformed = build_fi_2000_1021_candidate_account(
        occurrence,
        parse_result,
        stages,
        temporal,
    )
    assert type(malformed) is FiCandidateAccountRejection
    assert "structural=1" in malformed.message
    assert malformed.supplied_clause_ast is parse_result.clause_ast
    assert malformed.ast_structural_reasons == (
        "malformed_verb_group_population",
    )


def test_direct_join_rejects_clause_ast_verb_leaf_action_disagreement() -> None:
    occurrence, parse_result, stages, temporal = _direct_inputs()
    ast = parse_result.clause_ast
    group = ast.verb_groups[0]
    changed_ast = replace(
        ast,
        verb_groups=(replace(group, verb=StructuralAction.REPEAL),),
    )
    result = build_fi_2000_1021_candidate_account(
        occurrence,
        _with_clause_ast(parse_result, changed_ast),
        stages,
        temporal,
    )
    assert type(result) is FiCandidateAccountRejection
    assert "verb_leaf_action_disagreement" in result.message
    assert result.supplied_clause_ast is changed_ast
    assert result.rejected_ast_leaves[0].node is group.nodes[0]


def test_full_process_path_conserves_exception_ast_population_rejection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_parse = process_pipeline_module.parse_clause

    def inject_unlowered_exception_semantics(*args, **kwargs):
        result = original_parse(*args, **kwargs)
        ast = result.clause_ast
        group = ast.verb_groups[0]
        node = group.nodes[0]
        assert type(node) is RefAmend
        return replace(
            result,
            clause_ast=replace(
                ast,
                verb_groups=(
                    replace(group, nodes=(replace(node, is_exception=True),)),
                ),
            ),
        )

    monkeypatch.setattr(
        process_pipeline_module,
        "parse_clause",
        inject_unlowered_exception_semantics,
    )
    accounts: list = []
    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(draft_candidate_accounts_out=accounts),
    )
    assert len(accounts) == 1
    rejection = accounts[0]
    assert type(rejection) is FiCandidateAccountRejection
    assert rejection.code == "fi_pilot_clause_ast_population_rejected"
    assert "exception_semantics_not_carried_downstream" in rejection.message
    assert rejection.supplied_clause_ast is not None
    rejected_node = rejection.rejected_ast_leaves[0].node
    assert isinstance(rejected_node, RefAmend)
    assert rejected_node.is_exception


def test_full_process_path_rejects_duplicate_ast_population(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_parse = process_pipeline_module.parse_clause
    original_compile = process_pipeline_module.compile_amendment_ops
    captured_parse_results: list[ClauseParseResult] = []

    def capture_parse(*args, **kwargs):
        result = original_parse(*args, **kwargs)
        captured_parse_results.append(result)
        return result

    def inject_duplicate_after_real_compile(*args, **kwargs):
        result = original_compile(*args, **kwargs)
        assert len(captured_parse_results) == 1
        parse_result = captured_parse_results[0]
        ast = parse_result.clause_ast
        group = ast.verb_groups[0]
        node = group.nodes[0]
        parse_result.clause_ast = replace(
            ast,
            verb_groups=(replace(group, nodes=(node, node)),),
        )
        return result

    monkeypatch.setattr(process_pipeline_module, "parse_clause", capture_parse)
    monkeypatch.setattr(
        process_pipeline_module,
        "compile_amendment_ops",
        inject_duplicate_after_real_compile,
    )
    accounts: list = []
    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(draft_candidate_accounts_out=accounts),
    )
    assert len(accounts) == 1
    rejection = accounts[0]
    assert type(rejection) is FiCandidateAccountRejection
    assert rejection.code == "fi_pilot_clause_ast_population_rejected"
    assert rejection.prelowering_population is not None
    assert rejection.prelowering_population.coverage.total == 2
    assert rejection.prelowering_population.coverage.violation == 2
    assert (
        rejection.evidence_root
        == rejection.prelowering_population.recompute_population_root()
    )


@pytest.mark.parametrize(
    ("field_name", "malformed_value"),
    [
        ("target", None),
        ("anchor", object()),
    ],
)
def test_direct_join_conserves_malformed_ref_address(
    field_name: str,
    malformed_value: object,
) -> None:
    occurrence, parse_result, stages, temporal = _direct_inputs()
    node = parse_result.clause_ast.verb_groups[0].nodes[0]
    assert type(node) is RefAmend
    object.__setattr__(node, field_name, malformed_value)

    result = build_fi_2000_1021_candidate_account(
        occurrence,
        parse_result,
        stages,
        temporal,
    )
    assert type(result) is FiCandidateAccountRejection
    assert result.code == "fi_pilot_clause_ast_population_rejected"
    assert result.supplied_clause_ast is parse_result.clause_ast
    assert result.rejected_ast_leaves[0].node is node
    assert result.rejected_ast_leaves[0].reason_code == "malformed_ref_amend_leaf"


def test_direct_join_conserves_malformed_nested_parse_witness() -> None:
    occurrence, parse_result, stages, temporal = _direct_inputs()
    node = parse_result.clause_ast.verb_groups[0].nodes[0]
    assert type(node) is RefAmend
    witness = node.parse_witness
    assert type(witness) is ParseWitness
    object.__setattr__(witness, "resolution", object())

    result = build_fi_2000_1021_candidate_account(
        occurrence,
        parse_result,
        stages,
        temporal,
    )
    assert type(result) is FiCandidateAccountRejection
    assert result.code == "fi_pilot_clause_ast_population_rejected"
    assert result.supplied_clause_ast is parse_result.clause_ast
    assert result.rejected_ast_leaves[0].node is node
    assert result.rejected_ast_leaves[0].reason_code == "malformed_ref_amend_leaf"


@pytest.mark.parametrize("corruption", ["target", "parse_witness_resolution"])
def test_full_process_path_conserves_malformed_ref_leaf(
    monkeypatch: pytest.MonkeyPatch,
    corruption: str,
) -> None:
    original_parse = process_pipeline_module.parse_clause
    original_compile = process_pipeline_module.compile_amendment_ops
    captured_parse_results: list[ClauseParseResult] = []

    def capture_parse(*args, **kwargs):
        result = original_parse(*args, **kwargs)
        captured_parse_results.append(result)
        return result

    def corrupt_leaf_after_real_compile(*args, **kwargs):
        result = original_compile(*args, **kwargs)
        assert len(captured_parse_results) == 1
        parse_result = captured_parse_results[0]
        ast = parse_result.clause_ast
        group = ast.verb_groups[0]
        node = group.nodes[0]
        assert type(node) is RefAmend
        if corruption == "target":
            corrupted_node = replace(node)
            object.__setattr__(corrupted_node, "target", None)
        else:
            witness = node.parse_witness
            assert type(witness) is ParseWitness
            corrupted_witness = replace(witness)
            corrupted_node = replace(node, parse_witness=corrupted_witness)
            object.__setattr__(corrupted_witness, "resolution", object())
        parse_result.clause_ast = replace(
            ast,
            verb_groups=(replace(group, nodes=(corrupted_node,)),),
        )
        return result

    monkeypatch.setattr(process_pipeline_module, "parse_clause", capture_parse)
    monkeypatch.setattr(
        process_pipeline_module,
        "compile_amendment_ops",
        corrupt_leaf_after_real_compile,
    )
    accounts: list = []
    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(draft_candidate_accounts_out=accounts),
    )
    assert len(accounts) == 1
    rejection = accounts[0]
    assert type(rejection) is FiCandidateAccountRejection
    assert rejection.code == "fi_pilot_clause_ast_population_rejected"
    assert rejection.supplied_clause_ast is not None
    assert rejection.rejected_ast_leaves[0].reason_code == "malformed_ref_amend_leaf"


def test_direct_join_rejects_transplanted_clean_totality_row() -> None:
    occurrence, parse_result, stages, temporal = _direct_inputs()
    coverage = parse_result.parse_totality_coverage
    assert coverage is not None
    object.__setattr__(
        parse_result,
        "parse_totality_coverage",
        replace(
            coverage,
            source_hash="sha256:" + "0" * 64,
            selected=True,
            checked=True,
            coverage_status=ParseTotalityCoverageStatus.CHECKED_CLEAN,
        ),
    )
    result = build_fi_2000_1021_candidate_account(
        occurrence,
        parse_result,
        stages,
        temporal,
    )
    assert type(result) is FiCandidateAccountRejection
    assert "source_hash does not bind" in result.message


@pytest.mark.parametrize(
    ("mode", "sample_rate"),
    [
        (ParseTotalityMode.SAMPLED, 0),
        (ParseTotalityMode.OFF, 2),
    ],
)
def test_direct_join_rejects_tampered_totality_policy(
    mode: ParseTotalityMode,
    sample_rate: int,
) -> None:
    occurrence, parse_result, stages, temporal = _direct_inputs()
    policy = ParseTotalityPolicy(mode=mode)
    object.__setattr__(policy, "sample_rate", sample_rate)
    object.__setattr__(parse_result, "parse_totality_policy", policy)
    result = build_fi_2000_1021_candidate_account(
        occurrence,
        parse_result,
        stages,
        temporal,
    )
    assert type(result) is FiCandidateAccountRejection
    assert result.code == FI_DRAFT_PARSE_TOTALITY_UNCHECKED
    assert "requires PARSE_TOTALITY_FULL" in result.message


def test_direct_join_rejects_checked_clean_sampled_totality() -> None:
    occurrence, _parse_result, stages, temporal = _direct_inputs()
    sampled = parse_clause(
        occurrence.extraction.canonical_text.strip(),
        statute_id=FI_DRAFT_AMENDING_WORK_ID,
        totality_policy=ParseTotalityPolicy(
            mode=ParseTotalityMode.SAMPLED,
            sample_rate=1,
        ),
    )
    assert sampled.parse_totality_coverage is not None
    assert (
        sampled.parse_totality_coverage.coverage_status
        is ParseTotalityCoverageStatus.CHECKED_CLEAN
    )
    result = build_fi_2000_1021_candidate_account(
        occurrence,
        sampled,
        stages,
        temporal,
    )
    assert type(result) is FiCandidateAccountRejection
    assert result.code == FI_DRAFT_PARSE_TOTALITY_UNCHECKED
    assert "requires PARSE_TOTALITY_FULL" in result.message


def test_direct_join_uses_distinct_unchecked_full_totality_rejection() -> None:
    occurrence, parse_result, stages, temporal = _direct_inputs()
    coverage = parse_result.parse_totality_coverage
    assert coverage is not None
    object.__setattr__(coverage, "checked", False)
    result = build_fi_2000_1021_candidate_account(
        occurrence,
        parse_result,
        stages,
        temporal,
    )
    assert type(result) is FiCandidateAccountRejection
    assert result.code == FI_DRAFT_PARSE_TOTALITY_UNCHECKED


def test_direct_join_uses_distinct_temporal_authority_rejection() -> None:
    occurrence, parse_result, stages, temporal = _direct_inputs()
    unqualified = replace(
        temporal,
        effective_step="text_regex",
        fixed_entry_into_force_authority=None,
    )
    result = build_fi_2000_1021_candidate_account(
        occurrence,
        parse_result,
        stages,
        unqualified,
    )
    assert type(result) is FiCandidateAccountRejection
    assert result.code == FI_DRAFT_TEMPORAL_AUTHORITY_ESTIMATED
    assert "unqualified derivation step" in result.message


def test_direct_join_uses_distinct_missing_temporal_carrier_rejection() -> None:
    occurrence, parse_result, stages, temporal = _direct_inputs()
    object.__setattr__(
        temporal,
        "fixed_entry_into_force_authority",
        None,
    )
    result = build_fi_2000_1021_candidate_account(
        occurrence,
        parse_result,
        stages,
        temporal,
    )
    assert type(result) is FiCandidateAccountRejection
    assert result.code == FI_DRAFT_TEMPORAL_AUTHORITY_ESTIMATED
    assert "lost its source authority carrier" in result.message


def test_direct_join_rejects_payloadless_replace_materiality() -> None:
    occurrence, parse_result, stages, temporal = _direct_inputs()
    stages[0].value[0].muutos_ir = None
    result = build_fi_2000_1021_candidate_account(
        occurrence,
        parse_result,
        stages,
        temporal,
    )
    assert type(result) is FiCandidateAccountRejection
    assert result.code == "fi_pilot_candidate_join_rejected"
    assert "does not carry payload materiality" in result.message


def test_downstream_lo_mismatch_rejection_preserves_exact_prelowering_population(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    occurrence, parse_result, stages, temporal = _direct_inputs()
    prelowering_population = draft_candidate_account_module._prelowering_population(
        occurrence,
        parse_result,
    )
    assert type(prelowering_population) is FiPreloweringPopulation
    monkeypatch.setattr(
        draft_candidate_account_module,
        "_prelowering_population",
        lambda _occurrence, _parse_result: prelowering_population,
    )
    object.__setattr__(
        stages[0].value[0].op.lo,
        "witness_rule_id",
        "fi.tampered_witness",
    )
    result = build_fi_2000_1021_candidate_account(
        occurrence,
        parse_result,
        stages,
        temporal,
    )
    assert type(result) is FiCandidateAccountRejection
    assert "parser-owned fields" in result.message
    assert (
        result.evidence_root
        == prelowering_population.recompute_population_root()
    )
    assert result.prelowering_population is prelowering_population


def test_post_construction_candidate_or_root_tamper_fails_live_reconciliation() -> None:
    account, _state = _drive()
    object.__setattr__(account, "account_root", "sha256:" + "0" * 64)
    assert not account.supplied_account_reconciled

    account, _state = _drive()
    object.__setattr__(
        account.prelowering_population,
        "population_root",
        "sha256:" + "2" * 64,
    )
    assert not account.supplied_account_reconciled

    account, _state = _drive()
    object.__setattr__(
        account.prelowering_population.candidates[0],
        "precursor_id",
        "sha256:" + "3" * 64,
    )
    assert not account.supplied_account_reconciled

    account, _state = _drive()
    witness = account.prelowering_population.candidates[0].parse_witness
    object.__setattr__(witness, "resolution", object())
    assert not account.supplied_account_reconciled

    account, _state = _drive()
    object.__setattr__(
        account.selected_claim,
        "payload_materiality_commitment",
        "sha256:" + "1" * 64,
    )
    assert not account.supplied_account_reconciled

    account, _state = _drive()
    object.__setattr__(
        account.candidate_set.coverage,
        "candidate_set_kind",
        "legal_interpretations",
    )
    assert not account.supplied_account_reconciled

    account, _state = _drive()
    object.__setattr__(
        account.frontier_residuals[0].residual,
        "detail_hash",
        "sha256:" + "4" * 64,
    )
    assert not account.supplied_account_reconciled


def test_coherent_candidate_scope_relocation_is_rejected() -> None:
    account, _state = _drive()
    forged_coverage = replace(
        account.candidate_set.coverage,
        scope_id="forged:scope",
    )
    forged_set = replace(
        account.candidate_set,
        scope_id="forged:scope",
        coverage=forged_coverage,
    )
    forged_claim = replace(
        account.selected_claim,
        candidate_set_hash=forged_set.candidate_set_hash,
    )
    with pytest.raises(ValueError, match="exact bounded compiler population"):
        replace(
            account,
            candidate_set=forged_set,
            selected_claim=forged_claim,
        )


def test_coherent_frontier_residual_replacement_is_rejected() -> None:
    account, _state = _drive()
    original = account.frontier_residuals[0]
    forged_residual = PromotionResidual(
        code=original.residual.code,
        blocking=True,
        subject_id="sha256:" + "5" * 64,
        detail_hash=original.residual.detail_hash,
    )
    forged_owned = FiOwnedFrontierResidual(
        residual=forged_residual,
        owner_phase=original.owner_phase,
    )
    with pytest.raises(
        ValueError,
        match="residual identities differ from live derivation",
    ):
        replace(
            account,
            frontier_residuals=(
                forged_owned,
                *account.frontier_residuals[1:],
            ),
        )


def test_coherently_rebuilt_nonzero_migration_is_rejected() -> None:
    account, _state = _drive()
    migration = account.identity_migration
    object.__setattr__(migration, "prior_persisted_population_count", 1)
    object.__setattr__(
        migration,
        "crosswalk_rows",
        (
            (
                migration.candidate_identity_crosswalk.candidate_id_before,
                migration.candidate_identity_crosswalk.candidate_id_after,
            ),
        ),
    )
    with pytest.raises(ValueError, match="zero-population migration"):
        migration.recompute_migration_root()
    with pytest.raises(ValueError, match="zero-population migration"):
        replace(account, identity_migration=migration)


def test_payload_change_preserves_ast_precursor_but_fails_pinned_candidate_id() -> None:
    occurrence, parse_result, stages, temporal = _direct_inputs()
    baseline = build_fi_2000_1021_candidate_account(
        occurrence,
        parse_result,
        stages,
        temporal,
    )
    assert type(baseline) is FiCandidateAccount

    changed_op = stages[0].value[0]
    payload = changed_op.muutos_ir
    assert payload is not None
    changed_children = list(payload.children)
    changed_children[1] = replace(
        changed_children[1],
        text=changed_children[1].text + " [identity falsifier]",
    )
    changed_payload = replace(payload, children=tuple(changed_children))
    changed_op.muutos_ir = changed_payload
    changed_op.intent = replace(changed_op.intent, payload=changed_payload)

    changed = build_fi_2000_1021_candidate_account(
        occurrence,
        parse_result,
        stages,
        temporal,
    )
    assert type(changed) is FiCandidateAccountRejection
    assert "pinned v3 semantic identity" in changed.message
    assert changed.prelowering_population is not None
    assert (
        changed.prelowering_population.candidates[0].precursor_id
        == baseline.prelowering_population.candidates[0].precursor_id
    )


def test_candidate_identity_crosswalk_rejects_nonnull_dependency() -> None:
    with pytest.raises(
        ValueError,
        match="applies only to exact null target_version_dependency",
    ):
        draft_candidate_account_module._candidate_identity_v3_to_v4(
            {
                "legal_operation": {
                    "target_version_dependency": {
                        "source_statute_id": "2000/1021",
                    },
                },
            }
        )


def test_candidate_identity_crosswalk_rejects_nonnull_text_split() -> None:
    with pytest.raises(
        ValueError,
        match="applies only to exact null target_version_dependency, text_split",
    ):
        draft_candidate_account_module._candidate_identity_v3_to_v4(
            {
                "legal_operation": {
                    "target_version_dependency": None,
                    "text_split": {"source_rule_id": "forged"},
                },
            }
        )


def test_candidate_identity_crosswalk_recompute_rejects_rule_tampering() -> None:
    account, _state = _drive()
    crosswalk = account.identity_migration.candidate_identity_crosswalk
    object.__setattr__(crosswalk, "rule_id", "fi.pilot.candidate_identity.forged")
    with pytest.raises(ValueError, match="not the pinned v3→v4 schema row"):
        crosswalk.recompute_crosswalk_root()


def test_candidate_sink_is_observation_only_and_preserves_canonical_stage_sink() -> None:
    accounts: list = []
    stages: list = []
    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(
            draft_candidate_accounts_out=accounts,
            canonical_op_stages=stages,
        ),
    )
    assert len(accounts) == 1
    assert len(stages) == 1
    assert stages[0].authority.effect_execution_authorization is False
    assert stages[0].value[0].resolved_action_type.value == "REPLACE"


def test_non_pilot_amendment_cannot_emit_a_pilot_candidate_account() -> None:
    request = _request()
    request = ProcessAmendmentRequest(
        amendment_id="1995/2",
        state=request.state,
        ctx=request.ctx,
        replay_mode=request.replay_mode,
        parent_id=request.parent_id,
        corpus=request.corpus,
    )
    accounts: list = []
    process_muutoslaki(
        request,
        ProcessAmendmentSinks(draft_candidate_accounts_out=accounts),
    )
    assert accounts == []


def test_production_path_rejects_multiple_canonical_stages(monkeypatch) -> None:
    original = process_pipeline_module.compile_amendment_ops

    def duplicate_stage(*args, **kwargs):
        result = original(*args, **kwargs)
        stage_sink = kwargs.get("canonical_op_stage_out")
        assert isinstance(stage_sink, list)
        assert len(stage_sink) == 1
        stage_sink.append(stage_sink[0])
        return result

    monkeypatch.setattr(
        process_pipeline_module,
        "compile_amendment_ops",
        duplicate_stage,
    )
    accounts: list = []
    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(draft_candidate_accounts_out=accounts),
    )
    assert len(accounts) == 1
    rejection = accounts[0]
    assert type(rejection) is FiCandidateAccountRejection
    assert rejection.code == "fi_pilot_candidate_join_rejected"
    assert "exactly one stage, got 2" in rejection.message


def test_production_candidate_capture_uses_full_occurrence_totality(monkeypatch) -> None:
    original = process_pipeline_module.parse_clause
    observed_statute_ids: list[str] = []
    observed_policies: list[ParseTotalityPolicy] = []
    observed_statuses: list[ParseTotalityCoverageStatus] = []

    def observe_policy(
        text: str,
        *,
        statute_id: str,
        totality_policy: ParseTotalityPolicy,
    ) -> ClauseParseResult:
        result = original(
            text,
            statute_id=statute_id,
            totality_policy=totality_policy,
        )
        observed_statute_ids.append(statute_id)
        observed_policies.append(totality_policy)
        coverage = result.parse_totality_coverage
        assert coverage is not None
        observed_statuses.append(coverage.coverage_status)
        return result

    monkeypatch.setattr(
        process_pipeline_module,
        "parse_clause",
        observe_policy,
    )
    account, _result = _drive()
    assert observed_statute_ids == [FI_DRAFT_AMENDING_WORK_ID]
    assert observed_policies == [PARSE_TOTALITY_FULL]
    assert observed_statuses == [ParseTotalityCoverageStatus.CHECKED_CLEAN]
    assert FI_DRAFT_PARSE_TOTALITY_UNCHECKED not in {
        item.code for item in account.candidate_set.all_residuals
    }
