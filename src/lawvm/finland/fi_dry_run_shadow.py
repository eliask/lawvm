"""Process-local dry-run verification for the pinned FI pilot.

The production verifier resolves one exact caller-declared runner/apply profile
before execution, consumes the process-private scheduled operation, and binds
the caller-owned context and selection to its detached prefix.  It independently
reconstructs the one supported operation's expected state from immutable
closed-operation bytes, requires two distinct unpublished ``ReplayState`` runs
to produce it, and checks both complete results through the maintained FI/core
transition-account seam.

AGENTS.md §2.6a lifecycle: stop at this pinned single-operation, all-write,
no-migration/no-noop profile and add no public proof/authority schema.  Bank
only the process-local dry-run claim.  Delete the internal repeated-shadow
carrier when the maintained runner can return the same verified terminal
directly; replace this FI-local verifier only after a portable checker owns the
closed transition vocabulary.  Stop if either step needs a generic runner
registry or a second replay compiler.
"""

import json
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar, Literal, TypeAlias, cast

if TYPE_CHECKING:
    from lawvm.finland.fi_transition_reconstruction import (
        FiTransitionReconstructionVerificationResultRC0,
    )

from lawvm.core.compile_result import StrictProfile
from lawvm.core.filter_result import FilterResult, RejectedItem
from lawvm.core.ir import IRNode
from lawvm.core.promotion_chain_carriers.execution_subject import (
    ExecutionSubjectDescriptor,
    ExecutionSubjectMember,
    SubjectKind,
)
from lawvm.core.promotion_chain_carriers.commitments import (
    PinnedStateCheckpointV2,
    TransitionContextDescriptorV2,
)
from lawvm.core.promotion_chain_carriers.dossier import PromotionDossier
from lawvm.core.promotion_chain_carriers.evidence import (
    AdjudicationDecision,
    AuthorizationAssessment,
    DryRunTransitionProof,
)
from lawvm.core.promotion_chain_carriers.types import (
    AdjudicationStatus,
    AssessmentStatus,
    DeterminismStatus,
    DryRunStatus,
    PromotionResidualDisposition,
    ProofCheckStatus,
    ResidualDispositionStatus,
)
from lawvm.core.mutation_boundary_proof import (
    PER_OP_MUTATION_BOUNDARY_VERIFIER_RECIPE_ID,
)
from lawvm.core.promotion_chain_carriers.hashing import content_address, is_content_hash
from lawvm.core.provenance_graph import ArtifactRef
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
)
from lawvm.core.promotion_chain_carriers.transition_account import (
    ClosedOperationSubjectRecord,
    ResolverBindingAccountRecord,
    TransitionAccountLeafKind,
    _TransitionAccountRC0,
    capture_finding_account_projection,
)
from lawvm.core.promotion_chain_carriers.transition_account_reconstruction import (
    TransitionAccountReconstructionStatusRC0,
)
from lawvm.core.promotion_chain_carriers.transition_account_validation import (
    AccountLocalResolverEvidence,
    AccountLocalSubjectPopulation,
    TransitionAccountPreflightRejection,
    TransitionAccountPreflightRejectionCode,
    TransitionAccountPreflightResult,
    TransitionAccountValidationResultRC0,
    TransitionAccountValidationStatusRC0,
    TransitionSelectionCoordinates,
)
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.stage_result import CoverageCertificate
from lawvm.core.tree_ops import replace_at_required, resolve_required
from lawvm.finland.fi_section_apply_capture import (
    FiSectionApplyCaptureRejected,
    FiSectionApplyExecutionInput,
)
from lawvm.finland.fi_substitutions_occurrence import (
    FI_DRAFT_AMENDING_WORK_ID,
    FI_DRAFT_TARGET_WORK_ID,
)
from lawvm.finland.fi_validation_traversal import (
    deduplicate_nested_validation,
)
from lawvm.finland.fi_candidate_apply_join import (
    FI_DRAFT_CANDIDATE_RESOLUTION_RULE_ID,
    FiCandidateApplyJoin,
)
from lawvm.finland.fi_candidate_account import (
    _temporal_authority_projection,
)
from lawvm.finland.fi_dry_run_admission_assessment import (
    FI_DRAFT_PROMOTION_POLICY_ID,
    FI_DRAFT_PROMOTION_POLICY_PROFILE_FINGERPRINT,
    FI_DRAFT_PROMOTION_PROFILE_ID,
    FiPromotionAssessmentPolicy,
    validate_fi_draft_authorization_assessment,
)
from lawvm.finland.execution_subject_adapter import (
    FI_EXECUTION_SUBJECT_ADAPTER_VERSION,
    FI_EXECUTION_SUBJECT_READ_SET_MANIFEST_ID,
    FI_PROMOTION_MUTATION_BOUNDARY_STRIP_ROOT_PREFIX,
)
from lawvm.finland.promotion_shadow_batch import (
    FiPromotionShadowApplyBinding,
    FiPromotionShadowRequest,
    FiPromotionShadowResult,
    FiPromotionShadowExecuted,
    FiPromotionShadowDisposition,
    FiPromotionShadowRejected,
    run_fi_promotion_shadow_batch,
    validate_fi_promotion_shadow_candidate,
)
from lawvm.finland.promotion_apply_batch import (
    FiPromotionApplyBatchClosed,
    FiPromotionBatchAtomicStatus,
    FiTransitionAccountPreflightChecked,
    finalize_fi_promotion_transition_preflight,
)
from lawvm.finland.promotion_occupancy import (
    FiPreApplyOccupancyAssessment,
    FiPreApplyOccupancyAssessed,
    FiPreApplyOccupancyAssessmentStatus,
    FiPromotionApplySequencer,
    FiPromotionPreApplyOccupancyInput,
    assess_fi_promotion_preapply_occupancy_at_apply_boundary,
)
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes, nfc

_CLOSED_PROJECTION_DOMAIN = "fi.pilot.closed_projection_denotation_input.v1"
_RUNNER_PROFILE_MANIFEST_DOMAIN = "fi.pilot.runner_profile_manifest.v0"
_APPLY_PROFILE_MANIFEST_DOMAIN = "fi.pilot.apply_profile_manifest.v0"
_CHECKED_REPEATABILITY_EVIDENCE_DOMAIN = (
    "lawvm.fi.checked_transition_repeatability.rc0"
)
_CHECKED_REPEATABILITY_EVIDENCE_SCHEMA = (
    "lawvm.fi.checked_transition_repeatability.rc0"
)
_CHECKED_REPEATABILITY_VERIFIER_PROTOCOL = (
    "lawvm.fi.pilot.repeated-shadow-verifier.rc0"
)
_CHECKED_REPEATABILITY_LIMITATIONS = (
    "INDEPENDENT_LEGAL_INTERPRETATION_UNPROVEN",
    "PORTABLE_RELIANCE_UNPROVEN",
    "RUNNER_PROVENANCE_UNPROVEN",
    "FULL_RUNNER_EQUIVALENCE_UNPROVEN",
)
_FI_DRAFT_TEMPORAL_SELECTION_PROOF_DOMAIN = (
    "lawvm.fi.pilot.temporal_selection_proof.v1"
)
FI_DRAFT_TEMPORAL_SELECTION_PROOF_RULE_ID = (
    "fi.2000_1021.source_qualified_effective_checkpoint_join.v1"
)
_FI_DRAFT_RUNTIME_STATUTE_ID = "283/1995"

# Maintained semantic declarations for the narrow process-local verifier.
# The closed resolver below maps this exact pair to the invoked local runner.
# The named entrypoints still do not attest source bytes, binaries, portable
# callable identity, or full-runner equivalence.
FI_DRAFT_DETERMINISTIC_RUNNER_REF = ArtifactRef(
    artifact_type="deterministic_runner",
    artifact_id="lawvm.fi.pilot.repeated-shadow-profile.v0",
    content_hash=content_address(
        _RUNNER_PROFILE_MANIFEST_DOMAIN,
        {
            "entrypoint": (
                "lawvm.finland.fi_dry_run_shadow:"
                "_run_fi_draft_repeated_shadow"
            ),
            "executor_entrypoint": (
                "lawvm.finland.promotion_shadow_batch:"
                "run_fi_promotion_shadow_batch"
            ),
            "execution_count": 2,
            "requires_distinct_state_graphs": True,
            "source_byte_attestation": False,
        },
    ),
)
FI_DRAFT_APPLY_CODE_REF = ArtifactRef(
    artifact_type="apply_code",
    artifact_id="lawvm.fi.promotion-shadow-apply-profile.v0",
    content_hash=content_address(
        _APPLY_PROFILE_MANIFEST_DOMAIN,
        {
            "entrypoint": (
                "lawvm.finland.apply_resolved_op:"
                "apply_resolved_op_with_audit"
            ),
            "batch_finalizer": (
                "lawvm.finland.promotion_apply_batch:"
                "finalize_fi_promotion_apply_batch"
            ),
            "profile": "all_write_no_migration_no_noop",
            "source_byte_attestation": False,
        },
    ),
)

_EXPECTED_TOP_LEVEL_KEYS = frozenset(
    {
        "applicability",
        "elaboration_bundle",
        "execution_action",
        "execution_provenance",
        "mutation_boundary_binding",
        "operation_identity",
        "projection_schema",
        "resolved_relocation",
        "resolved_target",
        "routing_intent",
        "scope_confidence",
        "source_execution_slice",
    }
)
_EXPECTED_BUNDLE_KEYS = frozenset(
    {
        "assigned_subsection_ir",
        "cross_ir",
        "payload_completeness",
        "payload_materiality_kind",
        "primary_ir",
        "selected_slot_ir",
        "sparse_slot_bindings",
    }
)
_IR_KEYS = frozenset({"attrs", "children", "kind", "label", "text"})
_LEGAL_TARGET_PATH = (("section", "2"),)
_RESOLVER_TARGET_PATH = (("hcontainer", ""), ("section", "2"))
_TAIL_POLICY = "replace_if_target_scope_requires"
_COMPLETENESS_KIND = "complete"


class FiRepeatedShadowRejectionCode(StrEnum):
    OUT_OF_SCOPE = "out_of_scope"
    INPUT_MISMATCH = "input_mismatch"
    RECONSTRUCTION_REJECTED = "reconstruction_rejected"
    EXECUTION_DISAGREEMENT = "execution_disagreement"
    SHADOW_NOT_CANDIDATE = "shadow_not_candidate"
    RECONSTRUCTED_ROOT_MISMATCH = "reconstructed_root_mismatch"


@dataclass(frozen=True, slots=True)
class FiRepeatedShadowRejected:
    code: FiRepeatedShadowRejectionCode
    diagnostic: str
    first_result: FiPromotionShadowResult | None = None
    second_result: FiPromotionShadowResult | None = None
    upstream_join_result: (
        FiCandidateApplyJoin | FiSectionApplyCaptureRejected | None
    ) = None

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    proves_dry_run_transition: ClassVar[bool] = False
    proves_independent_verification: ClassVar[bool] = False
    proves_atomic_commit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.code) is not FiRepeatedShadowRejectionCode:
            raise TypeError("code must be a registered repeated-shadow rejection")
        diagnostic = nfc(self.diagnostic.strip())[:400]
        if not diagnostic or diagnostic != self.diagnostic:
            raise ValueError("diagnostic must be bounded canonical NFC text")
        for result in (self.first_result, self.second_result):
            if result is not None and type(result) not in {
                FiPromotionShadowExecuted,
                FiPromotionShadowRejected,
            }:
                raise TypeError("shadow results must use the exact closed result union")
        if self.upstream_join_result is not None and type(
            self.upstream_join_result
        ) not in {
            FiCandidateApplyJoin,
            FiSectionApplyCaptureRejected,
        }:
            raise TypeError("upstream_join_result has the wrong exact result type")


@dataclass(frozen=True, slots=True)
class _FiDenotationDerivation:
    closed_operation_commitment: str
    target_before_snapshot: ImmutableIRStateSnapshot
    reconstructed_payload_snapshot: ImmutableIRStateSnapshot
    reconstructed_candidate_snapshot: ImmutableIRStateSnapshot


@dataclass(frozen=True, slots=True)
class _FiReconstructionValidation:
    candidate_root: str
    execution_subject_root: str
    resolver_binding_account_leaf_hash: str


@dataclass(frozen=True, slots=True)
class FiClosedProjectionReconstruction:
    """Expected state derived without a ``ResolvedOp`` or FI apply helper."""

    closed_operation_canonical_json: str
    prefix_snapshot: ImmutableIRStateSnapshot
    execution_subject_member: ExecutionSubjectMember
    resolver_record: ResolverBindingAccountRecord
    target_path: tuple[tuple[str, str], ...]
    closed_operation_commitment: str
    target_before_snapshot: ImmutableIRStateSnapshot
    reconstructed_payload_snapshot: ImmutableIRStateSnapshot
    reconstructed_candidate_snapshot: ImmutableIRStateSnapshot

    reconstruction_status: ClassVar[str] = "RECONSTRUCTED_EVIDENCE_ONLY"
    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    proves_closed_projection_denotation_reconstruction: ClassVar[bool] = True
    proves_dry_run_transition: ClassVar[bool] = False
    proves_independent_legal_verification: ClassVar[bool] = False
    proves_legal_interpretation_exhaustiveness: ClassVar[bool] = False
    proves_policy_admission: ClassVar[bool] = False
    proves_atomic_commit: ClassVar[bool] = False
    proves_timeline_or_pit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        self.recompute_validation()

    @property
    def prefix_snapshot_root(self) -> str:
        return self.prefix_snapshot.snapshot_root

    @deduplicate_nested_validation
    def recompute_validation(self) -> _FiReconstructionValidation:
        """Live-recompute every claimed edge from retained immutable inputs."""

        if type(self.closed_operation_canonical_json) is not str:
            raise TypeError("closed_operation_canonical_json must be exactly str")
        if type(self.prefix_snapshot) is not ImmutableIRStateSnapshot:
            raise TypeError("prefix_snapshot must be exactly ImmutableIRStateSnapshot")
        if self.prefix_snapshot.snapshot_root != self.prefix_snapshot.recompute_root():
            raise ValueError("prefix_snapshot carries a stale snapshot root")
        member = self.execution_subject_member
        if type(member) is not ExecutionSubjectMember:
            raise TypeError("execution_subject_member must be exactly ExecutionSubjectMember")
        if member.recompute_leaf_hash() != member.member_leaf_hash:
            raise ValueError("execution_subject_member carries a stale leaf hash")
        resolver_record = self.resolver_record
        if type(resolver_record) is not ResolverBindingAccountRecord:
            raise TypeError("resolver_record must be exactly ResolverBindingAccountRecord")
        if (
            resolver_record.recompute_leaf_hash()
            != resolver_record.resolver_binding_account_leaf_hash
            or resolver_record.member_ordinal != member.member_ordinal
            or resolver_record.subject_leaf_hash != member.member_leaf_hash
            or resolver_record.binding.binding_id != member.resolver_binding_id
        ):
            raise ValueError(
                "resolver_record is stale or differs from the execution-subject member"
            )
        member_projection = (member.to_canonical_dict())["closed_executable_operation"]
        if (
            canonical_json_bytes(member_projection).decode("utf-8")
            != self.closed_operation_canonical_json
        ):
            raise ValueError(
                "reconstruction bytes differ from the bound execution-subject member"
            )
        if self.target_path != _RESOLVER_TARGET_PATH:
            raise ValueError("reconstruction is scoped only to the exact pilot target")
        derived = _derive_closed_projection_denotation(
            canonical=self.closed_operation_canonical_json,
            prefix_snapshot=self.prefix_snapshot,
            target_path=self.target_path,
        )
        if (
            self.closed_operation_commitment
            != derived.closed_operation_commitment
            or self.target_before_snapshot != derived.target_before_snapshot
            or self.reconstructed_payload_snapshot
            != derived.reconstructed_payload_snapshot
            or self.reconstructed_candidate_snapshot
            != derived.reconstructed_candidate_snapshot
        ):
            raise ValueError(
                "reconstruction fields differ from the live closed-projection derivation"
            )
        for field_name, snapshot in (
            ("target_before_snapshot", self.target_before_snapshot),
            ("reconstructed_payload_snapshot", self.reconstructed_payload_snapshot),
            ("reconstructed_candidate_snapshot", self.reconstructed_candidate_snapshot),
        ):
            if type(snapshot) is not ImmutableIRStateSnapshot:
                raise TypeError(f"{field_name} must be exactly ImmutableIRStateSnapshot")
            if snapshot.snapshot_root != snapshot.recompute_root():
                raise ValueError(f"{field_name} carries a stale snapshot root")
        subject = ExecutionSubjectDescriptor(
            kind=SubjectKind.SINGLE,
            members=(member,),
        )
        return _FiReconstructionValidation(
            candidate_root=derived.reconstructed_candidate_snapshot.snapshot_root,
            execution_subject_root=subject.execution_subject_root,
            resolver_binding_account_leaf_hash=(
                resolver_record.resolver_binding_account_leaf_hash
            ),
        )


@dataclass(frozen=True, slots=True)
class FiRepeatedShadowAgreed:
    """Two shadow results equal one independently reconstructed denotation."""

    first_result: FiPromotionShadowExecuted
    second_result: FiPromotionShadowExecuted
    prefix_snapshot_root: str
    upstream_join: FiCandidateApplyJoin
    authorization_assessment: AuthorizationAssessment
    assessment_policy: FiPromotionAssessmentPolicy | None
    reconstruction: FiClosedProjectionReconstruction
    expected_preapply_occupancy: FiPreApplyOccupancyAssessment

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    agreement_status: ClassVar[str] = "MATCHED_WITH_OPEN_PREREQUISITES"
    proves_successful_result_repeatability: ClassVar[bool] = True
    proves_closed_projection_denotation_reconstruction: ClassVar[bool] = True
    proves_dry_run_transition: ClassVar[bool] = False
    proves_independent_verification: ClassVar[bool] = False
    proves_atomic_commit: ClassVar[bool] = False
    proves_full_runner_equivalence: ClassVar[bool] = False

    def __post_init__(self) -> None:
        self.recompute_validation()

    @deduplicate_nested_validation
    def recompute_validation(self) -> None:
        """Re-run every agreement check live before a later seam consumes it."""

        if (
            type(self.first_result) is not FiPromotionShadowExecuted
            or type(self.second_result) is not FiPromotionShadowExecuted
        ):
            raise TypeError("agreement requires exact executed shadow results")
        if self.first_result is self.second_result:
            raise ValueError("agreement requires two distinct execution results")
        if self.first_result != self.second_result:
            raise ValueError("repeated shadow results differ")
        if type(self.reconstruction) is not FiClosedProjectionReconstruction:
            raise TypeError(
                "reconstruction must be exactly FiPilotClosedProjectionReconstruction"
            )
        if type(self.expected_preapply_occupancy) is not FiPreApplyOccupancyAssessed:
            raise TypeError(
                "pilot expectation must be exactly FiPreApplyOccupancyAssessed"
            )
        if type(self.upstream_join) is not FiCandidateApplyJoin:
            raise TypeError("upstream_join must be exactly FiPilotCandidateApplyJoin")
        self.upstream_join.recompute_validation()
        validate_fi_draft_authorization_assessment(
            self.upstream_join.qualification,
            self.assessment_policy,
            self.authorization_assessment,
        )
        if (
            self.authorization_assessment.candidate_claim_id
            != self.upstream_join.member.candidate_claim.candidate_claim_id
        ):
            raise ValueError(
                "authorization assessment binds another execution-subject claim"
            )
        validation = self.reconstruction.recompute_validation()
        if (
            self.upstream_join.member
            != self.reconstruction.execution_subject_member
            or self.upstream_join.resolver_record
            != self.reconstruction.resolver_record
            or self.upstream_join.capture.prefix_state.snapshot_root
            != self.reconstruction.prefix_snapshot_root
        ):
            raise ValueError(
                "agreement execution subject or reconstruction differs from its "
                "qualification-bound join"
            )
        candidate = self.first_result.candidate_snapshot
        if candidate is None:
            raise ValueError("agreement requires a complete first candidate snapshot")
        if (
            not is_content_hash(self.prefix_snapshot_root)
            or self.first_result.disposition
            is not FiPromotionShadowDisposition.RESOLVED_OP_CANDIDATE_COMPLETE
            or self.second_result.disposition
            is not FiPromotionShadowDisposition.RESOLVED_OP_CANDIDATE_COMPLETE
            or self.first_result.candidate_snapshot is None
            or self.second_result.candidate_snapshot is None
            or self.first_result.starting_snapshot.snapshot_root
            != self.prefix_snapshot_root
            or self.second_result.starting_snapshot.snapshot_root
            != self.prefix_snapshot_root
            or self.reconstruction.prefix_snapshot_root
            != self.prefix_snapshot_root
            or candidate.snapshot_root != validation.candidate_root
        ):
            raise ValueError(
                "agreement requires two complete candidates equal to the "
                "independently reconstructed state"
            )
        for result in (self.first_result, self.second_result):
            validate_fi_promotion_shadow_candidate(result)
            candidate_snapshot = result.candidate_snapshot
            batch = result.batch_result
            if candidate_snapshot is None or type(batch) is not FiPromotionApplyBatchClosed:
                raise ValueError("agreement requires exact closed shadow batches")
            if len(batch.ordered_occurrences) != 1:
                raise ValueError("the exact pilot agreement requires one batch occurrence")
            occurrence = batch.ordered_occurrences[0]
            occurrence_after = occurrence.after_state
            audit = occurrence.apply_audit
            landed = occurrence.landed_write_evidence
            if (
                batch.atomic_status
                is not FiPromotionBatchAtomicStatus.NOT_APPLICABLE
                or result.starting_snapshot.recompute_root()
                != result.starting_snapshot.snapshot_root
                or candidate_snapshot.recompute_root()
                != candidate_snapshot.snapshot_root
                or batch.batch_before.recompute_root()
                != batch.batch_before.snapshot_root
                or batch.batch_after.recompute_root()
                != batch.batch_after.snapshot_root
                or batch.batch_before != result.starting_snapshot
                or batch.batch_after != candidate_snapshot
                or batch.execution_subject_root != validation.execution_subject_root
                or occurrence.execution_subject_root
                != validation.execution_subject_root
                or occurrence.member_ordinal != 0
                or occurrence.apply_sequence_ordinal != 0
                or self.reconstruction.execution_subject_member.member_ordinal != 0
                or occurrence.subject_leaf_hash
                != self.reconstruction.execution_subject_member.member_leaf_hash
                or occurrence.resolver_binding_account_leaf_hash
                != validation.resolver_binding_account_leaf_hash
                or occurrence.assessment.execution_subject_root
                != validation.execution_subject_root
                or occurrence.assessment.subject_leaf_hash
                != self.reconstruction.execution_subject_member.member_leaf_hash
                or occurrence.assessment.resolver_binding_account_leaf_hash
                != validation.resolver_binding_account_leaf_hash
                or occurrence.assessment != self.expected_preapply_occupancy
                or type(occurrence.assessment)
                is not FiPreApplyOccupancyAssessed
                or occurrence.assessment.assessment_status
                is not FiPreApplyOccupancyAssessmentStatus.COMPATIBLE
                or occurrence.state_identity_changed is not True
                or occurrence.before_state != batch.batch_before
                or occurrence_after is None
                or occurrence_after.recompute_root()
                != occurrence_after.snapshot_root
                or occurrence_after != batch.batch_after
                or audit is None
                or audit.op_id
                != self.reconstruction.execution_subject_member.operation_id()
                or landed is None
                or landed.receipt.op_id != audit.op_id
                or landed.audit.op_id != audit.op_id
            ):
                raise ValueError(
                    "shadow batch identity, snapshots, or execution subject are stale "
                    "or differ from the reconstructed operation"
                )


_FiRepeatedShadowExecutionResult: TypeAlias = (
    FiRepeatedShadowAgreed | FiRepeatedShadowRejected
)


@dataclass(frozen=True, slots=True)
class _FiTransitionInputs:
    execution_subject: ExecutionSubjectDescriptor
    occurrence_population: AccountLocalSubjectPopulation
    resolver_evidence: AccountLocalResolverEvidence


def _fi_draft_transition_inputs(
    join: FiCandidateApplyJoin,
) -> _FiTransitionInputs:
    if type(join) is not FiCandidateApplyJoin:
        raise TypeError("join must be exactly FiPilotCandidateApplyJoin")
    join.recompute_validation()
    member = join.member
    subject = ExecutionSubjectDescriptor(
        kind=SubjectKind.SINGLE,
        members=(member,),
    )
    population = AccountLocalSubjectPopulation(
        dispositions=FilterResult(
            accepted_items=(
                ClosedOperationSubjectRecord(
                    member_ordinal=member.member_ordinal,
                    member_leaf_hash=member.member_leaf_hash,
                    candidate_claim_id=member.candidate_claim.candidate_claim_id,
                    candidate_id=member.candidate_claim.candidate_id(),
                    op_id_trace=member.operation_id(),
                    resolver_binding_id=member.resolver_binding_id,
                ),
            )
        ),
        pending_residual_mirrors=(),
        coverage=CoverageCertificate(
            unit="account_local_execution_subject_members",
            total=1,
            owned=1,
        ),
    )
    return _FiTransitionInputs(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=AccountLocalResolverEvidence(
            resolver_bindings=(join.resolver_record,)
        ),
    )


def _predict_fi_draft_preapply_occupancy(
    *,
    observed_input: FiSectionApplyExecutionInput,
    join: FiCandidateApplyJoin,
) -> FiPreApplyOccupancyAssessment:
    """Classify the exact single-member initial slot before either shadow run."""

    inputs = _fi_draft_transition_inputs(join)
    dispositions = inputs.occurrence_population.dispositions
    if (
        inputs.execution_subject.kind is not SubjectKind.SINGLE
        or len(inputs.execution_subject.members) != 1
        or len(dispositions.accepted_items) != 1
        or dispositions.rejected_items
        or dispositions.pending_items
        or inputs.occurrence_population.pending_residual_mirrors
        or not observed_input.resolved_op.replay_requires_apply_pass
    ):
        raise ValueError(
            "pilot pre-run occupancy prediction requires one accepted all-write "
            "member with no rejected, pending, or no-op lane"
        )
    sequencer = FiPromotionApplySequencer(inputs.execution_subject)
    prediction_input = FiPromotionPreApplyOccupancyInput(
        member=join.member,
        resolver_record=join.resolver_record,
        sequencer=sequencer,
    )
    return assess_fi_promotion_preapply_occupancy_at_apply_boundary(
        ReplayState(
            ir=observed_input.capture.prefix_state.to_ir_node(),
            revision=observed_input.capture.prefix_revision,
        ),
        observed_input.resolved_op,
        prediction_input,
    )


def _build_fi_draft_shadow_request(
    *,
    observed_input: FiSectionApplyExecutionInput,
    join: FiCandidateApplyJoin,
    starting_snapshot: ImmutableIRStateSnapshot,
    context: StatuteContext,
    amendment_id: str,
    replay_mode: Literal["official_consolidation", "legal_pit"],
    strict_profile: StrictProfile | None,
    expected_preapply_occupancy: FiPreApplyOccupancyAssessment,
) -> FiPromotionShadowRequest:
    """Build the one maintained FI pilot request from exact typed owners."""

    if type(observed_input) is not FiSectionApplyExecutionInput:
        raise TypeError("observed_input must be the exact process-private carrier")
    if type(join) is not FiCandidateApplyJoin:
        raise TypeError("join must be exactly FiPilotCandidateApplyJoin")
    if type(starting_snapshot) is not ImmutableIRStateSnapshot:
        raise TypeError("starting_snapshot must be exactly ImmutableIRStateSnapshot")
    if starting_snapshot.recompute_root() != starting_snapshot.snapshot_root:
        raise ValueError("starting_snapshot carries a stale state root")
    if observed_input.capture != join.capture:
        raise ValueError("candidate/apply join does not own the observed capture")
    if (
        observed_input.atomic_subsection_wave_authorization_present
        or observed_input.atomic_subsection_wave_block_present
    ):
        raise ValueError(
            "the pilot shadow executor does not model atomic subsection wave inputs"
        )
    transition_inputs = _fi_draft_transition_inputs(join)
    return FiPromotionShadowRequest(
        execution_subject=transition_inputs.execution_subject,
        occurrence_population=transition_inputs.occurrence_population,
        resolver_evidence=transition_inputs.resolver_evidence,
        ordered_bindings=(
            FiPromotionShadowApplyBinding(
                member=join.member,
                resolver_record=join.resolver_record,
                resolved_op=observed_input.resolved_op,
            ),
        ),
        starting_state=ReplayState(
            ir=starting_snapshot.to_ir_node(),
            revision=observed_input.capture.prefix_revision,
        ),
        context=context,
        amendment_id=amendment_id,
        replay_mode=replay_mode,
        strict_profile=strict_profile,
        path_hint=observed_input.path_hint,
        standalone_section_targets=observed_input.standalone_section_targets,
        migration_history_seed=observed_input.migration_history_seed,
        replay_history_seed=observed_input.replay_history_seed,
        expected_preapply_occupancy=expected_preapply_occupancy,
    )


def _draft_transition_preflight_rejected(
    code: TransitionAccountPreflightRejectionCode,
    message: str,
    *,
    carrier_path: str,
    expected: str = "",
    actual: str = "",
) -> TransitionAccountPreflightResult:
    return TransitionAccountPreflightResult(
        rejection=TransitionAccountPreflightRejection(
            code=code,
            message=nfc(message.strip())[:400],
            carrier_path=nfc(carrier_path.strip())[:400],
            expected_commitment=nfc(expected.strip())[:400],
            actual_commitment=nfc(actual.strip())[:400],
        )
    )


def _validate_fi_draft_invocation_context(
    *,
    observed_input: FiSectionApplyExecutionInput,
    join: FiCandidateApplyJoin,
    authorization_assessment: AuthorizationAssessment,
    assessment_policy: FiPromotionAssessmentPolicy | None,
    amendment_id: str,
    replay_mode: Literal["official_consolidation", "legal_pit"],
    transition_context: TransitionContextDescriptorV2 | None,
    selection: TransitionSelectionCoordinates | None,
) -> TransitionAccountPreflightResult | None:
    """Resolve the one closed FI runner profile before any shadow executes."""

    if type(observed_input) is not FiSectionApplyExecutionInput:
        return _draft_transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
            "pilot runner input has the wrong exact carrier type",
            carrier_path="observed_input",
        )
    if type(join) is not FiCandidateApplyJoin:
        return _draft_transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
            "pilot candidate/apply join has the wrong exact carrier type",
            carrier_path="join",
        )
    if type(authorization_assessment) is not AuthorizationAssessment:
        return _draft_transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
            "pilot authorization assessment has the wrong exact carrier type",
            carrier_path="authorization_assessment",
        )
    if type(assessment_policy) is not FiPromotionAssessmentPolicy:
        return _draft_transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.FRONTEND_EXECUTION_PROFILE_MISMATCH,
            "pilot dry run requires one exact promotion assessment policy",
            carrier_path="assessment_policy",
        )
    if type(transition_context) is not TransitionContextDescriptorV2:
        return _draft_transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
            "pilot transition context has the wrong exact carrier type",
            carrier_path="transition_context",
        )
    if type(selection) is not TransitionSelectionCoordinates:
        return _draft_transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
            "pilot transition selection has the wrong exact carrier type",
            carrier_path="selection",
        )
    try:
        join.recompute_validation()
        validate_fi_draft_authorization_assessment(
            join.qualification,
            assessment_policy,
            authorization_assessment,
        )
        context_root = transition_context.recompute_root()
        selection_id = selection.recompute_id()
        checkpoint = transition_context.checkpoint
        prefix = observed_input.capture.prefix_state
    except (AttributeError, RecursionError, TypeError, ValueError) as error:
        return _draft_transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
            str(error).strip() or type(error).__name__,
            carrier_path="invocation_context",
        )
    claim = join.member.candidate_claim
    if (
        authorization_assessment.authorization_status
        is not AssessmentStatus.ELIGIBLE_FOR_DRY_RUN
    ):
        return _draft_transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.FRONTEND_EXECUTION_PROFILE_MISMATCH,
            "pilot authorization assessment is not eligible for dry run",
            carrier_path="authorization_assessment.authorization_status",
        )
    if (
        authorization_assessment.candidate_claim_id != claim.candidate_claim_id
        or assessment_policy.candidate_claim_id != claim.candidate_claim_id
        or assessment_policy.qualification_root != join.qualification_root
    ):
        return _draft_transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.FRONTEND_EXECUTION_PROFILE_MISMATCH,
            "pilot assessment policy does not bind the joined candidate claim",
            carrier_path="assessment_policy",
        )
    if (
        amendment_id != FI_DRAFT_AMENDING_WORK_ID
        or replay_mode != "legal_pit"
        or authorization_assessment.policy_id != FI_DRAFT_PROMOTION_POLICY_ID
        or authorization_assessment.profile_id != FI_DRAFT_PROMOTION_PROFILE_ID
        or authorization_assessment.policy_profile_fingerprint
        != FI_DRAFT_PROMOTION_POLICY_PROFILE_FINGERPRINT
    ):
        return _draft_transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.FRONTEND_EXECUTION_PROFILE_MISMATCH,
            "pilot invocation differs from the admitted amendment or policy profile",
            carrier_path="invocation_profile",
        )
    if observed_input.capture != join.capture:
        return _draft_transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
            "pilot runner input and candidate/apply join bind different captures",
            carrier_path="observed_input.capture",
        )
    if type(checkpoint) is not PinnedStateCheckpointV2:
        return _draft_transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
            "pilot context has no exact V2 checkpoint",
            carrier_path="transition_context.checkpoint",
        )
    if transition_context.transition_context_root() != context_root:
        return _draft_transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.CONTEXT_ROOT_INVALID,
            "pilot transition context root is stale",
            carrier_path="transition_context.transition_context_root",
            expected=context_root,
            actual=transition_context.transition_context_root(),
        )
    if selection.selection_id != selection_id:
        return _draft_transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.SELECTION_ID_STALE,
            "pilot transition selection identity is stale",
            carrier_path="selection.selection_id",
            expected=selection_id,
            actual=selection.selection_id,
        )
    if (
        checkpoint.before_state_snapshot_root != prefix.snapshot_root
        or checkpoint.node_count != prefix.node_count
    ):
        return _draft_transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.BEFORE_CHECKPOINT_ROOT_MISMATCH,
            "pilot checkpoint does not bind the live unpublished prefix state",
            carrier_path="transition_context.checkpoint.before_state",
            expected=prefix.snapshot_root,
            actual=checkpoint.before_state_snapshot_root,
        )
    coordinate_pairs = (
        ("work_id", selection.work_id, checkpoint.work_id),
        ("branch_id", selection.branch_id, checkpoint.branch_id),
        ("as_of", selection.as_of, checkpoint.as_of),
        (
            "account_version_ref",
            selection.account_version_ref,
            checkpoint.account_version_ref,
        ),
        ("scope_query_ref", selection.scope_query_ref, checkpoint.scope_query_ref),
    )
    for field_name, selected, pinned in coordinate_pairs:
        if selected != pinned:
            return _draft_transition_preflight_rejected(
                TransitionAccountPreflightRejectionCode.SELECTION_CHECKPOINT_MISMATCH,
                "pilot selection differs from its pinned checkpoint",
                carrier_path=f"selection.{field_name}",
            )
    if checkpoint.work_id != FI_DRAFT_TARGET_WORK_ID:
        return _draft_transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.FRONTEND_TARGET_WORK_MISMATCH,
            "pilot checkpoint work differs from the source-proven target work",
            carrier_path="transition_context.checkpoint.work_id",
        )
    if checkpoint.branch_id != claim.branch_id:
        return _draft_transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.MEMBER_BRANCH_MISMATCH,
            "pilot checkpoint branch differs from the selected candidate claim",
            carrier_path="transition_context.checkpoint.branch_id",
        )
    if checkpoint.as_of != claim.effective_time_scope().valid_from:
        return _draft_transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.FRONTEND_EFFECTIVE_TIME_MISMATCH,
            "pilot checkpoint date differs from the source-proven effective date",
            carrier_path="transition_context.checkpoint.as_of",
        )
    if (
        transition_context.deterministic_runner_ref
        != FI_DRAFT_DETERMINISTIC_RUNNER_REF
    ):
        return _draft_transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.FRONTEND_EXECUTION_PROFILE_MISMATCH,
            "pilot context does not resolve to the maintained repeated-shadow runner",
            carrier_path="transition_context.deterministic_runner_ref",
        )
    if transition_context.apply_code_ref != FI_DRAFT_APPLY_CODE_REF:
        return _draft_transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.FRONTEND_EXECUTION_PROFILE_MISMATCH,
            "pilot context does not resolve to the maintained FI apply profile",
            carrier_path="transition_context.apply_code_ref",
        )
    if (
        transition_context.policy_ref.artifact_id
        != authorization_assessment.policy_id
        or transition_context.policy_ref.content_hash
        != authorization_assessment.policy_profile_fingerprint
        or transition_context.profile_id != authorization_assessment.profile_id
    ):
        return _draft_transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.FRONTEND_EXECUTION_PROFILE_MISMATCH,
            "pilot context does not bind the admitted policy and execution profile",
            carrier_path="transition_context.policy_ref",
        )
    return None


def _qualify_pilot_lane_rejection(
    *,
    lane_path: str,
    result: TransitionAccountPreflightResult,
) -> TransitionAccountPreflightResult:
    rejection = result.rejection
    carrier_path = (
        f"{lane_path}/{rejection.carrier_path}"
        if rejection.carrier_path
        else lane_path
    )
    return TransitionAccountPreflightResult(
        rejection=TransitionAccountPreflightRejection(
            code=rejection.code,
            message=rejection.message,
            carrier_path=nfc(carrier_path)[:400],
            expected_commitment=rejection.expected_commitment,
            actual_commitment=rejection.actual_commitment,
        )
    )


_FiCheckedPair: TypeAlias = tuple[
    FiTransitionAccountPreflightChecked,
    FiTransitionAccountPreflightChecked,
]
_FiCheckedPairResult: TypeAlias = (
    TransitionAccountPreflightResult | _FiCheckedPair
)


def _check_fi_draft_transition_results(
    *,
    agreement: FiRepeatedShadowAgreed,
    transition_context: TransitionContextDescriptorV2,
    selection: TransitionSelectionCoordinates,
) -> _FiCheckedPairResult:
    """Check both invoked pilot results through the maintained V2 account seam.

    This is private verifier machinery, not a post-hoc public proof path.  The
    invocation-owning verifier below is its only production caller.
    """

    if type(agreement) is not FiRepeatedShadowAgreed:
        return _draft_transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
            "pilot agreement has the wrong exact carrier type",
            carrier_path="agreement",
        )
    try:
        agreement.recompute_validation()
        transition_inputs = _fi_draft_transition_inputs(
            agreement.upstream_join
        )
    except (AttributeError, TypeError, ValueError) as error:
        return _draft_transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
            str(error).strip() or type(error).__name__,
            carrier_path="agreement",
        )
    checkpoint = (
        transition_context.checkpoint
        if type(transition_context) is TransitionContextDescriptorV2
        else None
    )
    if type(checkpoint) is PinnedStateCheckpointV2:
        if checkpoint.work_id != FI_DRAFT_TARGET_WORK_ID:
            return _draft_transition_preflight_rejected(
                TransitionAccountPreflightRejectionCode.FRONTEND_TARGET_WORK_MISMATCH,
                "pilot checkpoint work differs from the source-proven target work",
                carrier_path="transition_context.checkpoint.work_id",
            )
        valid_from = (
            agreement.upstream_join.member.candidate_claim.effective_time_scope().valid_from
        )
        if checkpoint.as_of != valid_from:
            return _draft_transition_preflight_rejected(
                TransitionAccountPreflightRejectionCode.FRONTEND_EFFECTIVE_TIME_MISMATCH,
                "pilot checkpoint date differs from the source-proven effective date",
                carrier_path="transition_context.checkpoint.as_of",
            )
        if (
            transition_context.deterministic_runner_ref
            != FI_DRAFT_DETERMINISTIC_RUNNER_REF
        ):
            return _draft_transition_preflight_rejected(
                TransitionAccountPreflightRejectionCode.FRONTEND_EXECUTION_PROFILE_MISMATCH,
                "pilot context does not match the declared repeated-shadow "
                "runner profile reference",
                carrier_path="transition_context.deterministic_runner_ref",
            )
        if transition_context.apply_code_ref != FI_DRAFT_APPLY_CODE_REF:
            return _draft_transition_preflight_rejected(
                TransitionAccountPreflightRejectionCode.FRONTEND_EXECUTION_PROFILE_MISMATCH,
                "pilot context does not match the declared FI apply profile reference",
                carrier_path="transition_context.apply_code_ref",
            )
    first_batch = agreement.first_result.batch_result
    second_batch = agreement.second_result.batch_result
    if (
        type(first_batch) is not FiPromotionApplyBatchClosed
        or type(second_batch) is not FiPromotionApplyBatchClosed
    ):
        return _draft_transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
            "pilot agreement does not carry two exact closed transition batches",
            carrier_path="agreement.first_result/second_result.batch_result",
        )
    if first_batch is second_batch:
        return _draft_transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.FRONTEND_CHECKED_CONTENT_REPEATABILITY_UNPROVEN,
            "pilot agreement aliases one closed batch across both execution lanes",
            carrier_path="agreement.second_result.batch_result",
        )

    checked_results: list[FiTransitionAccountPreflightChecked] = []
    for lane_path, closed_batch in (
        ("agreement.first_result.batch_result", first_batch),
        ("agreement.second_result.batch_result", second_batch),
    ):
        result = finalize_fi_promotion_transition_preflight(
            execution_subject=transition_inputs.execution_subject,
            transition_context=transition_context,
            selection=selection,
            occurrence_population=transition_inputs.occurrence_population,
            resolver_evidence=transition_inputs.resolver_evidence,
            closed_batch=closed_batch,
        )
        if type(result) is TransitionAccountPreflightResult:
            return _qualify_pilot_lane_rejection(
                lane_path=lane_path,
                result=result,
            )
        if type(result) is not FiTransitionAccountPreflightChecked:
            raise AssertionError("invariant violated: type(result) is FiTransitionAccountPreflightChecked")
        checked_results.append(result)
    first_checks, second_checks = checked_results
    if (
        first_checks is second_checks
        or first_checks.core_checks is second_checks.core_checks
        or first_checks.core_checks.provisional_account_value()
        is second_checks.core_checks.provisional_account_value()
        or first_checks != second_checks
    ):
        return _draft_transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.FRONTEND_CHECKED_CONTENT_REPEATABILITY_UNPROVEN,
            "two FI/core preflights did not yield distinct value-equal checked contents",
            carrier_path="agreement.first_result/second_result.batch_result",
        )
    return first_checks, second_checks


def _run_fi_draft_repeated_shadow(
    *,
    observed_input: FiSectionApplyExecutionInput,
    join: FiCandidateApplyJoin,
    authorization_assessment: AuthorizationAssessment,
    assessment_policy: FiPromotionAssessmentPolicy | None,
    context: StatuteContext,
    amendment_id: str,
    replay_mode: Literal["official_consolidation", "legal_pit"],
    strict_profile: StrictProfile | None,
) -> _FiRepeatedShadowExecutionResult:
    """Reconstruct the expected state, then compare two existing shadow runs."""

    try:
        if type(join) is not FiCandidateApplyJoin:
            raise TypeError("join must be exactly FiPilotCandidateApplyJoin")
        validate_fi_draft_authorization_assessment(
            join.qualification,
            assessment_policy,
            authorization_assessment,
        )
        reconstruction = _reconstruct_closed_projection_denotation(join)
        expected_preapply_occupancy = _predict_fi_draft_preapply_occupancy(
            observed_input=observed_input,
            join=join,
        )
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        return _rejected(
            FiRepeatedShadowRejectionCode.RECONSTRUCTION_REJECTED,
            error,
        )

    try:
        if type(observed_input) is not FiSectionApplyExecutionInput:
            raise TypeError("observed_input must be the exact process-private carrier")
        if observed_input.capture != join.capture:
            raise ValueError("candidate/apply join does not own the observed capture")
        first_request = _build_fi_draft_shadow_request(
            observed_input=observed_input,
            join=join,
            starting_snapshot=observed_input.capture.prefix_state,
            context=context,
            amendment_id=amendment_id,
            replay_mode=replay_mode,
            strict_profile=strict_profile,
            expected_preapply_occupancy=expected_preapply_occupancy,
        )
    except (AttributeError, TypeError, ValueError) as error:
        return _rejected(
            FiRepeatedShadowRejectionCode.INPUT_MISMATCH,
            error,
        )

    def execute_once() -> FiPromotionShadowResult:
        return run_fi_promotion_shadow_batch(
            _build_fi_draft_shadow_request(
                observed_input=observed_input,
                join=join,
                starting_snapshot=observed_input.capture.prefix_state,
                context=context,
                amendment_id=amendment_id,
                replay_mode=replay_mode,
                strict_profile=strict_profile,
                expected_preapply_occupancy=expected_preapply_occupancy,
            )
        )

    first = run_fi_promotion_shadow_batch(first_request)
    second = execute_once()
    if first != second:
        return FiRepeatedShadowRejected(
            code=FiRepeatedShadowRejectionCode.EXECUTION_DISAGREEMENT,
            diagnostic="separately reconstructed FI pilot shadow executions differ",
            first_result=first,
            second_result=second,
        )
    if (
        type(first) is not FiPromotionShadowExecuted
        or type(second) is not FiPromotionShadowExecuted
        or first.disposition
        is not FiPromotionShadowDisposition.RESOLVED_OP_CANDIDATE_COMPLETE
        or second.disposition
        is not FiPromotionShadowDisposition.RESOLVED_OP_CANDIDATE_COMPLETE
    ):
        return FiRepeatedShadowRejected(
            code=FiRepeatedShadowRejectionCode.SHADOW_NOT_CANDIDATE,
            diagnostic="matching shadow runs did not produce two complete candidates",
            first_result=first,
            second_result=second,
        )
    expected_root = reconstruction.reconstructed_candidate_snapshot.snapshot_root
    first_candidate = first.candidate_snapshot
    second_candidate = second.candidate_snapshot
    if first_candidate is None:
        raise AssertionError("invariant violated: first_candidate is not None")
    if second_candidate is None:
        raise AssertionError("invariant violated: second_candidate is not None")
    if (
        first_candidate.snapshot_root != expected_root
        or second_candidate.snapshot_root != expected_root
    ):
        return FiRepeatedShadowRejected(
            code=FiRepeatedShadowRejectionCode.RECONSTRUCTED_ROOT_MISMATCH,
            diagnostic=(
                "matching FI pilot shadows differ from the independently "
                "reconstructed closed-projection denotation"
            ),
            first_result=first,
            second_result=second,
        )
    return FiRepeatedShadowAgreed(
        first_result=first,
        second_result=second,
        prefix_snapshot_root=observed_input.capture.prefix_state.snapshot_root,
        upstream_join=join,
        authorization_assessment=authorization_assessment,
        assessment_policy=assessment_policy,
        reconstruction=reconstruction,
        expected_preapply_occupancy=expected_preapply_occupancy,
    )


@dataclass(frozen=True, slots=True)
class FiDryRunTransitionVerified:
    """Process-local proof of one pinned, unpublished FI transition.

    The verifier owned profile resolution and invocation before this terminal
    existed.  The terminal retains enough live typed input to recheck every
    binding.  Its aggregate root addresses only the already-proven process-local
    checked-repeatability claim; it is not a run identity, portable determinism
    proof, runner-provenance proof, or mutation authority.
    """

    observed_input: FiSectionApplyExecutionInput
    agreement: FiRepeatedShadowAgreed
    transition_context: TransitionContextDescriptorV2
    selection: TransitionSelectionCoordinates
    first_checks: FiTransitionAccountPreflightChecked
    second_checks: FiTransitionAccountPreflightChecked
    transition_primitive_manifest: bytes
    transition_account_validation: TransitionAccountValidationResultRC0
    transition_account_reconstruction: (
        "FiTransitionReconstructionVerificationResultRC0"
    )
    checked_repeatability_evidence_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    publishes_state: ClassVar[bool] = False
    commits_state: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    emits_transition_account: ClassVar[bool] = False
    emits_portable_dry_run_proof: ClassVar[bool] = False
    proves_process_local_runner_resolution: ClassVar[bool] = True
    proves_runner_provenance: ClassVar[bool] = False
    proves_context_profile_compatibility: ClassVar[bool] = True
    proves_two_run_checked_content_repeatability: ClassVar[bool] = True
    proves_independently_reconstructed_transition: ClassVar[bool] = True
    proves_dry_run_transition: ClassVar[bool] = True
    proves_target_work_selection: ClassVar[bool] = True
    proves_temporal_selection: ClassVar[bool] = True
    proves_independent_verification: ClassVar[bool] = False
    proves_independent_legal_interpretation: ClassVar[bool] = False
    proves_full_runner_equivalence: ClassVar[bool] = False
    proves_atomic_commit: ClassVar[bool] = False
    proves_timeline: ClassVar[bool] = False
    proves_pit_materialization: ClassVar[bool] = False

    def __post_init__(self) -> None:
        self._validate_components()
        object.__setattr__(
            self,
            "checked_repeatability_evidence_root",
            self._compute_checked_repeatability_evidence_root(),
        )

    @deduplicate_nested_validation
    def recompute_validation(self) -> None:
        """Re-run every process-local verification check from retained inputs."""

        self._validate_components()
        if (
            self.checked_repeatability_evidence_root
            != self._compute_checked_repeatability_evidence_root()
        ):
            raise ValueError(
                "checked-repeatability evidence root differs from retained inputs"
            )

    def _validate_components(self) -> None:
        """Validate the retained live graph without upgrading its authority."""

        from lawvm.finland.fi_transition_reconstruction import (
            FiTransitionReconstructionVerificationResultRC0,
            build_fi_2000_1021_transition_primitive_manifest_rc0,
            verify_fi_2000_1021_transition_reconstruction_rc0,
        )

        if type(self.agreement) is not FiRepeatedShadowAgreed:
            raise TypeError("agreement must be exactly FiPilotRepeatedShadowAgreed")
        if (
            type(self.first_checks) is not FiTransitionAccountPreflightChecked
            or type(self.second_checks) is not FiTransitionAccountPreflightChecked
        ):
            raise TypeError(
                "both checks must be exactly FiTransitionAccountPreflightChecked"
            )
        if type(self.transition_primitive_manifest) is not bytes:
            raise TypeError("transition_primitive_manifest must be exactly bytes")
        if (
            type(self.transition_account_validation)
            is not TransitionAccountValidationResultRC0
        ):
            raise TypeError(
                "transition_account_validation must be exactly "
                "TransitionAccountValidationResultRC0"
            )
        if (
            type(self.transition_account_reconstruction)
            is not FiTransitionReconstructionVerificationResultRC0
        ):
            raise TypeError(
                "transition_account_reconstruction must be exactly "
                "FiTransitionReconstructionVerificationResultRC0"
            )
        if self.selection.selection_id != self.selection.recompute_id():
            raise ValueError("transition selection carries a stale selection identity")
        self.agreement.recompute_validation()
        live_expected_occupancy = _predict_fi_draft_preapply_occupancy(
            observed_input=self.observed_input,
            join=self.agreement.upstream_join,
        )
        if (
            live_expected_occupancy
            != self.agreement.expected_preapply_occupancy
        ):
            raise ValueError(
                "retained pilot occupancy expectation differs from the live "
                "single-member initial-slot classification"
            )
        context_rejection = _validate_fi_draft_invocation_context(
            observed_input=self.observed_input,
            join=self.agreement.upstream_join,
            authorization_assessment=self.agreement.authorization_assessment,
            assessment_policy=self.agreement.assessment_policy,
            amendment_id=FI_DRAFT_AMENDING_WORK_ID,
            replay_mode="legal_pit",
            transition_context=self.transition_context,
            selection=self.selection,
        )
        if context_rejection is not None:
            raise ValueError(
                "verified terminal no longer satisfies its invocation context"
            )
        if (
            self.first_checks is self.second_checks
            or self.first_checks.core_checks is self.second_checks.core_checks
            or self.first_checks.core_checks.provisional_account_value()
            is self.second_checks.core_checks.provisional_account_value()
        ):
            raise ValueError("dry-run proof requires distinct checked objects")
        if self.first_checks != self.second_checks:
            raise ValueError("dry-run checked contents differ")
        live_checks = _check_fi_draft_transition_results(
            agreement=self.agreement,
            transition_context=self.transition_context,
            selection=self.selection,
        )
        if type(live_checks) is TransitionAccountPreflightResult:
            raise ValueError("verified terminal no longer passes transition preflight")
        if live_checks != (self.first_checks, self.second_checks):
            raise ValueError("verified terminal retains forged checked contents")
        reconstruction = self.agreement.reconstruction.recompute_validation()
        context_root = self.transition_context.recompute_root()
        candidate_after_root = self.agreement.first_result.candidate_snapshot
        if candidate_after_root is None:
            raise ValueError("agreement lost its candidate snapshot")
        candidate_after_root_value = candidate_after_root.snapshot_root
        for checks in (self.first_checks, self.second_checks):
            core = checks.core_checks
            if (
                core.execution_subject_root != reconstruction.execution_subject_root
                or core.transition_context_root != context_root
                or core.before_state_root != self.agreement.prefix_snapshot_root
                or core.after_state_root != candidate_after_root_value
            ):
                raise ValueError(
                    "checked contents differ from the invoked reconstructed transition"
                )
        live_manifest = build_fi_2000_1021_transition_primitive_manifest_rc0(
            observed_input=self.observed_input,
            join=self.agreement.upstream_join,
            transition_context=self.transition_context,
        )
        if live_manifest != self.transition_primitive_manifest:
            raise ValueError(
                "retained transition primitives differ from the live preflight input"
            )
        live_validation = (
            TransitionAccountValidationResultRC0.verified_from_core_checks(
                self.first_checks.core_checks
            )
        )
        if (
            live_validation.validation_status
            is not TransitionAccountValidationStatusRC0.VERIFIED
            or live_validation != self.transition_account_validation
            or type(live_validation.account) is not _TransitionAccountRC0
            or self.transition_account_validation.validation_result_root
            != self.transition_account_validation.recompute_validation_result_root()
        ):
            raise ValueError(
                "retained neutral transition-account validation is not live VERIFIED"
            )
        live_comparison = verify_fi_2000_1021_transition_reconstruction_rc0(
            primitive_manifest_bytes=live_manifest,
            validation_result=live_validation,
        )
        if (
            live_comparison.verification_status
            is not TransitionAccountReconstructionStatusRC0.VERIFIED
            or live_comparison != self.transition_account_reconstruction
            or self.transition_account_reconstruction.reconstruction_verification_root
            != self.transition_account_reconstruction.recompute_reconstruction_verification_root()
        ):
            raise ValueError(
                "retained primitive reconstruction does not verify the live account"
            )
        for result in (
            self.agreement.first_result,
            self.agreement.second_result,
        ):
            environment = result.environment
            if (
                environment.statute_id != _FI_DRAFT_RUNTIME_STATUTE_ID
                or environment.amendment_id != FI_DRAFT_AMENDING_WORK_ID
                or environment.replay_mode != "legal_pit"
            ):
                raise ValueError(
                    "dry-run environment differs from the admitted FI pilot profile: "
                    f"{environment.statute_id!r}, {environment.amendment_id!r}, "
                    f"{environment.replay_mode!r}"
                )

    @staticmethod
    def _artifact_ref_body(reference: ArtifactRef) -> dict[str, JsonValue]:
        return {
            "artifact_type": reference.artifact_type,
            "artifact_id": reference.artifact_id,
            "content_hash": reference.content_hash,
        }

    def _checked_repeatability_evidence_body(self) -> dict[str, JsonValue]:
        first = self.first_checks.core_checks
        second = self.second_checks.core_checks
        first_account = first.provisional_account_value()
        second_account = second.provisional_account_value()
        claim = self.agreement.upstream_join.member.candidate_claim
        assessment = self.agreement.authorization_assessment
        return {
            "schema": _CHECKED_REPEATABILITY_EVIDENCE_SCHEMA,
            "authority_plane": "evidence",
            "authorizes_mutation": False,
            "replay_authorized": False,
            "portable": False,
            "verifier_protocol_id": _CHECKED_REPEATABILITY_VERIFIER_PROTOCOL,
            "candidate_claim_id": claim.candidate_claim_id,
            "assessment_id": assessment.assessment_id,
            "transition_context_schema": self.transition_context.schema,
            "transition_context_root": self.transition_context.recompute_root(),
            "deterministic_runner_ref": self._artifact_ref_body(
                self.transition_context.deterministic_runner_ref
            ),
            "apply_code_ref": self._artifact_ref_body(
                self.transition_context.apply_code_ref
            ),
            "checker_ref": self._artifact_ref_body(
                self.transition_context.checker_ref
            ),
            "selection_id": self.selection.recompute_id(),
            "execution_subject_root": first.execution_subject_root,
            "before_state_root": first.before_state_root,
            "after_state_root": first.after_state_root,
            "execution_count": 2,
            "checked_transition_account_roots": [
                first_account.recompute_root(),
                second_account.recompute_root(),
            ],
            "validation_result_root": (
                self.transition_account_validation.recompute_validation_result_root()
            ),
            "reconstruction_verification_root": (
                self.transition_account_reconstruction
                .recompute_reconstruction_verification_root()
            ),
            "repeatability_scope": "PROCESS_LOCAL_DISTINCT_OBJECT_GRAPHS",
            "repeatability_status": "CHECKED_CONTENT_EQUAL",
            "unresolved_limitations": list(_CHECKED_REPEATABILITY_LIMITATIONS),
        }

    def recompute_checked_repeatability_evidence_root(self) -> str:
        """Address the process-local repeatability evidence, never either run."""

        self._validate_components()
        return self._compute_checked_repeatability_evidence_root()

    def _compute_checked_repeatability_evidence_root(self) -> str:
        return content_address(
            _CHECKED_REPEATABILITY_EVIDENCE_DOMAIN,
            self._checked_repeatability_evidence_body(),
        )


def project_fi_draft_promotion_dossier(
    terminal: FiDryRunTransitionVerified,
) -> PromotionDossier | RejectedItem[FiDryRunTransitionVerified]:
    """Compose the real pilot evidence into the existing generic dossier.

    This projection binds the neutral account, its validator-owned result, the
    independent primitive reconstruction, and exact target/time/context/head
    proofs.  It remains evidence: runner provenance, portable determinism,
    independent legal interpretation, and current reliance are not claimed.
    The legacy permit minter remains rejection-only.
    """

    if type(terminal) is not FiDryRunTransitionVerified:
        raise TypeError(
            "promotion dossier projection requires exactly "
            "FiDryRunTransitionVerified"
        )
    terminal.recompute_validation()
    agreement = terminal.agreement
    join = agreement.upstream_join
    claim = join.member.candidate_claim
    assessment = agreement.authorization_assessment
    batch = cast(FiPromotionApplyBatchClosed, agreement.first_result.batch_result)
    validated_account = cast(
        _TransitionAccountRC0,
        terminal.transition_account_validation.account,
    )
    reconstruction = terminal.transition_account_reconstruction
    if (
        terminal.transition_account_validation.validation_status
        is not TransitionAccountValidationStatusRC0.VERIFIED
        or reconstruction.verification_status
        is not TransitionAccountReconstructionStatusRC0.VERIFIED
    ):
        return RejectedItem(
            item=terminal,
            reason=(
                "promotion dossier requires the live verified neutral account "
                "and independent reconstruction"
            ),
            reason_code=(
                "fi.pilot.promotion_dossier.transition_proof_unverified"
            ),
            blocking=True,
        )
    residual_dispositions = _fi_draft_residual_dispositions(agreement.upstream_join)
    temporal_selection_proof_root = (
        _fi_draft_temporal_selection_proof_root(terminal)
    )
    observed_write_audit_root = dict(validated_account.category_roots)[
        TransitionAccountLeafKind.OBSERVED_WRITE_AUDIT.value
    ]

    finding_ids = tuple(
        capture_finding_account_projection(finding).finding_leaf_hash
        for finding in batch.findings
    )
    dry_run = DryRunTransitionProof(
        candidate_claim_id=claim.candidate_claim_id,
        assessment_id=assessment.assessment_id,
        policy_id=assessment.policy_id,
        profile_id=assessment.profile_id,
        policy_profile_fingerprint=assessment.policy_profile_fingerprint,
        before_state_root=terminal.first_checks.core_checks.before_state_root,
        after_state_root=terminal.first_checks.core_checks.after_state_root,
        resolver_binding=join.resolver_record.binding.binding_id,
        candidate_resolution_proof_root=join.candidate_resolution_proof_root,
        predicted_write_receipt_ids=tuple(
            record.write_receipt_account_leaf_hash
            for record in batch.write_receipts
        ),
        predicted_migration_ids=(),
        predicted_finding_ids=finding_ids,
        rejected_item_ids=(),
        observed_write_audit_root=observed_write_audit_root,
        mutation_boundary_status=ProofCheckStatus.CLEAN,
        occupancy_status=ProofCheckStatus.CLEAN,
        conservation_status=ProofCheckStatus.CLEAN,
        deterministic_runner_id=(
            terminal.transition_context.deterministic_runner_ref.artifact_id
        ),
        determinism_status=DeterminismStatus.UNRESOLVED,
        determinism_proof_root=terminal.checked_repeatability_evidence_root,
        determinism_execution_count=2,
        checker_equivalent_proof=False,
        phase_status=DryRunStatus.PROVED,
        transition_account_root=validated_account.recompute_root(),
        transition_account_validation_root=(
            terminal.transition_account_validation
            .recompute_validation_result_root()
        ),
        transition_account_validation_profile_id=(
            terminal.transition_account_validation.validation_profile_id
        ),
        transition_account_validation_status=ProofCheckStatus.CLEAN,
        primitive_manifest_hash=reconstruction.primitive_manifest_hash,
        reconstruction_verification_root=(
            reconstruction.recompute_reconstruction_verification_root()
        ),
        reconstruction_profile_id=reconstruction.reconstruction_profile_id,
        reconstruction_status=ProofCheckStatus.CLEAN,
        transition_context_root=terminal.transition_context.recompute_root(),
        transition_selection_id=terminal.selection.recompute_id(),
        checkpoint_id=terminal.transition_context.checkpoint.recompute_id(),
        target_selection_proof_root=join.candidate_resolution_proof_root,
        temporal_selection_proof_root=temporal_selection_proof_root,
    )
    decision = AdjudicationDecision(
        candidate_claim_id=claim.candidate_claim_id,
        dry_run_proof_id=dry_run.dry_run_proof_id,
        policy_id=assessment.policy_id,
        authority_regime=claim.authority_regime(),
        resolution_status=AdjudicationStatus.SOURCE_PROOF_SUFFICIENT,
        dependency_heads=terminal.transition_context.dependency_heads,
        revocation_heads=terminal.transition_context.revocation_heads,
        residual_disposition_ids=tuple(
            disposition.disposition_id
            for disposition in residual_dispositions
        ),
    )
    candidate_account = join.candidate_account
    return PromotionDossier(
        policy_id=assessment.policy_id,
        profile_id=assessment.profile_id,
        policy_profile_fingerprint=assessment.policy_profile_fingerprint,
        checker_id=terminal.transition_context.checker_ref.artifact_id,
        code_id=terminal.transition_context.apply_code_ref.artifact_id,
        authority_regime=claim.authority_regime(),
        jurisdiction=claim.jurisdiction,
        source_witness_set=candidate_account.source_witness_set,
        candidate_set=candidate_account.candidate_set,
        candidate_claim=claim,
        authorization_assessment=assessment,
        dry_run_transition_proof=dry_run,
        adjudication_decision=decision,
        residuals=tuple(
            row.residual for row in candidate_account.frontier_residuals
        ),
        residual_dispositions=residual_dispositions,
        finding_ids=finding_ids,
        dependencies=terminal.transition_context.dependency_heads,
        revocation_heads=terminal.transition_context.revocation_heads,
    )


def _fi_draft_residual_dispositions(
    join: FiCandidateApplyJoin,
) -> tuple[PromotionResidualDisposition, ...]:
    """Re-derive both current dispositions from their live typed owners."""

    join.recompute_validation()
    source_resolution = join.qualification.residual_resolutions[0]
    subject_blocker = join.closed_execution_subject_blocker
    return (
        PromotionResidualDisposition(
            original_residual_id=source_resolution.original_residual_id,
            residual_code=source_resolution.residual_code,
            disposition_status=ResidualDispositionStatus.RESOLVED,
            disposition_rule_id=source_resolution.resolution_rule_id,
            proof_root=source_resolution.proof_root,
        ),
        PromotionResidualDisposition(
            original_residual_id=subject_blocker.original_residual_id,
            residual_code=subject_blocker.blocker_code,
            disposition_status=ResidualDispositionStatus.RESOLVED,
            disposition_rule_id=FI_DRAFT_CANDIDATE_RESOLUTION_RULE_ID,
            proof_root=join.recompute_candidate_resolution_proof_root(),
        ),
    )


def _fi_draft_temporal_selection_proof_root(
    terminal: FiDryRunTransitionVerified,
) -> str:
    """Join typed source time to exact selection and checkpoint coordinates."""

    join = terminal.agreement.upstream_join
    join.recompute_validation()
    account = join.candidate_account
    claim = join.member.candidate_claim
    temporal = account.temporal_authority
    selection = terminal.selection
    context = terminal.transition_context
    checkpoint = context.checkpoint
    effective_date = (
        temporal.effective_date.isoformat()
        if temporal.effective_date is not None
        else ""
    )
    if (
        not effective_date
        or claim.effective_time_scope().valid_from != effective_date
        or selection.as_of != effective_date
        or checkpoint.as_of != effective_date
        or selection.work_id != FI_DRAFT_TARGET_WORK_ID
        or checkpoint.work_id != FI_DRAFT_TARGET_WORK_ID
        or selection.branch_id != claim.branch_id
        or checkpoint.branch_id != claim.branch_id
        or selection.account_version_ref != checkpoint.account_version_ref
        or selection.scope_query_ref != checkpoint.scope_query_ref
    ):
        raise ValueError(
            "typed source time, claim, selection, and checkpoint do not form "
            "one exact FI pilot temporal proof"
        )
    return content_address(
        _FI_DRAFT_TEMPORAL_SELECTION_PROOF_DOMAIN,
        {
            "rule_id": FI_DRAFT_TEMPORAL_SELECTION_PROOF_RULE_ID,
            "authority_plane": "evidence",
            "authorizes_mutation": False,
            "candidate_account_root": account.recompute_account_root(),
            "qualification_root": join.qualification.recompute_qualification_root(),
            "candidate_claim_id": claim.recompute_id(),
            "effective_time_scope": claim.effective_time_scope().to_canonical_dict(),
            "temporal_authority": _temporal_authority_projection(temporal),
            "transition_context_root": context.recompute_root(),
            "selection_id": selection.recompute_id(),
            "checkpoint_id": checkpoint.recompute_id(),
            "target_work_id": FI_DRAFT_TARGET_WORK_ID,
            "branch_id": claim.branch_id,
            "as_of": effective_date,
        },
    )


FiDryRunTransitionVerificationResult: TypeAlias = (
    FiDryRunTransitionVerified
    | FiRepeatedShadowRejected
    | TransitionAccountPreflightResult
)
FiPromotionDossierProjectionResult: TypeAlias = (
    PromotionDossier
    | RejectedItem[FiDryRunTransitionVerified]
    | FiRepeatedShadowRejected
    | TransitionAccountPreflightResult
)


def _invoke_registered_fi_draft_runner(
    *,
    observed_input: FiSectionApplyExecutionInput,
    join: FiCandidateApplyJoin,
    authorization_assessment: AuthorizationAssessment,
    assessment_policy: FiPromotionAssessmentPolicy,
    context: StatuteContext,
    amendment_id: str,
    replay_mode: Literal["official_consolidation", "legal_pit"],
    strict_profile: StrictProfile | None,
    _registered_runner=_run_fi_draft_repeated_shadow,
) -> _FiRepeatedShadowExecutionResult:
    """Invoke the closed FI-local binding captured when this module loaded."""

    return _registered_runner(
        observed_input=observed_input,
        join=join,
        authorization_assessment=authorization_assessment,
        assessment_policy=assessment_policy,
        context=context,
        amendment_id=amendment_id,
        replay_mode=replay_mode,
        strict_profile=strict_profile,
    )


def verify_fi_draft_dry_run_transition(
    *,
    observed_input: FiSectionApplyExecutionInput,
    join: FiCandidateApplyJoin,
    authorization_assessment: AuthorizationAssessment,
    assessment_policy: FiPromotionAssessmentPolicy | None,
    context: StatuteContext,
    amendment_id: str,
    replay_mode: Literal["official_consolidation", "legal_pit"],
    strict_profile: StrictProfile | None,
    transition_context: TransitionContextDescriptorV2 | None,
    selection: TransitionSelectionCoordinates | None,
) -> FiDryRunTransitionVerificationResult:
    """Resolve, invoke, and verify the pinned FI unpublished transition.

    The exact profile tuple is a closed FI-local resolver: mismatched refs or
    coordinates reject before the maintained runner is called.  This function
    never accepts a callback and never publishes the returned candidate state.
    """

    context_rejection = _validate_fi_draft_invocation_context(
        observed_input=observed_input,
        join=join,
        authorization_assessment=authorization_assessment,
        assessment_policy=assessment_policy,
        amendment_id=amendment_id,
        replay_mode=replay_mode,
        transition_context=transition_context,
        selection=selection,
    )
    if context_rejection is not None:
        return context_rejection
    if type(transition_context) is not TransitionContextDescriptorV2:
        raise AssertionError("invariant violated: type(transition_context) is TransitionContextDescriptorV2")
    if type(selection) is not TransitionSelectionCoordinates:
        raise AssertionError("invariant violated: type(selection) is TransitionSelectionCoordinates")
    if type(assessment_policy) is not FiPromotionAssessmentPolicy:
        raise AssertionError("invariant violated: type(assessment_policy) is FiPromotionAssessmentPolicy")
    from lawvm.finland.fi_transition_reconstruction import (
        build_fi_2000_1021_transition_primitive_manifest_rc0,
        verify_fi_2000_1021_transition_reconstruction_rc0,
    )

    try:
        transition_primitive_manifest = (
            build_fi_2000_1021_transition_primitive_manifest_rc0(
                observed_input=observed_input,
                join=join,
                transition_context=transition_context,
            )
        )
    except (AttributeError, RecursionError, TypeError, ValueError) as error:
        return _draft_transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
            str(error).strip() or type(error).__name__,
            carrier_path="transition_primitive_manifest",
        )

    result = _invoke_registered_fi_draft_runner(
        observed_input=observed_input,
        join=join,
        authorization_assessment=authorization_assessment,
        assessment_policy=assessment_policy,
        context=context,
        amendment_id=amendment_id,
        replay_mode=replay_mode,
        strict_profile=strict_profile,
    )
    if type(result) is FiRepeatedShadowRejected:
        return result
    if type(result) is not FiRepeatedShadowAgreed:
        raise AssertionError("invariant violated: type(result) is FiRepeatedShadowAgreed")
    checked = _check_fi_draft_transition_results(
        agreement=result,
        transition_context=transition_context,
        selection=selection,
    )
    if type(checked) is TransitionAccountPreflightResult:
        return checked
    if type(checked) is not tuple:
        raise AssertionError("invariant violated: type(checked) is tuple")
    first_checks, second_checks = checked
    transition_account_validation = (
        TransitionAccountValidationResultRC0.verified_from_core_checks(
            first_checks.core_checks
        )
    )
    if (
        transition_account_validation.validation_status
        is not TransitionAccountValidationStatusRC0.VERIFIED
        or type(transition_account_validation.account)
        is not _TransitionAccountRC0
    ):
        return FiRepeatedShadowRejected(
            code=FiRepeatedShadowRejectionCode.RECONSTRUCTION_REJECTED,
            diagnostic=(
                "neutral transition account did not reach the exact RC0 "
                "validation profile"
            ),
            first_result=result.first_result,
            second_result=result.second_result,
        )
    transition_account_reconstruction = (
        verify_fi_2000_1021_transition_reconstruction_rc0(
            primitive_manifest_bytes=transition_primitive_manifest,
            validation_result=transition_account_validation,
        )
    )
    if (
        transition_account_reconstruction.verification_status
        is not TransitionAccountReconstructionStatusRC0.VERIFIED
    ):
        return FiRepeatedShadowRejected(
            code=FiRepeatedShadowRejectionCode.RECONSTRUCTION_REJECTED,
            diagnostic=(
                "detached transition primitives did not reconstruct the "
                "validated neutral account"
            ),
            first_result=result.first_result,
            second_result=result.second_result,
        )
    return FiDryRunTransitionVerified(
        observed_input=observed_input,
        agreement=result,
        transition_context=transition_context,
        selection=selection,
        first_checks=first_checks,
        second_checks=second_checks,
        transition_primitive_manifest=transition_primitive_manifest,
        transition_account_validation=transition_account_validation,
        transition_account_reconstruction=transition_account_reconstruction,
    )


def _reconstruct_closed_projection_denotation(
    join: FiCandidateApplyJoin,
) -> FiClosedProjectionReconstruction:
    """Interpret only the pinned closed projection, before observing shadows."""

    capture = join.capture
    canonical = capture.closed_operation_canonical_json
    if join.member.recompute_leaf_hash() != join.member.member_leaf_hash:
        raise ValueError("execution-subject member identity is stale")
    if (
        join.resolver_record.recompute_leaf_hash()
        != join.resolver_record.resolver_binding_account_leaf_hash
        or capture.binding != join.resolver_record.binding
    ):
        raise ValueError("resolver binding account is stale or differs from capture")
    member_projection = (join.member.to_canonical_dict())["closed_executable_operation"]
    if canonical_json_bytes(member_projection).decode("utf-8") != canonical:
        raise ValueError(
            "capture bytes differ from the execution-subject member's immutable operation"
        )
    if (
        capture.binding.target_path != _RESOLVER_TARGET_PATH
        or join.target_equivalence.resolver_target_path != _RESOLVER_TARGET_PATH
        or join.target_equivalence.legal_target_path != _LEGAL_TARGET_PATH
    ):
        raise ValueError("resolver/legal-path evidence is not the exact pilot equivalence")
    derived = _derive_closed_projection_denotation(
        canonical=canonical,
        prefix_snapshot=capture.prefix_state,
        target_path=_RESOLVER_TARGET_PATH,
    )
    return FiClosedProjectionReconstruction(
        closed_operation_canonical_json=canonical,
        prefix_snapshot=capture.prefix_state,
        execution_subject_member=join.member,
        resolver_record=join.resolver_record,
        target_path=_RESOLVER_TARGET_PATH,
        closed_operation_commitment=derived.closed_operation_commitment,
        target_before_snapshot=derived.target_before_snapshot,
        reconstructed_payload_snapshot=derived.reconstructed_payload_snapshot,
        reconstructed_candidate_snapshot=derived.reconstructed_candidate_snapshot,
    )


def _derive_closed_projection_denotation(
    *,
    canonical: str,
    prefix_snapshot: ImmutableIRStateSnapshot,
    target_path: tuple[tuple[str, str], ...],
) -> _FiDenotationDerivation:
    """Parse canonical bytes once, then apply the typed projection denotation."""

    if type(canonical) is not str:
        raise TypeError("canonical closed projection must be exactly str")

    def _closed_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"closed projection contains duplicate key {key!r}")
            result[key] = value
        return result

    parsed = json.loads(canonical, object_pairs_hook=_closed_object)
    operation = _exact_mapping(parsed, _EXPECTED_TOP_LEVEL_KEYS, "closed projection")
    if canonical_json_bytes(cast("JsonValue", operation)).decode("utf-8") != canonical:
        raise ValueError("closed projection bytes are not canonical")
    return _derive_closed_projection_denotation_from_projection(
        projection=cast("JsonValue", operation),
        prefix_snapshot=prefix_snapshot,
        target_path=target_path,
    )


def _derive_closed_projection_denotation_from_projection(
    *,
    projection: JsonValue,
    prefix_snapshot: ImmutableIRStateSnapshot,
    target_path: tuple[tuple[str, str], ...],
) -> _FiDenotationDerivation:
    """Apply the one pilot denotation to an already-validated projection."""

    if type(prefix_snapshot) is not ImmutableIRStateSnapshot:
        raise TypeError("prefix_snapshot must be exactly ImmutableIRStateSnapshot")
    if prefix_snapshot.snapshot_root != prefix_snapshot.recompute_root():
        raise ValueError("prefix_snapshot carries a stale snapshot root")
    if target_path != _RESOLVER_TARGET_PATH:
        raise ValueError("denotation derivation is scoped only to the pilot target")
    operation = _exact_mapping(
        projection,
        _EXPECTED_TOP_LEVEL_KEYS,
        "closed projection",
    )
    if operation["projection_schema"] != {
        "adapter_id": "fi.execution_subject_adapter",
        "adapter_version": FI_EXECUTION_SUBJECT_ADAPTER_VERSION,
        "read_set_manifest_id": FI_EXECUTION_SUBJECT_READ_SET_MANIFEST_ID,
    }:
        raise ValueError("closed projection uses an unsupported adapter/read-set profile")
    boundary_binding = _exact_mapping(
        operation["mutation_boundary_binding"],
        frozenset(
            {
                "legal_operation_projection_hash",
                "strip_root_prefix",
                "recipe_id",
            }
        ),
        "mutation_boundary_binding",
    )
    boundary_operation_hash = boundary_binding[
        "legal_operation_projection_hash"
    ]
    if (
        type(boundary_operation_hash) is not str
        or not is_content_hash(boundary_operation_hash)
        or boundary_binding["strip_root_prefix"]
        != [
            list(step)
            for step in FI_PROMOTION_MUTATION_BOUNDARY_STRIP_ROOT_PREFIX
        ]
        or boundary_binding["recipe_id"]
        != PER_OP_MUTATION_BOUNDARY_VERIFIER_RECIPE_ID
    ):
        raise ValueError(
            "closed projection carries an unsupported mutation-boundary binding"
        )
    if operation["execution_action"] != {"action": "REPLACE"}:
        raise ValueError("closed projection is not the exact REPLACE action")
    if operation["resolved_relocation"] != {
        "destination_address": None,
        "move_destination": None,
    }:
        raise ValueError("closed projection unexpectedly carries relocation semantics")
    if operation["routing_intent"] != {
        "kind": "Replace",
        "target_family": "node",
        "target_leaf_kind": "section",
        "target_facet": None,
        "relabel_source": None,
        "relabel_destination": None,
        "move_source": None,
        "move_destination_parent": None,
    }:
        raise ValueError("closed projection is not the exact node-replace routing intent")
    target = _exact_mapping(
        operation["resolved_target"],
        frozenset({"address", "target_unit_kind", "effective_special_mode"}),
        "resolved_target",
    )
    if (
        target["address"]
        != {
            "path": [["section", "2"]],
            "special": None,
            "ordinals": [],
            "root": None,
        }
        or target["target_unit_kind"] != "section"
        or target["effective_special_mode"] is not None
    ):
        raise ValueError("closed projection is not the exact section-2 body target")

    bundle = _exact_mapping(
        operation["elaboration_bundle"],
        _EXPECTED_BUNDLE_KEYS,
        "elaboration_bundle",
    )
    if (
        bundle["payload_materiality_kind"] != "payload"
        or bundle["cross_ir"] is not None
        or bundle["assigned_subsection_ir"] is not None
        or bundle["selected_slot_ir"] is not None
        or bundle["sparse_slot_bindings"] != []
    ):
        raise ValueError("closed projection carries an unsupported elaboration lane")
    completeness = _exact_mapping(
        bundle["payload_completeness"],
        frozenset({"detail", "kind", "reasons", "tail_policy"}),
        "payload_completeness",
    )
    if (
        completeness["kind"] != _COMPLETENESS_KIND
        or completeness["tail_policy"] != _TAIL_POLICY
    ):
        raise ValueError("closed projection lacks exact complete-replacement semantics")

    payload = _ir_from_closed_projection(bundle["primary_ir"], path="primary_ir")
    if payload.kind is not IRNodeKind.SECTION or payload.label != "2":
        raise ValueError("primary_ir is not section 2")
    leftover_completeness_attrs = (
        "lawvm_tail_policy",
        "lawvm_payload_completeness_kind",
        "lawvm_materialization_policy",
    )
    if any(key in payload.attrs for key in leftover_completeness_attrs):
        raise ValueError("primary_ir already carries leftover completeness attrs")
    # Completeness is proved by the typed payload_completeness witness above.
    # Reconstruction must not stamp leftover lawvm_* attrs onto live IR.

    prefix = prefix_snapshot.to_ir_node()
    target_before = resolve_required(prefix, target_path)
    candidate = replace_at_required(prefix, target_path, payload)
    return _FiDenotationDerivation(
        closed_operation_commitment=content_address(
            _CLOSED_PROJECTION_DOMAIN,
            cast("JsonValue", operation),
        ),
        target_before_snapshot=ImmutableIRStateSnapshot(
            exclusively_owned_root=target_before
        ),
        reconstructed_payload_snapshot=ImmutableIRStateSnapshot(
            exclusively_owned_root=payload
        ),
        reconstructed_candidate_snapshot=ImmutableIRStateSnapshot(
            exclusively_owned_root=candidate
        ),
    )


def _exact_mapping(
    value: object,
    expected_keys: frozenset[str],
    path: str,
) -> dict[str, object]:
    if type(value) is not dict:
        raise TypeError(f"{path} must be an exact object")
    mapping = cast("dict[str, object]", value)
    if frozenset(mapping) != expected_keys:
        raise ValueError(f"{path} has missing or surplus fields")
    return mapping


def _ir_from_closed_projection(value: object, *, path: str) -> IRNode:
    mapping = _exact_mapping(value, _IR_KEYS, path)
    kind = mapping["kind"]
    label = mapping["label"]
    text = mapping["text"]
    attrs = mapping["attrs"]
    children = mapping["children"]
    if type(kind) is not str:
        raise TypeError(f"{path}.kind must be exactly str")
    if label is not None and type(label) is not str:
        raise TypeError(f"{path}.label must be exactly str or null")
    if type(text) is not str:
        raise TypeError(f"{path}.text must be exactly str")
    if type(attrs) is not dict:
        raise TypeError(f"{path}.attrs must be an exact object")
    if type(children) is not list:
        raise TypeError(f"{path}.children must be an exact list")
    return IRNode(
        kind=IRNodeKind(kind),
        label=label,
        text=text,
        attrs=cast(
            "dict[str, object]",
            _closed_attrs(cast("dict[str, object]", attrs), path=f"{path}.attrs"),
        ),
        children=tuple(
            _ir_from_closed_projection(child, path=f"{path}.children[{index}]")
            for index, child in enumerate(cast("list[object]", children))
        ),
    )


def _closed_attrs(value: object, *, path: str) -> object:
    if value is None or type(value) in {str, int, bool}:
        return value
    if type(value) is list:
        return tuple(
            _closed_attrs(inner, path=f"{path}[{index}]")
            for index, inner in enumerate(cast("list[object]", value))
        )
    if type(value) is dict:
        mapping = cast("dict[object, object]", value)
        if any(type(key) is not str for key in mapping):
            raise TypeError(f"{path} keys must be exactly str")
        return {
            cast("str", key): _closed_attrs(inner, path=f"{path}.{key}")
            for key, inner in mapping.items()
        }
    raise TypeError(f"{path} contains unsupported exact type {type(value).__name__}")


def _rejected(
    code: FiRepeatedShadowRejectionCode,
    error: Exception,
) -> FiRepeatedShadowRejected:
    return FiRepeatedShadowRejected(
        code=code,
        diagnostic=nfc(str(error).strip())[:400] or type(error).__name__,
    )


__all__ = [
    "FI_DRAFT_APPLY_CODE_REF",
    "FI_DRAFT_DETERMINISTIC_RUNNER_REF",
    "FiClosedProjectionReconstruction",
    "FiDryRunTransitionVerificationResult",
    "FiDryRunTransitionVerified",
    "FiPromotionDossierProjectionResult",
    "FiRepeatedShadowAgreed",
    "FiRepeatedShadowRejected",
    "FiRepeatedShadowRejectionCode",
    "project_fi_draft_promotion_dossier",
    "verify_fi_draft_dry_run_transition",
]
