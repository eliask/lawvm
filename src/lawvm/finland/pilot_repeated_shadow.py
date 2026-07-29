"""Closed-projection reconstruction and shadow comparison for the FI pilot.

This evidence-only coordinator consumes the process-private exact scheduled
operation immediately after the production fold.  Before either shadow runs,
it independently reconstructs the one supported operation's expected state
from immutable closed-operation bytes and the detached prefix snapshot.  It
then requires two distinct ``ReplayState`` graphs to produce that exact state.

AGENTS.md §2.6a lifecycle: stop at the pinned single-operation pilot and add no
public proof/authority schema; bank only the closed-projection denotation and
comparison evidence; stop if another FI preparation rule is needed; replace
this seam with the formal dry-run verifier and delete it when that verifier
owns the same real process input.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import ClassVar, Literal, TypeAlias, cast

from lawvm.core.compile_result import StrictProfile
from lawvm.core.filter_result import FilterResult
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
from lawvm.core.promotion_chain_carriers.evidence import AuthorizationAssessment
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
)
from lawvm.core.promotion_chain_carriers.transition_account_validation import (
    AccountLocalResolverEvidence,
    AccountLocalSubjectPopulation,
    TransitionAccountPreflightRejection,
    TransitionAccountPreflightRejectionCode,
    TransitionAccountPreflightResult,
    TransitionSelectionCoordinates,
)
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.stage_result import CoverageCertificate
from lawvm.core.tree_ops import replace_at_required, resolve_required
from lawvm.finland.pilot_apply_capture import (
    FiPilotSectionApplyCaptureRejected,
    FiPilotSectionApplyExecutionInput,
)
from lawvm.finland.pilot_text_occurrence import FI_PILOT_TARGET_WORK_ID
from lawvm.finland.pilot_candidate_apply_join import FiPilotCandidateApplyJoin
from lawvm.finland.pilot_authorization_assessment import (
    FiPilotPromotionAssessmentPolicy,
    validate_fi_pilot_authorization_assessment,
)
from lawvm.finland.execution_subject_adapter import (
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
    FiPreApplyOccupancyAssessed,
    FiPreApplyOccupancyAssessmentStatus,
)
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes, nfc

_CLOSED_PROJECTION_DOMAIN = "fi.pilot.closed_projection_denotation_input.v1"
_RUNNER_PROFILE_MANIFEST_DOMAIN = "fi.pilot.runner_profile_manifest.v0"
_APPLY_PROFILE_MANIFEST_DOMAIN = "fi.pilot.apply_profile_manifest.v0"

# Maintained semantic declarations for the narrow repeated-shadow pilot.
# Bank only exact context-ref equality for this pinned pilot; stop before code
# identity or full-runner equivalence.  Replace/delete these declarations and
# the pilot receipt when a formal dry-run verifier resolves runner/apply
# artifacts.  The named entrypoints describe the intended profile; they are
# not source-byte, binary, callable-identity, or invocation attestations.
FI_PILOT_DETERMINISTIC_RUNNER_REF = ArtifactRef(
    artifact_type="deterministic_runner",
    artifact_id="lawvm.fi.pilot.repeated-shadow-profile.v0",
    content_hash=content_address(
        _RUNNER_PROFILE_MANIFEST_DOMAIN,
        {
            "entrypoint": (
                "lawvm.finland.pilot_repeated_shadow:"
                "run_fi_pilot_repeated_shadow"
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
FI_PILOT_APPLY_CODE_REF = ArtifactRef(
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


@dataclass(frozen=True, slots=True)
class FiPilotTransitionPreflightChecked:
    """Pilot-local two-run checked-content repeatability receipt.

    Both separately allocated shadow batches traverse the maintained FI/core
    preflight independently and yield distinct but value-equal checked
    contents.  This remains repeatability evidence, not a dry-run proof,
    independent legal verification, runner provenance, or mutation authority.
    Delete/replace it when the formal FI runner verifier owns invocation-time
    context/selection and resolves the declared artifacts to the callable run.
    """

    first_checks: FiTransitionAccountPreflightChecked
    second_checks: FiTransitionAccountPreflightChecked
    execution_subject_root: str
    prefix_state_root: str
    reconstructed_after_state_root: str

    authorizes_mutation: ClassVar[bool] = False
    proves_runner_provenance: ClassVar[bool] = False
    proves_context_profile_compatibility: ClassVar[bool] = True
    proves_two_run_checked_content_repeatability: ClassVar[bool] = True
    proves_dry_run_transition: ClassVar[bool] = False
    proves_independent_verification: ClassVar[bool] = False
    proves_target_work_selection: ClassVar[bool] = False
    proves_temporal_selection: ClassVar[bool] = False
    emits_transition_account: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if (
            type(self.first_checks) is not FiTransitionAccountPreflightChecked
            or type(self.second_checks) is not FiTransitionAccountPreflightChecked
        ):
            raise TypeError(
                "both checks must be exactly FiTransitionAccountPreflightChecked"
            )
        if (
            self.first_checks is self.second_checks
            or self.first_checks.core_checks is self.second_checks.core_checks
            or self.first_checks.core_checks._captured_content
            is self.second_checks.core_checks._captured_content
        ):
            raise ValueError("two-run receipt requires distinct checked objects")
        if self.first_checks != self.second_checks:
            raise ValueError("two-run checked contents differ")
        for field_name, value in (
            ("execution_subject_root", self.execution_subject_root),
            ("prefix_state_root", self.prefix_state_root),
            (
                "reconstructed_after_state_root",
                self.reconstructed_after_state_root,
            ),
        ):
            if not is_content_hash(value):
                raise ValueError(f"{field_name} must be a canonical content hash")
        for checks in (self.first_checks, self.second_checks):
            core = checks.core_checks
            if (
                core.execution_subject_root != self.execution_subject_root
                or core.before_state_root != self.prefix_state_root
                or core.after_state_root != self.reconstructed_after_state_root
            ):
                raise ValueError(
                    "checked roots differ from the reconstructed pilot transition"
                )


FiPilotTransitionPreflightResult: TypeAlias = (
    TransitionAccountPreflightResult | FiPilotTransitionPreflightChecked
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


class FiPilotRepeatedShadowRejectionCode(StrEnum):
    OUT_OF_SCOPE = "out_of_scope"
    INPUT_MISMATCH = "input_mismatch"
    RECONSTRUCTION_REJECTED = "reconstruction_rejected"
    EXECUTION_DISAGREEMENT = "execution_disagreement"
    SHADOW_NOT_CANDIDATE = "shadow_not_candidate"
    RECONSTRUCTED_ROOT_MISMATCH = "reconstructed_root_mismatch"


@dataclass(frozen=True, slots=True)
class FiPilotRepeatedShadowRejected:
    code: FiPilotRepeatedShadowRejectionCode
    diagnostic: str
    first_result: FiPromotionShadowResult | None = None
    second_result: FiPromotionShadowResult | None = None
    upstream_join_result: (
        FiPilotCandidateApplyJoin | FiPilotSectionApplyCaptureRejected | None
    ) = None

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    proves_dry_run_transition: ClassVar[bool] = False
    proves_independent_verification: ClassVar[bool] = False
    proves_atomic_commit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.code) is not FiPilotRepeatedShadowRejectionCode:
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
            FiPilotCandidateApplyJoin,
            FiPilotSectionApplyCaptureRejected,
        }:
            raise TypeError("upstream_join_result has the wrong exact result type")


@dataclass(frozen=True, slots=True)
class _FiPilotDenotationDerivation:
    closed_operation_commitment: str
    target_before_snapshot: ImmutableIRStateSnapshot
    reconstructed_payload_snapshot: ImmutableIRStateSnapshot
    reconstructed_candidate_snapshot: ImmutableIRStateSnapshot


@dataclass(frozen=True, slots=True)
class _FiPilotReconstructionValidation:
    candidate_root: str
    execution_subject_root: str
    resolver_binding_account_leaf_hash: str


@dataclass(frozen=True, slots=True)
class FiPilotClosedProjectionReconstruction:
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

    def recompute_validation(self) -> _FiPilotReconstructionValidation:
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
        member_projection = cast(
            "dict[str, JsonValue]",
            member.to_canonical_dict(),
        )["closed_executable_operation"]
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
        return _FiPilotReconstructionValidation(
            candidate_root=derived.reconstructed_candidate_snapshot.snapshot_root,
            execution_subject_root=subject.execution_subject_root,
            resolver_binding_account_leaf_hash=(
                resolver_record.resolver_binding_account_leaf_hash
            ),
        )


@dataclass(frozen=True, slots=True)
class FiPilotRepeatedShadowAgreed:
    """Two shadow results equal one independently reconstructed denotation."""

    first_result: FiPromotionShadowExecuted
    second_result: FiPromotionShadowExecuted
    prefix_snapshot_root: str
    upstream_join: FiPilotCandidateApplyJoin
    authorization_assessment: AuthorizationAssessment
    assessment_policy: FiPilotPromotionAssessmentPolicy | None
    reconstruction: FiPilotClosedProjectionReconstruction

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
        if type(self.reconstruction) is not FiPilotClosedProjectionReconstruction:
            raise TypeError(
                "reconstruction must be exactly FiPilotClosedProjectionReconstruction"
            )
        if type(self.upstream_join) is not FiPilotCandidateApplyJoin:
            raise TypeError("upstream_join must be exactly FiPilotCandidateApplyJoin")
        self.upstream_join.recompute_validation()
        validate_fi_pilot_authorization_assessment(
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
            or candidate.snapshot_root
            != validation.candidate_root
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
                != self.reconstruction.execution_subject_member.operation_id
                or landed is None
                or landed.receipt.op_id != audit.op_id
                or landed.audit.op_id != audit.op_id
            ):
                raise ValueError(
                    "shadow batch identity, snapshots, or execution subject are stale "
                    "or differ from the reconstructed operation"
                )


FiPilotRepeatedShadowResult: TypeAlias = (
    FiPilotRepeatedShadowAgreed | FiPilotRepeatedShadowRejected
)


@dataclass(frozen=True, slots=True)
class _FiPilotTransitionInputs:
    execution_subject: ExecutionSubjectDescriptor
    occurrence_population: AccountLocalSubjectPopulation
    resolver_evidence: AccountLocalResolverEvidence


def _fi_pilot_transition_inputs(
    join: FiPilotCandidateApplyJoin,
) -> _FiPilotTransitionInputs:
    if type(join) is not FiPilotCandidateApplyJoin:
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
                    candidate_id=member.candidate_claim.candidate_id,
                    op_id_trace=member.operation_id,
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
    return _FiPilotTransitionInputs(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=AccountLocalResolverEvidence(
            resolver_bindings=(join.resolver_record,)
        ),
    )


def _pilot_transition_preflight_rejected(
    code: TransitionAccountPreflightRejectionCode,
    message: str,
    *,
    carrier_path: str,
) -> TransitionAccountPreflightResult:
    return TransitionAccountPreflightResult(
        rejection=TransitionAccountPreflightRejection(
            code=code,
            message=nfc(message.strip())[:400],
            carrier_path=carrier_path,
        )
    )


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


def finalize_fi_pilot_transition_preflight(
    *,
    agreement: FiPilotRepeatedShadowAgreed,
    transition_context: TransitionContextDescriptorV2,
    selection: TransitionSelectionCoordinates,
) -> FiPilotTransitionPreflightResult:
    """Drive the real pilot agreement through the maintained V2 account seam.

    The caller owns the checkpoint, semantic-registry references, capture
    boundary, and selection.  This adapter neither synthesizes those facts nor
    emits an account or authority; it propagates the neutral/FI preflight
    terminal unchanged.
    """

    if type(agreement) is not FiPilotRepeatedShadowAgreed:
        return _pilot_transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
            "pilot agreement has the wrong exact carrier type",
            carrier_path="agreement",
        )
    try:
        agreement.recompute_validation()
        transition_inputs = _fi_pilot_transition_inputs(
            agreement.upstream_join
        )
    except (AttributeError, TypeError, ValueError) as error:
        return _pilot_transition_preflight_rejected(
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
        if checkpoint.work_id != FI_PILOT_TARGET_WORK_ID:
            return _pilot_transition_preflight_rejected(
                TransitionAccountPreflightRejectionCode.FRONTEND_TARGET_WORK_MISMATCH,
                "pilot checkpoint work differs from the source-proven target work",
                carrier_path="transition_context.checkpoint.work_id",
            )
        valid_from = (
            agreement.upstream_join.member.candidate_claim.effective_time_scope.valid_from
        )
        if checkpoint.as_of != valid_from:
            return _pilot_transition_preflight_rejected(
                TransitionAccountPreflightRejectionCode.FRONTEND_EFFECTIVE_TIME_MISMATCH,
                "pilot checkpoint date differs from the source-proven effective date",
                carrier_path="transition_context.checkpoint.as_of",
            )
        if (
            transition_context.deterministic_runner_ref
            != FI_PILOT_DETERMINISTIC_RUNNER_REF
        ):
            return _pilot_transition_preflight_rejected(
                TransitionAccountPreflightRejectionCode.FRONTEND_EXECUTION_PROFILE_MISMATCH,
                "pilot context does not match the declared repeated-shadow "
                "runner profile reference",
                carrier_path="transition_context.deterministic_runner_ref",
            )
        if transition_context.apply_code_ref != FI_PILOT_APPLY_CODE_REF:
            return _pilot_transition_preflight_rejected(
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
        return _pilot_transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
            "pilot agreement does not carry two exact closed transition batches",
            carrier_path="agreement.first_result/second_result.batch_result",
        )
    if first_batch is second_batch:
        return _pilot_transition_preflight_rejected(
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
        assert type(result) is FiTransitionAccountPreflightChecked
        checked_results.append(result)
    first_checks, second_checks = checked_results
    if (
        first_checks is second_checks
        or first_checks.core_checks is second_checks.core_checks
        or first_checks.core_checks._captured_content
        is second_checks.core_checks._captured_content
        or first_checks != second_checks
    ):
        return _pilot_transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.FRONTEND_CHECKED_CONTENT_REPEATABILITY_UNPROVEN,
            "two FI/core preflights did not yield distinct value-equal checked contents",
            carrier_path="agreement.first_result/second_result.batch_result",
        )
    reconstruction = agreement.reconstruction.recompute_validation()
    return FiPilotTransitionPreflightChecked(
        first_checks=first_checks,
        second_checks=second_checks,
        execution_subject_root=reconstruction.execution_subject_root,
        prefix_state_root=agreement.prefix_snapshot_root,
        reconstructed_after_state_root=reconstruction.candidate_root,
    )


def run_fi_pilot_repeated_shadow(
    *,
    observed_input: FiPilotSectionApplyExecutionInput,
    join: FiPilotCandidateApplyJoin,
    authorization_assessment: AuthorizationAssessment,
    assessment_policy: FiPilotPromotionAssessmentPolicy | None,
    context: StatuteContext,
    amendment_id: str,
    replay_mode: Literal["official_consolidation", "legal_pit"],
    strict_profile: StrictProfile | None,
) -> FiPilotRepeatedShadowResult:
    """Reconstruct the expected state, then compare two existing shadow runs."""

    try:
        if type(join) is not FiPilotCandidateApplyJoin:
            raise TypeError("join must be exactly FiPilotCandidateApplyJoin")
        validate_fi_pilot_authorization_assessment(
            join.qualification,
            assessment_policy,
            authorization_assessment,
        )
        reconstruction = _reconstruct_closed_projection_denotation(join)
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        return _rejected(
            FiPilotRepeatedShadowRejectionCode.RECONSTRUCTION_REJECTED,
            error,
        )

    try:
        if type(observed_input) is not FiPilotSectionApplyExecutionInput:
            raise TypeError("observed_input must be the exact process-private carrier")
        if observed_input.capture != join.capture:
            raise ValueError("candidate/apply join does not own the observed capture")
        transition_inputs = _fi_pilot_transition_inputs(join)
        member = join.member
        binding = FiPromotionShadowApplyBinding(
            member=member,
            resolver_record=join.resolver_record,
            resolved_op=observed_input.resolved_op,
        )
        if (
            observed_input.atomic_subsection_wave_authorization_present
            or observed_input.atomic_subsection_wave_block_present
        ):
            raise ValueError(
                "the pilot shadow executor does not model atomic subsection wave inputs"
            )
    except (AttributeError, TypeError, ValueError) as error:
        return _rejected(
            FiPilotRepeatedShadowRejectionCode.INPUT_MISMATCH,
            error,
        )

    def execute_once() -> FiPromotionShadowResult:
        return run_fi_promotion_shadow_batch(
            FiPromotionShadowRequest(
                execution_subject=transition_inputs.execution_subject,
                occurrence_population=transition_inputs.occurrence_population,
                resolver_evidence=transition_inputs.resolver_evidence,
                ordered_bindings=(binding,),
                starting_state=ReplayState(
                    ir=observed_input.capture.prefix_state.to_ir_node(),
                    revision=observed_input.capture.prefix_revision,
                ),
                context=context,
                amendment_id=amendment_id,
                replay_mode=replay_mode,
                strict_profile=strict_profile,
                path_hint=observed_input.path_hint,
                standalone_section_targets=(
                    observed_input.standalone_section_targets
                ),
                migration_history_seed=observed_input.migration_history_seed,
                replay_history_seed=observed_input.replay_history_seed,
            )
        )

    first = execute_once()
    second = execute_once()
    if first != second:
        return FiPilotRepeatedShadowRejected(
            code=FiPilotRepeatedShadowRejectionCode.EXECUTION_DISAGREEMENT,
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
        return FiPilotRepeatedShadowRejected(
            code=FiPilotRepeatedShadowRejectionCode.SHADOW_NOT_CANDIDATE,
            diagnostic="matching shadow runs did not produce two complete candidates",
            first_result=first,
            second_result=second,
        )
    expected_root = reconstruction.reconstructed_candidate_snapshot.snapshot_root
    first_candidate = first.candidate_snapshot
    second_candidate = second.candidate_snapshot
    assert first_candidate is not None
    assert second_candidate is not None
    if (
        first_candidate.snapshot_root != expected_root
        or second_candidate.snapshot_root != expected_root
    ):
        return FiPilotRepeatedShadowRejected(
            code=FiPilotRepeatedShadowRejectionCode.RECONSTRUCTED_ROOT_MISMATCH,
            diagnostic=(
                "matching FI pilot shadows differ from the independently "
                "reconstructed closed-projection denotation"
            ),
            first_result=first,
            second_result=second,
        )
    return FiPilotRepeatedShadowAgreed(
        first_result=first,
        second_result=second,
        prefix_snapshot_root=observed_input.capture.prefix_state.snapshot_root,
        upstream_join=join,
        authorization_assessment=authorization_assessment,
        assessment_policy=assessment_policy,
        reconstruction=reconstruction,
    )


def _reconstruct_closed_projection_denotation(
    join: FiPilotCandidateApplyJoin,
) -> FiPilotClosedProjectionReconstruction:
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
    member_projection = cast(
        "dict[str, JsonValue]",
        join.member.to_canonical_dict(),
    )["closed_executable_operation"]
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
    return FiPilotClosedProjectionReconstruction(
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
) -> _FiPilotDenotationDerivation:
    """Pure live derivation retained by the positive evidence carrier."""

    if type(canonical) is not str:
        raise TypeError("canonical closed projection must be exactly str")
    if type(prefix_snapshot) is not ImmutableIRStateSnapshot:
        raise TypeError("prefix_snapshot must be exactly ImmutableIRStateSnapshot")
    if prefix_snapshot.snapshot_root != prefix_snapshot.recompute_root():
        raise ValueError("prefix_snapshot carries a stale snapshot root")
    if target_path != _RESOLVER_TARGET_PATH:
        raise ValueError("denotation derivation is scoped only to the pilot target")

    def closed_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"closed projection contains duplicate key {key!r}")
            result[key] = value
        return result

    parsed = json.loads(canonical, object_pairs_hook=closed_object)
    operation = _exact_mapping(parsed, _EXPECTED_TOP_LEVEL_KEYS, "closed projection")
    if canonical_json_bytes(cast("JsonValue", operation)).decode("utf-8") != canonical:
        raise ValueError("closed projection bytes are not canonical")
    if operation["projection_schema"] != {
        "adapter_id": "fi.execution_subject_adapter",
        "adapter_version": "v6",
        "read_set_manifest_id": "fi.execution_subject_read_set.v5",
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
    marker_values = {
        "lawvm_tail_policy": _TAIL_POLICY,
        "lawvm_payload_completeness_kind": _COMPLETENESS_KIND,
    }
    if any(key in payload.attrs for key in marker_values):
        raise ValueError("primary_ir already carries reconstruction-owned markers")
    payload = replace(payload, attrs={**dict(payload.attrs), **marker_values})

    prefix = prefix_snapshot.to_ir_node()
    target_before = resolve_required(prefix, target_path)
    candidate = replace_at_required(prefix, target_path, payload)
    return _FiPilotDenotationDerivation(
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
    code: FiPilotRepeatedShadowRejectionCode,
    error: Exception,
) -> FiPilotRepeatedShadowRejected:
    return FiPilotRepeatedShadowRejected(
        code=code,
        diagnostic=nfc(str(error).strip())[:400] or type(error).__name__,
    )


__all__ = [
    "FI_PILOT_APPLY_CODE_REF",
    "FI_PILOT_DETERMINISTIC_RUNNER_REF",
    "FiPilotTransitionPreflightChecked",
    "FiPilotTransitionPreflightResult",
    "FiPilotClosedProjectionReconstruction",
    "FiPilotRepeatedShadowAgreed",
    "FiPilotRepeatedShadowRejected",
    "FiPilotRepeatedShadowRejectionCode",
    "FiPilotRepeatedShadowResult",
    "finalize_fi_pilot_transition_preflight",
    "run_fi_pilot_repeated_shadow",
]
