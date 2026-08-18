"""Typed request boundary for one Finland amendment processing step."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Dict, Literal, Optional, Set

if TYPE_CHECKING:
    from lawvm.core.promotion_chain_carriers.commitments import (
        TransitionContextDescriptorV2,
    )
    from lawvm.core.promotion_chain_carriers.transition_account_validation import (
        TransitionSelectionCoordinates,
    )
    from lawvm.finland.pilot_authorization_assessment import (
        FiPilotPromotionAssessmentPolicy,
    )
    from lawvm.finland.pilot_execution_admission import (
        FiPilotLocalNamespaceHeadOwner,
    )
    from lawvm.finland.pilot_closed_label_account import (
        FiPilotClosedLabelAttestation,
        FiPilotLabelTrustPolicy,
    )
    from lawvm.finland.source_formula_carriage import (
        FinlandSourceFormulaOccurrenceRequest,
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
class ProcessAmendmentRequest:
    """Semantic inputs for processing one amendment statute.

    Diagnostic and artifact destinations belong in ``ProcessAmendmentSinks``.
    """

    amendment_id: str
    state: ReplayState
    ctx: StatuteContext
    replay_mode: Literal["official_consolidation", "legal_pit"] = "official_consolidation"
    parent_id: str = ""
    strict_profile: Optional[StrictProfile] = None
    chapter_seed_skip: Optional[Set[ChapterSeedSkipInput]] = None
    corpus: Optional[CorpusStore] = None
    future_repeals: Optional[Set[RepealTargetRef]] = None
    prior_migration_events: tuple[MigrationEvent, ...] = ()
    # Canonical executable temporal authority emitted by already-processed
    # amendments.  The apply seam receives this prefix together with the
    # current amendment's events; source dates never stand in for it.
    prior_temporal_events: tuple[TemporalEvent, ...] = ()
    processed_amendment_titles: Optional[Dict[str, str]] = None
    selection_metadata: Optional[SourceMetadataSeed] = None
    expression_source_pair: Optional[FinlandExpressionSourcePair] = None
    # An exact paired lane may have FI operations while the selected payload
    # expression is absent.  This typed gap permits only payload-free FI ops;
    # it never supplies a body fallback.
    expression_source_gap: Optional[FinlandExpressionSourceGap] = None
    amendment_edge_kind: str = "oracle_amendedBy"
    # Detached manual evidence inputs for the one pinned FI reliance pilot.
    # They are evidence-plane inputs only; the process path verifies and reports
    # them but never feeds them into replay mutation.
    pilot_label_trust_policy: Optional["FiPilotLabelTrustPolicy"] = None
    pilot_closed_label_attestation: Optional[
        "FiPilotClosedLabelAttestation"
    ] = None
    pilot_promotion_assessment_policy: Optional[
        "FiPilotPromotionAssessmentPolicy"
    ] = None
    # Caller-owned, non-authorizing invocation context for the pinned FI dry-run
    # verifier.  Both are required when the repeated-shadow output is requested;
    # the process pipeline never synthesizes a checkpoint or selection.
    pilot_transition_context: Optional["TransitionContextDescriptorV2"] = None
    pilot_transition_selection: Optional["TransitionSelectionCoordinates"] = None
    # Externally created owner for the disposable FI pilot namespace head.
    # It is required only when an admitted isolated-attempt sink is requested;
    # the process path never synthesizes current-head authority from a checkpoint.
    pilot_local_namespace_owner: Optional[
        "FiPilotLocalNamespaceHeadOwner"
    ] = None
    # Explicit evidence-only opt-in for the existing source-formula account.
    # The request is fixed to one producer-owned route and does not authorize
    # replay or create a second source/effect owner.
    source_formula_occurrence_request: Optional[
        "FinlandSourceFormulaOccurrenceRequest"
    ] = None
