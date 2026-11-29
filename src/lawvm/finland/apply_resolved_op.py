"""Typed resolved-op apply boundary with replay evidence."""

import datetime as dt
import json
import logging
import contextvars
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, field, replace as dc_replace
from typing import TYPE_CHECKING, Literal, final

from lawvm.core.canonical_intent import Move, Relabel
from lawvm.contracts import WireValue
from lawvm.core.compile_result import SourcePathology, StrictProfile
from lawvm.core.ir import IRNode, LegalOperation
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.temporal import TemporalEvent
from lawvm.core.temporal import TemporalEventBindingMode
from lawvm.core.timeline_temporal_events import (
    TemporalEventSelectionAccount,
    TemporalOperationSelectionInput,
    build_temporal_event_selection_account,
    matching_temporal_events_for_op,
    temporal_event_execution_date,
)
from lawvm.core.mutation_accounting import (
    MutationAccountingResult,
    observed_vs_declared_cross_check,
)
from lawvm.core.mutation_boundary import (
    TreePath,
    TreePaths,
    diff_ir_paths_identity_pruned,
    paths_related,
)
from lawvm.core.mutation_boundary_proof import (
    MUTATION_BOUNDARY_FINDING_AT_OP_CODE,
    MUTATION_BOUNDARY_VIOLATION_AT_OP_CODE,
    verify_per_op,
)
from lawvm.core.occupancy import (
    InvalidOccupancyTransition,
    OccupancyAction,
    validate_transition,
)
from lawvm.core.execution_authorization import AssessmentVerdict, ExecutionAuthorization
from lawvm.core.observation_registry import make_bound_prefix_observation
from lawvm.core.observed_write_audit import (
    COMPLETE_SECTION_REPLACE_AUDIT_REFINEMENT_PROFILE,
    ObservedCompleteSectionReplaceAuditRefinement,
    ObservedWriteAudit,
    build_observed_write_audit,
)
from lawvm.core.phase_result import Finding
from lawvm.core.provenance import MigrationEvent
from lawvm.core.branch_authority import branch_context_from_source
from lawvm.core.promotion_chain_carriers.hashing import (
    canonical_json_bytes,
    canonical_json_hash,
)
from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
from lawvm.core.stage_result import (
    AuthoritySurface,
    CoverageCertificate,
    EMPTY_EVIDENCE,
    EvidenceBundle,
    NEUTRAL_AUTHORITY,
    Residual,
    StageResult,
)
from lawvm.core.source_witness import DigestWitness, SourceWitness
from lawvm.core.tree_ops import (
    insert_sorted,
    normalized_label_key,
    receipt_from_diff,
    remove_at,
    replace_at,
    replace_at_required,
    resolve,
)
from lawvm.core.write_receipt import (
    DivergenceKind,
    WriteReceipt,
    _paths_consistent_under_prefix,
    receipt_address_string,
)
from lawvm.finland._receipt_path_norm import (
    _qualify_canonical_receipt_storage_path,
    _normalize_receipt_path_for_comparison,
    _resolve_canonical_receipt_path,
    fi_mutation_boundary_strip_prefix_for_ir_diff,
)
from lawvm.finland.apply_op_closure_sweeps import (
    gate_unknown_attestation_policy,
    run_per_op_closure_sweeps,
)
from lawvm.finland.apply_replay_authorization import (
    WRITE_RECEIPT_VIOLATION_FINDING_CODE,
    op_apply_outcome_consistent,
)
from lawvm.finland.apply_ir_ops import (
    _relabel_chapter_ir,
    _relabel_paragraph_ir,
    _relabel_section_ir,
    _relabel_subsection_ir,
)
from lawvm.finland.apply_events import (
    ApplyMutationEvent,
    FI_SUBSECTION_HEADING_PAYLOAD_PROJECTION_RULE_ID,
    _emit_apply_mutation_event_for_rop,
)
from lawvm.finland.apply import _apply_op_with_attempt_recorder
from lawvm.finland.apply_policy import (
    FiOccupancyPolicyEvaluation,
    FiOccupancyPolicyEvaluationDisposition,
    evaluate_fi_occupancy_policy,
)
from lawvm.finland.apply_subsection_ops import InsertTargetResolutionError
from lawvm.finland.migration_ledger import MigrationLedger
from lawvm.finland.replay_capture import ReplayLegalOperationCaptureList
from lawvm.finland.source_normalization_kinds import (
    EXPRESSION_PAYLOAD_SOURCE_POSITIONAL_WITNESS_ATTR,
    FI_EMBEDDED_PARAGRAPH_SPLIT_LABELS_ATTR,
)
from lawvm.finland.source_normalize import strip_native_source_positional_witnesses
from lawvm.finland.relabel_identity import (
    FI_ATOMIC_SUBSECTION_RELABEL_WAVE_RULE_ID,
    AtomicSubsectionRelabelAuthorization,
    AtomicSubsectionWaveBlock,
)
from lawvm.finland.apply_typed_dispatch import (
    apply_authorized_atomic_subsection_terminal_relabel,
)
from lawvm.core.recovery_kind import RecoveryKind, coerce_recovery_kind
from lawvm.finland.op_provenance import (
    AcceptanceMode,
    Recovered,
    RecognizerId,
    admits,
    has_recognizer,
    mode_for,
)
from lawvm.finland.scoped_section_resolver import (
    resolve_scoped_section_insert_parent,
    section_candidate_paths_for_write,
)
from lawvm.finland.ops import (
    FailedOp,
    ResolvedOp,
    SectionPathResolution,
    SectionPathResolutionReason,
)
from lawvm.finland.promotion_occupancy import (
    FiPreApplyOccupancyAssessment,
    FiPreApplyOccupancyAssessed,
    FiPreApplyOccupancyNotApplicable,
    FiPreApplyOccupancyUnresolved,
    FiPromotionPreApplyOccupancyInput,
    FiPromotionApplySequencer,
    assess_fi_promotion_preapply_occupancy_at_apply_boundary,
    _resolver_legal_path_equivalence,
)
from lawvm.finland.apply_policy import (
    FiSectionResolverAttempt,
    FiSectionResolverAttemptRecorder,
)
from lawvm.core.promotion_chain_carriers.execution_subject import (
    ExecutionSubjectDescriptor,
    ExecutionSubjectMember,
    SubjectKind,
)
from lawvm.core.promotion_chain_carriers.transition_account import (
    ResolverBindingAccountRecord,
    capture_resolver_binding_account_record,
)
from lawvm.finland.execution_subject_adapter import (
    fi_composite_operation_projection_for_resolved_op,
    extract_closed_executable_operation,
)
from lawvm.finland.ordinary_apply_subject_crosswalk import (
    FiOrdinaryApplySubjectCrosswalk,
    FiOrdinaryApplyResolverAttemptProjection,
    FiOrdinaryApplySubjectCrosswalkCode,
    FiOrdinaryApplySubjectCrosswalkRejection,
    build_fi_ordinary_apply_subject_crosswalk,
    project_fi_ordinary_apply_resolved_operation,
)
from lawvm.finland.promotion_apply_occurrence import (
    FiAppliedOperationValidationFrame,
    FiExpiredTemporarySectionInsertProof,
    FiPromotionApplyExceptionPhase,
    FiFailedApplyRecord,
    FiLandedPathState,
    FiLandedWriteEvidence,
    FiMutationBoundaryAccount,
    FiMutationBoundaryDisposition,
    FiOccurrenceProjectionResidual,
    FiOccurrenceProjectionSource,
    FiPromotionApplyAudit,
    FiPromotionApplyOccurrence,
    FiPromotionApplyTerminalResidual,
    FiPromotionApplyTerminalStatus,
    _execution_contract_hash,
    capture_fi_migration_event,
    observe_fi_idempotent_no_write,
)
from lawvm.finland.fi_creation_population import (
    FiCreationApplyObservation,
    capture_fi_creation_apply_observation,
)
# Public companion accounting seam for callers that already depend on this
# apply boundary.  The explicit same-name alias is a deliberate re-export; the
# finalizer remains implemented in its FI-local module and has no mutation
# authority.
from lawvm.finland.promotion_apply_batch import (
    finalize_fi_promotion_apply_batch as finalize_fi_promotion_apply_batch,
)
from lawvm.finland.replay_notices import replay_print as _replay_print
from lawvm.finland.source_pathology import (
    FI_RENUMBER_DESTINATION_PAYLOAD_ABSENT_SOURCE_RULE_ID,
    FI_RENUMBER_DESTINATION_PAYLOAD_SOURCE_ABSENT_CODE,
)
from lawvm.finland.standalone_targets import StandaloneSectionTarget
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.substrate.canonical_json import nfc

logger = logging.getLogger(__name__)

FI_VTS_CROSS_STATUTE_TARGET_RESOLUTION_RULE_ID = (
    "fi.vts.cross_statute_target_resolution.v1"
)
FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID = (
    "fi.timeline.part_container_scope_rebind.v1"
)

def _part_container_scope_rebind_prefix(
    rop: ResolvedOp,
    *,
    target_path: TreePath,
    observed_paths: TreePaths,
) -> TreePath | None:
    """Prove a typed FI operation's rebind into one enclosing part.

    Some FI source clauses name a chapter/section and a typed live-section
    resolver lands the write under a document ``part``.  The part is allowed
    only with a non-fallback scope witness, and only when every observed path
    has the exact same one-step ``part`` prefix followed by the canonical
    operation target.  This is a recovery-region witness for the
    mutation-boundary gate; it does not alter the LegalOperation target or
    manufacture a target from text.  Facets and ordinary descendants use the
    same structural proof because the container distinction is about the
    source-backed address frame, not the payload kind.
    """

    scope = rop.resolved_scope_confidence
    if scope is None or scope.rung_id == "fallback":
        return None
    if not target_path or target_path[0][0] == "part" or not observed_paths:
        return None
    prefixes: set[TreePath] = set()
    for raw_path in observed_paths:
        path = _normalize_receipt_path_for_comparison(raw_path)
        if (
            len(path) < len(target_path) + 1
            or path[0][0] != "part"
            or not path[0][1]
            or path[1 : len(target_path) + 1] != target_path
        ):
            return None
        prefixes.add(path[: len(target_path) + 1])
    return next(iter(prefixes)) if len(prefixes) == 1 else None


def _part_container_scope_repeal_target(
    rop: ResolvedOp,
    *,
    target_path: TreePath,
    observed_paths: TreePaths,
) -> TreePath | None:
    """Prove a whole-section repeal whose diff is only its enclosing host.

    Removing the only changed section child leaves the identity-pruned diff at
    the enclosing ``part/chapter`` host.  That host is the recovery boundary;
    the returned path is the *typed* qualified section target that a later
    receipt refinement may publish.  This is deliberately limited to explicit
    whole-section REPEAL scope and one exact host path, so a parent diff cannot
    authorize a sibling or an inferred section.
    """

    scope = rop.resolved_scope_confidence
    if (
        scope is None
        or scope.rung_id == "fallback"
        or rop.resolved_action_type != "REPEAL"
        or not target_path
        or target_path[0][0] == "part"
        or target_path[-1][0] != "section"
        or len(observed_paths) != 1
    ):
        return None
    observed = _normalize_receipt_path_for_comparison(observed_paths[0])
    if not observed or observed[0][0] != "part" or not observed[0][1]:
        return None
    # A destructive section write may be observed either at the physical
    # qualified section (the normal receipt path) or at its identity-pruned
    # part/chapter host (the mutation-boundary path).  Both are accepted only
    # when the typed source target is the exact suffix; neither form licenses
    # a sibling or a broader container.
    if len(observed) == len(target_path) + 1 and observed[1:] == target_path:
        return observed
    if len(observed) == len(target_path) and observed[1:] == target_path[:-1]:
        return (*observed, target_path[-1])
    return None


def _part_container_scope_repeal_host(
    rop: ResolvedOp,
    *,
    target_path: TreePath,
    observed_paths: TreePaths,
) -> TreePath | None:
    """Return the observed host path for a typed section-repeal rebind."""

    target = _part_container_scope_repeal_target(
        rop,
        target_path=target_path,
        observed_paths=observed_paths,
    )
    return target[:-1] if target is not None else None

if TYPE_CHECKING:
    from lawvm.finland.ordinary_candidate_population import (
        FiOrdinaryCandidateDossier,
    )
    from lawvm.finland.promotion_shadow_batch import (
        FiPromotionShadowRequest,
        FiPromotionShadowResult,
    )

# Stage-0 passive observed-vs-declared tree cross-check. Defaults ON: after each
# applied op the replay fold computes an identity-pruned structural diff of the
# before/after IR and verifies every observed changed path is explained by the
# op's declared mutation-event paths. It only records findings; it never alters
# replay behavior, so it is safe to leave enabled.
OBSERVED_MUTATION_CROSS_CHECK_ENABLED = True

ApplyDisposition = Literal[
    "APPLIED",
    "APPLY_FAILED",
    "NO_APPLY_PASS",
    "idempotent_no_write",
    "failed_before_write",
]
APPLY_RESOLVED_OP_AUDIT_KIND = "APPLY.RESOLVED_OP_AUDIT"
FI_APPLY_RESOLVED_OP_RULE_ID = "fi.apply.resolved_op"
FI_MUTATION_BOUNDARY_COORDINATE_PROJECTION_RULE_ID = (
    "fi.mutation_boundary.target_coordinate_projection.v1"
)
# Only addressable legal units may pull a coarse bound back from a deeper
# observed diff.  Facet/projection children (heading, section intro, content,
# etc.) must retain their physical landed path: timeline export owns those
# paths separately and a parent refinement would erase the facet mutation.
_RECEIPT_EXACT_BOUNDARY_KINDS: frozenset[str] = frozenset(
    {
        "chapter",
        "part",
        "section",
        "subsection",
        "paragraph",
        "subparagraph",
        "item",
    }
)


def _recovery_rule_ids_from_pathologies(
    pathologies: list[SourcePathology],
) -> tuple[str, ...]:
    """Project apply-owned pathology evidence onto the canonical receipt."""

    rule_ids: list[str] = []
    for pathology in pathologies:
        if (
            pathology.code
            == FI_RENUMBER_DESTINATION_PAYLOAD_SOURCE_ABSENT_CODE
        ):
            rule_ids.append(
                FI_RENUMBER_DESTINATION_PAYLOAD_ABSENT_SOURCE_RULE_ID
            )
        if pathology.code != "DESTRUCTIVE_SHAPE_LOSS_RISK":
            continue
        if pathology.detail.get("mutation_executed") is False:
            continue
        raw_recovery_kind = pathology.detail.get("recovery_kind")
        if isinstance(raw_recovery_kind, (str, RecoveryKind)):
            # SourcePathology freezes diagnostic detail at the evidence waist,
            # normalizing StrEnum values to their stable string form.  Re-enter
            # the closed vocabulary here; an unregistered value must fail loud
            # rather than silently dropping the recovery allowance from the
            # write receipt.
            rule_ids.append(coerce_recovery_kind(raw_recovery_kind).value)
        elif raw_recovery_kind is not None:
            raise TypeError(
                "FI recovery-kind pathology detail must be a string or RecoveryKind"
            )
    return tuple(dict.fromkeys(rule_ids))


def _recovery_rule_ids_from_mutation_events(
    events: tuple[ApplyMutationEvent, ...],
) -> tuple[str, ...]:
    """Project the one typed atomic-terminal recovery event onto its receipt."""
    recovery_rule = (
        RecoveryKind
        .SUBSECTION_RELABEL_EXPIRED_TEMPORARY_DESTINATION_CONSUME
        .value
    )
    return (
        (recovery_rule,)
        if any(
            event.outcome == "applied"
            and any(
                allowance.kind == "recovery_path"
                and allowance.rule_id == recovery_rule
                for allowance in event.declared_allowances
            )
            for event in events
        )
        else ()
    )


@dataclass(frozen=True, slots=True)
class ApplyResolvedOpAudit:
    """One visible audit record for a resolved op considered by apply."""

    source_statute: str
    source_effective: str
    source_expires: str
    op_id: str
    action_type: str
    description: str
    target_unit_kind: str
    target_norm: str
    target_chapter: str
    target_part: str
    target_paragraph: str
    target_item: str
    target_special: str
    disposition: ApplyDisposition

    def to_observation(self) -> dict[str, WireValue]:
        return {
            "kind": APPLY_RESOLVED_OP_AUDIT_KIND,
            "source_statute": self.source_statute,
            "detail": {
                "rule_id": FI_APPLY_RESOLVED_OP_RULE_ID,
                "source_effective": self.source_effective,
                "source_expires": self.source_expires,
                "op_id": self.op_id,
                "action_type": self.action_type,
                "description": self.description,
                "target_unit_kind": self.target_unit_kind,
                "target_norm": self.target_norm,
                "target_chapter": self.target_chapter,
                "target_part": self.target_part,
                "target_paragraph": self.target_paragraph,
                "target_item": self.target_item,
                "target_special": self.target_special,
                "disposition": self.disposition,
            },
        }


@dataclass(frozen=True, slots=True)
class ApplyResolvedOpRequest:
    """Semantic inputs for one ResolvedOp apply pass."""

    state: ReplayState
    ctx: StatuteContext
    rop: ResolvedOp
    amendment_id: str
    replay_mode: Literal["official_consolidation", "legal_pit"]
    path_hint: tuple[tuple[str, str], ...] | None = None
    standalone_section_targets: frozenset[StandaloneSectionTarget] = frozenset()
    migration_ledger: MigrationLedger | None = None
    strict_profile: StrictProfile | None = None
    error_prefix: str = ""
    force_apply_pass: bool = False
    promotion_preapply_occupancy_input: FiPromotionPreApplyOccupancyInput | None = None
    promotion_expected_preapply_occupancy_assessment: (
        FiPreApplyOccupancyAssessment | None
    ) = None
    atomic_subsection_wave_authorization: (
        AtomicSubsectionRelabelAuthorization | None
    ) = None
    atomic_subsection_wave_block: AtomicSubsectionWaveBlock | None = None
    # The production replay fold supplies its LawVM-owned capture list as a
    # read-only history view for this op.  Direct callers may continue to pass
    # the immutable tuple form.  The apply seam never mutates either carrier.
    replay_history_ops: (
        tuple[LegalOperation, ...] | ReplayLegalOperationCaptureList | None
    ) = None
    temporal_events: tuple[TemporalEvent, ...] = ()
    temporal_target_statute: str = ""
    ordinary_candidate_dossier: "FiOrdinaryCandidateDossier | None" = None
    ordinary_apply_subject_crosswalk: FiOrdinaryApplySubjectCrosswalk | None = None

    def __post_init__(self) -> None:
        if type(self.rop) is not ResolvedOp:
            raise TypeError(
                "FI_APPLY_REQUEST_OP_CARRIER_INVALID: structural admission "
                "requires an exact ResolvedOp, not an evidence relation"
            )
        if self.rop.resolved_target_address is None:
            raise ValueError(
                "FI_APPLY_REQUEST_TARGET_UNBOUND: structural admission requires "
                "a ResolvedOp with a bound target address"
            )


FI_APPLY_OP_WRITE_HELPER = "fi.apply.resolved_op_write"
_ITEM_INSERT_SUFFIX_RENUMBER_AUDIT_UNPROVED = "FI_ITEM_INSERT_SUFFIX_RENUMBER_AUDIT_UNPROVED"
# Strict-mode blocking code for a landed write whose conservation receipt does
# not cover the observed mutation footprint (ObservedWriteAudit.audit_status ==
# "violation") or whose bound→landed divergence is unexplained. This reuses the
# registered apply-boundary touch-outside-target violation code (coordinated
# with the mutation-boundary guard-liveness lane) rather than minting a new one.
# Imported from apply_replay_authorization (above) so the producer and the
# authority consumer share one literal and cannot silently diverge.


@dataclass(frozen=True, slots=True)
class ApplyResolvedOpSinks:
    """Mutable evidence/artifact channels for one ResolvedOp apply pass.

    ``write_receipts_out`` and ``write_audits_out`` are NON-Optional: every
    apply pass collects a conservation receipt + observed-write audit for each
    landed write by construction. A caller cannot run the apply path without
    providing the receipt accumulator — this closes the opt-in-None path where
    a production caller could omit the sink and let writes land un-audited.
    """

    write_receipts_out: list[WriteReceipt] = field(default_factory=list)
    write_audits_out: list[ObservedWriteAudit] = field(default_factory=list)
    lo_ops_out: list[LegalOperation] | None = None
    failed_ops_out: list[FailedOp] | None = None
    source_pathologies_out: list[SourcePathology] | None = None
    mutation_events_out: list[ApplyMutationEvent] | None = None
    findings_out: list[Finding] | None = None
    observed_touch_results_out: list[MutationAccountingResult] | None = None
    promotion_preapply_occupancy_assessments_out: list[FiPreApplyOccupancyAssessment] | None = None
    promotion_apply_occurrences_out: list[FiPromotionApplyOccurrence] | None = None
    promotion_apply_terminal_residuals_out: list[FiPromotionApplyTerminalResidual] = field(
        default_factory=list
    )
    # FI-C0B evidence-only compact observation.  The apply boundary owns the
    # exact before/after state, receipt, audit, finding, failure, and migration
    # slices; the detached carrier retains hashes/projections only.
    fi_creation_observations_out: list[FiCreationApplyObservation] | None = None
    ordinary_apply_subject_crosswalk_rejections_out: list[
        FiOrdinaryApplySubjectCrosswalkRejection
    ] | None = None
    section_attempt_recorder: FiSectionResolverAttemptRecorder | None = None
    section_attempts_out: list[FiSectionResolverAttempt] = field(
        default_factory=list
    )


@final
@dataclass(frozen=True, slots=True)
class FiRejectedLandedWrite:
    """A landed write that ordinary execution must not install.

    ``failed_candidate`` is the tree the write produced. It travels with the
    receipt and the post-write exception as evidence. It is not the next
    statute, and this carrier does not authorize an inverse operation.
    """

    exception_type: str
    exception_diagnostic: str
    failed_candidate: ReplayState
    receipt: WriteReceipt | None
    migration_events: tuple[MigrationEvent, ...] = ()

    def __post_init__(self) -> None:
        if type(self.exception_type) is not str or not self.exception_type:
            raise ValueError("rejected landed write requires an exception type")
        if type(self.exception_diagnostic) is not str:
            raise TypeError("rejected landed write diagnostic must be a string")
        if type(self.failed_candidate) is not ReplayState:
            raise TypeError("rejected landed write candidate must be ReplayState")
        if self.receipt is not None and type(self.receipt) is not WriteReceipt:
            raise TypeError("rejected landed write receipt must be WriteReceipt")
        if type(self.migration_events) is not tuple or any(
            type(event) is not MigrationEvent for event in self.migration_events
        ):
            raise TypeError(
                "rejected landed write migration events must be MigrationEvent values"
            )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ApplyResolvedOpResult:
    """Result of one ResolvedOp apply pass.

    ``state`` is the eligible ordinary successor. A non-admitted outcome keeps
    the immutable prestate there. A rejected landed write, when present, is
    evidence and is not that successor.
    """

    state: ReplayState
    disposition: ApplyDisposition
    audit: ApplyResolvedOpAudit
    landed_evidence: FiLandedWriteEvidence | None
    migration_events: tuple[MigrationEvent, ...]
    rejected_landed_write: FiRejectedLandedWrite | None = None


class _PromotionPostWriteError(Exception):
    """Private transport preserving known landed state across a fail-loud audit."""

    def __init__(
        self,
        original: Exception,
        state: ReplayState,
        landed_evidence: FiLandedWriteEvidence | None,
    ) -> None:
        super().__init__(str(original))
        self.original = original
        self.state = state
        self.landed_evidence = landed_evidence


class FiPreApplyOccupancyExpectationMismatch(ValueError):
    """The actual immediate-before-write assessment differs from its preview."""


def _prepare_ordinary_apply_crosswalk_at_boundary(
    request: ApplyResolvedOpRequest,
    sinks: ApplyResolvedOpSinks,
) -> tuple[ApplyResolvedOpRequest, FiSectionResolverAttempt | None]:
    """Build the evidence crosswalk from one apply-owned resolver attempt.

    The process-owned dossier is the only A3 input crossing this boundary.  The
    resolver is prepared exactly once here; the crosswalk receives only scalar
    evidence about that attempt while the exact attempt object remains local to
    dispatch and occurrence capture.
    """

    dossier = request.ordinary_candidate_dossier
    from lawvm.finland.ordinary_candidate_population import (
        FiOrdinaryCandidateDossier,
        FiOrdinaryCandidateMember,
    )

    # A caller-carried crosswalk is never an additional input alongside the
    # process-owned dossier.  The old branch simply overwrote/ignored that
    # value while rebuilding the crosswalk, which made an unsupported evidence
    # carrier disappear without a terminal.  Reject the mixed shape before any
    # resolver work; the ordinary legal apply remains unaffected and the
    # rejection is retained in the evidence sink.
    if dossier is not None and request.ordinary_apply_subject_crosswalk is not None:
        rejection_sink = sinks.ordinary_apply_subject_crosswalk_rejections_out
        if type(rejection_sink) is not list:
            raise RuntimeError("ordinary A5 crosswalk rejection sink is required")
        dossier_id = (
            dossier.dossier_id
            if type(dossier) is FiOrdinaryCandidateDossier
            else ""
        )
        rejection_sink.append(
            FiOrdinaryApplySubjectCrosswalkRejection(
                dossier_id=dossier_id,
                member_id="",
                code=FiOrdinaryApplySubjectCrosswalkCode.INPUT_SHAPE_INVALID,
                detail=(
                    "caller-carried ordinary A5 crosswalk cannot accompany the "
                    "process-owned dossier; supply only the dossier"
                ),
            )
        )
        return (
            dc_replace(
                request,
                ordinary_candidate_dossier=None,
                ordinary_apply_subject_crosswalk=None,
                promotion_preapply_occupancy_input=None,
                promotion_expected_preapply_occupancy_assessment=None,
            ),
            None,
        )

    if dossier is None:
        if request.ordinary_apply_subject_crosswalk is not None:
            crosswalk = request.ordinary_apply_subject_crosswalk
            if type(crosswalk) is not FiOrdinaryApplySubjectCrosswalk:
                raise TypeError("caller-carried ordinary A5 crosswalk has the wrong exact type")
            rejection_sink = sinks.ordinary_apply_subject_crosswalk_rejections_out
            if type(rejection_sink) is not list:
                raise RuntimeError("ordinary A5 crosswalk rejection sink is required")
            rejection_sink.append(
                FiOrdinaryApplySubjectCrosswalkRejection(
                    dossier_id=crosswalk.dossier.dossier_id,
                    member_id=crosswalk.ordinary_member.member_id,
                    code=FiOrdinaryApplySubjectCrosswalkCode.INPUT_SHAPE_INVALID,
                    detail=(
                        "caller-carried ordinary A5 crosswalk is not admitted; "
                        "supply the process-owned dossier"
                    ),
                )
            )
            return (
                dc_replace(
                    request,
                    ordinary_apply_subject_crosswalk=None,
                    promotion_preapply_occupancy_input=None,
                    promotion_expected_preapply_occupancy_assessment=None,
                ),
                None,
            )
        return request, None

    if type(dossier) is not FiOrdinaryCandidateDossier:
        raise TypeError("ordinary A3 dossier has the wrong exact type")
    matching_members = tuple(
        member
        for member in dossier.members
        if member.canonical_member.operation_id == (request.rop.op_id or "")
    )
    if len(matching_members) != 1:
        rejection_sink = sinks.ordinary_apply_subject_crosswalk_rejections_out
        if type(rejection_sink) is not list:
            raise RuntimeError(
                "ordinary A5 crosswalk rejection sink is required for member binding"
            )
        matching_count = len(matching_members)
        rejection_sink.append(
            FiOrdinaryApplySubjectCrosswalkRejection(
                dossier_id=dossier.dossier_id,
                member_id="",
                code=FiOrdinaryApplySubjectCrosswalkCode.RESOLVED_OPERATION_MISMATCH,
                detail=(
                    "ordinary A5 dossier does not have exactly one member for "
                    f"live operation {request.rop.op_id!r} (matches={matching_count})"
                )[:400],
            )
        )
        return (
            dc_replace(
                request,
                ordinary_candidate_dossier=None,
                ordinary_apply_subject_crosswalk=None,
                promotion_preapply_occupancy_input=None,
                promotion_expected_preapply_occupancy_assessment=None,
            ),
            None,
        )
    ordinary_member = matching_members[0]
    if type(ordinary_member) is not FiOrdinaryCandidateMember:
        raise TypeError("ordinary A3 member has the wrong exact type")
    prepared_attempt: FiSectionResolverAttempt | None = None

    def emit_rejection(
        code: FiOrdinaryApplySubjectCrosswalkCode, detail: str
    ) -> tuple[
        ApplyResolvedOpRequest, FiSectionResolverAttempt | None
    ]:
        nonlocal prepared_attempt
        bounded_detail = nfc(detail.strip())[:400] or code.value
        if prepared_attempt is None:
            prepared_attempt = FiSectionResolverAttempt(
                resolution=SectionPathResolution(
                    path=None,
                    rung_id="fi.ordinary_a5.apply_owned_preparation_failed",
                ),
                binding=None,
                rejection_diagnostic=bounded_detail,
            )
        rejection_sink = sinks.ordinary_apply_subject_crosswalk_rejections_out
        if type(rejection_sink) is not list:
            raise RuntimeError(
                "ordinary A5 crosswalk rejection sink is required at apply boundary"
            )
        rejection_sink.append(
            FiOrdinaryApplySubjectCrosswalkRejection(
                dossier_id=dossier.dossier_id,
                member_id=ordinary_member.member_id,
                code=code,
                detail=bounded_detail,
            )
        )
        return (
            dc_replace(
                request,
                ordinary_apply_subject_crosswalk=None,
                ordinary_candidate_dossier=None,
                promotion_preapply_occupancy_input=None,
                promotion_expected_preapply_occupancy_assessment=None,
            ),
            prepared_attempt,
        )

    if request.rop.intent is None:
        return emit_rejection(
            FiOrdinaryApplySubjectCrosswalkCode.RESOLVED_OPERATION_MISMATCH,
            "live apply operation has no canonical typed intent",
        )

    from lawvm.finland.apply_typed_dispatch import prepare_section_resolution

    try:
        preparation = prepare_section_resolution(
            request.state,
            request.rop,
            request.rop.intent,
            path_hint=request.path_hint,
            ctx_label=(
                f"[{request.rop.resolved_source_statute}] "
                f"{request.rop.description()}"
            ),
            migration_ledger=request.migration_ledger,
        )
    except (TypeError, ValueError, RuntimeError) as error:
        return emit_rejection(
            FiOrdinaryApplySubjectCrosswalkCode.RESOLVER_ATTEMPT_INVALID,
            f"apply-owned resolver preparation failed: {error}",
        )
    except Exception as error:
        return emit_rejection(
            FiOrdinaryApplySubjectCrosswalkCode.RESOLVER_ATTEMPT_INVALID,
            "apply-owned resolver preparation raised an unexpected "
            f"{type(error).__name__}: {error}",
        )
    attempt = preparation.attempt
    if type(attempt) is not FiSectionResolverAttempt:
        return emit_rejection(
            FiOrdinaryApplySubjectCrosswalkCode.RESOLVER_ATTEMPT_INVALID,
            "apply-owned resolver did not emit an exact typed attempt",
        )
    prepared_attempt = attempt

    if attempt.binding is None:
        return emit_rejection(
            FiOrdinaryApplySubjectCrosswalkCode.RESOLVER_ENVELOPE_MISMATCH,
            attempt.rejection_diagnostic,
        )
    binding = attempt.binding
    if binding.target_path is None or request.rop.resolved_target_address is None:
        return emit_rejection(
            FiOrdinaryApplySubjectCrosswalkCode.RESOLVER_ENVELOPE_MISMATCH,
            "ordinary A5 resolver binding has no exact target path",
        )
    try:
        apply_member = ExecutionSubjectMember(
            member_ordinal=ordinary_member.execution_subject.members[0].member_ordinal,
            candidate_claim=ordinary_member.selected_claim,
            resolver_binding_id=binding.binding_id,
            closed_executable_operation=json.loads(
                canonical_json_bytes(
                    ordinary_member.execution_subject.members[0]
                    .closed_executable_operation
                ).decode("utf-8")
            ),
        )
        apply_subject = ExecutionSubjectDescriptor(
            kind=SubjectKind.SINGLE,
            members=(apply_member,),
        )
        resolver_record = capture_resolver_binding_account_record(
            ResolverBindingAccountRecord(
                member_ordinal=apply_member.member_ordinal,
                subject_leaf_hash=apply_member.member_leaf_hash,
                binding=binding,
            )
        )
        target_equivalence = _resolver_legal_path_equivalence(
            binding.target_path,
            tuple(request.rop.resolved_target_address.path),
        )
        if target_equivalence is None:
            return emit_rejection(
                FiOrdinaryApplySubjectCrosswalkCode.TARGET_EQUIVALENCE_MISMATCH,
                "ordinary A5 resolver target is not equivalent to the live legal target",
            )
        crosswalk_result = build_fi_ordinary_apply_subject_crosswalk(
            dossier=dossier,
            ordinary_member=ordinary_member,
            resolved_op=project_fi_ordinary_apply_resolved_operation(request.rop),
            apply_subject=apply_subject,
            resolver_record=resolver_record,
            resolver_attempt_projection=(
                FiOrdinaryApplyResolverAttemptProjection.from_attempt(attempt)
            ),
            target_equivalence=target_equivalence,
            before_state=ImmutableIRStateSnapshot(exclusively_owned_root=request.state.ir),
        )
    except (TypeError, ValueError, RuntimeError) as error:
        return emit_rejection(
            FiOrdinaryApplySubjectCrosswalkCode.RESOLVER_ATTEMPT_INVALID,
            f"apply-owned crosswalk construction failed: {error}",
        )
    except Exception as error:
        return emit_rejection(
            FiOrdinaryApplySubjectCrosswalkCode.RESOLVED_OPERATION_MISMATCH,
            "apply-owned crosswalk construction raised an unexpected "
            f"{type(error).__name__}: {error}",
        )
    if type(crosswalk_result) is FiOrdinaryApplySubjectCrosswalkRejection:
        if sinks.ordinary_apply_subject_crosswalk_rejections_out is None:
            raise RuntimeError("ordinary A5 crosswalk rejection sink is required")
        sinks.ordinary_apply_subject_crosswalk_rejections_out.append(crosswalk_result)
        return (
            dc_replace(
                request,
                ordinary_candidate_dossier=None,
                ordinary_apply_subject_crosswalk=None,
                promotion_preapply_occupancy_input=None,
            ),
            attempt,
        )
    if type(crosswalk_result) is not FiOrdinaryApplySubjectCrosswalk:
        return emit_rejection(
            FiOrdinaryApplySubjectCrosswalkCode.INPUT_SHAPE_INVALID,
            "ordinary A5 crosswalk builder returned an unknown terminal",
        )
    expected_before_state = ImmutableIRStateSnapshot(
        exclusively_owned_root=request.state.ir
    )
    expected_attempt_projection = (
        FiOrdinaryApplyResolverAttemptProjection.from_attempt(attempt)
    )
    if crosswalk_result.dossier.dossier_id != dossier.dossier_id:
        return emit_rejection(
            FiOrdinaryApplySubjectCrosswalkCode.DOSSIER_INVALID,
            "ordinary A5 crosswalk returned a different dossier",
        )
    if crosswalk_result.ordinary_member.member_id != ordinary_member.member_id:
        return emit_rejection(
            FiOrdinaryApplySubjectCrosswalkCode.A3_MEMBER_DETACHED,
            "ordinary A5 crosswalk returned a different A3 member",
        )
    if not crosswalk_result.matches_resolved_op(request.rop):
        return emit_rejection(
            FiOrdinaryApplySubjectCrosswalkCode.RESOLVED_OPERATION_MISMATCH,
            "ordinary A5 crosswalk does not match the live resolved operation",
        )
    if crosswalk_result.before_state != expected_before_state:
        return emit_rejection(
            FiOrdinaryApplySubjectCrosswalkCode.BEFORE_STATE_INVALID,
            "ordinary A5 crosswalk before-state is not the immediate apply state",
        )
    if crosswalk_result.resolver_attempt_projection != expected_attempt_projection:
        return emit_rejection(
            FiOrdinaryApplySubjectCrosswalkCode.RESOLVER_ATTEMPT_INVALID,
            "ordinary A5 crosswalk resolver attempt differs from the live attempt",
        )
    if crosswalk_result.resolver_record.binding != binding:
        return emit_rejection(
            FiOrdinaryApplySubjectCrosswalkCode.RESOLVER_ENVELOPE_MISMATCH,
            "ordinary A5 crosswalk resolver record differs from the live binding",
        )
    if (
        crosswalk_result.apply_subject.execution_subject_root
        != apply_subject.execution_subject_root
        or crosswalk_result.apply_subject_leaf_hash
        != apply_member.member_leaf_hash
    ):
        return emit_rejection(
            FiOrdinaryApplySubjectCrosswalkCode.APPLY_SUBJECT_MISMATCH,
            "ordinary A5 crosswalk returned a different apply subject",
        )
    promotion_input = FiPromotionPreApplyOccupancyInput(
        member=crosswalk_result.apply_member,
        resolver_record=crosswalk_result.resolver_record,
        sequencer=FiPromotionApplySequencer(crosswalk_result.apply_subject),
    )
    return (
        dc_replace(
            request,
            ordinary_candidate_dossier=None,
            ordinary_apply_subject_crosswalk=crosswalk_result,
            promotion_preapply_occupancy_input=promotion_input,
        ),
        attempt,
    )


def _section_attempt_since(
    sinks: ApplyResolvedOpSinks,
    cursor: int,
) -> FiSectionResolverAttempt | None:
    """Return the one live resolver attempt emitted by this apply pass."""

    attempts = sinks.section_attempts_out[cursor:]
    if len(attempts) > 1:
        raise RuntimeError(
            "FI_SECTION_RESOLVER_ATTEMPT_CARDINALITY: one resolved op emitted "
            f"{len(attempts)} section resolver attempts"
        )
    return attempts[0] if attempts else None


def _capture_promotion_operation_frame(
    request: ApplyResolvedOpRequest,
    assessment: FiPreApplyOccupancyAssessment,
    before_snapshot: ImmutableIRStateSnapshot,
) -> FiAppliedOperationValidationFrame:
    """Detach the exact typed operation immediately before the apply attempt."""

    resolved_op = request.rop
    legal_operation = resolved_op.op.lo
    if type(legal_operation) is not LegalOperation:
        raise TypeError(
            "promotion apply requires the exact typed LegalOperation used by apply"
        )
    # Native parser-order labels are source evidence, not legal-operation
    # identity.  The FI composite projection and closed execution subject
    # already commit the source-semantic payload; detach the same typed
    # projection here so the generic mutation-boundary frame hashes the exact
    # operation it stores instead of rejecting the otherwise valid candidate as
    # stale merely because ``closed_ir_projection`` preserves source attrs.
    detached_payload = legal_operation.payload
    if detached_payload is not None:
        detached_payload = strip_native_source_positional_witnesses(detached_payload)
    detached_legal_operation = deepcopy(
        legal_operation
        if detached_payload is legal_operation.payload
        else dc_replace(legal_operation, payload=detached_payload)
    )
    operation_projection = fi_composite_operation_projection_for_resolved_op(
        resolved_op
    )
    intent = resolved_op.intent
    detached_contract = (
        deepcopy(intent.contract) if intent is not None else None
    )
    return FiAppliedOperationValidationFrame(
        member_ordinal=assessment.member_ordinal,
        subject_leaf_hash=assessment.subject_leaf_hash,
        legal_operation=detached_legal_operation,
        legal_operation_projection_hash=operation_projection.selected_hash,
        closed_executable_operation_hash=canonical_json_hash(
            extract_closed_executable_operation(resolved_op)
        ),
        execution_contract=detached_contract,
        execution_contract_hash=_execution_contract_hash(detached_contract),
        before_state_root=before_snapshot.snapshot_root,
    )


def run_fi_promotion_shadow_batch(
    request: "FiPromotionShadowRequest",
) -> "FiPromotionShadowResult":
    """Production facade for the FI-local unpublished promotion driver."""

    # Local import keeps the apply primitive independent of its orchestration
    # companion while making the companion reachable through this live public
    # boundary.  The driver itself calls ``apply_resolved_op_with_audit`` below.
    from lawvm.finland.promotion_shadow_batch import (
        run_fi_promotion_shadow_batch as _run,
    )

    return _run(request)


def _record_atomic_subsection_wave_block(
    request: ApplyResolvedOpRequest,
    sinks: ApplyResolvedOpSinks,
    block: AtomicSubsectionWaveBlock,
) -> None:
    """Account one member withheld by an all-or-nothing wave preflight."""
    rop = request.rop
    op_id = rop.op_id or ""
    if op_id not in block.member_op_ids:
        raise RuntimeError(
            "FI_ATOMIC_SUBSECTION_RELABEL_BLOCK_MEMBER_MISMATCH"
        )
    reason_code = (
        f"{FI_ATOMIC_SUBSECTION_RELABEL_WAVE_RULE_ID}."
        f"{block.failure_code.value}"
    )
    if sinks.failed_ops_out is not None:
        sinks.failed_ops_out.append(
            FailedOp.from_scope(
                amendment_id=request.amendment_id,
                description=rop.description(),
                action_type=rop.resolved_action_type,
                reason=block.reason,
                reason_code=reason_code,
                target_section=(
                    rop.resolved_target_section_label
                    or rop.resolved_target_label
                ),
                target_chapter=rop.resolved_target_scope_chapter_label,
                target_part=rop.resolved_target_scope_part_label,
                target_subsection=rop.resolved_target_subsection_label,
                target_item=rop.resolved_target_item_label,
                target_unit_kind=rop.target_unit_kind,
            )
        )
    if sinks.findings_out is not None:
        source = rop.resolved_op_source
        sinks.findings_out.append(
            Finding(
                kind="APPLY.ATOMIC_SUBSECTION_RELABEL_WAVE_BLOCKED",
                role="violation",
                stage="apply",
                blocking=True,
                source_statute=request.amendment_id,
                detail={
                    "message": (
                        "Atomic subsection relabel wave failed typed "
                        "preflight; this member was withheld before mutation."
                    ),
                    "rule_id": FI_ATOMIC_SUBSECTION_RELABEL_WAVE_RULE_ID,
                    "reason_code": reason_code,
                    "failure_reason": block.reason,
                    "failure_code": block.failure_code.value,
                    "wave_id": block.wave_id,
                    "op_id": op_id,
                    "member_op_ids": list(block.member_op_ids),
                    "parent_path": [
                        list(step) for step in block.parent_path
                    ],
                    "clause_text": (
                        source.raw_text[:400] if source is not None else ""
                    ),
                },
            )
        )
    _emit_apply_mutation_event_for_rop(
        sinks.mutation_events_out,
        rop=rop,
        helper="fi.atomic_subsection_relabel_wave_preflight",
        outcome="failed",
        resolved_target_path=(
            tuple(rop.resolved_target_address.path)
            if rop.resolved_target_address is not None
            else None
        ),
        used_fallback_tags=(
            "APPLY.ATOMIC_SUBSECTION_RELABEL_WAVE_BLOCKED",
            reason_code,
        ),
        failure_reason=block.reason,
        reason_code=reason_code,
    )


_APPLY_PATH_RESOLUTION_SCOPE: contextvars.ContextVar[
    dict[tuple[int, TreePath], IRNode | None] | None
] = contextvars.ContextVar(
    "lawvm_apply_path_resolution_cache",
    default=None,
)


def check_subsection_replace_context_transition(*args, **kwargs):
    """Independent applied-transition checker for carried subsection context.

    Owned beside this apply module; invoked from the executor after pairing
    the actual result/slices and immediately before ``append_rop``. Does not
    change dispatch, landing, receipt generation, or authorization.
    """
    from lawvm.finland.subsection_context_account import (
        check_subsection_replace_context_transition as _check,
    )

    return _check(*args, **kwargs)


def apply_resolved_op_with_audit(
    request: ApplyResolvedOpRequest,
    sinks: ApplyResolvedOpSinks,
) -> ApplyResolvedOpResult:
    """Apply one resolved op with a bounded per-op path-resolution memo."""
    if type(request) is not ApplyResolvedOpRequest:
        raise TypeError("FI_APPLY_REQUEST_CARRIER_INVALID: expected ApplyResolvedOpRequest")
    if type(request.rop) is not ResolvedOp:
        raise TypeError(
            "FI_APPLY_REQUEST_OP_CARRIER_INVALID: structural admission requires "
            "an exact ResolvedOp, not an evidence relation"
        )
    if request.rop.resolved_target_address is None:
        raise ValueError(
            "FI_APPLY_REQUEST_TARGET_UNBOUND: structural admission requires "
            "a ResolvedOp with a bound target address"
        )
    if sinks.fi_creation_observations_out is not None and type(
        sinks.fi_creation_observations_out
    ) is not list:
        raise TypeError("fi_creation_observations_out must be an exact list")
    observe_creation = (
        sinks.fi_creation_observations_out is not None
        and request.rop.resolved_action_type == "INSERT"
    )
    receipt_cursor = len(sinks.write_receipts_out)
    audit_cursor = len(sinks.write_audits_out)
    finding_cursor = len(sinks.findings_out) if sinks.findings_out is not None else 0
    failed_cursor = len(sinks.failed_ops_out) if sinks.failed_ops_out is not None else 0
    migration_cursor = (
        len(request.migration_ledger.events)
        if request.migration_ledger is not None
        else 0
    )
    before_ir = request.state.ir
    token = _APPLY_PATH_RESOLUTION_SCOPE.set({})
    try:
        result = _apply_resolved_op_with_audit(request, sinks)
    except Exception:
        # This is an apply-boundary capture, not a recovery fallback: retain a
        # named APPLY_EXCEPTION observation and re-raise the original failure.
        if observe_creation:
            observations = sinks.fi_creation_observations_out
            if observations is None:
                raise AssertionError("invariant violated: observations is not None")
            observations.append(
                capture_fi_creation_apply_observation(
                    operation=(
                        request.rop.op.lo
                        if isinstance(request.rop.op.lo, LegalOperation)
                        else None
                    ),
                    source=request.rop.resolved_op_source,
                    target_path=(
                        tuple(request.rop.resolved_target_address.path)
                        if request.rop.resolved_target_address is not None
                        else None
                    ),
                    disposition="apply_exception",
                    before_ir=before_ir,
                    after_ir=None,
                    landed_evidence=None,
                    receipts=tuple(sinks.write_receipts_out[receipt_cursor:]),
                    audits=tuple(sinks.write_audits_out[audit_cursor:]),
                    findings=(
                        tuple(sinks.findings_out[finding_cursor:])
                        if sinks.findings_out is not None
                        else ()
                    ),
                    failures=(
                        tuple(sinks.failed_ops_out[failed_cursor:])
                        if sinks.failed_ops_out is not None
                        else ()
                    ),
                    migrations=(
                        tuple(request.migration_ledger.events[migration_cursor:])
                        if request.migration_ledger is not None
                        else ()
                    ),
                    residual_codes=("apply_exception",),
                )
            )
        raise
    else:
        if observe_creation:
            observations = sinks.fi_creation_observations_out
            if observations is None:
                raise AssertionError("invariant violated: observations is not None")
            observations.append(
                capture_fi_creation_apply_observation(
                    operation=(
                        request.rop.op.lo
                        if isinstance(request.rop.op.lo, LegalOperation)
                        else None
                    ),
                    source=request.rop.resolved_op_source,
                    target_path=(
                        tuple(request.rop.resolved_target_address.path)
                        if request.rop.resolved_target_address is not None
                        else None
                    ),
                    disposition=result.disposition,
                    before_ir=before_ir,
                    after_ir=result.state.ir,
                    landed_evidence=result.landed_evidence,
                    receipts=tuple(sinks.write_receipts_out[receipt_cursor:]),
                    audits=tuple(sinks.write_audits_out[audit_cursor:]),
                    findings=(
                        tuple(sinks.findings_out[finding_cursor:])
                        if sinks.findings_out is not None
                        else ()
                    ),
                    failures=(
                        tuple(sinks.failed_ops_out[failed_cursor:])
                        if sinks.failed_ops_out is not None
                        else ()
                    ),
                    migrations=(
                        tuple(request.migration_ledger.events[migration_cursor:])
                        if request.migration_ledger is not None
                        else ()
                    ),
                )
            )
        return result
    finally:
        # The cache is deliberately per apply operation.  Resetting the
        # ContextVar releases any root-valued result immediately and prevents
        # an IR identity from being reused across state transitions.
        _APPLY_PATH_RESOLUTION_SCOPE.reset(token)


def _withdraw_uncommitted_migration_events(
    request: ApplyResolvedOpRequest,
    event_count: int,
) -> tuple[MigrationEvent, ...]:
    """Withdraw this attempt's events from the live ledger.

    Earlier events stay. The returned events are failed-attempt evidence only.
    """

    ledger = request.migration_ledger
    if ledger is None or len(ledger.events) <= event_count:
        return ()
    return ledger.rollback_since(event_count)


def _apply_resolved_op_with_audit(
    request: ApplyResolvedOpRequest,
    sinks: ApplyResolvedOpSinks,
) -> ApplyResolvedOpResult:
    """Apply one ResolvedOp and cross-check declared mutation evidence."""
    request, section_attempt_prepared = (
        _prepare_ordinary_apply_crosswalk_at_boundary(request, sinks)
    )
    state = request.state
    rop = request.rop
    result_migration_cursor = (
        len(request.migration_ledger.events)
        if request.migration_ledger is not None
        else 0
    )
    if (
        request.atomic_subsection_wave_authorization is not None
        and request.atomic_subsection_wave_block is not None
    ):
        raise ValueError(
            "atomic subsection wave member cannot be both authorized and blocked"
        )
    promotion_input = request.promotion_preapply_occupancy_input
    expected_assessment = (
        request.promotion_expected_preapply_occupancy_assessment
    )
    assessment: FiPreApplyOccupancyAssessment | None = None
    before_snapshot: ImmutableIRStateSnapshot | None = None
    operation_frame: FiAppliedOperationValidationFrame | None = None
    finding_cursor = 0
    failed_cursor = 0
    mutation_cursor = 0
    migration_cursor = 0
    section_attempt_cursor = len(sinks.section_attempts_out)
    exact_assessment_types = {
        FiPreApplyOccupancyAssessed,
        FiPreApplyOccupancyNotApplicable,
        FiPreApplyOccupancyUnresolved,
    }
    if expected_assessment is not None and (
        promotion_input is None
        or type(expected_assessment) not in exact_assessment_types
    ):
        raise ValueError(
            "an expected pre-apply occupancy assessment requires one exact "
            "promotion occupancy input and carrier"
        )
    if promotion_input is not None:
        assessments = sinks.promotion_preapply_occupancy_assessments_out
        occurrences = sinks.promotion_apply_occurrences_out
        required_lists = (
            (assessments, "promotion_preapply_occupancy_assessments_out"),
            (occurrences, "promotion_apply_occurrences_out"),
            (
                sinks.promotion_apply_terminal_residuals_out,
                "promotion_apply_terminal_residuals_out",
            ),
            (sinks.findings_out, "findings_out"),
            (sinks.failed_ops_out, "failed_ops_out"),
            (sinks.mutation_events_out, "mutation_events_out"),
            (sinks.write_receipts_out, "write_receipts_out"),
            (sinks.write_audits_out, "write_audits_out"),
        )
        invalid = [name for value, name in required_lists if type(value) is not list]
        if invalid or type(request.migration_ledger) is not MigrationLedger:
            raise ValueError(
                "promotion mode requires exact occurrence-local list sinks and an "
                "exact MigrationLedger; invalid: "
                + ", ".join(invalid or ("migration_ledger",))
            )
        if type(assessments) is not list:
            raise AssertionError("invariant violated: type(assessments) is list")
        if type(occurrences) is not list:
            raise AssertionError("invariant violated: type(occurrences) is list")
        if type(sinks.findings_out) is not list:
            raise AssertionError("invariant violated: type(sinks.findings_out) is list")
        if type(sinks.failed_ops_out) is not list:
            raise AssertionError("invariant violated: type(sinks.failed_ops_out) is list")
        if type(sinks.mutation_events_out) is not list:
            raise AssertionError("invariant violated: type(sinks.mutation_events_out) is list")
        if type(request.migration_ledger) is not MigrationLedger:
            raise AssertionError("invariant violated: type(request.migration_ledger) is MigrationLedger")
        before_snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=state.ir)
        finding_cursor = len(sinks.findings_out)
        failed_cursor = len(sinks.failed_ops_out)
        mutation_cursor = len(sinks.mutation_events_out)
        migration_cursor = len(request.migration_ledger)
        assessment = assess_fi_promotion_preapply_occupancy_at_apply_boundary(
            state,
            rop,
            promotion_input,
        )
        assessments.append(assessment)
        if (
            expected_assessment is not None
            and assessment != expected_assessment
        ):
            raise FiPreApplyOccupancyExpectationMismatch(
                "actual immediate-before-write occupancy assessment differs "
                "from the single-member pre-run expectation"
            )
    disposition: ApplyDisposition = "NO_APPLY_PASS"
    landed_evidence: FiLandedWriteEvidence | None = None
    rejected_landed_write: FiRejectedLandedWrite | None = None
    try:
        if promotion_input is not None:
            if assessment is None:
                raise AssertionError("invariant violated: assessment is not None")
            if before_snapshot is None:
                raise AssertionError("invariant violated: before_snapshot is not None")
            operation_frame = _capture_promotion_operation_frame(
                request,
                assessment,
                before_snapshot,
            )
        if request.atomic_subsection_wave_block is not None:
            _record_atomic_subsection_wave_block(
                request,
                sinks,
                request.atomic_subsection_wave_block,
            )
            disposition = "APPLY_FAILED"
        elif request.force_apply_pass or rop.replay_requires_apply_pass:
            required = _apply_required_resolved_op(
                request,
                sinks,
                section_attempt_prepared=section_attempt_prepared,
            )
            state = required.state
            disposition = required.disposition
            landed_evidence = required.landed_evidence
            rejected_landed_write = required.rejected_landed_write
    except _PromotionPostWriteError as transport:
        if promotion_input is None:
            raise AssertionError("invariant violated: promotion_input is not None")
        if assessment is None:
            raise AssertionError("invariant violated: assessment is not None")
        if before_snapshot is None:
            raise AssertionError("invariant violated: before_snapshot is not None")
        _append_promotion_apply_occurrence(
            request=request,
            sinks=sinks,
            assessment=assessment,
            operation_frame=operation_frame,
            before_snapshot=before_snapshot,
            after_state=transport.state,
            disposition=None,
            landed_evidence=transport.landed_evidence,
            finding_cursor=finding_cursor,
            failed_cursor=failed_cursor,
            mutation_cursor=mutation_cursor,
            migration_cursor=migration_cursor,
            section_attempt=_section_attempt_since(sinks, section_attempt_cursor),
            error=transport.original,
            exception_phase=FiPromotionApplyExceptionPhase.POST_WRITE_AUDIT,
        )
        _withdraw_uncommitted_migration_events(request, result_migration_cursor)
        raise transport.original from transport
    except Exception as error:
        if promotion_input is not None:
            if assessment is None:
                raise AssertionError("invariant violated: assessment is not None")
            if before_snapshot is None:
                raise AssertionError("invariant violated: before_snapshot is not None")
            _append_promotion_apply_occurrence(
                request=request,
                sinks=sinks,
                assessment=assessment,
                operation_frame=operation_frame,
                before_snapshot=before_snapshot,
                after_state=None,
                disposition=None,
                landed_evidence=None,
                finding_cursor=finding_cursor,
                failed_cursor=failed_cursor,
                mutation_cursor=mutation_cursor,
                migration_cursor=migration_cursor,
                section_attempt=_section_attempt_since(sinks, section_attempt_cursor),
                error=error,
                exception_phase=FiPromotionApplyExceptionPhase.PRE_RETURN,
            )
        _withdraw_uncommitted_migration_events(request, result_migration_cursor)
        raise
    # The eligible tree and the eligible migration events commit together.
    # A rejected candidate, or an APPLY_FAILED attempt that did not install a
    # new tree, withdraws the events recorded for this operation. Earlier
    # accepted events stay live. The withdrawn events remain failed-attempt
    # evidence on the ledger and, when a write was rejected, on that carrier.
    uncommitted_attempt = rejected_landed_write is not None or (
        disposition == "APPLY_FAILED" and state.ir is request.state.ir
    )
    if uncommitted_attempt:
        withdrawn_migration_events = _withdraw_uncommitted_migration_events(
            request,
            result_migration_cursor,
        )
        if rejected_landed_write is not None:
            rejected_landed_write = dc_replace(
                rejected_landed_write,
                migration_events=withdrawn_migration_events,
            )
    audit = _audit_for_rop(request, disposition)
    result = ApplyResolvedOpResult(
        state=state,
        disposition=disposition,
        audit=audit,
        landed_evidence=landed_evidence,
        migration_events=(
            tuple(
                request.migration_ledger.events[
                    result_migration_cursor:
                ]
            )
            if request.migration_ledger is not None
            else ()
        ),
        rejected_landed_write=rejected_landed_write,
    )
    if promotion_input is not None:
        if assessment is None:
            raise AssertionError("invariant violated: assessment is not None")
        if before_snapshot is None:
            raise AssertionError("invariant violated: before_snapshot is not None")
        _append_promotion_apply_occurrence(
            request=request,
            sinks=sinks,
            assessment=assessment,
            operation_frame=operation_frame,
            before_snapshot=before_snapshot,
            after_state=state,
            disposition=disposition,
            landed_evidence=landed_evidence,
            finding_cursor=finding_cursor,
            failed_cursor=failed_cursor,
            mutation_cursor=mutation_cursor,
            migration_cursor=migration_cursor,
            section_attempt=_section_attempt_since(sinks, section_attempt_cursor),
            error=None,
            exception_phase=None,
        )
    if sinks.section_attempt_recorder is not None:
        sinks.section_attempt_recorder.record_terminal(result)
    return result


def _append_promotion_apply_occurrence(
    *,
    request: ApplyResolvedOpRequest,
    sinks: ApplyResolvedOpSinks,
    assessment: FiPreApplyOccupancyAssessment,
    operation_frame: FiAppliedOperationValidationFrame | None,
    before_snapshot: ImmutableIRStateSnapshot,
    after_state: ReplayState | None,
    disposition: ApplyDisposition | None,
    landed_evidence: FiLandedWriteEvidence | None,
    finding_cursor: int,
    failed_cursor: int,
    mutation_cursor: int,
    migration_cursor: int,
    section_attempt: FiSectionResolverAttempt | None,
    error: Exception | None,
    exception_phase: FiPromotionApplyExceptionPhase | None,
) -> None:
    """Guarantee a rich occurrence or a minimal typed terminal residual."""

    occurrences = sinks.promotion_apply_occurrences_out
    terminal_residuals = sinks.promotion_apply_terminal_residuals_out
    if type(occurrences) is not list or type(terminal_residuals) is not list:
        raise RuntimeError("promotion terminal sinks changed after admission")
    occurrence_cursor = len(occurrences)
    try:
        _build_and_append_promotion_apply_occurrence(
            request=request,
            sinks=sinks,
            assessment=assessment,
            operation_frame=operation_frame,
            before_snapshot=before_snapshot,
            after_state=after_state,
            disposition=disposition,
            landed_evidence=landed_evidence,
            finding_cursor=finding_cursor,
            failed_cursor=failed_cursor,
            mutation_cursor=mutation_cursor,
            migration_cursor=migration_cursor,
            section_attempt=section_attempt,
            error=error,
            exception_phase=exception_phase,
        )
    except Exception as projection_error:
        # Named total-accounting boundary: if the rich builder emitted nothing,
        # preserve the member/assessment terminality before failing loud.
        if len(occurrences) == occurrence_cursor:
            diagnostic = nfc(str(projection_error).strip())[:400] or type(
                projection_error
            ).__name__
            terminal_residuals.append(
                FiPromotionApplyTerminalResidual(
                    member_ordinal=assessment.member_ordinal,
                    apply_sequence_ordinal=assessment.apply_sequence_ordinal,
                    execution_subject_root=assessment.execution_subject_root,
                    subject_leaf_hash=assessment.subject_leaf_hash,
                    assessment=assessment,
                    before_state=before_snapshot,
                    failure_phase=FiPromotionApplyExceptionPhase.OCCURRENCE_CAPTURE,
                    exception_type=(
                        f"{type(projection_error).__module__}."
                        f"{type(projection_error).__qualname__}"
                    )[:400],
                    exception_diagnostic=diagnostic,
                    original_terminal_phase=exception_phase,
                    original_exception_type=(
                        (
                            f"{type(error).__module__}."
                            f"{type(error).__qualname__}"
                        )[:400]
                        if error is not None
                        else ""
                    ),
                    original_exception_diagnostic=(
                        (nfc(str(error).strip())[:400] or type(error).__name__)
                        if error is not None
                        else ""
                    ),
                    ordinary_subject_crosswalk=(
                        request.ordinary_apply_subject_crosswalk
                    ),
                )
            )
        if error is not None:
            return
        raise


def _build_and_append_promotion_apply_occurrence(
    *,
    request: ApplyResolvedOpRequest,
    sinks: ApplyResolvedOpSinks,
    assessment: FiPreApplyOccupancyAssessment,
    operation_frame: FiAppliedOperationValidationFrame | None,
    before_snapshot: ImmutableIRStateSnapshot,
    after_state: ReplayState | None,
    disposition: ApplyDisposition | None,
    landed_evidence: FiLandedWriteEvidence | None,
    finding_cursor: int,
    failed_cursor: int,
    mutation_cursor: int,
    migration_cursor: int,
    section_attempt: FiSectionResolverAttempt | None,
    error: Exception | None,
    exception_phase: FiPromotionApplyExceptionPhase | None,
) -> None:
    """Append one terminal promotion occurrence from this invocation's slices."""

    promotion_input = request.promotion_preapply_occupancy_input
    occurrences = sinks.promotion_apply_occurrences_out
    findings = sinks.findings_out
    failed_ops = sinks.failed_ops_out
    mutation_events = sinks.mutation_events_out
    migration_ledger = request.migration_ledger
    if (
        type(promotion_input) is not FiPromotionPreApplyOccupancyInput
        or type(occurrences) is not list
        or type(findings) is not list
        or type(failed_ops) is not list
        or type(mutation_events) is not list
        or type(migration_ledger) is not MigrationLedger
    ):
        raise RuntimeError("promotion occurrence sinks changed after admission")
    resolved_op = request.rop
    if type(operation_frame) is not FiAppliedOperationValidationFrame:
        raise TypeError(
            "promotion occurrence requires its immediate-pre-apply operation frame"
        )
    ordinary_crosswalk = request.ordinary_apply_subject_crosswalk
    if ordinary_crosswalk is not None:
        if type(ordinary_crosswalk) is not FiOrdinaryApplySubjectCrosswalk:
            raise TypeError(
                "ordinary apply subject crosswalk has the wrong exact type"
            )
        if (
            type(section_attempt) is not FiSectionResolverAttempt
            or FiOrdinaryApplyResolverAttemptProjection.from_attempt(section_attempt)
            != ordinary_crosswalk.resolver_attempt_projection
            or before_snapshot != ordinary_crosswalk.before_state
            or assessment.execution_subject_root
            != ordinary_crosswalk.apply_subject_root
            or assessment.subject_leaf_hash
            != ordinary_crosswalk.apply_subject_leaf_hash
        ):
            raise ValueError(
                "ordinary apply subject crosswalk disagrees with live apply facts"
            )
    projection_residuals: list[FiOccurrenceProjectionResidual] = []
    failure_records_list: list[FiFailedApplyRecord] = []
    for index, failed in enumerate(failed_ops[failed_cursor:]):
        try:
            if type(failed) is not FailedOp:
                raise TypeError("legacy failure slice value is not exactly FailedOp")
            failure_records_list.append(
                FiFailedApplyRecord(
                    amendment_id=failed.amendment_id,
                    description=failed.description,
                    reason=failed.reason,
                    target_section=failed.target_section,
                    target_unit_kind=failed.target_unit_kind,
                    target_chapter=failed.target_chapter or "",
                    target_part=failed.target_part or "",
                    target_subsection=failed.target_subsection or "",
                    target_item=failed.target_item or "",
                    reason_code=failed.reason_code,
                    target_statute_id=failed.target_statute_id or "",
                )
            )
        except (TypeError, ValueError) as projection_error:
            projection_residuals.append(
                _occurrence_projection_residual(
                    FiOccurrenceProjectionSource.FAILED_RECORD,
                    index,
                    failed,
                    projection_error,
                )
            )
    failure_records = tuple(failure_records_list)
    local_findings_list: list[Finding] = []
    for index, finding in enumerate(findings[finding_cursor:]):
        if type(finding) is Finding:
            local_findings_list.append(finding)
        else:
            projection_residuals.append(
                _occurrence_projection_residual(
                    FiOccurrenceProjectionSource.FINDING,
                    index,
                    finding,
                    TypeError("legacy finding slice value is not exactly Finding"),
                )
            )
    local_findings = tuple(local_findings_list)
    local_mutation_events_list: list[ApplyMutationEvent] = []
    for index, event in enumerate(mutation_events[mutation_cursor:]):
        if type(event) is ApplyMutationEvent:
            local_mutation_events_list.append(event)
        else:
            projection_residuals.append(
                _occurrence_projection_residual(
                    FiOccurrenceProjectionSource.MUTATION_EVENT,
                    index,
                    event,
                    TypeError("legacy mutation slice value has the wrong type"),
                )
            )
    local_mutation_events = tuple(local_mutation_events_list)
    # Capture the open witness slot exactly once.  The projection is total over
    # every exact MigrationEvent and records unknown witness shapes as residue,
    # so a terminal fallback never retries the same fallible conversion.
    local_migration_events_list = []
    for index, event in enumerate(migration_ledger.events[migration_cursor:]):
        try:
            local_migration_events_list.append(capture_fi_migration_event(event))
        except (TypeError, ValueError) as projection_error:
            projection_residuals.append(
                _occurrence_projection_residual(
                    FiOccurrenceProjectionSource.MIGRATION_EVENT,
                    index,
                    event,
                    projection_error,
                )
            )
    local_migration_events = tuple(local_migration_events_list)
    if error is not None:
        if exception_phase is None:
            raise RuntimeError("exception occurrence lacks its failure phase")
        diagnostic = nfc(str(error).strip())[:400] or type(error).__name__
        after_snapshot = None
        if after_state is not None:
            try:
                after_snapshot = ImmutableIRStateSnapshot(
                    exclusively_owned_root=after_state.ir
                )
            except (TypeError, ValueError) as snapshot_error:
                projection_residuals.append(
                    _occurrence_projection_residual(
                        FiOccurrenceProjectionSource.AFTER_SNAPSHOT,
                        0,
                        after_state.ir,
                        snapshot_error,
                    )
                )
        occurrence = FiPromotionApplyOccurrence(
            member_ordinal=assessment.member_ordinal,
            apply_sequence_ordinal=assessment.apply_sequence_ordinal,
            execution_subject_root=assessment.execution_subject_root,
            subject_leaf_hash=assessment.subject_leaf_hash,
            resolver_binding_account_leaf_hash=(
                assessment.resolver_binding_account_leaf_hash
            ),
            assessment=assessment,
            resolved_op=resolved_op,
            operation_frame=operation_frame,
            terminal_status=FiPromotionApplyTerminalStatus.APPLY_EXCEPTION,
            before_state=before_snapshot,
            after_state=after_snapshot,
            apply_audit=None,
            state_identity_changed=(
                after_state.ir is not request.state.ir
                if after_snapshot is not None and after_state is not None
                else None
            ),
            landed_write_evidence=landed_evidence,
            failed_records=failure_records,
            findings=local_findings,
            mutation_events=local_mutation_events,
            migration_events=local_migration_events,
            exception_phase=exception_phase,
            exception_type=f"{type(error).__module__}.{type(error).__qualname__}",
            exception_diagnostic=diagnostic,
            projection_residuals=tuple(projection_residuals),
            ordinary_subject_crosswalk=ordinary_crosswalk,
        )
    else:
        if exception_phase is not None:
            raise RuntimeError("normal occurrence cannot carry an exception phase")
        if disposition is None or after_state is None:
            raise RuntimeError("normal promotion occurrence lacks its terminal state")
        terminal_status = {
            "APPLIED": FiPromotionApplyTerminalStatus.APPLIED,
            "APPLY_FAILED": FiPromotionApplyTerminalStatus.APPLY_FAILED,
            "NO_APPLY_PASS": FiPromotionApplyTerminalStatus.NO_APPLY_PASS,
        }[disposition]
        audit = _audit_for_rop(request, disposition)
        after_snapshot: ImmutableIRStateSnapshot | None = None
        try:
            after_snapshot = ImmutableIRStateSnapshot(
                exclusively_owned_root=after_state.ir
            )
            idempotent_no_write_observation = observe_fi_idempotent_no_write(
                member_ordinal=assessment.member_ordinal,
                subject_leaf_hash=assessment.subject_leaf_hash,
                resolver_binding_account_leaf_hash=(
                    assessment.resolver_binding_account_leaf_hash
                ),
                assessment=assessment,
                resolved_op=request.rop,
                operation_frame=operation_frame,
                terminal_status=terminal_status,
                before_state=before_snapshot,
                after_state=after_snapshot,
                state_identity_changed=after_state.ir is not request.state.ir,
                landed_write_evidence=landed_evidence,
                failed_records=failure_records,
                mutation_events=local_mutation_events,
                migration_events=local_migration_events,
            )
            occurrence = FiPromotionApplyOccurrence(
                member_ordinal=assessment.member_ordinal,
                apply_sequence_ordinal=assessment.apply_sequence_ordinal,
                execution_subject_root=assessment.execution_subject_root,
                subject_leaf_hash=assessment.subject_leaf_hash,
                resolver_binding_account_leaf_hash=(
                    assessment.resolver_binding_account_leaf_hash
                ),
                assessment=assessment,
                resolved_op=resolved_op,
                operation_frame=operation_frame,
                terminal_status=terminal_status,
                before_state=before_snapshot,
                after_state=after_snapshot,
                apply_audit=FiPromotionApplyAudit(
                    source_statute=audit.source_statute,
                    source_effective=audit.source_effective,
                    source_expires=audit.source_expires,
                    op_id=audit.op_id,
                    action_type=audit.action_type,
                    description=audit.description,
                    target_unit_kind=audit.target_unit_kind,
                    target_norm=audit.target_norm,
                    target_chapter=audit.target_chapter,
                    target_part=audit.target_part,
                    target_paragraph=audit.target_paragraph,
                    target_item=audit.target_item,
                    target_special=audit.target_special,
                    disposition=terminal_status,
                ),
                state_identity_changed=after_state.ir is not request.state.ir,
                landed_write_evidence=landed_evidence,
                failed_records=failure_records,
                findings=local_findings,
                mutation_events=local_mutation_events,
                migration_events=local_migration_events,
                idempotent_no_write_observation=(
                    idempotent_no_write_observation
                ),
                projection_residuals=tuple(projection_residuals),
                ordinary_subject_crosswalk=ordinary_crosswalk,
            )
        except Exception as capture_error:
            if after_snapshot is None:
                projection_residuals.append(
                    _occurrence_projection_residual(
                        FiOccurrenceProjectionSource.AFTER_SNAPSHOT,
                        0,
                        after_state.ir,
                        capture_error,
                    )
                )
            diagnostic = nfc(str(capture_error).strip())[:400] or type(
                capture_error
            ).__name__
            occurrence = FiPromotionApplyOccurrence(
                member_ordinal=assessment.member_ordinal,
                apply_sequence_ordinal=assessment.apply_sequence_ordinal,
                execution_subject_root=assessment.execution_subject_root,
                subject_leaf_hash=assessment.subject_leaf_hash,
                resolver_binding_account_leaf_hash=(
                    assessment.resolver_binding_account_leaf_hash
                ),
                assessment=assessment,
                resolved_op=resolved_op,
                operation_frame=operation_frame,
                terminal_status=FiPromotionApplyTerminalStatus.APPLY_EXCEPTION,
                before_state=before_snapshot,
                after_state=after_snapshot,
                apply_audit=None,
                state_identity_changed=(
                    after_state.ir is not request.state.ir
                    if after_snapshot is not None
                    else None
                ),
                landed_write_evidence=landed_evidence,
                failed_records=failure_records,
                findings=local_findings,
                mutation_events=local_mutation_events,
                migration_events=local_migration_events,
                exception_phase=FiPromotionApplyExceptionPhase.OCCURRENCE_CAPTURE,
                exception_type=(
                    f"{type(capture_error).__module__}."
                    f"{type(capture_error).__qualname__}"
                ),
                exception_diagnostic=diagnostic,
                projection_residuals=tuple(projection_residuals),
                ordinary_subject_crosswalk=ordinary_crosswalk,
            )
            occurrences.append(occurrence)
            raise
    occurrences.append(occurrence)


def _occurrence_projection_residual(
    source: FiOccurrenceProjectionSource,
    source_index: int,
    value: object,
    error: Exception,
) -> FiOccurrenceProjectionResidual:
    runtime_type = nfc(f"{type(value).__module__}.{type(value).__qualname__}")
    diagnostic = nfc(str(error).strip())[:400] or type(error).__name__
    return FiOccurrenceProjectionResidual(
        source=source,
        source_index=source_index,
        runtime_type=runtime_type,
        diagnostic=diagnostic,
    )


@final
@dataclass(frozen=True, slots=True)
class _RequiredResolvedOpTerminal:
    """Ordinary successor plus evidence that must not be installed as one."""

    state: ReplayState
    disposition: ApplyDisposition
    landed_evidence: FiLandedWriteEvidence | None
    rejected_landed_write: FiRejectedLandedWrite | None = None


def _apply_required_resolved_op(
    request: ApplyResolvedOpRequest,
    sinks: ApplyResolvedOpSinks,
    *,
    section_attempt_prepared: FiSectionResolverAttempt | None,
) -> _RequiredResolvedOpTerminal:
    state = request.state
    rop = request.rop
    disposition: ApplyDisposition = "APPLIED"
    landed_evidence: FiLandedWriteEvidence | None = None
    prev_state = state
    mutation_events = (
        sinks.mutation_events_out
        if sinks.mutation_events_out is not None
        else []
    )
    event_cursor = len(mutation_events)
    failed_ops = sinks.failed_ops_out
    pathologies = sinks.source_pathologies_out
    if rop.is_insert_action and rop.resolved_target_item_label is not None:
        # The suffix writer and receiver consume these witnesses even when
        # the caller does not retain the diagnostic lists.
        if failed_ops is None:
            failed_ops = []
        if pathologies is None:
            pathologies = []
    failed_cursor = len(failed_ops) if failed_ops is not None else 0
    pathology_cursor = len(pathologies) if pathologies is not None else 0
    finding_cursor = len(sinks.findings_out) if sinks.findings_out is not None else 0
    section_attempt_cursor = len(sinks.section_attempts_out)

    def _record_required_renumber_no_write(reason: str) -> None:
        if (
            sinks.failed_ops_out is not None
            and len(sinks.failed_ops_out) == failed_cursor
        ):
            sinks.failed_ops_out.append(
                FailedOp.from_scope(
                    amendment_id=request.amendment_id,
                    description=rop.description(),
                    action_type=rop.resolved_action_type,
                    reason=reason,
                    reason_code="required_renumber_no_write",
                    target_section=(
                        rop.resolved_target_section_label
                        or rop.resolved_target_label
                    ),
                    target_chapter=(
                        rop.resolved_target_scope_chapter_label
                    ),
                    target_part=rop.resolved_target_scope_part_label,
                    target_subsection=(
                        rop.resolved_target_subsection_label
                    ),
                    target_item=rop.resolved_target_item_label,
                    target_unit_kind=rop.target_unit_kind,
                )
            )
        if len(mutation_events) == event_cursor:
            _emit_apply_mutation_event_for_rop(
                mutation_events,
                rop=rop,
                helper="fi.required_renumber_preflight",
                outcome="failed",
                resolved_target_path=(
                    tuple(rop.resolved_target_address.path)
                    if rop.resolved_target_address is not None
                    else None
                ),
                failure_reason=reason,
                reason_code="required_renumber_no_write",
            )

    replay_history_before = (
        request.replay_history_ops
        if request.replay_history_ops is not None
        else (
            tuple(sinks.lo_ops_out)
            if sinks.lo_ops_out is not None
            else None
        )
    )
    replay_history_for_audit = (
        tuple(replay_history_before)
        if replay_history_before is not None
        else None
    )
    intent = rop.intent
    if (
        rop.is_renumber_action
        and isinstance(intent, Relabel)
        and intent.destination is not None
        and (
            intent.source.address == intent.destination.address
            or (
                rop.resolved_target_address is not None
                and rop.resolved_target_address
                == rop.resolved_destination_address
            )
        )
    ):
        _record_required_renumber_no_write(
            "required RENUMBER source and destination are the same exact slot"
        )
        return _RequiredResolvedOpTerminal(
            state=prev_state,
            disposition="APPLY_FAILED",
            landed_evidence=None,
        )
    # === Stage 1: the WRITE ATTEMPT (apply_op). ==========================
    # ``state`` is only re-bound to the mutated tree on a NORMAL return; if
    # apply_op raises, ``state`` stays ``prev_state`` and NO write landed. Such an
    # exception is a legitimate SOFT per-op apply failure (the op could not apply),
    # so it degrades to APPLY_FAILED with the un-mutated state. NameError/TypeError/
    # AttributeError are genuine programming defects and fail loud.
    try:
        if sinks.section_attempt_recorder is not None:
            sinks.section_attempt_recorder.record_environment(
                path_hint=request.path_hint,
                standalone_section_targets=request.standalone_section_targets,
                atomic_subsection_wave_authorization_present=(
                    request.atomic_subsection_wave_authorization is not None
                ),
                atomic_subsection_wave_block_present=(
                    request.atomic_subsection_wave_block is not None
                ),
                migration_history_seed=(
                    tuple(request.migration_ledger.events)
                    if request.migration_ledger is not None
                    else ()
                ),
                replay_history_seed=tuple(replay_history_before or ()),
            )
        atomic_authorization = (
            request.atomic_subsection_wave_authorization
        )
        if (
            atomic_authorization is not None
            and atomic_authorization.terminal_expired_slot_proof is not None
        ):
            state = apply_authorized_atomic_subsection_terminal_relabel(
                state,
                rop,
                atomic_authorization,
                mutation_events_out=mutation_events,
                findings_out=sinks.findings_out,
                migration_ledger=request.migration_ledger,
            )
        else:
            state = _apply_op_with_attempt_recorder(
                state,
                None,
                request.ctx,
                None,
                recorder=sinks.section_attempt_recorder,
                replay_mode=request.replay_mode,
                failed_ops_out=failed_ops,
                source_pathologies_out=pathologies,
                mutation_events_out=mutation_events,
                findings_out=sinks.findings_out,
                path_hint=request.path_hint,
                rop=rop,
                replay_history_ops=(
                    replay_history_before
                    if isinstance(
                        replay_history_before,
                        ReplayLegalOperationCaptureList,
                    )
                    else (
                        list(replay_history_before)
                        if replay_history_before is not None
                        else None
                    )
                ),
                standalone_section_targets=request.standalone_section_targets,
                migration_ledger=request.migration_ledger,
                strict_profile=request.strict_profile,
                _section_attempt_prepared=section_attempt_prepared,
                section_attempts_out=sinks.section_attempts_out,
                # ``apply_resolved_op_with_audit`` is the canonical landed-write
                # waist: it derives one receipt and one independent audit from the
                # returned before/after states below. Direct ``apply_op`` callers
                # may still request helper-local audits, but forwarding this sink
                # here would emit a helper audit plus the canonical audit for one
                # landed write and sever the receipt/audit pairing.
                write_audits_out=None,
            )
    except (NameError, TypeError, AttributeError):
        raise
    # lawvm-failloud: the typed APPLY_FAILED disposition and error log preserve
    # the failed operation without landing a mutation. Explicit FI_ runtime
    # contracts stay fail-loud; every other soft failure keeps one FailedOp
    # and one failed mutation event so replay history can see the reason.
    except Exception as error:  # lawvm-failloud: typed APPLY_FAILED disposition
        if isinstance(error, RuntimeError) and str(error).startswith("FI_"):
            raise
        # apply_op raised BEFORE returning a mutated tree: ``state`` is unchanged
        # (still ``prev_state``), so no write landed. Soft APPLY_FAILED.
        if isinstance(error, InsertTargetResolutionError):
            reason_code = error.reason_code
            reason = str(error)
        else:
            reason_code = type(error).__name__
            reason = f"{reason_code}: {error}"
        if sinks.failed_ops_out is not None:
            sinks.failed_ops_out.append(
                FailedOp.from_scope(
                    amendment_id=request.amendment_id,
                    description=rop.description(),
                    action_type=rop.resolved_action_type,
                    reason=reason,
                    reason_code=reason_code,
                    target_section=(
                        rop.resolved_target_section_label
                        or rop.resolved_target_label
                    ),
                    target_chapter=rop.resolved_target_scope_chapter_label,
                    target_part=rop.resolved_target_scope_part_label,
                    target_subsection=rop.resolved_target_subsection_label,
                    target_item=rop.resolved_target_item_label,
                    target_unit_kind=rop.target_unit_kind,
                )
            )
        _emit_apply_mutation_event_for_rop(
            mutation_events,
            rop=rop,
            helper="_apply_required_resolved_op",
            outcome="failed",
            resolved_target_path=(
                tuple(rop.resolved_target_address.path)
                if rop.resolved_target_address is not None
                else None
            ),
            failure_reason=reason,
            reason_code=reason_code,
        )
        _log_apply_op_error(request, rop, error)
        return _RequiredResolvedOpTerminal(
            state=prev_state,
            disposition="APPLY_FAILED",
            landed_evidence=None,
        )
    section_attempts = sinks.section_attempts_out[section_attempt_cursor:]
    if len(section_attempts) > 1:
        raise RuntimeError(
            "FI_SECTION_RESOLVER_ATTEMPT_CARDINALITY: one resolved op emitted "
            f"{len(section_attempts)} section resolver attempts"
        )
    section_attempt = section_attempts[0] if section_attempts else None
    # ``tree_ops`` is copy-on-write, so a no-op helper may return a fresh root
    # that is structurally identical to the previous one.  The apply contract
    # is about legal state, not Python object identity: derive the observed
    # footprint once and use its emptiness as the landed-write discriminator.
    observed_paths: TreePaths | None = None
    if state.ir is not prev_state.ir:
        observed_paths = _source_witness_projected_observed_paths(
            prev_state.ir,
            state.ir,
        )
    if not observed_paths:
        # A governed skip or byte/structure-identical application is an
        # explicit no-write pass, not an APPLIED mutation.  Keeping APPLIED
        # here forged a member that appeared to require a receipt even though
        # the conservation boundary correctly emitted none.
        if rop.is_renumber_action:
            disposition = "APPLY_FAILED"
            _record_required_renumber_no_write(
                "required RENUMBER produced no tree write"
            )
        else:
            disposition = "NO_APPLY_PASS"

    # === S0-02 fail-loud (STRICT): a LANDED strict write MUST have a finding ledger.
    # AUTHORITY CONTAINMENT (P2-S0-02). Under a STRICT profile, if a tree mutation
    # LANDED (``state.ir is not prev_state.ir``) but no finding sink was wired, the
    # per-op authority suite (``EVID.REPLAY_AUTHORIZATION_PROOF_REQUIRED``) and the
    # landed-non-APPLIED firewall (``WRITE_RECEIPT_VIOLATION``) below would SILENTLY
    # return before emitting their blocking records — a landed mutation could then
    # recompute as CONSISTENT with an empty finding sequence (sol's reproduced hole,
    # which used a STRICT request). Refuse: a STRICT landed write may NEVER skip its
    # blocking record because the sink was ``None`` (the finding ledger is effectively
    # NON-OPTIONAL for a strict landed write). This is 0-delta in production, where a
    # strict replay is always driven with a concrete process-findings ledger.
    #
    # The PERMISSIVE (quirks) apply path legitimately runs with no finding sink for
    # observation-only / bench flows (those record via other channels and take no
    # blocking authority record), so this guard is strict-scoped and does NOT change
    # the permissive corpus/bench 0-delta.
    if (
        request.strict_profile is not None
        and observed_paths
        and sinks.findings_out is None
    ):
        raise LandedWriteMissingFindingSinkError(
            f"op {rop.op_id!r} LANDED a tree mutation under a STRICT profile but no "
            "finding ledger (ApplyResolvedOpSinks.findings_out) was wired; a strict "
            "landed write must never be able to skip its blocking authority/firewall "
            "record because the sink was absent (authority containment P2-S0-02)"
        )

    # === Stage 2: the POST-WRITE AUDIT of the already-landed write. =======
    # From here ``state`` was re-bound to apply_op's (possibly mutated) result — the
    # write has LANDED. Everything below AUDITS that landed write (receipt
    # conservation + per-op authority gates). AUTHORITY CONTAINMENT (S0-02): an
    # exception in THIS region must NEVER silently degrade to a clean-reading
    # APPLY_FAILED. A landed mutation whose audit could not complete emits the typed
    # BLOCKING finding (so the aggregate can never read the landed write as
    # CONSISTENT); genuine programming-defect families (NameError/TypeError/
    # AttributeError) and the conservation-totality breach additionally FAIL LOUD,
    # while any other post-write exception conservatively downgrades to APPLY_FAILED
    # with that blocking finding. The narrow Stage-1 try above already separated the
    # legitimate soft apply failure from this defect region.
    #
    # The conservation receipt is built from the before/after diff BEFORE the
    # authority gates. A later gate exception still returns that evidence with
    # APPLY_FAILED. Every mandatory post-write failure withholds the landed
    # tree through the rejected-candidate outcome: the attempted state, the
    # receipt when one exists, and the diagnostic stay evidence and do not
    # become the next statute. Successor eligibility does not depend on the
    # findings sink. A soft FailedOp recorded beside a successful receipt and
    # authority check keeps that write. This does not invent an inverse op.
    # History keeps rejecting APPLY_FAILED.
    undeclared_touch: MutationAccountingResult | None = None
    pre_receipt_error: Exception | None = None
    receipt_account_error: Exception | None = None
    rejected_landed_write: FiRejectedLandedWrite | None = None

    def _remember_post_write_rejection(error: Exception) -> None:
        nonlocal rejected_landed_write
        if not observed_paths:
            return
        diagnostic = str(error).strip()[:400] or type(error).__name__
        rejected_landed_write = FiRejectedLandedWrite(
            exception_type=(
                f"{type(error).__module__}.{type(error).__qualname__}"
            ),
            exception_diagnostic=diagnostic,
            failed_candidate=state,
            receipt=(
                landed_evidence.receipt if landed_evidence is not None else None
            ),
        )

    def _terminal() -> _RequiredResolvedOpTerminal:
        # A recorded FailedOp is accounting. It does not by itself discard a
        # write that already landed. Withhold the candidate only when a
        # post-write rejection stored it as evidence.
        successor = prev_state if rejected_landed_write is not None else state
        return _RequiredResolvedOpTerminal(
            state=successor,
            disposition=disposition,
            landed_evidence=landed_evidence,
            rejected_landed_write=rejected_landed_write,
        )
    try:
        if failed_ops is not None and len(failed_ops) > failed_cursor:
            disposition = "APPLY_FAILED"
            _emit_landed_non_applied_write_finding(
                rop=rop,
                disposition=disposition,
                prev_state=prev_state,
                new_state=state,
                findings_out=sinks.findings_out,
                source_statute=request.amendment_id,
            )
        undeclared_touch = cross_check_observed_vs_declared(
            prev_state,
            state,
            rop.op_id or "",
            mutation_events[event_cursor:],
            sinks.observed_touch_results_out,
            observed_paths=observed_paths,
        )
    except (NameError, TypeError, AttributeError) as error:
        _emit_landed_non_applied_write_finding(
            rop=rop,
            disposition="APPLY_FAILED",
            prev_state=prev_state,
            new_state=state,
            findings_out=sinks.findings_out,
            source_statute=request.amendment_id,
            post_write_gate_exception=True,
            post_write_gate_error=error,
        )
        if request.promotion_preapply_occupancy_input is not None:
            raise _PromotionPostWriteError(error, state, landed_evidence) from error
        raise
    except Exception as error:  # lawvm-failloud: deferred, re-raised once the landed-write receipt exists
        pre_receipt_error = error
    try:
        # Conservation receipt for this op's landed write, computed by
        # construction from the actual before/after IR diff (landed reality),
        # never from the nominal target. An op that mutated the tree yields
        # exactly one receipt + observed-write audit; the waist totality
        # assertion (inside) checks |receipts| == |landed writes|. The strict
        # path promotes the passive observed-vs-declared undeclared-touch signal
        # (a genuine production violation) into a blocking finding.
        landed_evidence = _collect_op_write_receipt(
            prev_state,
            state,
            rop=rop,
            strict_profile=request.strict_profile,
            source_statute=request.amendment_id,
            sinks=sinks,
            undeclared_touch=undeclared_touch,
            observed_paths=observed_paths,
            recovery_rule_ids=tuple(
                dict.fromkeys(
                    (
                        *_recovery_rule_ids_from_pathologies(
                            pathologies[pathology_cursor:]
                            if pathologies is not None
                            else []
                        ),
                        *_recovery_rule_ids_from_mutation_events(
                            tuple(mutation_events[event_cursor:])
                        ),
                    )
                )
            ),
            mutation_events=tuple(mutation_events[event_cursor:]),
            replay_history_ops=replay_history_for_audit,
            base_ir=request.ctx.base_ir,
            migration_history_events=(
                tuple(request.migration_ledger.events)
                if request.migration_ledger is not None
                else ()
            ),
            temporal_events=tuple(request.temporal_events),
            temporal_target_statute=request.temporal_target_statute,
        )
    except (NameError, TypeError, AttributeError) as error:
        _emit_landed_non_applied_write_finding(
            rop=rop,
            disposition="APPLY_FAILED",
            prev_state=prev_state,
            new_state=state,
            findings_out=sinks.findings_out,
            source_statute=request.amendment_id,
            post_write_gate_exception=True,
            post_write_gate_error=error,
        )
        if request.promotion_preapply_occupancy_input is not None:
            raise _PromotionPostWriteError(error, state, landed_evidence) from error
        raise
    except WriteReceiptTotalityError as error:
        _emit_landed_non_applied_write_finding(
            rop=rop,
            disposition="APPLY_FAILED",
            prev_state=prev_state,
            new_state=state,
            findings_out=sinks.findings_out,
            source_statute=request.amendment_id,
            post_write_gate_exception=True,
            post_write_gate_error=error,
        )
        if request.promotion_preapply_occupancy_input is not None:
            raise _PromotionPostWriteError(error, state, landed_evidence) from error
        raise
    except Exception as error:
        # A receipt-account failure after a landed write is a mandatory
        # post-write rejection. The candidate is evidence, not the successor,
        # whether or not a findings sink was wired. Returning here is allowed
        # only because the candidate is rejected; a no-write failure has no
        # candidate and still does not publish a changed tree.
        _emit_landed_non_applied_write_finding(
            rop=rop,
            disposition="APPLY_FAILED",
            prev_state=prev_state,
            new_state=state,
            findings_out=sinks.findings_out,
            source_statute=request.amendment_id,
            post_write_gate_exception=True,
            post_write_gate_error=error,
        )
        if request.promotion_preapply_occupancy_input is not None:
            raise _PromotionPostWriteError(
                error,
                state,
                landed_evidence,
            ) from error
        if observed_paths:
            disposition = "APPLY_FAILED"
            _remember_post_write_rejection(error)
            return _terminal()
        # No landed candidate, so this failure must not return before the
        # authority check. The check below still runs.
        receipt_account_error = error
    if (
        landed_evidence is not None
        and landed_evidence.boundary_account.diagnostic_code
        == _ITEM_INSERT_SUFFIX_RENUMBER_AUDIT_UNPROVED
    ):
        error = RuntimeError(_ITEM_INSERT_SUFFIX_RENUMBER_AUDIT_UNPROVED)
        if request.promotion_preapply_occupancy_input is not None:
            raise _PromotionPostWriteError(error, state, landed_evidence) from error
        disposition = "APPLY_FAILED"
        _remember_post_write_rejection(error)
        return _terminal()
    try:
        if pre_receipt_error is not None:
            raise pre_receipt_error
        # Per-op apply-authority gates (LS-01 / LS-03 / EV-05+FW-01): run after
        # the receipt exists so a gate exception still returns that evidence.
        _enforce_per_op_apply_authority(
            prev_state,
            state,
            rop=rop,
            strict_profile=request.strict_profile,
            source_statute=request.amendment_id,
            findings_out=sinks.findings_out,
            migration_ledger=request.migration_ledger,
            observed_paths=observed_paths,
            replay_history_ops=replay_history_for_audit,
            current_apply_findings=(
                tuple(sinks.findings_out[finding_cursor:])
                if sinks.findings_out is not None
                else ()
            ),
            section_attempt=section_attempt,
            declared_editorial_projection_prefixes=tuple(
                _normalize_receipt_path_for_comparison(path)
                for event in mutation_events[event_cursor:]
                if event.op_id == rop.op_id
                for allowance in event.declared_allowances
                if (
                    allowance.kind == "editorial_projection"
                    and allowance.rule_id
                    == FI_SUBSECTION_HEADING_PAYLOAD_PROJECTION_RULE_ID
                )
                for path in allowance.paths
            ),
            declared_editorial_projection_rule_ids=tuple(
                dict.fromkeys(
                    allowance.rule_id
                    for event in mutation_events[event_cursor:]
                    if event.op_id == rop.op_id
                    for allowance in event.declared_allowances
                    if (
                        allowance.kind == "editorial_projection"
                        and allowance.rule_id
                        == FI_SUBSECTION_HEADING_PAYLOAD_PROJECTION_RULE_ID
                    )
                )
            ),
        )
    except (NameError, TypeError, AttributeError) as error:
        # Genuine programming defect surfaced in the post-write audit. Record the
        # landed-but-unaudited write as a BLOCKING finding (so a dossier can never
        # read it clean) and FAIL LOUD.
        _emit_landed_non_applied_write_finding(
            rop=rop,
            disposition="APPLY_FAILED",
            prev_state=prev_state,
            new_state=state,
            findings_out=sinks.findings_out,
            source_statute=request.amendment_id,
            post_write_gate_exception=True,
            post_write_gate_error=error,
        )
        if request.promotion_preapply_occupancy_input is not None:
            raise _PromotionPostWriteError(error, state, landed_evidence) from error
        raise
    except WriteReceiptTotalityError as error:
        # Waist-level conservation totality breach for a landed write (one landed
        # write must yield exactly one receipt + audit). Record the blocking finding
        # and FAIL LOUD — never mute the conservation guarantee into APPLY_FAILED.
        _emit_landed_non_applied_write_finding(
            rop=rop,
            disposition="APPLY_FAILED",
            prev_state=prev_state,
            new_state=state,
            findings_out=sinks.findings_out,
            source_statute=request.amendment_id,
            post_write_gate_exception=True,
            post_write_gate_error=error,
        )
        if request.promotion_preapply_occupancy_input is not None:
            raise _PromotionPostWriteError(error, state, landed_evidence) from error
        raise
    except Exception as error:
        # Any OTHER exception AFTER the mutation landed (e.g. a broken per-op
        # authority gate — the S0-02 leak, where the pre-fix broad ``except``
        # muted it into a clean-reading APPLY_FAILED). The failed candidate
        # stays on the receipt and the rejected-write evidence. Ordinary
        # execution continues from the immutable prestate. CONSERVATIVELY emit
        # the BLOCKING landed-write finding when a sink exists so the aggregate
        # consistency assessment can never read the landed write as CONSISTENT.
        # (Genuine defect families and conservation breaches above fail loud.)
        _emit_landed_non_applied_write_finding(
            rop=rop,
            disposition="APPLY_FAILED",
            prev_state=prev_state,
            new_state=state,
            findings_out=sinks.findings_out,
            source_statute=request.amendment_id,
            post_write_gate_exception=True,
            post_write_gate_error=error,
        )
        if request.promotion_preapply_occupancy_input is not None:
            # Promotion observation must retain the exact post-write failure
            # envelope.  Returning APPLY_FAILED without the landed evidence
            # would make the outer occurrence builder try to construct a normal
            # changed occurrence with no receipt/audit pair, masking the real
            # defect with a secondary shape error.
            raise _PromotionPostWriteError(
                error,
                state,
                landed_evidence,
            ) from error
        disposition = "APPLY_FAILED"
        _remember_post_write_rejection(error)
    if receipt_account_error is not None:
        disposition = "APPLY_FAILED"
    return _terminal()


def _log_apply_op_error(
    request: ApplyResolvedOpRequest,
    rop: ResolvedOp,
    error: Exception,
) -> None:
    """Debug/console log for a soft apply_op failure (no write landed)."""
    prefix = request.error_prefix
    if prefix:
        logger.debug(
            "  [%s] %s %s -> ERROR",
            request.amendment_id,
            prefix,
            rop.description(),
            exc_info=True,
        )
        _replay_print(
            f"  [{request.amendment_id}] {prefix} {rop.description()} -> ERROR: {error}"
        )
    else:
        logger.debug(
            "  [%s] %s -> ERROR",
            request.amendment_id,
            rop.description(),
            exc_info=True,
        )
        _replay_print(
            f"  [{request.amendment_id}] {rop.description()} -> ERROR: {error}"
        )


def _emit_landed_non_applied_write_finding(
    *,
    rop: ResolvedOp,
    disposition: ApplyDisposition,
    prev_state: ReplayState,
    new_state: ReplayState,
    findings_out: list[Finding] | None,
    source_statute: str,
    post_write_gate_exception: bool = False,
    post_write_gate_error: Exception | None = None,
) -> None:
    """Emit a BLOCKING finding for a LANDED write whose disposition is not APPLIED.

    Disposition firewall (S0-02). A landed write (``prev_state.ir is not
    new_state.ir``) under a non-APPLIED disposition is, by the per-op consistency
    predicate :func:`op_apply_outcome_consistent` (which requires
    ``disposition == "APPLIED"``), an INCONSISTENT write. The aggregate consistency
    assessment (:func:`assess_apply_outcome_consistency`) does not re-derive
    disposition, so this per-op site — where the disposition IS known — is where the
    disposition requirement is enforced: it surfaces the landed non-APPLIED write as
    a blocking ``WRITE_RECEIPT_VIOLATION`` finding so the aggregate's
    ``no_blocking_apply_finding`` conjunct trips and the outcome is NOT CONSISTENT.

    This makes ``op_apply_outcome_consistent``'s ``disposition == "APPLIED"``
    requirement LIVE in production: the finding is emitted exactly when the predicate
    says the landed write is inconsistent.
    """
    if findings_out is None:
        return
    if prev_state.ir is new_state.ir:
        # No write landed under this op: nothing to firewall.
        return
    # The predicate decides: a landed write with a non-APPLIED disposition is not a
    # consistent apply. (has_blocking_structural_residual / undeclared_touch_present
    # are the OTHER inconsistency axes, gated elsewhere; here disposition is the axis
    # under test, so pass them False and let disposition drive the verdict.)
    if op_apply_outcome_consistent(
        disposition=disposition,
        has_blocking_structural_residual=False,
        undeclared_touch_present=False,
    ):
        return
    message = (
        "A post-write authority gate raised AFTER a tree mutation landed; the "
        "landed write could not be audited and cannot authorize the replay."
        if post_write_gate_exception
        else (
            "A soft-failed (APPLY_FAILED) op landed a tree mutation; a write under "
            "a non-authorized disposition cannot authorize the replay."
        )
    )
    detail = {
        "message": message,
        "barrier_code": WRITE_RECEIPT_VIOLATION_FINDING_CODE,
        "op_id": rop.op_id or "",
        "disposition": disposition,
        "post_write_gate_exception": bool(post_write_gate_exception),
    }
    if post_write_gate_exception and post_write_gate_error is not None:
        # Preserve the concrete typed failure at the audit boundary.  The old
        # envelope only said "a gate raised", which made corpus residuals
        # impossible to diagnose without re-running the entire replay under a
        # debugger.  Keep the message bounded and diagnostic-only; it never
        # authorizes or changes the landed legal state.
        detail.update(
            {
                "post_write_gate_error_type": type(post_write_gate_error).__name__,
                "post_write_gate_error": str(post_write_gate_error)[:400],
            }
        )
    findings_out.append(
        Finding(
            kind=WRITE_RECEIPT_VIOLATION_FINDING_CODE,
            role="violation",
            stage="apply",
            blocking=True,
            source_statute=source_statute,
            detail=detail,
        )
    )


def _canonicalize_fi_boundary_event(
    event: ApplyMutationEvent,
) -> ApplyMutationEvent:
    """Project one FI event into the IR coordinate frame for boundary checks.

    Mutation events remain in legal-address vocabulary in the public replay
    evidence.  The independent observed-vs-declared check compares those
    declarations with identity-pruned IR paths, where FI stores kohtas as
    ``paragraph``/``subparagraph``.  Keep this adapter at the FI seam instead
    of leaking a Finland-only alias relation into core mutation accounting.
    """

    def normalize_path(path: TreePath | None) -> TreePath | None:
        if path is None:
            return None
        return _normalize_receipt_path_for_comparison(path)

    def normalize_paths(paths: TreePaths) -> TreePaths:
        return tuple(
            normalized
            for path in paths
            if (normalized := normalize_path(path)) is not None
        )

    return dc_replace(
        event,
        resolved_target_path=normalize_path(event.resolved_target_path),
        parent_path=normalize_path(event.parent_path),
        declared_allowances=tuple(
            dc_replace(allowance, paths=normalize_paths(allowance.paths))
            for allowance in event.declared_allowances
        ),
        consumed_paths=normalize_paths(event.consumed_paths),
        created_paths=normalize_paths(event.created_paths),
        removed_paths=normalize_paths(event.removed_paths),
        replaced_paths=normalize_paths(event.replaced_paths),
        renumbered_paths=tuple(
            (
                _normalize_receipt_path_for_comparison(source_path),
                _normalize_receipt_path_for_comparison(destination_path),
            )
            for source_path, destination_path in event.renumbered_paths
        ),
        placeholder_created_paths=normalize_paths(event.placeholder_created_paths),
        placeholder_consumed_paths=normalize_paths(event.placeholder_consumed_paths),
    )


def cross_check_observed_vs_declared(
    prev_state: ReplayState,
    new_state: ReplayState,
    op_id: str,
    events: list[ApplyMutationEvent],
    observed_touch_results_out: list[MutationAccountingResult] | None,
    *,
    observed_paths: TreePaths | None = None,
) -> MutationAccountingResult | None:
    """Passively verify the op's observed tree diff against its declared events.

    Returns the undeclared-touch result when the observed diff is not fully
    explained by the op's declared mutation events, else ``None``. The result is
    appended to ``observed_touch_results_out`` when present (the legacy passive
    side-channel) AND returned so strict mode can promote it to blocking.
    """
    if not OBSERVED_MUTATION_CROSS_CHECK_ENABLED:
        return None
    if prev_state.ir is new_state.ir or (
        observed_paths is not None and not observed_paths
    ):
        return None
    if observed_paths is None:
        observed_paths = diff_ir_paths_identity_pruned(prev_state.ir, new_state.ir)
    if not observed_paths:
        return None
    helper = events[-1].helper if events else ""
    # The FI IR stores legal ``item``/``subitem`` nodes as
    # ``paragraph``/``subparagraph``.  The event ledger intentionally retains
    # the legal-address spelling for downstream evidence, so use a canonical
    # comparison projection here rather than teaching the jurisdiction-neutral
    # core accounting about FI's local aliases.  This projection is
    # representation-only and cannot authorize or widen a write.
    boundary_events = tuple(
        _canonicalize_fi_boundary_event(event) for event in events
    )
    boundary_observed_paths = tuple(
        _normalize_receipt_path_for_comparison(path)
        for path in observed_paths
    )
    result = observed_vs_declared_cross_check(
        op_id,
        helper,
        boundary_observed_paths,
        boundary_events,
    )
    if result is not None and observed_touch_results_out is not None:
        observed_touch_results_out.append(result)
    return result


def _source_witness_projected_observed_paths(
    before_ir: IRNode,
    after_ir: IRNode,
) -> TreePaths:
    """Diff legal-state structure after removing native source-order metadata.

    ``fi_xml_to_ir_node`` retains a parser-order label as a source witness on
    native payload nodes.  That witness is useful to extraction and remains
    available on the raw/source-model carrier, but it is not a legal mutation.
    Receipt accounting therefore compares the source-witness projection of the
    before/after roots.  The projection is deliberately confined to this
    evidence seam; the apply event still declares the original typed target and
    the published replay state is sanitized at the process boundary.
    """

    return _diff_source_witness_projected_paths(before_ir, after_ir, ())


def _source_witness_projected_attrs(node: IRNode) -> Mapping[str, object]:
    """Return attrs after the two evidence-only metadata projections.

    This is intentionally local to the receipt comparison seam.  It does not
    mutate or re-home source evidence; published IR still uses
    ``strip_native_source_positional_witnesses`` at its existing phase
    boundary.  Avoiding a full projected-tree allocation here is important:
    persistent replay shares untouched subtrees, so the receipt diff should
    inspect only the changed identity branches.
    """

    attrs = node.attrs
    if (
        "lawvm_source_positional_label" not in attrs
        and FI_EMBEDDED_PARAGRAPH_SPLIT_LABELS_ATTR not in attrs
    ):
        return attrs
    projected = dict(attrs)
    if (
        "lawvm_source_positional_label" in projected
        and projected.get(EXPRESSION_PAYLOAD_SOURCE_POSITIONAL_WITNESS_ATTR)
        is not True
    ):
        projected.pop("lawvm_source_positional_label", None)
    projected.pop(FI_EMBEDDED_PARAGRAPH_SPLIT_LABELS_ATTR, None)
    return projected


def _source_witness_projected_shape(node: IRNode) -> tuple[object, ...]:
    """Return the direct node shape used by the witness-projected diff."""

    return (
        node.kind,
        node.label,
        node.text,
        tuple(sorted(_source_witness_projected_attrs(node).items())),
    )


def _diff_source_witness_projected_paths(
    before: IRNode,
    after: IRNode,
    path: TreePath,
) -> TreePaths:
    """Diff two IR trees while ignoring source-only metadata, lazily.

    The ordinary replay state is persistent: an operation normally rebuilds
    only one ancestor chain and shares every untouched subtree by identity.
    The old implementation first projected both complete roots, defeating
    that invariant for every op.  This walker compares projected direct
    shapes, prunes identical children, and descends only into changed slots.
    A rekey or an ambiguous duplicate suffix returns the same conservative
    parent-path receipt as the established projected-tree diff.
    """

    if before is after:
        return ()
    if _source_witness_projected_shape(before) != _source_witness_projected_shape(after):
        return (path,)
    before_children = before.children
    after_children = after.children
    if len(before_children) != len(after_children):
        return (path,)
    changed_indices = [
        index
        for index, (before_child, after_child) in enumerate(
            zip(before_children, after_children, strict=True)
        )
        if before_child is not after_child
    ]
    if not changed_indices:
        return ()

    before_keys = tuple(
        (str(child.kind), child.label or "") for child in before_children
    )
    after_keys = tuple(
        (str(child.kind), child.label or "") for child in after_children
    )
    changed_keys: list[tuple[str, str]] = []
    if any(
        before_keys[index] != after_keys[index] for index in changed_indices
    ):
        changed_keys = []
    else:
        changed_keys = [before_keys[index] for index in changed_indices]
    if not changed_keys:
        # A changed child key is a rekey/insert/delete at this level.  Keep
        # the established conservative parent-path receipt; no source-only
        # projection can make that identity change more precise.
        return (path,)
    duplicate_changed_keys = {
        changed_key
        for index, changed_key in zip(changed_indices, changed_keys, strict=True)
        if changed_key in before_keys[:index] or changed_key in before_keys[index + 1 :]
        or changed_key in after_keys[:index] or changed_key in after_keys[index + 1 :]
    }
    if duplicate_changed_keys:
        # The core diff only descends through a duplicate-key group when its
        # direct shapes already distinguish every sibling.  Keep the same
        # conservative boundary here; absent a stable source id, a nested
        # suffix is not enough to identify one duplicate legal unit.
        for duplicate_key in duplicate_changed_keys:
            before_group = [
                _source_witness_projected_shape(child)
                for child, child_key in zip(before_children, before_keys, strict=True)
                if child_key == duplicate_key
            ]
            after_group = [
                _source_witness_projected_shape(child)
                for child, child_key in zip(after_children, after_keys, strict=True)
                if child_key == duplicate_key
            ]
            if (
                len(set(before_group)) != len(before_group)
                or len(set(after_group)) != len(after_group)
            ):
                return (path,)
        # Match the core duplicate-sibling proof without materialising a
        # projected copy of the complete subtree.  A changed suffix is useful
        # only when no sibling with the same emitted key contains that suffix;
        # otherwise the conservative parent path is mandatory.
        out: list[tuple[tuple[str, str], ...]] = []
        for index, changed_key in zip(changed_indices, changed_keys, strict=True):
            relative_paths = _diff_source_witness_projected_paths(
                before_children[index],
                after_children[index],
                (),
            )
            for relative_path in relative_paths:
                if any(
                    other_index != index
                    and before_keys[other_index] == changed_key
                    and (
                        _source_witness_tree_contains_relative_path(
                            before_children[other_index], relative_path
                        )
                        or _source_witness_tree_contains_relative_path(
                            after_children[other_index], relative_path
                        )
                    )
                    for other_index in range(len(before_keys))
                ):
                    return (path,)
                out.append((changed_key, *relative_path))
        return tuple(path + relative_path for relative_path in out)

    return tuple(
        changed_path
        for index, changed_key in zip(changed_indices, changed_keys, strict=True)
        for changed_path in _diff_source_witness_projected_paths(
            before_children[index],
            after_children[index],
            path + (changed_key,),
        )
    )


def _source_witness_tree_contains_relative_path(
    node: IRNode,
    path: TreePath,
) -> bool:
    """Return whether a structural suffix exists, ignoring source attrs."""

    if not path:
        return True
    step = path[0]
    return any(
        (str(child.kind), child.label or "") == step
        and _source_witness_tree_contains_relative_path(child, path[1:])
        for child in node.children
    )


# ---------------------------------------------------------------------------
# Per-op apply-authority gates (audit-registry lane L1: LS-01, LS-03, EV-05/FW-01)
# ---------------------------------------------------------------------------

OCCUPANCY_TRANSITION_BLOCKED_FINDING_CODE = "APPLY.OCCUPANCY_TRANSITION_BLOCKED"
FI_OCCUPANCY_POLICY_UNRESOLVED_FINDING_CODE = (
    "APPLY.FI_OCCUPANCY_POLICY_UNRESOLVED"
)
FI_OCCUPANCY_NAMED_EXCEPTION_RECEIPT_CODE = (
    "APPLY.FI_OCCUPANCY_NAMED_EXCEPTION_RECEIPT"
)
REPLAY_AUTHORIZATION_PROOF_REQUIRED_FINDING_CODE = "EVID.REPLAY_AUTHORIZATION_PROOF_REQUIRED"
# AM-01 (strict-blocking): a state-mutating op whose typed OpProvenance is
# ``Recovered`` (a recognizer guessed it) landed under a StrictProfile that
# forbids that recovery surface. ``mode_for(profile, prov)`` yields STRICT and
# ``admits`` rejects it, so a certified/strict claim provably rests only on
# ``Parsed`` (grammar-recognized) ops, never recovered ones. The bench/corpus
# replay runs permissive (``strict_profile is None`` -> QUIRKS -> admits all), so
# this gate is 0-delta on the production corpus by construction.
RECOVERED_OP_REJECTED_IN_STRICT_FINDING_CODE = "APPLY.RECOVERED_OP_REJECTED_IN_STRICT"
# Owner phase recorded on the per-op ExecutionAuthorization closure (EV-05/FW-01).
_APPLY_OP_AUTHORIZATION_OWNER_PHASE = "apply"
# AUTHORITY CONTAINMENT (S0-01). The per-op closure NEVER derives replay authority
# from an op's identity/status. The only "proof" a neutral apply-path authorization
# names is the one that DOES NOT EXIST yet: a promotion-boundary replay verifier.
# Until that boundary is designed, every state-mutating op strict-blocks with this
# proof outstanding.
_APPLY_OP_AUTHORIZATION_REQUIRED_PROOFS: tuple[str, ...] = (
    "apply_op_promotion_boundary_replay_verifier_absent",
)
# Fixed (identity-independent) rule_id/status carried by the NEUTRAL apply-path
# authorization. These are constants, NEVER derived from ``rop.op_id`` or any other
# identity/status/confidence — that derivation was the S0-01 op_id->replay-authority
# leak. ``ExecutionAuthorization`` requires a non-empty ``authorization_rule_id`` +
# ``authorization_status``; these satisfy that WITHOUT being an authority signal
# (``_gate_execution_authorization_at_op`` never accepts a non-empty rule_id as
# authorization — only an explicit ``effect_execution_authorization`` grant, which no op carries).
_APPLY_OP_NEUTRAL_AUTHORIZATION_RULE_ID = "apply_op_execution_verifier_absent"
_APPLY_OP_NEUTRAL_AUTHORIZATION_STATUS = "apply_op_execution_verifier_absent"
# EV-06: the known/pinned evidence-policy id set the per-op apply-authority gate
# validates a cited policy id against. The apply-path ExecutionAuthorizations
# minted by ``_resolve_op_execution_authorization`` cite NO kernel evidence
# policy, so this set is empty in production and the EV-06 gate is a no-op on the
# corpus (0-delta). It is populated only when the apply path begins consuming
# kernel-projected authorizations that cite a policy id.
_APPLY_OP_KNOWN_ATTESTATION_POLICY_IDS: frozenset[str] = frozenset()


def _enforce_per_op_apply_authority(
    prev_state: ReplayState,
    new_state: ReplayState,
    *,
    rop: ResolvedOp,
    strict_profile: StrictProfile | None,
    source_statute: str,
    findings_out: list[Finding] | None,
    migration_ledger: MigrationLedger | None = None,
    observed_paths: TreePaths | None = None,
    replay_history_ops: tuple[LegalOperation, ...] | None = None,
    current_apply_findings: tuple[Finding, ...] = (),
    section_attempt: FiSectionResolverAttempt | None = None,
    declared_editorial_projection_prefixes: tuple[TreePath, ...] = (),
    declared_editorial_projection_rule_ids: tuple[str, ...] = (),
) -> None:
    """Run the per-op apply-authority gates for one landed write.

    Three audit-registry gates fire here, PER OP, at the production apply site:

    * **LS-01** (mutation boundary): the op's observed changed paths must be a
      subset of its declared mutation boundary. Out-of-boundary → strict BLOCKS
      (``APPLY.MUTATION_BOUNDARY_VIOLATION_AT_OP``), quirks records a non-blocking
      accounting finding (``APPLY.MUTATION_BOUNDARY_FINDING_AT_OP``).
    * **LS-03** (occupancy gate-liveness): the FI policy owner first classifies
      named exceptions and the slot to observe; an ordinary state-mutating op
      must then pass the (action, from)->to table. Invalid transitions block as
      ``APPLY.OCCUPANCY_TRANSITION_BLOCKED``; an exception the strict lane lacks
      evidence to close blocks as ``APPLY.FI_OCCUPANCY_POLICY_UNRESOLVED``.
    * **EV-05/FW-01** (execution-authorization closure): every state-mutating op
      must resolve an :class:`ExecutionAuthorization` (a non-empty rule_id +
      required proofs). An op that landed a write with no resolvable authorization
      rule BLOCKS under strict (``EVID.REPLAY_AUTHORIZATION_PROOF_REQUIRED``).

    No tree change → no landed write → no state mutation → nothing to gate.
    ``strict_profile is not None`` is the strict-mode signal; ``None`` is the
    permissive (quirks) profile, which records rather than blocks where the audit
    contract says so.
    """
    if prev_state.ir is new_state.ir or (
        observed_paths is not None and not observed_paths
    ):
        # No state mutation: these gates only police writes that actually landed.
        return
    if findings_out is None:
        return
    is_strict = strict_profile is not None

    _gate_mutation_boundary_at_op(
        prev_state, new_state, rop=rop, is_strict=is_strict,
        source_statute=source_statute, findings_out=findings_out,
        observed_paths=observed_paths,
        declared_editorial_projection_prefixes=(
            declared_editorial_projection_prefixes
        ),
        declared_editorial_projection_rule_ids=(
            declared_editorial_projection_rule_ids
        ),
    )
    _gate_occupancy_transition_at_op(
        prev_state, rop=rop, is_strict=is_strict,
        source_statute=source_statute, findings_out=findings_out,
        replay_history_ops=replay_history_ops,
        current_apply_findings=current_apply_findings,
    )
    _gate_execution_authorization_at_op(
        rop=rop, is_strict=is_strict,
        source_statute=source_statute, findings_out=findings_out,
    )
    _gate_provenance_acceptance_at_op(
        rop=rop, strict_profile=strict_profile,
        source_statute=source_statute, findings_out=findings_out,
    )
    # Wave-2 apply-authority closure: the per-op totality sweeps (LS-05 scope-
    # confidence, LS-06 verb-conversion, LS-07 granularity-escalation, LS-09
    # payload-smuggling, LS-10 unstated-migration) gate at the SAME landed-write
    # apply site as LS-01/EV-05 above.
    run_per_op_closure_sweeps(
        rop=rop,
        is_strict=is_strict,
        source_statute=source_statute,
        findings_out=findings_out,
        migration_ledger=migration_ledger,
        section_attempt=section_attempt,
    )


def _gate_mutation_boundary_at_op(
    prev_state: ReplayState,
    new_state: ReplayState,
    *,
    rop: ResolvedOp,
    is_strict: bool,
    source_statute: str,
    findings_out: list[Finding],
    observed_paths: TreePaths | None = None,
    declared_editorial_projection_prefixes: tuple[TreePath, ...] = (),
    declared_editorial_projection_rule_ids: tuple[str, ...] = (),
) -> None:
    """LS-01: per-op mutation-boundary REJECT gate over the typed LegalOperation."""
    # ``rop.op`` is the AmendmentOp wrapper; its ``.lo`` is the typed core
    # LegalOperation (action + target) the verify gate needs.
    amendment_op = rop.op if rop is not None else None
    legal_op = amendment_op.lo if amendment_op is not None else None
    if legal_op is None:
        # No typed core operation available at this granularity — the op-level
        # boundary is carried by the observed-vs-declared cross-check + receipt
        # (already wired); there is no declared LegalOperation target to verify
        # the changed-path subset against here.
        return
    raw_target_path = tuple(legal_op.target.path)
    comparison_target_path = _normalize_receipt_path_for_comparison(
        raw_target_path
    )
    boundary_operation = legal_op
    if comparison_target_path != raw_target_path:
        # FI source addresses use ``item``/``subitem`` while the parsed replay
        # IR owns the same coordinates as ``paragraph``/``subparagraph``.
        # Mutation-boundary verification is a structural comparison seam, so
        # project only that typed coordinate vocabulary before checking the
        # changed-path subset.  This does not alter the canonical operation,
        # receipt, or replay target and therefore cannot grant authority.
        boundary_operation = dc_replace(
            legal_op,
            target=dc_replace(
                legal_op.target,
                path=comparison_target_path,
            ),
        )
    boundary_observed_paths = (
        observed_paths
        if observed_paths is not None
        else diff_ir_paths_identity_pruned(prev_state.ir, new_state.ir)
    )
    part_rebind_prefix = _part_container_scope_rebind_prefix(
        rop,
        target_path=comparison_target_path,
        observed_paths=boundary_observed_paths,
    )
    part_rebind_prefix = part_rebind_prefix or _part_container_scope_repeal_host(
        rop,
        target_path=comparison_target_path,
        observed_paths=boundary_observed_paths,
    )
    verdict = verify_per_op(
        prev_state.ir,
        new_state.ir,
        boundary_operation,
        op_id=rop.op_id or "",
        # The FI replay IR is rooted under an unlabeled ("hcontainer", "") wrapper
        # that tree-diff paths carry but op LegalAddress targets do not; strip it
        # so observed and declared surfaces align (same normalization as
        # mutation_accounting). Without it every wrapped diff path is a false escape.
        strip_root_prefix=fi_mutation_boundary_strip_prefix_for_ir_diff(
            prev_state.ir,
            new_state.ir,
            observed_paths=observed_paths,
        ),
        observed_paths=observed_paths,
        declared_recovery_prefixes=(
            (part_rebind_prefix,) if part_rebind_prefix is not None else ()
        ),
        declared_editorial_projection_prefixes=(
            declared_editorial_projection_prefixes
        ),
    )
    if verdict.within_boundary():
        return
    detail: dict[str, object] = {
        "message": (
            "Per-op mutation boundary escaped: the op's changed tree paths are not "
            "a subset of its declared target/migration/recovery/editorial boundary."
        ),
        "op_id": rop.op_id or "",
        "changed_paths": list(verdict.changed_paths),
        "out_of_boundary_paths": list(verdict.out_of_boundary_paths),
    }
    if comparison_target_path != raw_target_path:
        detail["coordinate_projection_rule_id"] = (
            FI_MUTATION_BOUNDARY_COORDINATE_PROJECTION_RULE_ID
        )
    if part_rebind_prefix is not None:
        detail["recovery_rule_id"] = FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID
        detail["recovery_path"] = part_rebind_prefix
    if declared_editorial_projection_prefixes:
        detail["declared_editorial_projection_paths"] = list(
            declared_editorial_projection_prefixes
        )
        detail["declared_editorial_projection_rule_ids"] = list(
            declared_editorial_projection_rule_ids
        )
    if is_strict:
        findings_out.append(
            Finding(
                kind=MUTATION_BOUNDARY_VIOLATION_AT_OP_CODE,
                role="violation",
                stage="apply",
                blocking=True,
                source_statute=source_statute,
                detail=detail,
            )
        )
    else:
        findings_out.append(
            Finding(
                kind=MUTATION_BOUNDARY_FINDING_AT_OP_CODE,
                role="observation",
                stage="apply",
                blocking=False,
                source_statute=source_statute,
                detail={**detail, "strict_disposition": "record"},
            )
        )


def _named_exception_receipt_detail(
    rop: ResolvedOp,
    evaluation: FiOccupancyPolicyEvaluation,
    *,
    apply_source_statute: str,
) -> dict[str, object]:
    return {
        "op_id": rop.op_id or "",
        "incoming_source_statute": rop.resolved_source_statute,
        "apply_source_statute": apply_source_statute,
        "disposition": evaluation.disposition.value,
        "rule_id": evaluation.rule_id,
        "observed_occupancy": (
            evaluation.observed.value if evaluation.observed is not None else ""
        ),
        "evaluated_path": (
            tuple(tuple(step) for step in evaluation.evaluated_path)
            if evaluation.evaluated_path is not None
            else ()
        ),
        "incoming_effective": evaluation.incoming_effective,
        "incoming_expires": evaluation.incoming_expires,
        "occupant_effective": evaluation.occupant_effective,
        "occupant_expires": evaluation.occupant_expires,
        "occupant_source_statute": evaluation.occupant_statute,
        "temporal_exception_kind": (
            evaluation.temporal_exception_kind.value
            if evaluation.temporal_exception_kind is not None
            else ""
        ),
        "base_frame_payload_kind": evaluation.base_frame_payload_kind,
        "base_frame_substantive_child_kinds": (
            evaluation.base_frame_substantive_child_kinds
        ),
    }


def _has_matching_temporal_exception_receipt(
    findings: tuple[Finding, ...],
    rop: ResolvedOp,
    evaluation: FiOccupancyPolicyEvaluation,
    *,
    apply_source_statute: str,
) -> bool:
    """Reuse the legacy temporal receipt only when every proof field matches."""

    if evaluation.temporal_exception_kind is None:
        return False
    if apply_source_statute != rop.resolved_source_statute:
        return False
    expected = _named_exception_receipt_detail(
        rop, evaluation, apply_source_statute=apply_source_statute
    )
    keys = (
        "op_id",
        "incoming_source_statute",
        "disposition",
        "rule_id",
        "observed_occupancy",
        "evaluated_path",
        "incoming_effective",
        "incoming_expires",
        "occupant_effective",
        "occupant_expires",
        "occupant_source_statute",
        "temporal_exception_kind",
    )
    return any(
        finding.kind == "APPLY.OCCUPANCY_TEMPORALLY_DISJOINT_INSERT"
        and finding.source_statute == expected["incoming_source_statute"]
        and all(finding.detail.get(key) == expected[key] for key in keys)
        for finding in findings
    )


def _gate_occupancy_transition_at_op(
    prev_state: ReplayState,
    *,
    rop: ResolvedOp,
    is_strict: bool,
    source_statute: str,
    findings_out: list[Finding],
    replay_history_ops: tuple[LegalOperation, ...] | None = None,
    current_apply_findings: tuple[Finding, ...] = (),
) -> None:
    """LS-03: strict occupancy gate routed through the single FI policy owner."""
    intent = rop.intent
    target_address = rop.resolved_target_address
    sec_path = (
        tuple((str(kind), str(label)) for kind, label in target_address.path)
        if target_address is not None and target_address.path
        else None
    )
    evaluation = evaluate_fi_occupancy_policy(
        prev_state,
        rop,
        intent,
        sec_path,
        replay_history_ops=replay_history_ops,
        require_exception_closure=True,
    )
    if evaluation.disposition is FiOccupancyPolicyEvaluationDisposition.NOT_APPLICABLE:
        return
    if evaluation.disposition is FiOccupancyPolicyEvaluationDisposition.NAMED_EXCEPTION:
        if is_strict and not _has_matching_temporal_exception_receipt(
            current_apply_findings,
            rop,
            evaluation,
            apply_source_statute=source_statute,
        ):
            findings_out.append(
                Finding(
                    kind=FI_OCCUPANCY_NAMED_EXCEPTION_RECEIPT_CODE,
                    role="observation",
                    stage="apply",
                    blocking=False,
                    source_statute=source_statute,
                    detail=_named_exception_receipt_detail(
                        rop, evaluation, apply_source_statute=source_statute
                    ),
                )
            )
        return
    if evaluation.disposition is FiOccupancyPolicyEvaluationDisposition.UNRESOLVED:
        if is_strict:
            findings_out.append(
                Finding(
                    kind=FI_OCCUPANCY_POLICY_UNRESOLVED_FINDING_CODE,
                    role="violation",
                    stage="apply",
                    blocking=True,
                    source_statute=source_statute,
                    detail={
                        "message": (
                            "Strict FI occupancy policy evaluation remains unresolved."
                        ),
                        "op_id": rop.op_id or "",
                        "rule_id": evaluation.rule_id,
                        "observed_occupancy": (
                            evaluation.observed.value
                            if evaluation.observed is not None
                            else ""
                        ),
                        "evaluated_path": (
                            [list(step) for step in evaluation.evaluated_path]
                            if evaluation.evaluated_path is not None
                            else []
                        ),
                        "incoming_effective": evaluation.incoming_effective,
                        "incoming_expires": evaluation.incoming_expires,
                        "occupant_effective": evaluation.occupant_effective,
                        "occupant_expires": evaluation.occupant_expires,
                        "occupant_source_statute": evaluation.occupant_statute,
                        "temporal_exception_kind": (
                            evaluation.temporal_exception_kind.value
                            if evaluation.temporal_exception_kind is not None
                            else ""
                        ),
                    },
                )
            )
        return
    current = evaluation.observed
    if current is None:
        return
    action_value = {
        "REPLACE": OccupancyAction.REPLACE,
        "INSERT": OccupancyAction.INSERT,
        "REPEAL": OccupancyAction.REPEAL,
    }.get(rop.resolved_action_type or "")
    if action_value is None:
        return
    try:
        validate_transition(action_value, current)
    except InvalidOccupancyTransition as exc:
        if not is_strict:
            # Quirks: the legacy observational APPLY.OCCUPANCY_POLICY_VIOLATION
            # lane already records the non-blocking signal; do not double-emit.
            return
        findings_out.append(
            Finding(
                kind=OCCUPANCY_TRANSITION_BLOCKED_FINDING_CODE,
                role="violation",
                stage="apply",
                blocking=True,
                source_statute=source_statute,
                detail={
                    "message": (
                        "Strict occupancy gate blocked an invalid (action, occupancy) "
                        "transition for a state-mutating op."
                    ),
                    "op_id": rop.op_id or "",
                    "action": action_value.value,
                    "current_occupancy": current.value,
                    "transition_error": str(exc),
                },
            )
        )


def _gate_execution_authorization_at_op(
    *,
    rop: ResolvedOp,
    is_strict: bool,
    source_statute: str,
    findings_out: list[Finding],
) -> None:
    """EV-05/FW-01: closure that every state-mutating op resolves an ExecutionAuthorization.

    AUTHORITY CONTAINMENT (P2-S0-01). This gate has NO ACCEPTING BRANCH. No
    promotion-boundary replay verifier exists yet, so there is no promotion PROOF to
    validate and NO op can be authorized today. ``_resolve_op_execution_authorization``
    returns a verifier-absent NEUTRAL authorization (``effect_execution_authorization=False``) for
    EVERY op; the defensive shape-guard below documents the MINIMUM carrier contract a
    FUTURE promotion boundary must satisfy (exact carrier type AND literal
    ``effect_execution_authorization is True``) but deliberately does NOT authorize — a
    truthy/int(``1``)/subclass/virtual-attr carrier fails the exact-type + ``is True``
    guard, and even a well-formed exact-True carrier still falls through to the
    unconditional strict-block because the (absent) proof cannot be validated. So
    EVERY strict state-mutating op strict-blocks below; no op's identity / status /
    ``op_id`` / a truthy surrogate is ever accepted as authority.
    """
    authorization = _resolve_op_execution_authorization(rop)
    # Defensive future-boundary carrier shape-guard: EXACT carrier type AND literal
    # ``effect_execution_authorization is True``. This is NOT an accepting branch — it never
    # returns/authorizes; it only documents the future contract and runs the EV-06
    # cited-policy check for defense-in-depth, then falls through to the block.
    future_boundary_carrier_shape_ok = (
        type(authorization) is ExecutionAuthorization
        and authorization.assessment_verdict is AssessmentVerdict.SATISFIED
    )
    if future_boundary_carrier_shape_ok:
        # Reachable ONLY once a producer mints an exact replay-authorized carrier
        # (no such path exists today). A FUTURE promotion boundary will, HERE,
        # validate the promotion proof and only THEN accept. Until that boundary is
        # designed there is no proof to validate: run the EV-06 cited-policy check
        # (future defense-in-depth) and FALL THROUGH to the block — NEVER accept.
        gate_unknown_attestation_policy(
            authorization=authorization,
            known_policy_ids=_APPLY_OP_KNOWN_ATTESTATION_POLICY_IDS,
            is_strict=is_strict,
            source_statute=source_statute,
            op_id=rop.op_id or "",
            findings_out=findings_out,
        )
        logger.debug(
            "apply-path op %r presented an exact effect_execution_authorization carrier but no "
            "promotion-boundary proof validator exists; NOT accepting.",
            rop.op_id or "",
        )
    if not is_strict:
        return
    findings_out.append(
        Finding(
            kind=REPLAY_AUTHORIZATION_PROOF_REQUIRED_FINDING_CODE,
            role="violation",
            stage="apply",
            blocking=True,
            source_statute=source_statute,
            detail={
                "message": (
                    "A state-mutating op landed without a validated promotion-boundary "
                    "replay proof; its identity/op_id/status and any truthy/non-exact "
                    "authorization carrier are NOT authority (the required "
                    "promotion-boundary replay verifier is absent — no accepting "
                    "branch exists at this gate)."
                ),
                "op_id": rop.op_id or "",
                "authorization_status": (
                    authorization.authorization_status if authorization is not None else ""
                ),
                # HONEST: True only for an exact-type carrier with literal
                # ``effect_execution_authorization is True`` — never for a truthy/int/subclass
                # surrogate — and even then the op is NOT accepted (no proof).
                "effect_execution_authorization_carrier_shape_ok": future_boundary_carrier_shape_ok,
                "required_proofs": list(_APPLY_OP_AUTHORIZATION_REQUIRED_PROOFS),
            },
        )
    )


def _gate_provenance_acceptance_at_op(
    *,
    rop: ResolvedOp,
    strict_profile: StrictProfile | None,
    source_statute: str,
    findings_out: list[Finding],
) -> None:
    """AM-01: a strict profile rejects a ``Recovered`` op at the type boundary.

    The typed-acceptance closure: ``mode_for(strict_profile, prov)`` derives the
    :class:`AcceptanceMode` for the op's typed :class:`OpProvenance` from the
    single source of truth (``StrictProfile``), and ``admits`` then decides
    acceptance. An op whose provenance is :class:`Recovered` (a recognizer guessed
    it) on a recovery surface the profile forbids yields ``AcceptanceMode.STRICT``,
    which does not admit it — so a certified/strict claim cannot silently rest on a
    guessed op. ``Parsed`` / ``None`` provenance is always admitted (a
    grammar-recognized op is never recovered); a permissive profile
    (``strict_profile is None`` -> QUIRKS) admits everything, so the bench/corpus
    replay is 0-delta by construction.

    This is the routing point that makes "silently relying on a guess in strict
    mode" a type-level impossibility for the apply path: acceptance is decided by
    :func:`admits` over the typed provenance, not by an ad-hoc tag inspection.
    """
    provenance = rop.provenance
    if not isinstance(provenance, Recovered):
        # Parsed / no-recovery op: admitted under every mode (and the strict
        # surface gate only applies to Recovered provenance).
        return
    mode = mode_for(strict_profile, provenance)
    if admits(mode, provenance):
        # QUIRKS (the permissive profile, or a profile that allows this recovery
        # surface) records-with-finding rather than rejecting; nothing to gate.
        return
    # mode is STRICT and admits() rejected the Recovered op.
    findings_out.append(
        Finding(
            kind=RECOVERED_OP_REJECTED_IN_STRICT_FINDING_CODE,
            role="violation",
            stage="apply",
            blocking=True,
            source_statute=source_statute,
            detail={
                "message": (
                    "A strict profile rejected a recovered (guessed) op at the "
                    "typed-acceptance boundary: a certified/strict claim may rest "
                    "only on grammar-recognized (Parsed) ops, never recovered ones "
                    "(AM-01)."
                ),
                "op_id": rop.op_id or "",
                "acceptance_mode": AcceptanceMode.STRICT.value,
                "recovery_surface": provenance.surface.value,
                "confidence_tier": provenance.tier.value,
                "recognizer_ids": sorted(
                    member.value for member in provenance.recognizer_ids
                ),
            },
        )
    )


def _resolve_op_execution_authorization(
    rop: ResolvedOp,
) -> ExecutionAuthorization | None:
    """Resolve the per-op NEUTRAL :class:`ExecutionAuthorization` for a state-mutating op.

    AUTHORITY CONTAINMENT (S0-01). This closure NEVER derives replay/mutation
    authority from an op's identity (``op_id``), status, confidence, or the mere
    fact a write landed. It returns a NEUTRAL authorization that is:

      * ``assessment_verdict=UNSATISFIED`` — no op carries replay authority;
      * no portable permission-shaped boolean — the canonical carrier retired
        ``executable`` and ``effect_execution_authorization``;
      * carries the outstanding ``required_proofs`` naming the ABSENT verifier, and a
        fixed identity-independent ``authorization_rule_id`` (NOT ``rop.op_id`` — that
        derivation was the exact op_id->replay-authority leak this severs).

    The consumer :func:`_gate_execution_authorization_at_op` has no accepting
    branch and accepts no carrier as replay authority. A satisfied assessment
    or non-empty ``authorization_rule_id`` would still not be a portable
    permit. The strict gate therefore always emits
    ``EVID.REPLAY_AUTHORIZATION_PROOF_REQUIRED`` — every state-mutating op is unauthorized
    today, by construction, and remains so until an explicit promotion boundary is
    designed (verified behaviorally by the exact-true-carrier containment test).

    ``rop`` is unused for authority derivation on purpose: keeping the parameter
    documents that the per-op site has the op in hand and STILL derives no authority
    from it.
    """
    del rop  # authority is NEVER derived from the op (identity/status/confidence).
    return ExecutionAuthorization(
        assessment_verdict=AssessmentVerdict.UNSATISFIED,
        authorization_status=_APPLY_OP_NEUTRAL_AUTHORIZATION_STATUS,
        authorization_rule_id=_APPLY_OP_NEUTRAL_AUTHORIZATION_RULE_ID,
        owner_phase=_APPLY_OP_AUTHORIZATION_OWNER_PHASE,
        strict_disposition="block",
        validator_status="replay_verifier_absent",
        required_proofs=_APPLY_OP_AUTHORIZATION_REQUIRED_PROOFS,
        safe_default="block_until_promotion_boundary_grants_replay_authority",
        forbidden_shortcuts=(
            "op_id_as_execution_authorization",
            "identity_or_status_as_replay_authority",
            "landed_write_existence_as_execution_authorization",
        ),
    )


class LandedWriteMissingFindingSinkError(AssertionError):
    """A landed tree mutation was audited with no finding ledger wired (S0-02).

    Authority containment: the finding ledger is the channel through which the
    per-op authority suite emits ``EVID.REPLAY_AUTHORIZATION_PROOF_REQUIRED`` and
    the landed-non-APPLIED firewall emits its blocking ``WRITE_RECEIPT_VIOLATION``.
    If a write LANDED but that ledger is absent, those blocking records would be
    silently skipped and the landed mutation could recompute CONSISTENT. This is
    the fail-loud that makes the finding ledger effectively NON-OPTIONAL for a
    landed write at the apply waist.
    """


class WriteReceiptTotalityError(AssertionError):
    """A landed write did not yield exactly one conservation receipt.

    This is the waist-level totality invariant for the apply receipt seam:
    every op that mutates the legal-state tree must produce exactly one
    WriteReceipt and one ObservedWriteAudit. A mismatch means a write landed
    without (or with a duplicate) conservation account — the single weakest
    conservation point this seam closes.
    """


_APPLY_PATH_RESOLUTION_SCOPE: contextvars.ContextVar[
    dict[tuple[int, TreePath], IRNode | None] | None
] = contextvars.ContextVar(
    "lawvm_apply_path_resolution_cache",
    default=None,
)


def _resolve_canonical_ir_path(
    ir: IRNode,
    path: tuple[tuple[str, str], ...],
) -> IRNode | None:
    cache = _APPLY_PATH_RESOLUTION_SCOPE.get()
    if cache is None:
        return _resolve_canonical_receipt_path(ir, path)
    key = (id(ir), path)
    if key in cache:
        return cache[key]
    resolved = _resolve_canonical_receipt_path(ir, path)
    cache[key] = resolved
    return resolved


def _proves_exact_descendant_transition(
    before_ir: IRNode,
    after_ir: IRNode,
    *,
    target_path: tuple[tuple[str, str], ...],
    action: str,
    repeal_placeholder_landed: bool = False,
) -> bool:
    """Prove that a coarse covering diff is exactly one child mutation."""

    if action not in {"INSERT", "REPLACE", "REPEAL"}:
        return False
    parent_path = target_path[:-1]
    target_kind, target_label = target_path[-1]
    before_parent = _resolve_canonical_ir_path(before_ir, parent_path)
    after_parent = _resolve_canonical_ir_path(after_ir, parent_path)
    if before_parent is None or after_parent is None:
        return False
    before_target = _resolve_canonical_ir_path(before_ir, target_path)
    after_target = _resolve_canonical_ir_path(after_ir, target_path)
    if action == "INSERT" and (
        before_target is not None or after_target is None
    ):
        return False
    if action == "REPLACE" and (
        before_target is None or after_target is None
    ):
        return False
    if action == "REPEAL" and (
        before_target is None
        or (
            after_target is not None
            and not repeal_placeholder_landed
        )
    ):
        return False

    def _matches(child: IRNode) -> bool:
        return child.kind.value == target_kind and (child.label or "") == target_label

    before_indices = tuple(
        index for index, child in enumerate(before_parent.children) if _matches(child)
    )
    after_indices = tuple(
        index for index, child in enumerate(after_parent.children) if _matches(child)
    )
    if action == "REPEAL":
        if len(before_indices) != 1 or after_indices:
            return False
        index = before_indices[0]
        expected = dc_replace(
            before_parent,
            children=(
                before_parent.children[:index]
                + before_parent.children[index + 1 :]
            ),
        )
        return expected == after_parent
    if action == "REPLACE":
        if len(before_indices) != 1 or len(after_indices) != 1:
            return False
        before_index = before_indices[0]
        after_child = after_parent.children[after_indices[0]]
        expected = dc_replace(
            before_parent,
            children=(
                before_parent.children[:before_index]
                + (after_child,)
                + before_parent.children[before_index + 1 :]
            ),
        )
        return expected == after_parent
    if before_indices or len(after_indices) != 1:
        return False
    after_index = after_indices[0]
    expected_before = dc_replace(
        after_parent,
        children=(
            after_parent.children[:after_index]
            + after_parent.children[after_index + 1 :]
        ),
    )
    return expected_before == before_parent


def _proves_exact_relabel_transition(
    before_ir: IRNode,
    after_ir: IRNode,
    *,
    source_path: TreePath,
    destination_path: TreePath,
) -> bool:
    """Prove that the full landed tree is exactly one source→destination move."""

    if (
        not source_path
        or not destination_path
        or source_path == destination_path
        or source_path[-1][0] != destination_path[-1][0]
    ):
        return False
    source_before = _resolve_canonical_ir_path(before_ir, source_path)
    destination_before = _resolve_canonical_ir_path(before_ir, destination_path)
    source_after = _resolve_canonical_ir_path(after_ir, source_path)
    destination_after = _resolve_canonical_ir_path(after_ir, destination_path)
    if (
        source_before is None
        or destination_before is not None
        or source_after is not None
        or destination_after is None
    ):
        return False
    source_storage_path = _qualify_canonical_receipt_storage_path(
        before_ir,
        source_path,
    )
    destination_parent_storage_path = (
        _qualify_canonical_receipt_storage_path(
            before_ir,
            destination_path[:-1],
        )
    )
    if (
        source_storage_path is None
        or destination_parent_storage_path is None
    ):
        return False
    if source_path[:-1] == destination_path[:-1]:
        # A same-parent relabel is an identity migration.  The source family
        # may be re-sorted around its legal siblings (2 -> 4 in a dense list),
        # but context carriers such as OMISSION/heading/num nodes must remain
        # at their native slots.  ``insert_sorted`` alone is too permissive: it
        # can move an OMISSION while proving an otherwise exact relabel.
        source_parent = _resolve_canonical_ir_path(before_ir, source_path[:-1])
        destination_parent = _resolve_canonical_ir_path(
            after_ir,
            destination_path[:-1],
        )
        if source_parent is None or destination_parent is None:
            return False
        source_index = next(
            (
                index
                for index, child in enumerate(source_parent.children)
                if child is source_before
            ),
            None,
        )
        if source_index is None:
            return False
        relabel_label = destination_path[-1][1]
        relabel_kind = source_path[-1][0]
        if relabel_kind == "chapter":
            relabelled = _relabel_chapter_ir(source_before, relabel_label)
        elif relabel_kind == "section":
            relabelled = _relabel_section_ir(source_before, relabel_label)
        elif relabel_kind == "subsection":
            relabelled = _relabel_subsection_ir(source_before, relabel_label)
        elif relabel_kind in {"item", "paragraph"}:
            relabelled = _relabel_paragraph_ir(source_before, relabel_label)
        else:
            relabelled = dc_replace(source_before, label=relabel_label)
        if destination_after != relabelled:
            return False
        remaining_children = (
            source_parent.children[:source_index]
            + source_parent.children[source_index + 1 :]
        )
        context_kinds = frozenset(
            {
                IRNodeKind.NUM,
                IRNodeKind.HEADING,
                IRNodeKind.CROSS_HEADING,
                IRNodeKind.OMISSION,
                IRNodeKind.INTRO,
            }
        )
        context_slots_before = tuple(
            (index, child.kind, child.label)
            for index, child in enumerate(source_parent.children)
            if child.kind in context_kinds
        )
        context_slots_after = tuple(
            (index, child.kind, child.label)
            for index, child in enumerate(destination_parent.children)
            if child.kind in context_kinds
        )
        if context_slots_before != context_slots_after:
            return False
        expected_after = None
        for insertion_index in range(len(remaining_children) + 1):
            candidate_children = (
                remaining_children[:insertion_index]
                + (destination_after,)
                + remaining_children[insertion_index:]
            )
            if candidate_children == destination_parent.children:
                expected_after = candidate_children
                break
        if expected_after is None:
            return False
        # ``expected_after`` is the exact landed child sequence; rebuilding the
        # parent through the canonical storage path proves no sibling/container
        # outside this relabel changed.
        parent_storage_path = _qualify_canonical_receipt_storage_path(
            before_ir,
            source_path[:-1],
        )
        if parent_storage_path is None:
            return False
        expected_after_ir = replace_at(
            before_ir,
            parent_storage_path,
            dc_replace(source_parent, children=expected_after),
        )
    else:
        expected_after_ir = insert_sorted(
            remove_at(before_ir, source_storage_path),
            destination_parent_storage_path,
            destination_after,
        )
    return expected_after_ir == after_ir


def _proves_exact_full_tree_transition(
    before_ir: IRNode,
    after_ir: IRNode,
    *,
    target_path: tuple[tuple[str, str], ...],
    action: str,
    repeal_placeholder_landed: bool = False,
) -> bool:
    """Prove a coarse observed ancestor changed only one exact target leaf."""

    if not target_path or action not in {"INSERT", "REPLACE", "REPEAL"}:
        return False
    before_target = _resolve_canonical_ir_path(before_ir, target_path)
    after_target = _resolve_canonical_ir_path(after_ir, target_path)
    if action == "INSERT" and (
        before_target is not None or after_target is None
    ):
        return False
    if action == "REPLACE" and (
        before_target is None or after_target is None
    ):
        return False
    if action == "REPEAL" and (
        before_target is None
        or (
            after_target is not None
            and not repeal_placeholder_landed
        )
    ):
        return False
    def _walk(
        before_node: IRNode,
        after_node: IRNode,
        depth: int,
    ) -> bool:
        # Compare the immutable node metadata directly.  The previous
        # ``dc_replace(..., children=())`` form allocated two temporary
        # ``IRNode`` instances for every visited pair even though this proof
        # intentionally ignores only ``children``.  Keeping the exact field
        # comparison preserves the proof boundary (kind, label, text, and
        # attrs must still match) without constructing a throwaway semantic
        # carrier on the hot apply path.
        if (
            before_node.kind != after_node.kind
            or before_node.label != after_node.label
            or before_node.text != after_node.text
            or before_node.attrs != after_node.attrs
        ):
            return False
        before_keys = tuple(
            (child.kind.value, normalized_label_key(child.label))
            for child in before_node.children
        )
        after_keys = tuple(
            (child.kind.value, normalized_label_key(child.label))
            for child in after_node.children
        )
        # Only the target key must be unique below. Unrelated duplicate-key
        # siblings (notably anonymous Finnish cross-headings) are conserved by
        # the exact before/after sibling-sequence comparisons around the target;
        # their mere presence must not collapse a proved section replacement
        # to the containing chapter.
        target_kind, target_label = target_path[depth]
        target_key = (
            target_kind,
            normalized_label_key(target_label),
        )
        before_indices = tuple(
            index
            for index, key in enumerate(before_keys)
            if key == target_key
        )
        after_indices = tuple(
            index
            for index, key in enumerate(after_keys)
            if key == target_key
        )
        if not before_indices and not after_indices:
            wrapper_key = ("hcontainer", "")
            before_wrappers = tuple(
                index
                for index, key in enumerate(before_keys)
                if key == wrapper_key
                and _resolve_canonical_ir_path(
                    before_node.children[index],
                    target_path[depth:],
                )
                is not None
            )
            after_wrappers = tuple(
                index
                for index, key in enumerate(after_keys)
                if key == wrapper_key
                and _resolve_canonical_ir_path(
                    after_node.children[index],
                    target_path[depth:],
                )
                is not None
            )
            if action == "REPEAL" and len(before_wrappers) == 1:
                wrapper_index = before_wrappers[0]
                after_wrappers = (
                    (wrapper_index,)
                    if (
                        wrapper_index < len(after_keys)
                        and after_keys[wrapper_index] == wrapper_key
                    )
                    else ()
                )
            elif action == "INSERT" and len(after_wrappers) == 1:
                wrapper_index = after_wrappers[0]
                before_wrappers = (
                    (wrapper_index,)
                    if (
                        wrapper_index < len(before_keys)
                        and before_keys[wrapper_index] == wrapper_key
                    )
                    else ()
                )
            if (
                len(before_wrappers) == 1
                and before_wrappers == after_wrappers
            ):
                wrapper_index = before_wrappers[0]
                if (
                    before_node.children[:wrapper_index]
                    + before_node.children[wrapper_index + 1 :]
                    != after_node.children[:wrapper_index]
                    + after_node.children[wrapper_index + 1 :]
                ):
                    return False
                return _walk(
                    before_node.children[wrapper_index],
                    after_node.children[wrapper_index],
                    depth,
                )
        at_leaf = depth == len(target_path) - 1
        if at_leaf and action == "INSERT":
            if before_indices or len(after_indices) != 1:
                return False
            index = after_indices[0]
            return (
                before_node.children
                == after_node.children[:index]
                + after_node.children[index + 1 :]
            )
        if at_leaf and action == "REPEAL":
            if len(before_indices) != 1:
                return False
            index = before_indices[0]
            if repeal_placeholder_landed:
                return (
                    after_indices == (index,)
                    and before_node.children[:index]
                    + before_node.children[index + 1 :]
                    == after_node.children[:index]
                    + after_node.children[index + 1 :]
                )
            if after_indices:
                return False
            return (
                before_node.children[:index]
                + before_node.children[index + 1 :]
                == after_node.children
            )
        if len(before_indices) != 1 or len(after_indices) != 1:
            return False
        index = before_indices[0]
        if index != after_indices[0]:
            return False
        if (
            before_node.children[:index]
            + before_node.children[index + 1 :]
            != after_node.children[:index]
            + after_node.children[index + 1 :]
        ):
            return False
        before_child = before_node.children[index]
        after_child = after_node.children[index]
        if at_leaf:
            return before_child != after_child
        return _walk(before_child, after_child, depth + 1)

    # Start from the actual roots. The optional wrapper is selected by the
    # complete target walk below, and every other wrapper must be conserved.
    return _walk(before_ir, after_ir, 0)


def _proves_exact_full_tree_replace_transition(
    before_ir: IRNode,
    after_ir: IRNode,
    *,
    target_path: tuple[tuple[str, str], ...],
) -> bool:
    return _proves_exact_full_tree_transition(
        before_ir,
        after_ir,
        target_path=target_path,
        action="REPLACE",
    )


def _qualify_exact_unscoped_section_insert_from_event(
    bound_path: TreePath,
    mutation_events: tuple[ApplyMutationEvent, ...],
    *,
    before_state: ReplayState,
    after_state: ReplayState,
    rop: ResolvedOp,
) -> TreePath | None:
    """Qualify the exact chaptered landing already owned by the apply event.

    A scope-less whole-section INSERT can be placed under a chapter by the
    structural apply helper's conservative neighbour/tail rules.  The identity-
    pruned tree diff then reports only the changed root/container, while the
    apply-time mutation event records the exact created section path.  Admit that
    event path into the receipt only when the event is the sole clean whole-
    section INSERT account and an independent full-tree reconstruction proves
    that exactly that section was inserted.

    This is deliberately not a post-hoc target resolver: a missing, ambiguous,
    recovery-bearing, or internally inconsistent event leaves the coarse receipt
    untouched so timeline export remains rejectable.
    """

    if (
        rop.resolved_action_type != "INSERT"
        or len(bound_path) != 1
        or bound_path[0][0] != "section"
    ):
        return None
    matching_events = tuple(
        event
        for event in mutation_events
        if (
            event.op_id == (rop.op_id or "")
            and event.helper == "_apply_whole_section_op"
            and event.action == "insert"
            and event.outcome == "applied"
        )
    )
    if len(matching_events) != 1:
        return None
    event = matching_events[0]
    if event.resolved_target_path is None or event.parent_path is None:
        return None
    candidate = _normalize_receipt_path_for_comparison(
        event.resolved_target_path
    )
    parent = _normalize_receipt_path_for_comparison(event.parent_path)
    if (
        not candidate
        or candidate[-1][0] != "section"
        or normalized_label_key(candidate[-1][1])
        != normalized_label_key(bound_path[0][1])
        or parent != candidate[:-1]
        or sum(kind == "chapter" for kind, _label in candidate[:-1]) != 1
        or any(
            kind not in {"part", "chapter"}
            for kind, _label in candidate[:-1]
        )
    ):
        return None
    created_paths = tuple(
        _normalize_receipt_path_for_comparison(path)
        for path in event.created_paths
    )
    if (
        created_paths != (candidate,)
        or event.declared_allowances
        or event.consumed_paths
        or event.removed_paths
        or event.replaced_paths
        or event.renumbered_paths
        or event.placeholder_created_paths
        or event.placeholder_consumed_paths
        or event.used_fallback_tags
        or event.failure_reason
        or event.reason_code
    ):
        return None
    if not _proves_exact_full_tree_transition(
        before_state.ir,
        after_state.ir,
        target_path=candidate,
        action="INSERT",
    ):
        return None
    return candidate


def _qualify_exact_vts_repeal_target_from_event(
    bound_path: TreePath,
    mutation_events: tuple[ApplyMutationEvent, ...],
    *,
    before_state: ReplayState,
    after_state: ReplayState,
    rop: ResolvedOp,
) -> TreePath | None:
    """Qualify a cross-statute VTS repeal from its typed landing event.

    The VTS carrier intentionally keeps a section/subsection target unscoped
    when the foreign statute title does not name a chapter.  Apply nevertheless
    records the uniquely landed chapter path in its mutation event.  This seam
    admits only that event-owned path after an exact repeal transition proof.
    The same proof covers the named FI recovery that inserts a unique live
    subsection between a bare item target and its landed paragraph.  It does
    not broaden a failed target search or infer scope from rendered text.
    """

    template = rop.op.lo
    parse_witness = template.parse_witness if template is not None else None
    rebound_tag = RecoveryKind.UNIQUE_ITEM_LABEL_SUBSECTION_FALLBACK.value
    if (
        rop.resolved_action_type != "REPEAL"
        or template is None
        or parse_witness is None
        or parse_witness.rule_id != "fi.repeal_vts_voimaantulo"
        or not bound_path
        or bound_path[-1][0] not in {"section", "subsection", "paragraph"}
    ):
        return None
    matching_events = tuple(
        event
        for event in mutation_events
        if (
            event.op_id == (rop.op_id or "")
            and event.action == "repeal"
            and event.outcome == "applied"
            and event.resolved_target_path is not None
            and event.parent_path is not None
        )
    )
    if len(matching_events) != 1:
        return None
    event = matching_events[0]
    event_target_path = event.resolved_target_path
    event_parent_path = event.parent_path
    if event_target_path is None or event_parent_path is None:
        return None
    candidate = _normalize_receipt_path_for_comparison(
        event_target_path
    )
    parent = _normalize_receipt_path_for_comparison(event_parent_path)
    item_subsection_rebound = (
        rebound_tag in event.used_fallback_tags
        and bound_path[-1][0] == "paragraph"
        and len(candidate) >= 2
        and candidate[-1][0] == "paragraph"
        and len(candidate) == len(bound_path) + 1
        and candidate[-2][0] == "subsection"
        and candidate[:-2] == bound_path[:-1]
        and candidate[-1] == bound_path[-1]
    )
    if (
        not candidate
        or candidate == bound_path
        or len(candidate) <= len(bound_path)
        or (
            candidate[-len(bound_path) :] != bound_path
            and not item_subsection_rebound
        )
        or parent != candidate[:-1]
        or (
            not item_subsection_rebound
            and any(
                kind not in {"part", "chapter"}
                for kind, _label in candidate[: -len(bound_path)]
            )
        )
    ):
        return None
    normalized_created = tuple(
        _normalize_receipt_path_for_comparison(path)
        for path in event.created_paths
    )
    normalized_removed = tuple(
        _normalize_receipt_path_for_comparison(path)
        for path in event.removed_paths
    )
    normalized_replaced = tuple(
        _normalize_receipt_path_for_comparison(path)
        for path in event.replaced_paths
    )
    normalized_consumed = tuple(
        _normalize_receipt_path_for_comparison(path)
        for path in event.consumed_paths
    )
    normalized_placeholder_created = tuple(
        _normalize_receipt_path_for_comparison(path)
        for path in event.placeholder_created_paths
    )
    normalized_placeholder_consumed = tuple(
        _normalize_receipt_path_for_comparison(path)
        for path in event.placeholder_consumed_paths
    )
    if (
        event.declared_allowances
        or (
            event.used_fallback_tags
            if not item_subsection_rebound
            else tuple(
                tag
                for tag in event.used_fallback_tags
                if tag != rebound_tag
            )
        )
        or event.failure_reason
        or event.reason_code
        or normalized_created
        or normalized_removed
        or event.renumbered_paths
        or normalized_placeholder_consumed
    ):
        return None
    before_target = _resolve_canonical_ir_path(before_state.ir, candidate)
    after_target = _resolve_canonical_ir_path(after_state.ir, candidate)
    if before_target is None:
        return None
    placeholder_landed = (
        after_target is not None
        and after_target.attrs.get("lawvm_repeal_placeholder") == "1"
    )
    if placeholder_landed:
        if normalized_placeholder_created != (candidate,) or normalized_consumed:
            return None
        if normalized_replaced not in {(), (candidate,)}:
            return None
    elif after_target is None:
        expected_replaced = (
            ((), (candidate[:-1],)) if item_subsection_rebound else ((),)
        )
        if (
            normalized_consumed != (candidate,)
            or normalized_replaced not in expected_replaced
        ):
            return None
        if normalized_placeholder_created:
            return None
    else:
        return None
    if not _proves_exact_full_tree_transition(
        before_state.ir,
        after_state.ir,
        target_path=candidate,
        action="REPEAL",
        repeal_placeholder_landed=placeholder_landed,
    ):
        return None
    return candidate


def _complete_whole_section_payload(rop: ResolvedOp) -> IRNode | None:
    """Return the canonical payload only with its complete-section witness.

    A few FI insertion forms carry the complete section in the typed
    ``muutos_ir`` carrier while ``LegalOperation.payload`` is intentionally
    empty (the operation target is still owned by the parsed source object).
    The completeness witness is the gate: use that source carrier only for a
    whole-section operation with a complete, replace-if-target-scope witness;
    never recover a payload from raw text or a fragmentary shell.
    """

    witness = rop.payload_completeness
    legal_operation = rop.op.lo
    payload = (
        legal_operation.payload
        if legal_operation is not None
        else None
    )
    if payload is None:
        payload = rop.muutos_ir
    if (
        not rop.targets_whole_unit("section")
        or witness is None
        or witness.kind != "complete"
        or witness.tail_policy != "replace_if_target_scope_requires"
        or payload is None
        or payload.kind is not IRNodeKind.SECTION
    ):
        return None
    return payload


@dataclass(frozen=True, slots=True)
class _ExpiredTemporarySectionInsertProofResult:
    proof: FiExpiredTemporarySectionInsertProof
    temporal_selection_account: TemporalEventSelectionAccount


def _prove_expired_temporary_section_insert_occupancy(
    *,
    rop: ResolvedOp,
    target_path: TreePath | None,
    before_state: ReplayState,
    after_state: ReplayState,
    receipt: WriteReceipt,
    audit: ObservedWriteAudit,
    replay_history_ops: tuple[LegalOperation, ...] | None,
    base_ir: IRNode,
    migration_history_events: tuple[MigrationEvent, ...],
    temporal_events: tuple[TemporalEvent, ...],
    temporal_target_statute: str,
    undeclared_touch: MutationAccountingResult | None,
) -> _ExpiredTemporarySectionInsertProofResult | None:
    """Prove a legal INSERT consumed one expired physical section overlay."""

    payload = _complete_whole_section_payload(rop)
    legal_operation = rop.op.lo
    source = rop.resolved_op_source
    if (
        rop.resolved_action_type != "INSERT"
        or legal_operation is None
        or legal_operation.action is not StructuralAction.INSERT
        or payload is None
        or source is None
        or source.expires
        or legal_operation.applicability
        or legal_operation.anchor is not None
        or legal_operation.destination is not None
        or legal_operation.move_destination is not None
        or legal_operation.text_patch is not None
        or legal_operation.target_version_dependency is not None
        or target_path is None
        or not target_path
        or target_path[-1][0] != "section"
        or replay_history_ops is None
        or undeclared_touch is not None
        or receipt.action != "insert"
        or receipt.bound_target_path != target_path
        or audit.audit_status != "clean"
        or not receipt.declared_footprint()
        or (
            receipt.declared_footprint() != (target_path,)
            and any(
                len(path) <= len(target_path)
                or path[: len(target_path)] != target_path
                for path in receipt.declared_footprint()
            )
        )
    ):
        return None
    if (
        not (rop.op_id or "").strip()
        or not source.effective
        or not branch_context_from_source(source).is_enacted_default()
    ):
        return None

    base_index = ReplayState(base_ir).provision_index
    section_key = (
        "section",
        normalized_label_key(target_path[-1][1]),
    )
    base_matches = tuple(
        normalized
        for raw_path in (base_index[section_key] if section_key in base_index else ())
        if (
            normalized := _normalize_receipt_path_for_comparison(
                tuple(raw_path)
            )
        )
        == target_path
    )
    if base_matches != (target_path,):
        return None

    before_target = _resolve_canonical_ir_path(before_state.ir, target_path)
    after_target = _resolve_canonical_ir_path(after_state.ir, target_path)
    if (
        before_target is None
        or before_target.kind is not IRNodeKind.SECTION
        or after_target is None
        or after_target.kind is not IRNodeKind.SECTION
        or after_target != payload
        or not _proves_exact_full_tree_transition(
            before_state.ir,
            after_state.ir,
            target_path=target_path,
            action="REPLACE",
        )
    ):
        return None

    related_history: list[LegalOperation] = []
    for row in replay_history_ops:
        address = row.target
        if not address.path:
            return None
        row_target_path = (
            _normalize_receipt_path_for_comparison(tuple(address.path))
            if address.path
            else ()
        )
        row_destination_path = (
            _normalize_receipt_path_for_comparison(
                tuple(row.destination.path)
            )
            if row.destination is not None and row.destination.path
            else ()
        )
        if not (
            (row_target_path and paths_related(row_target_path, target_path))
            or (
                row_destination_path
                and paths_related(row_destination_path, target_path)
            )
        ):
            continue
        if (
            address.special is not None
            or address.root is not None
            or address.ordinals
            or row_target_path != target_path
            or row_destination_path
            or row.applicability
            or row.anchor is not None
            or row.destination is not None
            or row.move_destination is not None
            or row.text_patch is not None
            or row.target_version_dependency is not None
        ):
            return None
        if row.source is None or not row.source.effective:
            return None
        if (
            not row.op_id.strip()
            or not branch_context_from_source(row.source).is_enacted_default()
        ):
            return None
        related_history.append(row)
    if len(related_history) != 2:
        return None
    underlying_repeal, temporary_owner = related_history
    if (
        underlying_repeal.op_id == temporary_owner.op_id
        or underlying_repeal.action is not StructuralAction.REPEAL
        or underlying_repeal.payload is not None
        or underlying_repeal.source is None
        or underlying_repeal.source.expires
    ):
        return None

    temporary_source = temporary_owner.source
    temporary_payload = temporary_owner.payload
    if (
        temporary_source is None
        or temporary_owner.action
        not in {StructuralAction.INSERT, StructuralAction.REPLACE}
        or temporary_payload is None
        or temporary_payload != before_target
        or temporary_payload.kind is not IRNodeKind.SECTION
        or not temporary_source.expires
    ):
        return None
    if any(
        not event.from_address.path
        or not event.to_address.path
        or
        (
            event.from_address.path
            and paths_related(
                _normalize_receipt_path_for_comparison(
                    tuple(event.from_address.path)
                ),
                target_path,
            )
        )
        or (
            event.to_address.path
            and paths_related(
                _normalize_receipt_path_for_comparison(
                    tuple(event.to_address.path)
                ),
                target_path,
            )
        )
        for event in migration_history_events
    ):
        return None

    if (
        legal_operation.target.path
        != target_path
        or legal_operation.target.special is not None
        or legal_operation.target.root is not None
        or legal_operation.target.ordinals
    ):
        return None

    def _selection_input(operation: LegalOperation) -> TemporalOperationSelectionInput:
        touched = [operation.target]
        if operation.destination is not None and operation.destination not in touched:
            touched.append(operation.destination)
        return TemporalOperationSelectionInput(
            operation=operation,
            touched_addresses=tuple(touched),
        )

    temporal_selection_operations = (
        underlying_repeal,
        temporary_owner,
        legal_operation,
    )
    relevant_temporal_events: dict[str, TemporalEvent] = {}
    for operation in temporal_selection_operations:
        for event in matching_temporal_events_for_op(
            operation,
            tuple(temporal_events),
            target_statute=temporal_target_statute,
            touched_addresses=(operation.target,),
        ):
            relevant_temporal_events[event.event_id] = event
    for event in temporal_events:
        if (
            event.binding_mode is TemporalEventBindingMode.SCOPE_STANDALONE
            and event.scope.target_statute == temporal_target_statute
            and target_path in tuple(
                address.path for address in event.scope.exact_addresses
            )
        ):
            relevant_temporal_events[event.event_id] = event
    temporal_selection_account = build_temporal_event_selection_account(
        tuple(_selection_input(operation) for operation in temporal_selection_operations),
        tuple(relevant_temporal_events.values()),
        target_statute=temporal_target_statute,
    )
    if (
        temporal_selection_account.identity_diagnostics
        or temporal_selection_account.selection_diagnostics
    ):
        return None

    def _row_for(operation: LegalOperation):
        matches = tuple(
            row
            for row in temporal_selection_account.operation_rows
            if row.operation is operation
        )
        return matches[0] if len(matches) == 1 else None

    def _require_unique_commence(
        operation: LegalOperation,
    ) -> TemporalEvent | None:
        row = _row_for(operation)
        if row is None or row.invalid_event_ids:
            return None
        matches = tuple(
            event
            for event in row.selected_events
            if event.kind in {"commence", "revive"}
            and event.source is not None
            and operation.source is not None
            and event.source.statute_id == operation.source.statute_id
        )
        return matches[0] if len(matches) == 1 else None

    repeal_commence_event = _require_unique_commence(underlying_repeal)
    temporary_commence_event = _require_unique_commence(temporary_owner)
    incoming_commence_event = _require_unique_commence(legal_operation)
    if (
        repeal_commence_event is None
        or temporary_commence_event is None
        or incoming_commence_event is None
    ):
        return None
    temporary_row = _row_for(temporary_owner)
    if temporary_row is None:
        return None
    expiry_matches = tuple(
        event
        for event in (
            *temporary_row.selected_events,
            *(standalone.event for standalone in temporal_selection_account.standalone_events),
        )
        if event.kind == "expire"
        and event.source is not None
        and event.source.statute_id == temporary_source.statute_id
        and event.scope.exact_addresses == (temporary_owner.target,)
    )
    if len(expiry_matches) != 1:
        return None
    temporary_expiry_event = expiry_matches[0]
    canonical_repeal_effective = temporal_event_execution_date(
        repeal_commence_event
    )
    canonical_temporary_effective = temporal_event_execution_date(
        temporary_commence_event
    )
    canonical_incoming_effective = temporal_event_execution_date(
        incoming_commence_event
    )
    canonical_temporary_expires = temporal_event_execution_date(
        temporary_expiry_event
    )
    if (
        not canonical_repeal_effective
        or not canonical_temporary_effective
        or not canonical_incoming_effective
        or not canonical_temporary_expires
        or canonical_repeal_effective != underlying_repeal.source.effective
        or canonical_temporary_effective != temporary_source.effective
        or canonical_incoming_effective != source.effective
        or canonical_temporary_expires != temporary_source.expires
    ):
        return None
    try:
        repeal_effective = dt.date.fromisoformat(canonical_repeal_effective)
        temporary_effective = dt.date.fromisoformat(canonical_temporary_effective)
        temporary_expiry = dt.date.fromisoformat(canonical_temporary_expires)
        incoming_effective = dt.date.fromisoformat(canonical_incoming_effective)
    except ValueError:
        return None
    if not (
        repeal_effective
        < temporary_effective
        < temporary_expiry
        <= incoming_effective
    ):
        return None

    return _ExpiredTemporarySectionInsertProofResult(
        proof=FiExpiredTemporarySectionInsertProof(
            target_path=target_path,
            temporary_owner_op_id=temporary_owner.op_id,
            temporary_owner_source_statute=temporary_source.statute_id,
            temporary_owner_action=temporary_owner.action,
            temporary_owner_effective=canonical_temporary_effective,
            temporary_owner_expires=canonical_temporary_expires,
            temporary_owner_payload_hash=structural_subtree_hash(before_target),
            incoming_op_id=rop.op_id or "",
            incoming_source_statute=source.statute_id,
            incoming_effective=canonical_incoming_effective,
            incoming_payload_hash=structural_subtree_hash(payload),
            underlying_repeal_op_id=underlying_repeal.op_id,
            underlying_repeal_source_statute=(
                underlying_repeal.source.statute_id
            ),
            underlying_repeal_effective=canonical_repeal_effective,
            temporal_target_statute=temporal_target_statute,
        ),
        temporal_selection_account=temporal_selection_account,
    )


def _qualify_exact_complete_section_replace_from_observed_descendants(
    bound_path: TreePath,
    observed_paths: TreePaths,
    *,
    before_state: ReplayState,
    after_state: ReplayState,
    rop: ResolvedOp,
) -> TreePath | None:
    """Prove a complete section REPLACE hidden by descendant-only diffs.

    A coordinated amendment-of-amendment can replace several descendants of a
    uniquely live section while the canonical lowerer already owns the exact
    complete section payload.  Refine that multi-path observation to the full
    section only when the bound address is an exact suffix of one live section,
    every observed write is strictly inside it, the payload is byte-for-byte
    the landed section, and an independent whole-tree reconstruction proves
    that no other state changed.
    """

    payload = _complete_whole_section_payload(rop)
    section_positions = tuple(
        index
        for index, (kind, _label) in enumerate(bound_path)
        if kind == "section"
    )
    if (
        rop.resolved_action_type != "REPLACE"
        or payload is None
        or not bound_path
        or section_positions != (len(bound_path) - 1,)
        or normalized_label_key(payload.label or "")
        != normalized_label_key(bound_path[-1][1])
        or not observed_paths
    ):
        return None

    normalized_observed = tuple(
        _normalize_receipt_path_for_comparison(path)
        for path in observed_paths
    )
    if (
        any(not path for path in normalized_observed)
        or len(set(normalized_observed)) != len(normalized_observed)
    ):
        return None

    section_key = (
        "section",
        normalized_label_key(bound_path[-1][1]),
    )
    live_matches = tuple(
        normalized
        for raw_path in (before_state.provision_index[section_key] if section_key in before_state.provision_index else ())
        if (
            normalized := _normalize_receipt_path_for_comparison(
                tuple(raw_path)
            )
        )
        and len(normalized) >= len(bound_path)
        and normalized[-len(bound_path) :] == bound_path
    )
    if len(live_matches) != 1:
        return None
    candidate = live_matches[0]
    if any(
        len(path) <= len(candidate)
        or path[: len(candidate)] != candidate
        for path in normalized_observed
    ):
        return None

    before_target = _resolve_canonical_ir_path(before_state.ir, candidate)
    after_target = _resolve_canonical_ir_path(after_state.ir, candidate)
    if (
        before_target is None
        or after_target is None
        or payload != after_target
        or not _proves_exact_full_tree_transition(
            before_state.ir,
            after_state.ir,
            target_path=candidate,
            action="REPLACE",
        )
    ):
        return None
    return candidate


def _qualify_exact_absent_section_insert_from_observed_parent(
    bound_path: TreePath,
    observed_paths: TreePaths,
    *,
    before_state: ReplayState,
    after_state: ReplayState,
    rop: ResolvedOp,
    recovery_rule_ids: tuple[str, ...],
) -> TreePath | None:
    """Prove an absent section INSERT hidden by a covering-parent diff.

    The Finland chapter-merge recovery reports its landed covering parent.
    Qualify the exact child only when the bound parent agrees with that landed
    suffix, the child was absent, the canonical complete payload is exactly the
    landed child, and the whole-tree INSERT reconstruction is exact.
    """

    payload = _complete_whole_section_payload(rop)
    if (
        rop.resolved_action_type != "INSERT"
        or payload is None
        or recovery_rule_ids
        != (
            RecoveryKind.SECTION_INSERT_CHAPTER_MERGE_ABSORB.value,
        )
        or len(bound_path) < 2
        or bound_path[-1][0] != "section"
        or bound_path[-2][0] != "chapter"
        or sum(kind == "section" for kind, _label in bound_path) != 1
        or normalized_label_key(payload.label or "")
        != normalized_label_key(bound_path[-1][1])
        or not observed_paths
    ):
        return None

    normalized_observed = tuple(
        _normalize_receipt_path_for_comparison(path)
        for path in observed_paths
    )
    if (
        len(normalized_observed) != 1
        or not normalized_observed[0]
    ):
        return None
    landed_parent = normalized_observed[0]
    bound_parent = bound_path[:-1]
    if (
        len(landed_parent) < len(bound_parent)
        or landed_parent[-len(bound_parent) :] != bound_parent
        or landed_parent[-1][0] != "chapter"
    ):
        return None

    chapter_key = (
        "chapter",
        normalized_label_key(bound_parent[-1][1]),
    )
    live_parent_matches = tuple(
        normalized
        for raw_path in (before_state.provision_index[chapter_key] if chapter_key in before_state.provision_index else ())
        if (
            normalized := _normalize_receipt_path_for_comparison(
                tuple(raw_path)
            )
        )
        and len(normalized) >= len(bound_parent)
        and normalized[-len(bound_parent) :] == bound_parent
    )
    if live_parent_matches != (landed_parent,):
        return None

    candidate = landed_parent + (bound_path[-1],)
    before_parent = _resolve_canonical_ir_path(
        before_state.ir,
        landed_parent,
    )
    after_parent = _resolve_canonical_ir_path(
        after_state.ir,
        landed_parent,
    )
    before_target = _resolve_canonical_ir_path(before_state.ir, candidate)
    after_target = _resolve_canonical_ir_path(after_state.ir, candidate)
    if (
        before_parent is None
        or after_parent is None
        or before_target is not None
        or after_target is None
        or payload != after_target
        or not _proves_exact_full_tree_transition(
            before_state.ir,
            after_state.ir,
            target_path=candidate,
            action="INSERT",
        )
    ):
        return None
    return candidate


def _qualify_exact_target_from_observed_parent(
    bound_path: tuple[tuple[str, str], ...],
    landed_path: tuple[tuple[str, str], ...] | None,
    *,
    before_state: ReplayState,
) -> tuple[tuple[str, str], ...]:
    """Add only a proved covering parent's leading scope to a child binding."""

    if landed_path is None:
        return bound_path
    if len(bound_path) == 1 and bound_path[0][0] == "section":
        candidate_path = landed_path + bound_path
        section_key = ("section", normalized_label_key(bound_path[0][1]))
        live_paths = {
            _normalize_receipt_path_for_comparison(tuple(path))
            for path in (before_state.provision_index[section_key] if section_key in before_state.provision_index else ())
        }
        if live_paths == {candidate_path}:
            return candidate_path
        return bound_path
    if len(bound_path) < 2:
        return bound_path
    section_positions = tuple(
        index
        for index, (kind, _label) in enumerate(bound_path)
        if kind == "section"
    )
    if len(section_positions) != 1:
        return bound_path
    section_index = section_positions[0]
    section_key = (
        "section",
        normalized_label_key(bound_path[section_index][1]),
    )
    bound_section_suffix = bound_path[: section_index + 1]
    live_section_matches = {
        _normalize_receipt_path_for_comparison(tuple(path))
        for path in (before_state.provision_index[section_key] if section_key in before_state.provision_index else ())
        if len(path) >= len(bound_section_suffix)
        and _normalize_receipt_path_for_comparison(tuple(path))[
            -len(bound_section_suffix) :
        ]
        == bound_section_suffix
    }
    live_target_matches = {
        section_path + bound_path[section_index + 1 :]
        for section_path in live_section_matches
    }
    if (
        len(landed_path) >= len(bound_path)
        and landed_path[-len(bound_path) :] == bound_path
        and live_target_matches == {landed_path}
    ):
        return landed_path
    bound_parent = bound_path[:-1]
    if (
        len(landed_path) >= len(bound_parent)
        and landed_path[-len(bound_parent) :] == bound_parent
        and live_target_matches == {landed_path + (bound_path[-1],)}
    ):
        return landed_path + (bound_path[-1],)
    return bound_path


def _qualify_exact_descendant_global_fallback_from_event(
    bound_path: TreePath,
    landed_path: TreePath | None,
    observed_paths: TreePaths,
    mutation_events: tuple[ApplyMutationEvent, ...],
    *,
    before_state: ReplayState,
    after_state: ReplayState,
    rop: ResolvedOp,
) -> TreePath | None:
    """Refine a proved root-level descendant fallback to its live target.

    A carried chapter scope can be wrong while a descendant operation still
    lands on a globally unique, chapter-less section.  The apply event owns
    that late fallback; the receipt must consume the event and an independent
    full-tree transition proof before treating the unscoped landed path as the
    exact target.  This keeps the source scope visible on ``rop`` while making
    the physical write address reconstructable for timeline publication.
    """

    if (
        rop.resolved_action_type not in {"INSERT", "REPLACE", "REPEAL"}
        or not bound_path
        or not landed_path
        or not observed_paths
        or not any(kind == "chapter" for kind, _label in bound_path)
        or any(kind == "chapter" for kind, _label in landed_path)
        or len(bound_path) <= 2
        or bound_path[-len(landed_path) :] != landed_path
    ):
        return None
    scope = rop.resolved_scope_confidence
    if scope is None or scope.is_explicit:
        return None
    normalized_observed = tuple(
        _normalize_receipt_path_for_comparison(path)
        for path in observed_paths
    )
    if normalized_observed != (landed_path,):
        return None
    matching_events = tuple(
        event
        for event in mutation_events
        if (
            event.op_id == (rop.op_id or "")
            and event.helper == "_apply_deterministic_subsection_op"
            and event.action == str(rop.resolved_action_type).lower()
            and event.outcome == "applied"
            and event.resolved_target_path is not None
            and event.parent_path is not None
            and event.used_fallback_tags
            == (
                "APPLY.SCOPE_CONFIDENCE_GLOBAL_FALLBACK",
                SectionPathResolutionReason.LIVE_UNIQUE_GLOBAL_FALLBACK.value,
            )
        )
    )
    if len(matching_events) != 1:
        return None
    event = matching_events[0]
    candidate = _normalize_receipt_path_for_comparison(
        event.resolved_target_path or ()
    )
    parent = _normalize_receipt_path_for_comparison(event.parent_path or ())
    if (
        candidate != landed_path
        or not candidate
        or candidate[-1][0] not in {"subsection", "paragraph", "intro", "heading"}
        or parent != candidate[:-1]
        or event.declared_allowances
        or event.renumbered_paths
        or event.removed_paths
        or event.consumed_paths
        or event.placeholder_created_paths
        or event.placeholder_consumed_paths
        or event.failure_reason
        or event.reason_code
    ):
        return None
    expected_category = {
        "INSERT": (event.created_paths, event.replaced_paths),
        "REPLACE": (event.replaced_paths, event.created_paths),
        "REPEAL": (event.removed_paths, event.created_paths),
    }[str(rop.resolved_action_type)]
    normalized_primary = tuple(
        _normalize_receipt_path_for_comparison(path)
        for path in expected_category[0]
    )
    if normalized_primary != (candidate,) or expected_category[1]:
        return None
    section_index = next(
        (index for index, (kind, _label) in enumerate(candidate) if kind == "section"),
        None,
    )
    if section_index is None:
        return None
    section_host = candidate[: section_index + 1]
    section_key = ("section", normalized_label_key(candidate[section_index][1]))
    live_section_paths = {
        _normalize_receipt_path_for_comparison(tuple(path))
        for path in (before_state.provision_index[section_key] if section_key in before_state.provision_index else ())
    }
    if live_section_paths != {section_host}:
        return None
    before_target = _resolve_canonical_ir_path(before_state.ir, candidate)
    after_target = _resolve_canonical_ir_path(after_state.ir, candidate)
    if rop.resolved_action_type == "REPEAL":
        if before_target is None or (after_target is not None and after_target.attrs.get("lawvm_repeal_placeholder") != "1"):
            return None
    elif before_target is None or after_target is None:
        return None
    if not _proves_exact_full_tree_transition(
        before_state.ir,
        after_state.ir,
        target_path=candidate,
        action=str(rop.resolved_action_type),
        repeal_placeholder_landed=(
            rop.resolved_action_type == "REPEAL"
            and after_target is not None
        ),
    ):
        return None
    return candidate


def _observed_change_is_attrs_only(
    before_ir: IRNode,
    after_ir: IRNode,
    observed_path: TreePath,
) -> bool:
    """Prove that a deeper observed node changed only its typed attributes.

    The bound-is-prefix-of-landed receipt arm is deliberately narrower than
    the converse relation.  A section-level source operation may physically
    rewrite a subsection's payload; that must remain a subsection landing so
    timeline export cannot replace the parent snapshot with sparse content.
    The parent refinement is safe only for the fire-drill shape where the
    observed legal unit has identical kind/label/text/children and an attrs
    change is the sole structural delta.
    """

    before_node = _resolve_canonical_ir_path(before_ir, observed_path)
    after_node = _resolve_canonical_ir_path(after_ir, observed_path)
    return bool(
        before_node is not None
        and after_node is not None
        and before_node.kind == after_node.kind
        and before_node.label == after_node.label
        and before_node.text == after_node.text
        and before_node.children == after_node.children
        and before_node.attrs != after_node.attrs
    )


def _classify_receipt_divergence_kind(
    receipt: WriteReceipt,
    *,
    normalized_bound_path: tuple[tuple[str, str], ...] | None,
    normalized_landed_path: tuple[tuple[str, str], ...] | None,
) -> DivergenceKind | None:
    """Classify the receipt's bound→landed divergence (PR2).

    The typed witness the §0 prime directive demands for any
    authority-bearing relation: classify HOW the (canonical-form)
    bound→landed relation was resolved so the receipt-boundary arm
    (``_receipt_boundary_authorized``) reads the typed value instead of
    recomputing the prefix relation from raw paths (§1.12 — no semantic
    reach-back once a typed owner exists). Both bound/landed inputs MUST
    already be in canonical form (``_normalize_receipt_path_for_comparison``
    from ``finland._receipt_path_norm``); the caller (``_collect_op_write_receipt``)
    canonicalizes both sides before constructing the receipt.

    Classification (PR2 of ``BOUND_TARGET_PATH_NORMALIZATION_DESIGN`` §3):

    * ``None``        — no resolver binding (``bound_target_path is None``);
      the legacy production op-level receipt has no divergence to explain.
    * EXACT_MATCH     — bound and landed paths reconcile to the same canonical
      address. Today's receipt-boundary arm short-circuits on this.
    * EXPLAINED_BY_RULE — bound != landed but the receipt carries a named
      recovery/migration/fallback rule id (``divergence_explained`` via
      ``named_rule_ids`` — the second arm of the property).
    * PREFIX_OF_LANDED — bound is a strict prefix of landed (or vice versa);
      benign per the receipt-prefix-equivalence rule
      (``receipt_prefix_equivalence``, family ``presentation_cleanup``).
      The CALLER emits the named ``APPLY.RECEIPT_BOUND_PREFIX_OF_LANDED``
      observation row carrying the bound/landed pair as the audit witness,
      so this authorization is OWNED, not silent.
    * UNEXPLAINED_DIVERGENCE — bound and landed diverge in a non-prefix way;
      the receipt's mutation-boundary divergence is unexplained (strict mode
      blocks via the receipt-boundary arm refusing authorization).
    """
    if normalized_bound_path is None:
        return None  # legacy op-level receipt — no resolver binding
    if normalized_bound_path == normalized_landed_path:
        return DivergenceKind.EXACT_MATCH
    if (
        RecoveryKind.SECTION_INSERT_CHAPTER_MERGE_ABSORB.value
        in receipt.recovery_rule_ids
    ):
        # This rule owns a covering-parent tree mutation, not target selection.
        # When the exact child transition can be proved later, retain the
        # producer-owned prefix relation as the receipt carrier; the timeline
        # exporter must still validate the complete child insertion before it
        # projects a row.  A non-prefix relation remains unexplained even when
        # the recovery family is present.
        if normalized_landed_path is not None and _paths_consistent_under_prefix(
            normalized_bound_path,
            normalized_landed_path,
        ):
            return DivergenceKind.PREFIX_OF_LANDED
        return DivergenceKind.UNEXPLAINED_DIVERGENCE
    if receipt.named_rule_ids():
        return DivergenceKind.EXPLAINED_BY_RULE
    # Both sides already canonical: the prefix check passes them through as-is
    # (no normalize_fn) so the helper trusts the typed input per §1.12.
    if normalized_landed_path is not None and _paths_consistent_under_prefix(
        normalized_bound_path,
        normalized_landed_path,
    ):
        return DivergenceKind.PREFIX_OF_LANDED
    return DivergenceKind.UNEXPLAINED_DIVERGENCE


def _placeholder_shadow_exact_target_path(
    before_state: ReplayState,
    rop: ResolvedOp,
    mutation_events: tuple[ApplyMutationEvent, ...],
) -> TreePath | None:
    """Reconstruct one typed unscoped target bound past tombstone slots."""

    address = rop.resolved_target_address
    if (
        address is None
        or address.special is not None
        or address.root is not None
        or address.ordinals
        or len(address.path) != 1
        or address.path[0][0] != "section"
    ):
        return None
    rule_id = (
        SectionPathResolutionReason
        .LIVE_UNIQUE_SUBSTANTIVE_OVER_PLACEHOLDER
        .value
    )
    matching_events = tuple(
        event
        for event in mutation_events
        if (
            event.op_id == (rop.op_id or "")
            and event.outcome == "applied"
            and event.resolved_target_path is not None
            and event.used_fallback_tags
            == (
                "APPLY.LIVE_UNIQUE_SUBSTANTIVE_OVER_PLACEHOLDER",
                rule_id,
            )
        )
    )
    if len(matching_events) != 1:
        return None
    target_path = _normalize_receipt_path_for_comparison(
        matching_events[0].resolved_target_path or ()
    )
    event = matching_events[0]
    event_parent_path = (
        _normalize_receipt_path_for_comparison(event.parent_path)
        if event.parent_path is not None
        else None
    )
    event_replaced_paths = tuple(
        _normalize_receipt_path_for_comparison(path)
        for path in event.replaced_paths
    )
    if (
        len(target_path) < 2
        or target_path[-1][0] != "section"
        or normalized_label_key(target_path[-1][1])
        != normalized_label_key(address.path[0][1])
        or event.action != "replace"
        or event.helper != "_apply_whole_section_op"
        or event_parent_path != target_path[:-1]
        or event.declared_allowances
        or event.consumed_paths
        or event.created_paths
        or event.removed_paths
        or event_replaced_paths != (target_path,)
        or event.renumbered_paths
        or event.placeholder_created_paths
        or event.placeholder_consumed_paths
        or event.failure_reason
        or event.reason_code
    ):
        return None
    candidates = tuple(
        _normalize_receipt_path_for_comparison(tuple(path))
        for path in (before_state.provision_index[("section", normalized_label_key(address.path[0][1]))] if ("section", normalized_label_key(address.path[0][1])) in before_state.provision_index else ())
    )
    if len(candidates) < 2 or target_path not in candidates:
        return None
    substantive_paths: list[TreePath] = []
    for path in candidates:
        node = _resolve_canonical_ir_path(before_state.ir, path)
        if node is None or node.kind is not IRNodeKind.SECTION:
            return None
        if node.attrs.get("lawvm_repeal_placeholder") != "1":
            substantive_paths.append(path)
    if substantive_paths != [target_path]:
        return None
    return target_path


def _observe_item_insert_suffix_paths(
    before_ir: IRNode,
    after_ir: IRNode,
    target: TreePath,
    declared_moves: tuple[tuple[TreePath, TreePath], ...],
) -> TreePaths | None:
    """Refine a host diff after proving ordered writes and unique occurrences."""
    host = target[:-1]
    if not host or host[-1][0] != "subsection" or target[-1][0] != "paragraph":
        return None
    storage_host = _qualify_canonical_receipt_storage_path(before_ir, host)
    if (
        storage_host is None
        or _qualify_canonical_receipt_storage_path(after_ir, host) != storage_host
    ):
        return None
    before_host = resolve(before_ir, storage_host)
    after_host = resolve(after_ir, storage_host)
    if (
        before_host is None
        or after_host is None
        or before_host.label != after_host.label
        or before_host.attrs != after_host.attrs
        or before_host.text != after_host.text
        or len(after_host.children) != len(before_host.children) + 1
        or replace_at_required(before_ir, storage_host, after_host) != after_ir
    ):
        return None
    storage_target = storage_host + (target[-1],)
    if _qualify_canonical_receipt_storage_path(after_ir, target) != storage_target:
        return None
    inserted_node = resolve(after_ir, storage_target)
    inserted_index = next(
        (index for index, child in enumerate(after_host.children) if child is inserted_node),
        None,
    )
    if inserted_index is None:
        return None
    carried = after_host.children[:inserted_index] + after_host.children[inserted_index + 1:]
    moves: list[tuple[TreePath, TreePath]] = []
    next_source = target[-1][1]
    for index, (before, after) in enumerate(zip(before_host.children, carried, strict=True)):
        if before == after:
            continue
        if (
            index < inserted_index
            or before.kind is not IRNodeKind.PARAGRAPH
            or after.kind is not IRNodeKind.PARAGRAPH
        ):
            return None
        source = normalized_label_key(before.label)
        destination = normalized_label_key(after.label)
        if (
            source != next_source
            or not source.isdecimal()
            or destination != str(int(source) + 1)
            or (
                after != _relabel_paragraph_ir(before, destination)
                and after != _relabel_paragraph_ir(
                    before, destination, preserve_implicit_numbering=True,
                )
            )
        ):
            return None
        source_step = ("paragraph", source)
        destination_step = ("paragraph", destination)
        source_path = host + (source_step,)
        destination_path = host + (destination_step,)
        # The steps came from the paired children in this host. Qualify each
        # in its own tree because later writes reuse the source addresses.
        if (
            _qualify_canonical_receipt_storage_path(before_ir, source_path)
            != storage_host + (source_step,)
            or _qualify_canonical_receipt_storage_path(after_ir, destination_path)
            != storage_host + (destination_step,)
        ):
            return None
        moves.append((source_path, destination_path))
        next_source = destination
    if tuple(moves) != declared_moves:
        return None
    return tuple(dict.fromkeys((target, *(path for move in moves for path in move))))


def _collect_op_write_receipt(
    prev_state: ReplayState,
    new_state: ReplayState,
    *,
    rop: ResolvedOp,
    strict_profile: StrictProfile | None,
    source_statute: str,
    sinks: ApplyResolvedOpSinks,
    undeclared_touch: MutationAccountingResult | None = None,
    observed_paths: TreePaths | None = None,
    recovery_rule_ids: tuple[str, ...] = (),
    mutation_events: tuple[ApplyMutationEvent, ...] = (),
    replay_history_ops: tuple[LegalOperation, ...] | None = None,
    base_ir: IRNode | None = None,
    migration_history_events: tuple[MigrationEvent, ...] = (),
    temporal_events: tuple[TemporalEvent, ...] = (),
    temporal_target_statute: str = "",
) -> FiLandedWriteEvidence | None:
    """Produce + account one landed write's receipt and observed-write audit.

    No tree change → no landed write → no receipt (the op was a no-op apply
    pass). A tree change yields exactly one receipt computed from landed reality
    and exactly one independent audit. The totality assertion enforces that the
    receipt/audit counts move in lockstep with landed writes.

    The event cross-check (``undeclared_touch``) and an unproved Item Insert
    suffix write raise blocking findings under either replay profile. The
    suffix observation must explain the entire write before the receiver
    can install the candidate.
    """
    if prev_state.ir is new_state.ir or (
        observed_paths is not None and not observed_paths
    ):
        # No landed write: receipts and audits must not grow for this op.
        return None

    receipts_before = len(sinks.write_receipts_out)
    audits_before = len(sinks.write_audits_out)

    # The op-level receipt is built from landed reality; the resolver binding
    # at this granularity is the rop's ``resolved_target_address``. Thread the
    # bound path through the receipt-side canonicalization (wrapper-strip +
    # kind-alias rewrite — see ``finland._receipt_path_norm``) so it aligns with
    # the IR-diff vocabulary the receipt's ``landed_primary_path`` uses, then
    # apply the same canonicalization to the landed path so the tuple-equality
    # ``divergence_explained`` check compares canonical-form paths.
    #
    # Wave N3a PR1 (``BOUND_TARGET_PATH_NORMALIZATION_DESIGN`` §3): the
    # canonicalization clears the 29 Pattern-C kind-label-mismatch
    # false-positives on the green corpus (1997/1339: ``item:7`` vs
    # ``paragraph:7`` reconcile). The 71+15 Pattern-A/B prefix-count cases
    # (86) remain surfaced as false-positives pending PR2's
    # prefix-equivalence rule; the receipt-boundary arm in
    # ``apply_replay_authorization._receipt_boundary_authorized`` is now LIVE
    # in production for any bound target (no longer vacuously True).
    rop_address = rop.resolved_target_address
    raw_bound_path = (
        tuple(rop_address.path)
        if rop_address is not None and rop_address.path
        else None
    )
    if rop.is_insert_action and raw_bound_path and raw_bound_path[-1][0] == "section":
        labels = dict(raw_bound_path)
        # Requalify the existing parent's raw binding against the same immutable
        # prestate. This is receipt checking, not a target inferred from the diff.
        # A future section slot has no live leaf from which to read this path.
        if not section_candidate_paths_for_write(
            prev_state.ir, target_section=labels["section"],
            target_chapter=labels.get("chapter"), target_part=labels.get("part"),
            provision_index=prev_state.provision_index,
        ):
            parent = resolve_scoped_section_insert_parent(
                prev_state.ir, chapter_label=labels.get("chapter"),
                part_label=labels.get("part"), provision_index=prev_state.provision_index,
            )
            if parent.path is not None:
                declared_parent = _normalize_receipt_path_for_comparison(raw_bound_path[:-1])
                admitted_parent = _normalize_receipt_path_for_comparison(parent.path)
                declared_kinds = tuple(kind for kind, _ in declared_parent)
                # This owner can requalify spelling at declared part/chapter
                # levels. Completing omitted scope still needs the existing
                # exact-payload/recovery proof below; uniqueness cannot grant it.
                if (declared_kinds in {(), ("part",), ("chapter",), ("part", "chapter")}
                    and declared_kinds == tuple(kind for kind, _ in admitted_parent)):
                    raw_bound_path = parent.path + (raw_bound_path[-1],)
    normalized_bound_path = (
        _normalize_receipt_path_for_comparison(raw_bound_path)
        if raw_bound_path is not None
        else None
    )
    # Pre-compute the canonical landed primary path so receipt_from_diff's
    # default-first-observed-pick (``observed[0]``) does not bypass the
    # wrapper-strip / kind-alias canonicalization. receipt_from_diff internally
    # re-computes the observed set for its own footprint/hashes — the
    # pre-compute here is a small O(1) extra pass that aligns the landed
    # primary with the canonical bound. With no observed change the landed
    # primary falls back to the canonical bound (matching receipt_from_diff's
    # existing semantic).
    if observed_paths is None:
        observed_paths = diff_ir_paths_identity_pruned(prev_state.ir, new_state.ir)
    normalized_landed_path = (
        _normalize_receipt_path_for_comparison(observed_paths[0])
        if observed_paths
        else normalized_bound_path
    )
    normalized_observed_paths_for_rebind = tuple(
        _normalize_receipt_path_for_comparison(path)
        for path in observed_paths
    )
    part_rebind_prefix = _part_container_scope_rebind_prefix(
        rop,
        target_path=normalized_bound_path or (),
        observed_paths=normalized_observed_paths_for_rebind,
    )
    part_repeal_target = _part_container_scope_repeal_target(
        rop,
        target_path=normalized_bound_path or (),
        observed_paths=normalized_observed_paths_for_rebind,
    )
    if (
        (part_rebind_prefix is not None or part_repeal_target is not None)
        and not recovery_rule_ids
    ):
        recovery_rule_ids = (FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID,)

    _rop_source = rop.resolved_op_source
    receipt = receipt_from_diff(
        prev_state.ir,
        new_state.ir,
        op_id=rop.op_id or "",
        helper=FI_APPLY_OP_WRITE_HELPER,
        action=str(rop.resolved_action_type or "").lower(),
        bound_target_path=normalized_bound_path,
        landed_primary_path=normalized_landed_path,
        source_anchor=_rop_source.source_anchor if _rop_source is not None else None,
        observed_paths=observed_paths,
        # The receipt is refined below when the typed exact-target proof has
        # run, and its final hash maps are rebuilt from the final declared
        # footprint immediately before the independent write audit. Avoid a
        # throwaway hash pass over the pre-refinement footprint; the public
        # ``receipt_from_diff`` default remains complete for standalone users.
        compute_hashes=False,
        recovery_rule_ids=recovery_rule_ids,
    )
    raw_declared_paths = receipt.declared_footprint()

    def _canonical_hashes(
        hashes: Mapping[str, str],
    ) -> dict[str, str]:
        canonical: dict[str, str] = {}
        for raw_path in raw_declared_paths:
            raw_key = receipt_address_string(raw_path)
            if raw_key not in hashes:
                continue
            canonical_path = _normalize_receipt_path_for_comparison(raw_path)
            canonical_key = receipt_address_string(canonical_path)
            prior = canonical.get(canonical_key)
            value = hashes[raw_key]
            if prior is not None and prior != value:
                raise RuntimeError(
                    "FI_WRITE_RECEIPT_CANONICAL_HASH_COLLISION"
                )
            canonical[canonical_key] = value
        return canonical
    canonical_created = tuple(
        _normalize_receipt_path_for_comparison(path)
        for path in receipt.created_paths
    )
    canonical_replaced = tuple(
        _normalize_receipt_path_for_comparison(path)
        for path in receipt.replaced_paths
    )
    canonical_removed = tuple(
        _normalize_receipt_path_for_comparison(path)
        for path in receipt.removed_paths
    )
    canonical_consumed = tuple(
        _normalize_receipt_path_for_comparison(path)
        for path in receipt.consumed_paths
    )
    canonical_placeholder_created = tuple(
        _normalize_receipt_path_for_comparison(path)
        for path in receipt.placeholder_created_paths
    )
    canonical_placeholder_consumed = tuple(
        _normalize_receipt_path_for_comparison(path)
        for path in receipt.placeholder_consumed_paths
    )
    canonical_renumbered = tuple(
        (
            _normalize_receipt_path_for_comparison(source_path),
            _normalize_receipt_path_for_comparison(destination_path),
        )
        for source_path, destination_path in receipt.renumbered_paths
    )
    receipt = dc_replace(
        receipt,
        created_paths=canonical_created,
        replaced_paths=canonical_replaced,
        removed_paths=canonical_removed,
        consumed_paths=canonical_consumed,
        renumbered_paths=canonical_renumbered,
        placeholder_created_paths=canonical_placeholder_created,
        placeholder_consumed_paths=canonical_placeholder_consumed,
        pre_hashes=_canonical_hashes(receipt.pre_hashes),
        post_hashes=_canonical_hashes(receipt.post_hashes),
    )
    exact_descendant_receipt_refined = False
    complete_section_replace_pre_refinement_receipt: WriteReceipt | None = None
    placeholder_shadow_exact_target = _placeholder_shadow_exact_target_path(
        prev_state,
        rop,
        mutation_events,
    )
    event_scoped_insert_exact_target = (
        _qualify_exact_unscoped_section_insert_from_event(
            normalized_bound_path,
            mutation_events,
            before_state=prev_state,
            after_state=new_state,
            rop=rop,
        )
        if normalized_bound_path is not None
        else None
    )
    normalized_observed_paths = tuple(
        _normalize_receipt_path_for_comparison(path)
        for path in observed_paths
    )
    normalized_observed_path_set = set(normalized_observed_paths)
    vts_event_exact_target = (
        _qualify_exact_vts_repeal_target_from_event(
            normalized_bound_path,
            mutation_events,
            before_state=prev_state,
            after_state=new_state,
            rop=rop,
        )
        if normalized_bound_path is not None
        else None
    )
    complete_section_replace_exact_target = (
        _qualify_exact_complete_section_replace_from_observed_descendants(
            normalized_bound_path,
            observed_paths,
            before_state=prev_state,
            after_state=new_state,
            rop=rop,
        )
        if normalized_bound_path is not None
        else None
    )
    descendant_global_fallback_exact_target = (
        _qualify_exact_descendant_global_fallback_from_event(
            normalized_bound_path,
            normalized_landed_path,
            observed_paths,
            mutation_events,
            before_state=prev_state,
            after_state=new_state,
            rop=rop,
        )
        if normalized_bound_path is not None
        else None
    )
    absent_section_insert_exact_target = (
        _qualify_exact_absent_section_insert_from_observed_parent(
            normalized_bound_path,
            observed_paths,
            before_state=prev_state,
            after_state=new_state,
            rop=rop,
            recovery_rule_ids=recovery_rule_ids,
        )
        if normalized_bound_path is not None
        else None
    )
    exact_target_path = (
        vts_event_exact_target
        or placeholder_shadow_exact_target
        or event_scoped_insert_exact_target
        or complete_section_replace_exact_target
        or descendant_global_fallback_exact_target
        or absent_section_insert_exact_target
        or (
            _qualify_exact_target_from_observed_parent(
                normalized_bound_path,
                normalized_landed_path,
                before_state=prev_state,
            )
            if normalized_bound_path is not None
            else None
        )
    )
    if (
        part_rebind_prefix is not None
        or part_repeal_target is not None
    ):
        if (
            part_rebind_prefix is not None
            and rop.effective_target_special in {
                "otsikko",
                "heading",
                "johd",
                "intro",
            }
            and len(normalized_observed_paths) == 1
            and normalized_observed_paths[0][: len(part_rebind_prefix)]
            == part_rebind_prefix
        ):
            # A facet's exact landed node is the typed part-rebound
            # observation; retain it as the exact-target state so the
            # hash/path-state account does not compare a chapter/section host
            # against a heading child.
            exact_target_path = normalized_observed_paths[0]
        elif part_repeal_target is not None and exact_target_path in {
            None,
            normalized_bound_path,
        }:
            # A section repeal removes the target itself, so the observed
            # identity-pruned host is one level shorter than the qualified
            # target.  The typed repeal proof supplies that final section
            # coordinate; it is never inferred from the host's remaining text.
            exact_target_path = part_repeal_target
        elif exact_target_path in {None, normalized_bound_path}:
            # Ordinary descendants are still owned by the canonical target,
            # but their physical node is under the source-backed part frame.
            # Promote only the already-proved wrapper prefix; never infer a
            # part from a raw path after the typed scope seam.
            exact_target_path = part_rebind_prefix
    live_unique_exact_qualification = (
        placeholder_shadow_exact_target is None
        and vts_event_exact_target is None
        and event_scoped_insert_exact_target is None
        and normalized_bound_path is not None
        and (
            len(normalized_bound_path) == 1
            or complete_section_replace_exact_target is not None
            or descendant_global_fallback_exact_target is not None
        )
        and exact_target_path != normalized_bound_path
    )
    exact_observed_path = (
        next(iter(normalized_observed_path_set))
        if len(normalized_observed_path_set) == 1
        else None
    )
    exact_observed_covering_path = (
        exact_target_path is not None
        and exact_observed_path is not None
        and (
            exact_observed_path == exact_target_path
            or (
                len(exact_observed_path) < len(exact_target_path)
                and exact_target_path[: len(exact_observed_path)]
                == exact_observed_path
            )
            or (
                len(exact_target_path) < len(exact_observed_path)
                and exact_observed_path[: len(exact_target_path)]
                == exact_target_path
                and exact_observed_path[-1][0]
                in _RECEIPT_EXACT_BOUNDARY_KINDS
                and _paths_consistent_under_prefix(
                    exact_target_path,
                    exact_observed_path,
                )
                and _observed_change_is_attrs_only(
                    prev_state.ir,
                    new_state.ir,
                    exact_observed_path,
                )
            )
        )
    )
    placeholder_shadow_observed_within_target = (
        placeholder_shadow_exact_target is not None
        and bool(normalized_observed_path_set)
        and all(
            path[: len(placeholder_shadow_exact_target)]
            == placeholder_shadow_exact_target
            for path in normalized_observed_path_set
        )
    )
    typed_shifted_subsection_replace_projection = (
        exact_target_path is not None
        and rop.resolved_action_type == "REPLACE"
        and exact_target_path[-1][0] == "subsection"
        and recovery_rule_ids
        == (
            RecoveryKind
            .SUBSECTION_REPLACE_STANDALONE_TAIL_APPEND
            .value,
        )
        and has_recognizer(
            rop.provenance,
            RecognizerId.REBASE_DUPLICATE_TARGET_SHIFTED_REPLACE,
        )
    )
    typed_sparse_omission_item_merge_projection = (
        exact_target_path is not None
        and rop.resolved_action_type == "REPLACE"
        and exact_target_path[-1][0] == "subsection"
        and recovery_rule_ids
        == (
            RecoveryKind
            .SUBSECTION_REPLACE_SPARSE_OMISSION_ITEM_MERGE
            .value,
        )
    )
    sparse_observed_ancestor_path = (
        typed_sparse_omission_item_merge_projection
        and len(normalized_observed_path_set) == 1
        and (
            observed_path := next(iter(normalized_observed_path_set))
        )
        == exact_target_path[: len(observed_path)]
        and _proves_exact_full_tree_replace_transition(
            prev_state.ir,
            new_state.ir,
            target_path=exact_target_path,
        )
    )
    complete_section_replace_observed_within_target = (
        complete_section_replace_exact_target is not None
    )
    absent_section_insert_observed_parent = (
        absent_section_insert_exact_target is not None
    )
    matching_placeholder_events = tuple(
        event
        for event in mutation_events
        if (
            event.op_id == (rop.op_id or "")
            and event.outcome == "applied"
            and event.action == "repeal"
            and event.resolved_target_path is not None
            and _normalize_receipt_path_for_comparison(
                event.resolved_target_path
            )
            == exact_target_path
            and tuple(
                _normalize_receipt_path_for_comparison(path)
                for path in event.placeholder_created_paths
            )
            == (exact_target_path,)
            and not event.created_paths
            and (
                not event.replaced_paths
                or (
                    vts_event_exact_target is not None
                    and tuple(
                        _normalize_receipt_path_for_comparison(path)
                        for path in event.replaced_paths
                    )
                    == (exact_target_path,)
                )
            )
            and not event.removed_paths
            and not event.consumed_paths
            and not event.renumbered_paths
            and not event.placeholder_consumed_paths
            and not event.declared_allowances
            and not event.used_fallback_tags
        )
    )
    typed_repeal_placeholder_landing = (
        rop.resolved_action_type == "REPEAL"
        and len(matching_placeholder_events) == 1
    )
    matching_exact_repeal_events = tuple(
        event
        for event in mutation_events
        if (
            event.op_id == (rop.op_id or "")
            and event.outcome == "applied"
            and event.action == "repeal"
            and event.resolved_target_path is not None
            and _normalize_receipt_path_for_comparison(
                event.resolved_target_path
            )
            == exact_target_path
            and len(event.consumed_paths) == 1
            and _normalize_receipt_path_for_comparison(
                event.consumed_paths[0]
            )
            == exact_target_path
            and not event.created_paths
            and not event.replaced_paths
            and not event.removed_paths
            and not event.renumbered_paths
            and not event.placeholder_created_paths
            and not event.placeholder_consumed_paths
            and not event.declared_allowances
            and not event.used_fallback_tags
        )
    )
    exact_repeal_event_full_tree_proof = (
        len(matching_exact_repeal_events) == 1
        and remove_at(
            prev_state.ir,
            matching_exact_repeal_events[0].consumed_paths[0],
        )
        == new_state.ir
    )
    if (
        exact_target_path is not None
        and undeclared_touch is None
        and (
            exact_observed_covering_path
            or placeholder_shadow_observed_within_target
            or sparse_observed_ancestor_path
            or complete_section_replace_observed_within_target
            or absent_section_insert_observed_parent
        )
        and (
            not recovery_rule_ids
            or recovery_rule_ids
            == ("section_insert_chapter_merge_absorb",)
            or (
                recovery_rule_ids
                == (FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID,)
                and part_repeal_target is not None
            )
            or typed_shifted_subsection_replace_projection
            or typed_sparse_omission_item_merge_projection
        )
        and len(exact_target_path) >= 1
        and (
            exact_target_path[-1][0]
            in {"section", "subsection", "paragraph", "subparagraph"}
            or (
                rop.resolved_action_type in {"INSERT", "REPEAL"}
                and exact_target_path[-1][0] in {"chapter", "part"}
            )
        )
        and (
            exact_repeal_event_full_tree_proof
            or _proves_exact_full_tree_transition(
                prev_state.ir,
                new_state.ir,
                target_path=exact_target_path,
                action=rop.resolved_action_type,
                repeal_placeholder_landed=(
                    typed_repeal_placeholder_landing
                ),
            )
        )
    ):
        before_target = _resolve_canonical_ir_path(
            prev_state.ir,
            exact_target_path,
        )
        after_target = _resolve_canonical_ir_path(
            new_state.ir,
            exact_target_path,
        )
        created_paths = (
            (exact_target_path,)
            if rop.resolved_action_type == "INSERT"
            else ()
        )
        replaced_paths = (
            (exact_target_path,)
            if rop.resolved_action_type == "REPLACE"
            else ()
        )
        consumed_paths = (
            (exact_target_path,)
            if (
                rop.resolved_action_type == "REPEAL"
                and not typed_repeal_placeholder_landing
            )
            else ()
        )
        if (
            complete_section_replace_exact_target is not None
            and exact_target_path == complete_section_replace_exact_target
        ):
            # Retain the pre-refinement receipt at the actual supported branch
            # before the shared exact-target rewrite replaces it.
            complete_section_replace_pre_refinement_receipt = receipt
        receipt = dc_replace(
            receipt,
            bound_target_path=exact_target_path,
            landed_primary_path=exact_target_path,
            created_paths=created_paths,
            replaced_paths=replaced_paths,
            removed_paths=(),
            consumed_paths=consumed_paths,
            renumbered_paths=(),
            placeholder_created_paths=(
                (exact_target_path,)
                if typed_repeal_placeholder_landing
                else ()
            ),
            placeholder_consumed_paths=(),
            recovery_rule_ids=tuple(
                dict.fromkeys(
                    (
                        *receipt.recovery_rule_ids,
                        *(
                            (
                                RecoveryKind
                                .SECTION_INSERT_UNSCOPED_CHAPTER_EVENT_LANDING
                                .value,
                            )
                            if event_scoped_insert_exact_target is not None
                            else ()
                        ),
                        *(
                            (
                                SectionPathResolutionReason
                                .LIVE_UNIQUE_GLOBAL_FALLBACK.value,
                            )
                            if live_unique_exact_qualification
                            else ()
                        ),
                        *(
                            (
                                SectionPathResolutionReason
                                .LIVE_UNIQUE_SUBSTANTIVE_OVER_PLACEHOLDER
                                .value,
                            )
                            if placeholder_shadow_exact_target is not None
                            else ()
                        ),
                    )
                )
            ),
            fallback_rule_ids=tuple(
                dict.fromkeys(
                    (
                        *receipt.fallback_rule_ids,
                        *(
                            (FI_VTS_CROSS_STATUTE_TARGET_RESOLUTION_RULE_ID,)
                            if vts_event_exact_target is not None
                            else ()
                        ),
                    )
                )
            ),
            pre_hashes={
                receipt_address_string(exact_target_path):
                structural_subtree_hash(before_target)
            },
            post_hashes={
                receipt_address_string(exact_target_path):
                structural_subtree_hash(after_target)
            },
        )
        exact_descendant_receipt_refined = True
    atomic_terminal_rule = (
        RecoveryKind
        .SUBSECTION_RELABEL_EXPIRED_TEMPORARY_DESTINATION_CONSUME
        .value
    )
    absent_source_rule = (
        FI_RENUMBER_DESTINATION_PAYLOAD_ABSENT_SOURCE_RULE_ID
    )
    if (
        isinstance(rop.intent, Relabel)
        and rop.resolved_action_type == "RENUMBER"
        and recovery_rule_ids == (absent_source_rule,)
    ):
        matching_absent_source_events = tuple(
            event
            for event in mutation_events
            if (
                event.op_id == (rop.op_id or "")
                and event.helper == "_apply_intent_relabel"
                and event.action == "renumber"
                and event.outcome == "applied"
            )
        )
        if len(matching_absent_source_events) != 1:
            raise RuntimeError(
                "FI_RENUMBER_ABSENT_SOURCE_EVENT_MISSING_OR_AMBIGUOUS"
            )
        absent_event = matching_absent_source_events[0]
        normalized_renumbered_paths = tuple(
            (
                _normalize_receipt_path_for_comparison(source_path),
                _normalize_receipt_path_for_comparison(destination_path),
            )
            for source_path, destination_path
            in absent_event.renumbered_paths
        )
        recovery_allowances = tuple(
            allowance
            for allowance in absent_event.declared_allowances
            if (
                allowance.kind == "recovery_path"
                and allowance.rule_id == absent_source_rule
            )
        )
        migration_allowances = tuple(
            allowance
            for allowance in absent_event.declared_allowances
            if allowance.kind == "migration_path"
        )
        if (
            len(normalized_renumbered_paths) != 1
            or len(recovery_allowances) != 1
            or len(migration_allowances) != 1
            or len(absent_event.declared_allowances) != 2
            or len(absent_event.created_paths) != 1
            or absent_event.replaced_paths
            or absent_event.removed_paths
            or absent_event.consumed_paths
            or absent_event.placeholder_created_paths
            or absent_event.placeholder_consumed_paths
            or absent_event.used_fallback_tags
            or absent_event.failure_reason
            or absent_event.reason_code
        ):
            raise RuntimeError(
                "FI_RENUMBER_ABSENT_SOURCE_EVENT_ACCOUNT_INVALID"
            )
        source_path, destination_path = normalized_renumbered_paths[0]
        normalized_created = tuple(
            _normalize_receipt_path_for_comparison(path)
            for path in absent_event.created_paths
        )
        normalized_recovery_paths = tuple(
            _normalize_receipt_path_for_comparison(path)
            for path in recovery_allowances[0].paths
        )
        normalized_migration_paths = tuple(
            _normalize_receipt_path_for_comparison(path)
            for path in migration_allowances[0].paths
        )
        destination_node = _resolve_canonical_ir_path(
            new_state.ir,
            destination_path,
        )
        if (
            normalized_created != (destination_path,)
            or set(normalized_recovery_paths)
            != {source_path, destination_path}
            or set(normalized_migration_paths)
            != {source_path, destination_path}
            or migration_allowances[0].rule_id
            != "subsection_relabel_renumber"
            or _resolve_canonical_ir_path(prev_state.ir, source_path)
            is not None
            or _resolve_canonical_ir_path(prev_state.ir, destination_path)
            is not None
            or destination_node is None
            or not _proves_exact_full_tree_transition(
                prev_state.ir,
                new_state.ir,
                target_path=destination_path,
                action="INSERT",
            )
        ):
            raise RuntimeError(
                "FI_RENUMBER_ABSENT_SOURCE_TRANSITION_INVALID"
            )
        receipt = dc_replace(
            receipt,
            bound_target_path=source_path,
            landed_primary_path=destination_path,
            created_paths=(destination_path,),
            replaced_paths=(),
            removed_paths=(),
            consumed_paths=(),
            renumbered_paths=((source_path, destination_path),),
            placeholder_created_paths=(),
            placeholder_consumed_paths=(),
            recovery_rule_ids=(absent_source_rule,),
            migration_rule_ids=("subsection_relabel_renumber",),
            fallback_rule_ids=(),
            pre_hashes={
                receipt_address_string(source_path): "",
                receipt_address_string(destination_path): "",
            },
            post_hashes={
                receipt_address_string(source_path): "",
                receipt_address_string(destination_path):
                structural_subtree_hash(destination_node),
            },
        )
    if (
        isinstance(rop.intent, Relabel)
        and rop.resolved_action_type == "RENUMBER"
        and atomic_terminal_rule not in recovery_rule_ids
        and absent_source_rule not in recovery_rule_ids
    ):
        matching_relabel_events = tuple(
            event
            for event in mutation_events
            if (
                event.op_id == (rop.op_id or "")
                and event.helper == "_apply_intent_relabel"
                and event.action == "renumber"
                and event.outcome == "applied"
            )
        )
        if len(matching_relabel_events) != 1:
            raise RuntimeError(
                "FI_RELABEL_RECEIPT_EVENT_MISSING_OR_AMBIGUOUS"
            )
        relabel_event = matching_relabel_events[0]
        normalized_renumbered_paths = tuple(
            (
                _normalize_receipt_path_for_comparison(source_path),
                _normalize_receipt_path_for_comparison(destination_path),
            )
            for source_path, destination_path
            in relabel_event.renumbered_paths
        )
        migration_allowances = tuple(
            allowance
            for allowance in relabel_event.declared_allowances
            if allowance.kind == "migration_path"
        )
        if (
            len(normalized_renumbered_paths) != 1
            or len(migration_allowances) != 1
            or len(relabel_event.declared_allowances) != 1
            or relabel_event.resolved_target_path is None
            or relabel_event.parent_path is None
            or relabel_event.created_paths
            or relabel_event.replaced_paths
            or relabel_event.removed_paths
            or relabel_event.consumed_paths
            or relabel_event.placeholder_created_paths
            or relabel_event.placeholder_consumed_paths
            or relabel_event.used_fallback_tags
            or relabel_event.failure_reason
            or relabel_event.reason_code
        ):
            raise RuntimeError("FI_RELABEL_RECEIPT_EVENT_ACCOUNT_INVALID")
        source_path, destination_path = normalized_renumbered_paths[0]
        relabel_leaf_kind = source_path[-1][0] if source_path else ""
        if relabel_leaf_kind == "section":
            expected_migration_rule_id = "section_relabel_renumber"
        elif relabel_leaf_kind == "subsection":
            expected_migration_rule_id = "subsection_relabel_renumber"
        elif relabel_leaf_kind == "paragraph":
            expected_migration_rule_id = "item_relabel_renumber"
        elif relabel_leaf_kind == "chapter":
            expected_migration_rule_id = "chapter_relabel_renumber"
        elif relabel_leaf_kind == "part":
            expected_migration_rule_id = "part_relabel_renumber"
        else:
            raise RuntimeError("FI_RELABEL_RECEIPT_LEAF_KIND_UNSUPPORTED")
        normalized_allowance_paths = tuple(
            _normalize_receipt_path_for_comparison(path)
            for path in migration_allowances[0].paths
        )
        qualified_bound_path = (
            _qualify_exact_target_from_observed_parent(
                normalized_bound_path,
                source_path,
                before_state=prev_state,
            )
            if normalized_bound_path is not None
            else None
        )
        physical_scope_qualification = (
            normalized_bound_path is not None
            and qualified_bound_path != normalized_bound_path
        )
        relabel_transition_proved = _proves_exact_relabel_transition(
            prev_state.ir,
            new_state.ir,
            source_path=source_path,
            destination_path=destination_path,
        )
        if (
            qualified_bound_path != source_path
            or _normalize_receipt_path_for_comparison(
                relabel_event.resolved_target_path
            )
            != destination_path
            or _normalize_receipt_path_for_comparison(
                relabel_event.parent_path
            )
            != destination_path[:-1]
            or normalized_allowance_paths != (source_path, destination_path)
            or migration_allowances[0].rule_id
            != expected_migration_rule_id
            or not relabel_transition_proved
        ):
            raise RuntimeError("FI_RELABEL_RECEIPT_TRANSITION_INVALID")
        receipt = dc_replace(
            receipt,
            bound_target_path=source_path,
            landed_primary_path=destination_path,
            created_paths=(),
            replaced_paths=(),
            removed_paths=(),
            consumed_paths=(),
            renumbered_paths=((source_path, destination_path),),
            placeholder_created_paths=(),
            placeholder_consumed_paths=(),
            recovery_rule_ids=(),
            migration_rule_ids=(migration_allowances[0].rule_id,),
            fallback_rule_ids=(
                (
                    SectionPathResolutionReason
                    .LIVE_UNIQUE_GLOBAL_FALLBACK.value,
                )
                if physical_scope_qualification
                else ()
            ),
        )
    if (
        isinstance(rop.intent, Move)
        and rop.resolved_action_type == "RENUMBER"
    ):
        matching_move_events = tuple(
            event
            for event in mutation_events
            if (
                event.op_id == (rop.op_id or "")
                and event.helper == "_apply_intent_move"
                and event.action == "renumber"
                and event.outcome == "applied"
            )
        )
        if len(matching_move_events) != 1:
            raise RuntimeError(
                "FI_MOVE_RECEIPT_EVENT_MISSING_OR_AMBIGUOUS"
            )
        move_event = matching_move_events[0]
        normalized_renumbered_paths = tuple(
            (
                _normalize_receipt_path_for_comparison(source_path),
                _normalize_receipt_path_for_comparison(destination_path),
            )
            for source_path, destination_path
            in move_event.renumbered_paths
        )
        migration_allowances = tuple(
            allowance
            for allowance in move_event.declared_allowances
            if allowance.kind == "migration_path"
        )
        if (
            len(normalized_renumbered_paths) != 1
            or len(migration_allowances) != 1
            or len(move_event.declared_allowances) != 1
            or move_event.resolved_target_path is None
            or move_event.parent_path is None
            or move_event.created_paths
            or move_event.replaced_paths
            or move_event.removed_paths
            or move_event.consumed_paths
            or move_event.placeholder_created_paths
            or move_event.placeholder_consumed_paths
            or move_event.used_fallback_tags
            or move_event.failure_reason
            or move_event.reason_code
        ):
            raise RuntimeError("FI_MOVE_RECEIPT_EVENT_ACCOUNT_INVALID")
        source_path, destination_path = normalized_renumbered_paths[0]
        if not source_path or not destination_path:
            raise RuntimeError("FI_MOVE_RECEIPT_EVENT_ACCOUNT_INVALID")
        intent_source_path = _normalize_receipt_path_for_comparison(
            tuple(rop.intent.source.address.path)
        )
        intent_destination_parent = _normalize_receipt_path_for_comparison(
            tuple(rop.intent.destination_parent.path)
        )
        intent_destination_path = intent_destination_parent + (
            source_path[-1],
        )
        normalized_allowance_paths = tuple(
            _normalize_receipt_path_for_comparison(path)
            for path in migration_allowances[0].paths
        )
        if (
            normalized_bound_path != source_path
            or source_path != intent_source_path
            or destination_path != intent_destination_path
            or source_path[:-1] == destination_path[:-1]
            or _normalize_receipt_path_for_comparison(
                move_event.resolved_target_path
            )
            != destination_path
            or _normalize_receipt_path_for_comparison(
                move_event.parent_path
            )
            != destination_path[:-1]
            or normalized_allowance_paths != (
                source_path,
                destination_path,
            )
            or migration_allowances[0].rule_id != "move_reparent"
            or not _proves_exact_relabel_transition(
                prev_state.ir,
                new_state.ir,
                source_path=source_path,
                destination_path=destination_path,
            )
        ):
            raise RuntimeError("FI_MOVE_RECEIPT_TRANSITION_INVALID")
        receipt = dc_replace(
            receipt,
            bound_target_path=source_path,
            landed_primary_path=destination_path,
            created_paths=(),
            replaced_paths=(),
            removed_paths=(),
            consumed_paths=(),
            renumbered_paths=((source_path, destination_path),),
            placeholder_created_paths=(),
            placeholder_consumed_paths=(),
            recovery_rule_ids=(),
            migration_rule_ids=(migration_allowances[0].rule_id,),
            fallback_rule_ids=(),
        )
    if atomic_terminal_rule in recovery_rule_ids:
        matching_atomic_events = tuple(
            event
            for event in mutation_events
            if (
                event.op_id == (rop.op_id or "")
                and event.outcome == "applied"
                and any(
                    allowance.kind == "recovery_path"
                    and allowance.rule_id == atomic_terminal_rule
                    for allowance in event.declared_allowances
                )
            )
        )
        if len(matching_atomic_events) != 1:
            raise RuntimeError(
                "FI_ATOMIC_SUBSECTION_RELABEL_EVENT_MISSING_OR_AMBIGUOUS"
            )
        atomic_event = matching_atomic_events[0]
        normalized_removed_paths = tuple(
            _normalize_receipt_path_for_comparison(path)
            for path in atomic_event.removed_paths
        )
        normalized_renumbered_paths = tuple(
            (
                _normalize_receipt_path_for_comparison(source_path),
                _normalize_receipt_path_for_comparison(destination_path),
            )
            for source_path, destination_path
            in atomic_event.renumbered_paths
        )
        recovery_allowances = tuple(
            allowance
            for allowance in atomic_event.declared_allowances
            if (
                allowance.kind == "recovery_path"
                and allowance.rule_id == atomic_terminal_rule
            )
        )
        migration_allowances = tuple(
            allowance
            for allowance in atomic_event.declared_allowances
            if (
                allowance.kind == "migration_path"
                and allowance.rule_id == "subsection_relabel_renumber"
            )
        )
        if (
            len(normalized_removed_paths) != 1
            or len(normalized_renumbered_paths) != 1
            or normalized_removed_paths[0]
            != normalized_renumbered_paths[0][1]
            or len(recovery_allowances) != 1
            or len(migration_allowances) != 1
            or atomic_event.created_paths
            or atomic_event.replaced_paths
            or atomic_event.consumed_paths
        ):
            raise RuntimeError(
                "FI_ATOMIC_SUBSECTION_RELABEL_EVENT_ACCOUNT_INVALID"
            )
        source_path, destination_path = normalized_renumbered_paths[0]
        declared_paths = tuple(
            dict.fromkeys((destination_path, source_path))
        )
        normalized_recovery_paths = tuple(
            _normalize_receipt_path_for_comparison(path)
            for path in recovery_allowances[0].paths
        )
        normalized_migration_paths = tuple(
            _normalize_receipt_path_for_comparison(path)
            for path in migration_allowances[0].paths
        )
        if (
            normalized_recovery_paths != declared_paths
            or normalized_migration_paths != declared_paths
        ):
            raise RuntimeError(
                "FI_ATOMIC_SUBSECTION_RELABEL_ALLOWANCE_INVALID"
            )
        receipt = dc_replace(
            receipt,
            bound_target_path=source_path,
            landed_primary_path=destination_path,
            created_paths=(),
            replaced_paths=(),
            removed_paths=(destination_path,),
            consumed_paths=(),
            renumbered_paths=((source_path, destination_path),),
            placeholder_created_paths=(),
            placeholder_consumed_paths=(),
            recovery_rule_ids=(atomic_terminal_rule,),
            migration_rule_ids=("subsection_relabel_renumber",),
            pre_hashes={
                receipt_address_string(path): structural_subtree_hash(
                    _resolve_canonical_ir_path(prev_state.ir, path)
                )
                for path in declared_paths
            },
            post_hashes={
                receipt_address_string(path): structural_subtree_hash(
                    _resolve_canonical_ir_path(new_state.ir, path)
                )
                for path in declared_paths
            },
        )
    suffix_renumber_rule = (
        RecoveryKind.ITEM_INSERT_SUFFIX_RENUMBER.value
    )
    suffix_observed_paths: TreePaths | None = None
    if suffix_renumber_rule in recovery_rule_ids:
        matching_suffix_events = tuple(
            event
            for event in mutation_events
            if (
                event.op_id == (rop.op_id or "")
                and event.outcome == "applied"
                and event.renumbered_paths
                and any(
                    allowance.kind == "migration_path"
                    and allowance.rule_id == suffix_renumber_rule
                    for allowance in event.declared_allowances
                )
            )
        )
        if len(matching_suffix_events) != 1:
            raise RuntimeError(
                "FI_ITEM_INSERT_SUFFIX_RENUMBER_EVENT_MISSING_OR_AMBIGUOUS"
            )
        suffix_event = matching_suffix_events[0]
        if suffix_event.resolved_target_path is None:
            raise RuntimeError(
                "FI_ITEM_INSERT_SUFFIX_RENUMBER_EVENT_TARGET_MISSING"
            )
        suffix_target_path = (
            _normalize_receipt_path_for_comparison(
                suffix_event.resolved_target_path
            )
        )
        suffix_renumbered_paths = tuple(
            (
                _normalize_receipt_path_for_comparison(source_path),
                _normalize_receipt_path_for_comparison(destination_path),
            )
            for source_path, destination_path
            in suffix_event.renumbered_paths
        )
        suffix_migration_paths = tuple(
            path
            for migration in suffix_renumbered_paths
            for path in migration
        )
        matching_allowances = tuple(
            allowance
            for allowance in suffix_event.declared_allowances
            if (
                allowance.kind == "migration_path"
                and allowance.rule_id == suffix_renumber_rule
            )
        )
        normalized_allowance_paths = (
            tuple(
                _normalize_receipt_path_for_comparison(path)
                for path in matching_allowances[0].paths
            )
            if len(matching_allowances) == 1
            else ()
        )
        normalized_created_paths = tuple(
            _normalize_receipt_path_for_comparison(path)
            for path in suffix_event.created_paths
        )
        if (
            not suffix_target_path
            or len(matching_allowances) != 1
            or normalized_allowance_paths != suffix_migration_paths
            or normalized_created_paths != (suffix_target_path,)
            or suffix_event.replaced_paths
            or suffix_event.removed_paths
            or suffix_event.consumed_paths
        ):
            raise RuntimeError(
                "FI_ITEM_INSERT_SUFFIX_RENUMBER_EVENT_ACCOUNT_INVALID"
            )
        suffix_observed_paths = _observe_item_insert_suffix_paths(
            prev_state.ir,
            new_state.ir,
            suffix_target_path,
            suffix_renumbered_paths,
        )
        receipt = dc_replace(
            receipt,
            bound_target_path=suffix_target_path,
            landed_primary_path=suffix_target_path,
            created_paths=(suffix_target_path,),
            replaced_paths=(),
            removed_paths=(),
            consumed_paths=(),
            renumbered_paths=suffix_renumbered_paths,
            placeholder_created_paths=(),
            placeholder_consumed_paths=(),
            migration_rule_ids=(suffix_renumber_rule,),
        )
    numeric_replace_insert_rule = (
        RecoveryKind.NUMERIC_ITEM_REPLACE_AS_INSERT.value
    )
    if (
        numeric_replace_insert_rule in recovery_rule_ids
        and normalized_bound_path is not None
        and _proves_exact_descendant_transition(
            prev_state.ir,
            new_state.ir,
            target_path=normalized_bound_path,
            action="INSERT",
        )
    ):
        matching_replace_insert_events = tuple(
            event
            for event in mutation_events
            if (
                event.op_id == (rop.op_id or "")
                and event.outcome == "applied"
                and any(
                    allowance.kind == "recovery_path"
                    and allowance.rule_id
                    == numeric_replace_insert_rule
                    for allowance in event.declared_allowances
                )
            )
        )
        if len(matching_replace_insert_events) != 1:
            raise RuntimeError(
                "FI_NUMERIC_ITEM_REPLACE_AS_INSERT_EVENT_MISSING_OR_AMBIGUOUS"
            )
        replace_insert_event = matching_replace_insert_events[0]
        if replace_insert_event.resolved_target_path is None:
            raise RuntimeError(
                "FI_NUMERIC_ITEM_REPLACE_AS_INSERT_EVENT_TARGET_MISSING"
            )
        replace_insert_target = (
            _normalize_receipt_path_for_comparison(
                replace_insert_event.resolved_target_path
            )
        )
        normalized_created_paths = tuple(
            _normalize_receipt_path_for_comparison(path)
            for path in replace_insert_event.created_paths
        )
        matching_allowances = tuple(
            allowance
            for allowance in replace_insert_event.declared_allowances
            if (
                allowance.kind == "recovery_path"
                and allowance.rule_id
                == numeric_replace_insert_rule
            )
        )
        normalized_allowance_paths = (
            tuple(
                _normalize_receipt_path_for_comparison(path)
                for path in matching_allowances[0].paths
            )
            if len(matching_allowances) == 1
            else ()
        )
        if (
            not replace_insert_target
            or normalized_created_paths != (replace_insert_target,)
            or normalized_allowance_paths != (replace_insert_target,)
            or replace_insert_event.replaced_paths
            or replace_insert_event.removed_paths
            or replace_insert_event.consumed_paths
            or replace_insert_event.renumbered_paths
        ):
            raise RuntimeError(
                "FI_NUMERIC_ITEM_REPLACE_AS_INSERT_EVENT_ACCOUNT_INVALID"
            )
        receipt = dc_replace(
            receipt,
            bound_target_path=replace_insert_target,
            landed_primary_path=replace_insert_target,
            created_paths=(replace_insert_target,),
            replaced_paths=(),
            removed_paths=(),
            consumed_paths=(),
            renumbered_paths=(),
            placeholder_created_paths=(),
            placeholder_consumed_paths=(),
            migration_rule_ids=(),
            pre_hashes={
                receipt_address_string(replace_insert_target):
                structural_subtree_hash(
                    _resolve_canonical_ir_path(
                        prev_state.ir,
                        replace_insert_target,
                    )
                )
            },
            post_hashes={
                receipt_address_string(replace_insert_target):
                structural_subtree_hash(
                    _resolve_canonical_ir_path(
                        new_state.ir,
                        replace_insert_target,
                    )
                )
            },
        )
        exact_target_path = replace_insert_target
        exact_descendant_receipt_refined = True
    shift_effect = rop.resolved_post_repeal_item_shift_effect
    if shift_effect is not None:
        if (
            normalized_bound_path is None
            or not normalized_bound_path
            or normalized_bound_path[-1][0] != "paragraph"
        ):
            raise RuntimeError(
                "FI_POST_REPEAL_ITEM_SHIFT_RECEIPT_TARGET_UNRESOLVED"
            )
        shift_parent_path = normalized_bound_path[:-1]
        renumbered_paths = tuple(
            (
                shift_parent_path + (("paragraph", source_item),),
                shift_parent_path + (("paragraph", target_item),),
            )
            for source_item, target_item in zip(
                shift_effect.source_items,
                shift_effect.target_items,
                strict=True,
            )
        )
        declared_paths = tuple(
            dict.fromkeys(
                (
                    normalized_bound_path,
                    *(
                        path
                        for migration in renumbered_paths
                        for path in migration
                    ),
                )
            )
        )
        receipt = dc_replace(
            receipt,
            landed_primary_path=normalized_bound_path,
            replaced_paths=(),
            consumed_paths=(normalized_bound_path,),
            renumbered_paths=renumbered_paths,
            migration_rule_ids=(shift_effect.rule_id,),
            pre_hashes={
                receipt_address_string(path): structural_subtree_hash(

                        resolve(prev_state.ir, path)
                        or resolve(
                            prev_state.ir,
                            (("hcontainer", ""),) + path,
                        )

                )
                for path in declared_paths
            },
            post_hashes={
                receipt_address_string(path): structural_subtree_hash(

                        resolve(new_state.ir, path)
                        or resolve(
                            new_state.ir,
                            (("hcontainer", ""),) + path,
                        )

                )
                for path in declared_paths
            },
        )
    # PR2 receipt-prefix-equivalence (BOUND_TARGET_PATH_NORMALIZATION_DESIGN §3):
    # classify the bound→landed relation's divergence_kind NOW that both sides
    # are in canonical form; the receipt-boundary arm reads this typed witness
    # instead of recomputing it (per §1.12 — no semantic reach-back from a
    # lossier representation once a typed owner exists). The PREFIX_OF_LANDED
    # case emits a named ``APPLY.RECEIPT_BOUND_PREFIX_OF_LANDED`` observation
    # row carrying the bound/landed pair so the prefix authorization is OWNED
    # (§0 prime directive: an *invisible* heuristic is forbidden), with the
    # undeclared-touch cross-check (``no_blocking_apply_finding`` in
    # ``assess_apply_outcome_consistency``) as the load-bearing independent witness.
    divergence_kind = _classify_receipt_divergence_kind(
        receipt,
        normalized_bound_path=receipt.bound_target_path,
        normalized_landed_path=receipt.landed_primary_path,
    )
    if divergence_kind is not None:
        receipt = dc_replace(receipt, divergence_kind=divergence_kind)
    # The PREFIX_OF_LANDED kind implies both bound/landed are non-None (the
    # classifier returns None when bound is None and PREFIX_OF_LANDED only
    # when landed is non-None too — see ``_classify_receipt_divergence_kind``).
    # The explicit None-checks below are NOT redundant at runtime — they
    # surface the invariant to the type checker so the
    # ``make_bound_prefix_observation`` call's Sequence[Tuple[str, str]]
    # parameter type is sound.
    if (
        divergence_kind is DivergenceKind.PREFIX_OF_LANDED
        and sinks.findings_out is not None
        and normalized_bound_path is not None
        and normalized_landed_path is not None
    ):
        sinks.findings_out.append(
            make_bound_prefix_observation(
                op_id=rop.op_id or "",
                bound_path=normalized_bound_path,
                landed_path=normalized_landed_path,
                rule_ids=receipt.named_rule_ids(),
                source_statute=source_statute,
            )
        )
    audit_observed_paths = (
        (exact_target_path,)
        if exact_descendant_receipt_refined and exact_target_path is not None
        else tuple(
            _normalize_receipt_path_for_comparison(path)
            for path in observed_paths
        )
    )
    if suffix_observed_paths is not None:
        audit_observed_paths = suffix_observed_paths
    audit_strip_root_prefix: tuple[tuple[str, str], ...] = ()
    if (
        exact_target_path is not None
        and len(exact_target_path) >= 1
        and receipt.action == "repeal"
        and receipt.consumed_paths == (exact_target_path,)
        and _resolve_canonical_ir_path(new_state.ir, exact_target_path) is None
    ):
        # A true legal-PIT child removal changes the parent's child sequence.
        # The audit builder maps that host observation back to the consumed
        # child under its named rule.
        storage_target = _qualify_canonical_receipt_storage_path(
            prev_state.ir,
            exact_target_path,
        )
        if (
            storage_target is not None
            and storage_target[-len(exact_target_path) :] == exact_target_path
        ):
            audit_strip_root_prefix = storage_target[: -len(exact_target_path)]
            audit_observed_paths = None
        else:
            audit_observed_paths = (exact_target_path[:-1],)
    final_pre_hashes = {
        receipt_address_string(path): structural_subtree_hash(
            _resolve_canonical_ir_path(prev_state.ir, path)
        )
        for path in receipt.declared_footprint()
    }
    final_post_hashes = {
        receipt_address_string(path): structural_subtree_hash(
            _resolve_canonical_ir_path(new_state.ir, path)
        )
        for path in receipt.declared_footprint()
    }
    # Some recovery receipts already carry the exact final hash maps from an
    # earlier typed refinement.  Avoid allocating an equivalent receipt when
    # the conservation account is already complete; equality is the only
    # admission condition, so this cannot hide or alter a hash transition.  Use
    # item order as well as mapping equality: receipt serialization is an
    # ordered projection, and an equivalent map with a different insertion
    # order must retain the incumbent replacement behavior.
    if (
        tuple(final_pre_hashes.items()) != tuple(receipt.pre_hashes.items())
        or tuple(final_post_hashes.items()) != tuple(receipt.post_hashes.items())
    ):
        receipt = dc_replace(
            receipt,
            pre_hashes=final_pre_hashes,
            post_hashes=final_post_hashes,
        )
    audit = build_observed_write_audit(
        prev_state.ir,
        new_state.ir,
        receipt,
        observed_paths=audit_observed_paths,
        strip_root_prefix=audit_strip_root_prefix,
    )
    sinks.write_receipts_out.append(receipt)
    sinks.write_audits_out.append(audit)

    # Waist-level totality: one landed write ⇒ exactly one receipt + audit.
    if len(sinks.write_receipts_out) != receipts_before + 1:
        raise WriteReceiptTotalityError(
            f"op {rop.op_id!r} landed a write but produced "
            f"{len(sinks.write_receipts_out) - receipts_before} receipts (expected 1)"
        )
    if len(sinks.write_audits_out) != audits_before + 1:
        raise WriteReceiptTotalityError(
            f"op {rop.op_id!r} landed a write but produced "
            f"{len(sinks.write_audits_out) - audits_before} observed-write audits (expected 1)"
        )

    suffix_unproved = suffix_renumber_rule in recovery_rule_ids and (
        suffix_observed_paths is None
        or audit.audit_status == "violation"
        or undeclared_touch is not None
    )
    if suffix_unproved:
        boundary_code = _ITEM_INSERT_SUFFIX_RENUMBER_AUDIT_UNPROVED
        boundary_paths = audit.undeclared_paths or audit.observed_changed_paths
    elif undeclared_touch is not None:
        boundary_code = undeclared_touch.code
        boundary_paths = tuple(undeclared_touch.out_of_scope_paths)
    else:
        boundary_code = ""
        boundary_paths = ()
    if sinks.findings_out is not None and boundary_code:
        sinks.findings_out.append(
            Finding(
                kind=WRITE_RECEIPT_VIOLATION_FINDING_CODE,
                role="violation",
                stage="apply",
                blocking=True,
                source_statute=source_statute,
                detail={
                    "message": (
                        "The Item Insert and its suffix migrations do not explain the complete tree change."
                        if suffix_unproved
                        else "Apply landed a write that touched tree paths its declared mutation events do not explain."
                    ),
                    "barrier_code": WRITE_RECEIPT_VIOLATION_FINDING_CODE,
                    "op_id": rop.op_id or "",
                    "helper": (
                        undeclared_touch.helper if undeclared_touch is not None else ""
                    ) or FI_APPLY_OP_WRITE_HELPER,
                    "observed_write_status": audit.audit_status,
                    "undeclared_touch_code": boundary_code,
                    "undeclared_paths": [
                        list(path) for path in boundary_paths
                    ],
                },
            )
        )
    def _resolve_receipt_path(
        state: ReplayState,
        path: TreePath,
    ) -> IRNode | None:
        return _resolve_canonical_ir_path(state.ir, path)

    path_states = tuple(
        FiLandedPathState(
            path=path,
            before_node=_resolve_receipt_path(prev_state, path),
            after_node=_resolve_receipt_path(new_state, path),
        )
        for path in receipt.declared_footprint()
    )
    exact_target_state = (
        FiLandedPathState(
            path=exact_target_path,
            before_node=_resolve_receipt_path(
                prev_state,
                exact_target_path,
            ),
            after_node=_resolve_receipt_path(
                new_state,
                exact_target_path,
            ),
        )
        if exact_target_path is not None
        else None
    )
    expired_temporary_section_insert_proof_result = (
        _prove_expired_temporary_section_insert_occupancy(
            rop=rop,
            target_path=exact_target_path,
            before_state=prev_state,
            after_state=new_state,
            receipt=receipt,
            audit=audit,
            replay_history_ops=replay_history_ops,
            base_ir=base_ir,
            migration_history_events=migration_history_events,
            temporal_events=temporal_events,
            temporal_target_statute=temporal_target_statute,
            undeclared_touch=undeclared_touch,
        )
        if base_ir is not None
        else None
    )
    expired_temporary_section_insert_proof = (
        expired_temporary_section_insert_proof_result.proof
        if expired_temporary_section_insert_proof_result is not None
        else None
    )
    complete_section_replace_audit_refinement: (
        ObservedCompleteSectionReplaceAuditRefinement | None
    ) = None
    if (
        complete_section_replace_exact_target is not None
        and exact_descendant_receipt_refined
        and exact_target_path == complete_section_replace_exact_target
        and complete_section_replace_pre_refinement_receipt is not None
        and rop.op.lo is not None
    ):
        # Capture only. Do not call the Core structural checker here to certify
        # the producer's own evidence.
        complete_section_replace_audit_refinement = (
            ObservedCompleteSectionReplaceAuditRefinement(
                profile_id=COMPLETE_SECTION_REPLACE_AUDIT_REFINEMENT_PROFILE,
                original_operation=rop.op.lo,
                pre_refinement_receipt=(
                    complete_section_replace_pre_refinement_receipt
                ),
                complete_physical_audit=build_observed_write_audit(
                    prev_state.ir,
                    new_state.ir,
                    complete_section_replace_pre_refinement_receipt,
                ),
                producer_observed_paths=tuple(observed_paths),
                canonicalized_observed_paths=normalized_observed_paths,
                refinement_selected_paths=(
                    complete_section_replace_exact_target,
                ),
            )
        )
    return FiLandedWriteEvidence(
        receipt=receipt,
        audit=audit,
        boundary_account=FiMutationBoundaryAccount(
            disposition=(
                FiMutationBoundaryDisposition.CLEAR
                if not boundary_code
                else FiMutationBoundaryDisposition.VIOLATION
            ),
            diagnostic_code=boundary_code,
            out_of_scope_paths=boundary_paths,
        ),
        path_states=path_states,
        exact_target_state=exact_target_state,
        full_tree_before=prev_state.ir,
        full_tree_after=new_state.ir,
        expired_temporary_section_insert_proof=(
            expired_temporary_section_insert_proof
        ),
        expired_temporary_section_temporal_events_frame=(
            tuple(temporal_events)
            if expired_temporary_section_insert_proof_result is not None
            else None
        ),
        expired_temporary_section_temporal_selection_account=(
            expired_temporary_section_insert_proof_result.temporal_selection_account
            if expired_temporary_section_insert_proof_result is not None
            else None
        ),
        complete_section_replace_audit_refinement=(
            complete_section_replace_audit_refinement
        ),
    )


def apply_resolved_op_staged(
    request: ApplyResolvedOpRequest,
    sinks: ApplyResolvedOpSinks,
) -> StageResult[ReplayState]:
    """Apply one ResolvedOp and return the typed apply stage (WAIST #7).

    A thin wrapper over :func:`apply_resolved_op_with_audit` (the value-path,
    kept untouched so existing callers stay 0-delta). It SURFACES the apply
    boundary's account as the canonical :class:`StageResult`:

      * ``value``    = the eligible ordinary successor. A non-admitted outcome
        keeps the immutable prestate; a rejected landed write is evidence.
      * ``coverage`` = the receipt declared-footprint partition; every declared
        path is ``owned``, ``violation==1`` iff the observed-vs-declared
        cross-check found an undeclared mutation touch.
      * ``residuals`` = the EXISTING #3 structural mutation-boundary residual
        (unexplained bound→landed divergence) + an undeclared-touch residual when
        the cross-check is dirty (REUSED signals, not recomputed semantics).
      * ``findings``  = the apply findings emitted for THIS op (the #3 blocking
        ``Finding`` etc.), projected as the typed tuple.
      * ``evidence``  = a :class:`SourceWitness` from the receipt ``source_anchor``
        quote-hash when present, else empty footing.
      * ``authority`` = the NEUTRAL authority surface. AUTHORITY CONTAINMENT (S0):
        a landed apply never mints authority. The per-replay landed-apply
        CONSISTENCY is assessed separately as EVIDENCE
        (``assess_apply_outcome_consistency``) and consumed only by the dry-run
        certificate's clean-claim; it can never authorize a strict consolidated-law
        write.

    The apply DECLINE verdict is UNCHANGED (it stays on the #3 residual→`Finding`
    channel — ESCALATE-3W).
    """
    receipts_before = len(sinks.write_receipts_out)
    findings_before = (
        len(sinks.findings_out) if sinks.findings_out is not None else 0
    )

    result = apply_resolved_op_with_audit(request, sinks)

    new_receipts = sinks.write_receipts_out[receipts_before:]
    new_findings = (
        sinks.findings_out[findings_before:]
        if sinks.findings_out is not None
        else []
    )

    # The op-level receipt (if a write landed) is the footprint + boundary
    # account; an undeclared touch surfaces as the apply-boundary violation
    # finding the value-path already emitted.
    receipt = new_receipts[-1] if new_receipts else None
    undeclared_touch_present = any(
        finding.kind == WRITE_RECEIPT_VIOLATION_FINDING_CODE and finding.blocking
        for finding in new_findings
    )

    coverage = _staged_apply_coverage(receipt, undeclared_touch_present)
    residuals = _staged_apply_residuals(receipt, undeclared_touch_present)
    evidence = _staged_apply_evidence(receipt)

    # AUTHORITY CONTAINMENT (S0): a landed apply NEVER mints authority. The
    # per-op stage carries the NEUTRAL authority surface; the landed-apply
    # CONSISTENCY of the whole replay is assessed separately as EVIDENCE by
    # ``assess_apply_outcome_consistency`` over the aggregated receipts/findings
    # (consumed by the dry-run certificate). ``coverage``/``residuals``/``findings``
    # above already carry the per-op structural account.
    authority: AuthoritySurface = NEUTRAL_AUTHORITY

    return StageResult(
        value=result.state,
        evidence=evidence,
        residuals=residuals,
        findings=tuple(new_findings),
        coverage=coverage,
        authority=authority,
    )


def _staged_apply_coverage(
    receipt: WriteReceipt | None,
    undeclared_touch_present: bool,
) -> CoverageCertificate:
    """The receipt declared-footprint partition (violation iff undeclared touch)."""
    declared = len(receipt.declared_footprint()) if receipt is not None else 0
    return CoverageCertificate(
        unit="paths",
        total=declared,
        owned=declared,
        residual=0,
        violation=1 if undeclared_touch_present else 0,
    )


def _staged_apply_residuals(
    receipt: WriteReceipt | None,
    undeclared_touch_present: bool,
) -> tuple[Residual, ...]:
    """REUSE the existing #3 structural + undeclared-touch residual signals.

    The op-level receipt carries no resolver binding (``bound_target_path is
    None``); there is no bound→landed divergence to explain, so the structural
    mutation-boundary residual only fires for a receipt that bound a target and
    landed elsewhere with no named rule (the exact #3 condition).
    """
    residuals: list[Residual] = []
    if (
        receipt is not None
        and receipt.bound_target_path is not None
        and not receipt.divergence_explained()
    ):
        residuals.append(
            Residual(
                kind="unowned_violation",
                reason="unexplained_mutation_boundary_divergence",
                scope=str(receipt.op_id or ""),
                text="",
                blocking=True,
            )
        )
    if undeclared_touch_present:
        residuals.append(
            Residual(
                kind="unowned_violation",
                reason="undeclared_mutation_touch",
                scope=str(receipt.op_id or "") if receipt is not None else "",
                text="",
                blocking=True,
            )
        )
    return tuple(residuals)


def _staged_apply_evidence(receipt: WriteReceipt | None) -> EvidenceBundle:
    """Project the receipt ``source_anchor`` quote-hash into a SourceWitness."""
    if receipt is None:
        return EMPTY_EVIDENCE
    anchor = receipt.source_anchor
    if anchor is None:
        return EMPTY_EVIDENCE
    algorithm, _, digest = anchor.quote_hash.partition(":")
    return EvidenceBundle(
        (
            SourceWitness(
                source_role="amendment_source_clause",
                artifact_id=anchor.source_artifact_id,
                digest=DigestWitness(digest_algorithm=algorithm, digest=digest),
            ),
        )
    )


def _audit_for_rop(
    request: ApplyResolvedOpRequest,
    disposition: ApplyDisposition,
) -> ApplyResolvedOpAudit:
    group = request.rop.resolved_group_key_view
    source = request.rop.resolved_op_source
    return ApplyResolvedOpAudit(
        source_statute=request.amendment_id,
        source_effective=source.effective if source is not None else "",
        source_expires=source.expires if source is not None else "",
        op_id=request.rop.op_id or "",
        action_type=str(request.rop.resolved_action_type),
        description=request.rop.description(),
        target_unit_kind=str(group.unit_kind or ""),
        target_norm=str(group.target_norm or ""),
        target_chapter=str(group.target_chapter or ""),
        target_part=str(group.target_part or ""),
        target_paragraph=str(request.rop.effective_target_paragraph)
        if request.rop.effective_target_paragraph is not None
        else "",
        target_item=str(request.rop.effective_target_item_label or "").strip(),
        target_special=str(request.rop.effective_target_special or "").strip(),
        disposition=disposition,
    )
