"""Typed request boundary for one Finland amendment processing step."""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal
from collections.abc import Callable

if TYPE_CHECKING:
    from lawvm.finland.subsection_occurrence_history import SparseReplacementReplayPrefix
    from lawvm.finland.checked_transition_history_ingress import FinlandParentSourcePlanSlot
    from lawvm.core.promotion_chain_carriers.commitments import (
        TransitionContextDescriptorV2,
    )
    from lawvm.core.promotion_chain_carriers.transition_account_validation import (
        TransitionSelectionCoordinates,
    )
    from lawvm.finland.fi_dry_run_admission_assessment import (
        FiPromotionAssessmentPolicy,
    )
    from lawvm.finland.fi_local_execution_admission import (
        FiLocalNamespaceHeadOwner,
    )
    from lawvm.finland.fi_closed_label_account import (
        FiClosedLabelAttestation,
        FiLabelTrustPolicy,
    )
    from lawvm.finland.source_formula_carriage import (
        FinlandSourceFormulaOccurrenceRequest,
    )
    from lawvm.finland.compiler_source_selection.admit_staged_input import (
        StagedCompilerSourceAdmission,
    )
    from lawvm.finland.source_compilation_plan.handoff_bundle import (
        FinlandSelectedFamilyProcessHandoffBundle,
    )

from lawvm.corpus_store import CorpusStore
from lawvm.core.compile_result import StrictProfile
from lawvm.core.provenance import MigrationEvent
from lawvm.core.temporal import TemporalEvent
from lawvm.finland.future_repeal import RepealTargetRef
from lawvm.finland.chapter_seed_targets import ChapterSeedSkipInput
from lawvm.finland.source_model import SourceMetadataSeed
from lawvm.finland.expression_lane import (
    FinlandExpressionSourceGap,
    FinlandExpressionSourcePair,
)
from lawvm.finland.statute import ReplayState, StatuteContext


@dataclass(frozen=True, slots=True)
class _ReplayParentSourceFormulaRoute:
    """Bind one exact source-formula request to one selected amendment id."""

    source_work_id: str
    request: "FinlandSourceFormulaOccurrenceRequest"

    def __post_init__(self) -> None:
        from lawvm.finland.source_formula_carriage import (
            FinlandSourceFormulaOccurrenceRequest,
            validate_finland_source_formula_occurrence_request,
        )

        if type(self.source_work_id) is not str or not self.source_work_id:
            raise ValueError("parent source-formula route requires a source work id")
        if type(self.request) is not FinlandSourceFormulaOccurrenceRequest:
            raise TypeError("parent source-formula route requires its exact request")
        validate_finland_source_formula_occurrence_request(self.request)
        if self.request.affecting_work_id != self.source_work_id:
            raise ValueError(
                "parent source-formula route does not name its request's source"
            )


@dataclass(frozen=True, slots=True)
class ProcessAmendmentRequest:
    """Semantic inputs for processing one amendment statute.

    Diagnostic and artifact destinations belong in ``ProcessAmendmentSinks``.
    """

    amendment_id: str
    state: ReplayState
    ctx: StatuteContext
    replay_mode: Literal["official_consolidation", "legal_pit"] = "official_consolidation"
    parent_id: str = ""
    strict_profile: StrictProfile | None = None
    chapter_seed_skip: set[ChapterSeedSkipInput] | None = None
    corpus: CorpusStore | None = None
    future_repeals: set[RepealTargetRef] | None = None
    prior_migration_events: tuple[MigrationEvent, ...] = ()
    # Canonical executable temporal authority emitted by already-processed
    # amendments.  The apply seam receives this prefix together with the
    # current amendment's events; source dates never stand in for it.
    prior_temporal_events: tuple[TemporalEvent, ...] = ()
    processed_amendment_titles: dict[str, str] | None = None
    selection_metadata: SourceMetadataSeed | None = None
    expression_source_pair: FinlandExpressionSourcePair | None = None
    # An exact paired lane may have FI operations while the selected payload
    # expression is absent.  This typed gap permits only payload-free FI ops;
    # it never supplies a body fallback.
    expression_source_gap: FinlandExpressionSourceGap | None = None
    amendment_edge_kind: str = "oracle_amendedBy"
    # Detached manual evidence inputs for the one pinned FI reliance pilot.
    # They are evidence-plane inputs only; the process path verifies and reports
    # them but never feeds them into replay mutation.
    draft_label_trust_policy: "FiLabelTrustPolicy | None" = None
    draft_closed_label_attestation: "FiClosedLabelAttestation | None" = None
    draft_promotion_assessment_policy: "FiPromotionAssessmentPolicy | None" = None
    # Caller-owned, non-authorizing invocation context for the pinned FI dry-run
    # verifier.  Both are required when the repeated-shadow output is requested;
    # the process pipeline never synthesizes a checkpoint or selection.
    draft_transition_context: "TransitionContextDescriptorV2 | None" = None
    draft_transition_selection: "TransitionSelectionCoordinates | None" = None
    # Externally created owner for the disposable FI pilot namespace head.
    # It is required only when an admitted isolated-attempt sink is requested;
    # the process path never synthesizes current-head authority from a checkpoint.
    draft_local_namespace_owner: "FiLocalNamespaceHeadOwner | None" = None
    # Explicit evidence-only opt-in for the existing source-formula account.
    # The request is fixed to one producer-owned route and does not authorize
    # replay or create a second source/effect owner.
    source_formula_occurrence_request: "FinlandSourceFormulaOccurrenceRequest | None" = None
    # Internal, default-off retention of exact apply-step bodies for the
    # checked-history composition receiving path. This changes evidence
    # retention only; it does not select sources or authorize mutation.
    retain_history_composition_process_evidence: bool = False
    # Exact frozen parent selection input; custody, not commencement authority.
    parent_source_slot: "FinlandParentSourcePlanSlot | None" = None
    capture_sparse_replay_prefix: "Callable[[], SparseReplacementReplayPrefix] | None" = None
    # Optional selected-compiler-source handoff (W3A C1). None keeps the
    # incumbent staged corpus read. Presence selects the bound lane; a
    # CONSUMABLE outcome does not authorize parse or mutation by itself.
    # Bundle retains selection computation; bare admission remains accepted
    # for gate-only tests that do not construct plans.
    compiler_source_handoff: (
        "FinlandSelectedFamilyProcessHandoffBundle | StagedCompilerSourceAdmission | None"
    ) = None
    # Explicit outside-profile disclosure for retained compatibility-route
    # invokers (tools / diagnose / oracle) on pairs that are *not* maintained
    # by ``maintained_selected_family_requirement_set``. Disclosure does not
    # waive a maintained obligation: a maintained pair still requires the
    # complete FinlandSelectedFamilyProcessHandoffBundle, and a bare staged
    # admission or absent handoff remains a typed missing-binding terminal.
    # When True on a genuine outside pair, the caller retains compatibility
    # under existing validation/transition contracts; this is not migrated
    # unit authority.
    explicit_outside_selected_family_compatibility: bool = False
