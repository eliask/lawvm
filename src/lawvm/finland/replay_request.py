"""Typed request/sink boundary for Finland single-statute replay."""

import contextlib
import io
from collections.abc import MutableMapping
from dataclasses import dataclass, field
from inspect import Parameter, signature
from typing import TYPE_CHECKING, Any, Literal
from collections.abc import Callable

if TYPE_CHECKING:
    from lawvm.core.ir import LegalAddress
    from lawvm.core.replay_contracts import ReplayCheckpoint
    from lawvm.core.transition_artifact import ReplayTransitionArtifactV0
    from lawvm.core.phase_result import Finding
    from lawvm.core.stage_result import StageResult
    from lawvm.core.write_receipt import WriteReceipt
    from lawvm.finland.checked_reconcile_batch import _ReconcileBatchRead
    from lawvm.finland.checked_permanent_section_read import (
        _BoundOutsidePermanentSectionProfile,
        _CheckedOriginalCommencementAbsence,
    )
    from lawvm.finland.ordinary_repeal_read import OrdinaryRepealRead
    from lawvm.core.promotion_chain_carriers.commitments import (
        TransitionContextDescriptorV2,
    )
    from lawvm.core.promotion_chain_carriers.transition_account_validation import (
        TransitionSelectionCoordinates,
    )
    from lawvm.finland.fi_dry_run_admission_assessment import (
        FiPromotionAssessmentPolicy,
    )
    from lawvm.finland.fi_closed_label_account import (
        FiClosedLabelAttestation,
        FiLabelTrustPolicy,
    )
    from lawvm.finland.fi_local_execution_admission import (
        FiLocalNamespaceHeadOwner,
    )
    from lawvm.finland.fi_timeline_pit_inclusion import (
        FiReplayEntrypointInclusionResult,
    )
    from lawvm.finland.ops import FailedOp
    from lawvm.finland.process_acquisition import FiSourceWitnessProjection
    from lawvm.finland.source_group_binding import FiSourceGroupBinding
    from lawvm.finland.ordinary_candidate_population import (
        FiOrdinaryCandidateDossierResult,
    )
    from lawvm.finland.source_compilation_plan.amendment_vertical_unavailable import (
        OrdinaryCandidateDossierObservationUnavailableForAmendmentVerticalV0,
        SourceGroupBindingUnavailable,
    )
    from lawvm.finland.promotion_apply_occurrence import (
        FiPromotionApplyOccurrence,
    )
    from lawvm.finland.ordinary_operation_account import (
        FiOrdinaryOperationBatchResult,
    )
    from lawvm.finland.ordinary_apply_subject_crosswalk import (
        FiOrdinaryApplySubjectCrosswalkRejection,
    )
    from lawvm.finland.promotion_apply_occurrence import (
        FiPromotionApplyTerminalResidual,
    )
    from lawvm.finland.fi_creation_population import (
        FiCreationApplyObservation,
        FiCreationC1ObservationProjection,
        FiCreationPopulationAccount,
    )
    from lawvm.finland.fi_fi_checkpoints import (
        FiFiReplayTransitionArtifactResidual,
        FiFiTransitionAccountRootResolution,
    )
    from lawvm.finland.process_request import _ReplayParentSourceFormulaRoute
    from lawvm.finland.transparent_direct_section_family_assembly import (
        _CheckedDatedCutCustody,
        TransparentFamilyAssemblyBinding,
    )

from lawvm.corpus_store import CorpusStore
from lawvm.core.compile_result import SourcePathology, StrictProfile
from lawvm.core.ir import LegalOperation
from lawvm.core.timeline_results import TimelineCheckedTransitionHistoryInputAccount
from lawvm.core.replay_contracts import ReplayCheckpointCallback
from lawvm.finland.consolidated_artifacts import ConsolidatedArtifactSelector
from lawvm.finland.expression_lane import FinlandExpressionLane
from lawvm.finland.replay_metadata import FiReplayMetadataSink

@dataclass(frozen=True, slots=True)
class FiReplayEvidenceInputs:
    """Caller-owned inputs for the temporary FI production-entrypoint proof.

    This aggregate only transports the already maintained pilot inputs through
    ``replay_xml``. It never supplies defaults or grants authority. Delete it
    when a shared product-inclusion seam has survived the heterogeneous cases
    named in ``draft_timeline_pit_inclusion``.
    """

    label_trust_policy: "FiLabelTrustPolicy"
    closed_label_attestation: "FiClosedLabelAttestation"
    promotion_assessment_policy: "FiPromotionAssessmentPolicy"
    transition_context: "TransitionContextDescriptorV2"
    transition_selection: "TransitionSelectionCoordinates"
    local_namespace_owner: "FiLocalNamespaceHeadOwner"


@dataclass(frozen=True, slots=True)
class ReplayCapturePolicy:
    """Semantic evidence-capture intent for one replay request.

    Output destinations are projections only.  This policy is the request's
    explicit statement that a proposition-specific evidence owner should be
    computed; the presence, contents, or identity of a destination never
    supplies that intent and never grants mutation authority.
    """

    source_group_bindings: bool = False
    ordinary_candidate_dossiers: bool = False
    fi_creation_population: bool = False


@dataclass(slots=True)
class _StockPreCommencementCustody:
    """The original boundary's terminal for this read, held apart from its return path."""

    decision: "_CheckedOriginalCommencementAbsence | _BoundOutsidePermanentSectionProfile | None" = field(
        default=None, init=False,
    )

@dataclass(frozen=True, slots=True, kw_only=True, eq=False)
class _StockSectionRead:
    """The stock section selector, with a fresh identity for each dated attempt."""

    work_id: str
    instant: str
    address: "LegalAddress"
    _pre_commencement: _StockPreCommencementCustody = field(
        default_factory=_StockPreCommencementCustody, init=False, repr=False,
    )


def _covers_fixed_term_section(work_id: str, instant: str, address: "LegalAddress") -> bool:
    from lawvm.core.ir import LegalAddress

    return (
        work_id == "2021/186" and instant == "2021-04-15"
        and address == LegalAddress(path=(("section", "1"),))
    )


def _covers_conditioned_original_section(
    work_id: str, instant: str, address: "LegalAddress",
) -> bool:
    """The one 2023/127 section 2 wording read qualified on its producing cut.

    Admission, not applicability: the same exact selector that requires the
    conditioned-original proof is the one the ordinary CLI may route to the
    checked receiver. Any other instant, address or selector form stays on the
    compatibility route.
    """
    from lawvm.core.ir import LegalAddress

    return (
        work_id == "2023/127" and instant == "2023-02-01"
        and address == LegalAddress(path=(("section", "2"),))
    )

@dataclass(slots=True)
class _ConditionedOriginalCustody:
    """The producer's completed cut, held apart from the replay return."""

    cut: "_CheckedDatedCutCustody | None" = field(default=None, init=False)


@dataclass(frozen=True, slots=True, kw_only=True, eq=False)
class _OrdinaryDatedSectionRead:
    """One ordinary CLI selector, carried to the checked cut as attempt identity."""

    work_id: str
    instant: str
    address: "LegalAddress"
    _conditioned_original: _ConditionedOriginalCustody = field(
        default_factory=_ConditionedOriginalCustody, init=False, repr=False,
    )

    @property
    def requires_fixed_term_proof(self) -> bool:
        return _covers_fixed_term_section(self.work_id, self.instant, self.address)

    @property
    def requires_conditioned_original_proof(self) -> bool:
        """Whether this selector's wording is checked on its producing cut."""

        return _covers_conditioned_original_section(self.work_id, self.instant, self.address)

    @property
    def requires_literal_cli_id(self) -> bool:
        """Whether ordinary admission needs the caller's own year-major id.

        Both exact qualifiers are keyed on the work id, which admission derives by
        normalization. A spelling that only normalizes to that id therefore reaches
        them without naming them, so it stays on its parent compatibility route.
        The checked producer still runs on the normalized work id.
        """

        return self.requires_fixed_term_proof or self.requires_conditioned_original_proof

    @staticmethod
    def covers(work_id: str, instant: str, address: "LegalAddress") -> bool:
        """The positive whole-section relation qualified for ordinary provision-state."""

        from lawvm.core.ir import LegalAddress
        from lawvm.finland.compiler_source_selection.requirement import FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0

        return (
            _covers_fixed_term_section(work_id, instant, address)
            or _covers_conditioned_original_section(work_id, instant, address)
            or (
                work_id == FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0.claim.affected_work_id
                # The pinned original's §9 commences on this date; earlier queries
                # require a negative-state projection outside this CLI cutover.
                and instant >= "2023-01-31"
                and (
                    address.path in ((("section", "3"),), (("section", "4"),))
                    # Qualify the retained original at the checked 2026/87 transition.
                    or (instant == "2026-01-26" and address.path == (("section", "1"),))
                )
                and address == LegalAddress(path=address.path)
            )
        )


@dataclass(frozen=True, slots=True)
class ReplayXmlRequest:
    """Semantic/control inputs for replaying one Finnish statute."""

    parent_id: str
    mode: Literal["official_consolidation", "legal_pit"] = "official_consolidation"
    stop_before: str = ""
    strict_profile: StrictProfile | None = None
    corpus: CorpusStore | None = None
    quiet: bool = False
    build_full_products: bool = True
    include_attachment_supplements: bool = True
    checkpoint_callback: ReplayCheckpointCallback | None = None
    as_of: str = ""
    strict_johto_temporal: bool = False
    oracle_selector: ConsolidatedArtifactSelector | None = None
    draft_evidence_inputs: FiReplayEvidenceInputs | None = None
    expression_lane: FinlandExpressionLane | None = None
    capture_policy: ReplayCapturePolicy = ReplayCapturePolicy()
    # Optional evidence-only producer for complete FI transition accounts.
    # The provider is admitted only together with both typed output sinks; it
    # never supplies replay authority or a cache hit.
    fi_transition_account_root_provider: (
        Callable[["ReplayCheckpoint"], "FiFiTransitionAccountRootResolution"]
        | None
    ) = None
    # Private opt-in compile account. Omitting it keeps the empty-contribution
    # default. Not a public schema field and never grants replay authority.
    checked_transition_history_input: (
        TimelineCheckedTransitionHistoryInputAccount | None
    ) = None
    # Private, exact per-source requests for the existing checked source-formula
    # family. This bounded construction input does not select the parent plan.
    _parent_source_formula_routes: tuple["_ReplayParentSourceFormulaRoute", ...] = ()
    # Exact expected footing for the transparent-family route gate. When set,
    # mismatch refuses protectively before fold build. Never an enable/disable
    # escape and never outside-family permission.
    transparent_family_expected_binding: (
        "TransparentFamilyAssemblyBinding | None"
    ) = None
    # Review-only i16040 caller intent; evaluated on the bound amendment input.
    _ordinary_cli_bound_amendment_policy: bool = False
    # The ordinary resolver carries the complete, non-reusable §2 read intent.
    _ordinary_repeal_read: OrdinaryRepealRead | None = None
    # Dated whole-work read intent, checked against the selected amendment use.
    _dated_whole_work_amendment_policy: bool = False
    # Dated provision-state intent; only the reviewed amendment-use check grants a profile.
    _ordinary_dated_section_read: _OrdinaryDatedSectionRead | None = None
    # The stock section reader also needs an original-source decision before selection.
    _stock_section_read: _StockSectionRead | None = None
    # Receipt-only binding, consumed by replay_xml when it returns a completed cut.
    _reconcile_batch_read: "_ReconcileBatchRead | None" = field(default=None, repr=False, compare=False)


def dated_whole_work_replay_request(*, parent_id: str, as_of: str) -> ReplayXmlRequest:
    """Use the same dated whole-work compiler policy for CLI and local readers."""

    return ReplayXmlRequest(
        parent_id=parent_id,
        mode="legal_pit",
        as_of=as_of,
        quiet=True,
        _dated_whole_work_amendment_policy=True,
    )


@dataclass(frozen=True, slots=True)
class ReplayXmlSinks:
    """External artifact/evidence destinations for ``replay_xml``."""

    compiled_ops_out: list[dict[str, object]] | None = None
    replay_meta_out: MutableMapping[str, object] | FiReplayMetadataSink | None = None
    lo_ops_out: list[LegalOperation] | None = None
    failed_ops_out: "list[FailedOp] | None" = None
    temporal_events_out: list[Any] | None = None
    source_pathologies_out: list[SourcePathology] | None = None
    mutation_events_out: list[Any] | None = None
    migration_ledger: list[Any] | None = None
    restructure_plans_out: list[Any] | None = None
    observations_out: list[Any] | None = None
    findings_out: list[Any] | None = None
    # Live, pre-final-filter signal stream for checkpoint-account observers.
    # This is deliberately separate from ``findings_out`` (the terminal product
    # sink) so a callback cannot confuse a pre-projection prefix with the final
    # replay finding ledger.
    checkpoint_findings_out: list["Finding"] | None = None
    observed_touch_results_out: list[Any] | None = None
    write_audits_out: list[Any] | None = None
    write_receipts_out: list["WriteReceipt"] | None = None
    source_group_binding_results_out: list[
        "StageResult[tuple[FiSourceGroupBinding, ...]] | SourceGroupBindingUnavailable"
    ] | None = None
    # Evidence-only A3b dossier sink. It is never consumed as replay input or
    # interpreted as a resolver/apply authorization.
    ordinary_candidate_dossiers_out: list[
        "FiOrdinaryCandidateDossierResult | OrdinaryCandidateDossierObservationUnavailableForAmendmentVerticalV0"
    ] | None = None
    source_witness_projections_out: list["FiSourceWitnessProjection"] | None = None
    promotion_apply_occurrences_out: list["FiPromotionApplyOccurrence"] | None = None
    # Evidence-only A6 sequential account derived from the real A3/A5 dossier
    # and apply-owned terminal occurrences. It is never replay input.
    ordinary_operation_account_results_out: list["FiOrdinaryOperationBatchResult"] | None = None
    ordinary_apply_subject_crosswalk_rejections_out: list["FiOrdinaryApplySubjectCrosswalkRejection"] | None = None
    promotion_apply_terminal_residuals_out: list["FiPromotionApplyTerminalResidual"] | None = None
    # FI-C0B evidence-only apply observations and the completed canonical
    # INSERT population account. Neither is replay input or authority.
    fi_creation_observations_out: list["FiCreationApplyObservation"] | None = None
    fi_creation_population_accounts_out: list["FiCreationPopulationAccount"] | None = None
    fi_creation_c1_projections_out: list["FiCreationC1ObservationProjection"] | None = None
    # Inert transition artifacts and fail-closed residuals emitted from the
    # complete replay checkpoint boundary.  These are evidence outputs only;
    # replay never consumes them as state or authorization.
    fi_transition_artifacts_out: list["ReplayTransitionArtifactV0"] | None = None
    fi_transition_artifact_residuals_out: list["FiFiReplayTransitionArtifactResidual"] | None = None
    draft_timeline_pit_inclusions_out: list["FiReplayEntrypointInclusionResult"] | None = None


@dataclass(frozen=True, slots=True)
class ResolvedReplayXmlCall:
    """Fully resolved replay_xml call boundary.

    Request fields and sink fields have been merged, so the replay executor
    consumes one normalized internal carrier.
    """

    parent_id: str
    mode: Literal["official_consolidation", "legal_pit"]
    stop_before: str
    strict_profile: StrictProfile | None
    corpus: CorpusStore | None
    quiet: bool
    build_full_products: bool
    include_attachment_supplements: bool
    checkpoint_callback: ReplayCheckpointCallback | None
    as_of: str
    strict_johto_temporal: bool
    oracle_selector: ConsolidatedArtifactSelector | None
    draft_evidence_inputs: FiReplayEvidenceInputs | None
    expression_lane: FinlandExpressionLane | None
    capture_policy: ReplayCapturePolicy
    fi_transition_account_root_provider: (
        Callable[["ReplayCheckpoint"], "FiFiTransitionAccountRootResolution"]
        | None
    )
    compiled_ops_out: list[dict[str, object]] | None
    replay_meta_out: FiReplayMetadataSink | None
    lo_ops_out: list[LegalOperation] | None
    failed_ops_out: "list[FailedOp] | None"
    temporal_events_out: list[Any] | None
    source_pathologies_out: list[SourcePathology] | None
    mutation_events_out: list[Any] | None
    migration_ledger: list[Any] | None
    restructure_plans_out: list[Any] | None
    observations_out: list[Any] | None
    findings_out: list[Any] | None
    checkpoint_findings_out: list["Finding"] | None
    observed_touch_results_out: list[Any] | None
    write_audits_out: list[Any] | None
    write_receipts_out: list["WriteReceipt"] | None
    source_group_binding_results_out: list[
        "StageResult[tuple[FiSourceGroupBinding, ...]] | SourceGroupBindingUnavailable"
    ] | None
    ordinary_candidate_dossiers_out: list[
        "FiOrdinaryCandidateDossierResult | OrdinaryCandidateDossierObservationUnavailableForAmendmentVerticalV0"
    ] | None
    source_witness_projections_out: list["FiSourceWitnessProjection"] | None
    promotion_apply_occurrences_out: list["FiPromotionApplyOccurrence"] | None
    ordinary_operation_account_results_out: list["FiOrdinaryOperationBatchResult"] | None
    ordinary_apply_subject_crosswalk_rejections_out: list["FiOrdinaryApplySubjectCrosswalkRejection"] | None
    promotion_apply_terminal_residuals_out: list["FiPromotionApplyTerminalResidual"] | None
    fi_creation_observations_out: list["FiCreationApplyObservation"] | None
    fi_creation_population_accounts_out: list["FiCreationPopulationAccount"] | None
    fi_creation_c1_projections_out: list["FiCreationC1ObservationProjection"] | None
    fi_transition_artifacts_out: list["ReplayTransitionArtifactV0"] | None
    fi_transition_artifact_residuals_out: list["FiFiReplayTransitionArtifactResidual"] | None
    draft_timeline_pit_inclusions_out: list["FiReplayEntrypointInclusionResult"] | None
    checked_transition_history_input: (
        TimelineCheckedTransitionHistoryInputAccount | None
    ) = None
    _parent_source_formula_routes: tuple["_ReplayParentSourceFormulaRoute", ...] = ()
    transparent_family_expected_binding: (
        "TransparentFamilyAssemblyBinding | None"
    ) = None
    _ordinary_cli_bound_amendment_policy: bool = False
    _ordinary_repeal_read: OrdinaryRepealRead | None = None
    _dated_whole_work_amendment_policy: bool = False
    _ordinary_dated_section_read: _OrdinaryDatedSectionRead | None = None
    _stock_section_read: _StockSectionRead | None = None


def _callable_accepts_typed_replay_call(fn: Callable[..., Any]) -> bool:
    try:
        params = signature(fn).parameters
    except (TypeError, ValueError):
        return False
    return "request" in params and "sinks" in params


def _filter_legacy_kwargs(fn: Callable[..., Any], kwargs: dict[str, object]) -> dict[str, object]:
    try:
        params = signature(fn).parameters
    except (TypeError, ValueError):
        return kwargs
    if any(param.kind is Parameter.VAR_KEYWORD for param in params.values()):
        return kwargs
    return {key: value for key, value in kwargs.items() if key in params}


def call_replay_xml(
    replay_xml_func: Callable[..., Any],
    *,
    request: ReplayXmlRequest,
    sinks: ReplayXmlSinks | None = None,
) -> Any:
    """Call ``replay_xml`` through the typed surface.

    ``quiet=True`` is a real boundary contract: tools that request quiet replay
    must not leak raw replay chatter, even when a legacy adapter or test fake
    writes directly to stdout/stderr.
    """
    if request.quiet:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return _call_replay_xml_unsuppressed(replay_xml_func, request=request, sinks=sinks)
    return _call_replay_xml_unsuppressed(replay_xml_func, request=request, sinks=sinks)


def _call_replay_xml_unsuppressed(
    replay_xml_func: Callable[..., Any],
    *,
    request: ReplayXmlRequest,
    sinks: ReplayXmlSinks | None = None,
) -> Any:
    """Call ``replay_xml`` through the typed surface, with legacy-fake fallback.

    This keeps production callers migrating toward ``ReplayXmlRequest`` /
    ``ReplayXmlSinks`` while test fakes and older adapters are retired in
    separate, reviewable slices. The real ``replay_xml`` function advertises the
    typed parameters and is always called that way.
    """
    if _callable_accepts_typed_replay_call(replay_xml_func):
        return replay_xml_func(request=request, sinks=sinks)

    sinks = sinks or ReplayXmlSinks()
    if (
        request.draft_evidence_inputs is not None
        or request.expression_lane is not None
        or sinks.draft_timeline_pit_inclusions_out is not None
        or sinks.source_group_binding_results_out is not None
        or sinks.ordinary_candidate_dossiers_out is not None
        or sinks.source_witness_projections_out is not None
        or sinks.promotion_apply_occurrences_out is not None
        or sinks.ordinary_operation_account_results_out is not None
        or sinks.ordinary_apply_subject_crosswalk_rejections_out is not None
        or sinks.promotion_apply_terminal_residuals_out is not None
        or sinks.fi_creation_observations_out is not None
        or sinks.fi_creation_population_accounts_out is not None
        or sinks.fi_creation_c1_projections_out is not None
        or sinks.fi_transition_artifacts_out is not None
        or sinks.fi_transition_artifact_residuals_out is not None
        or request.fi_transition_account_root_provider is not None
        or request.capture_policy != ReplayCapturePolicy()
        or request.checked_transition_history_input is not None
        or request._parent_source_formula_routes
        or request._ordinary_repeal_read is not None
        or request._stock_section_read is not None
        or request.transparent_family_expected_binding is not None
    ):
        raise TypeError(
            "canonical replay evidence requires the typed replay_xml boundary; "
            "legacy replay adapters cannot preserve its typed carriers"
        )
    legacy_kwargs: dict[str, object] = {"mode": request.mode}
    if request.stop_before:
        legacy_kwargs["stop_before"] = request.stop_before
    if request.strict_profile is not None:
        legacy_kwargs["strict_profile"] = request.strict_profile
    if request.corpus is not None:
        legacy_kwargs["corpus"] = request.corpus
    legacy_kwargs["quiet"] = request.quiet
    legacy_kwargs["build_full_products"] = request.build_full_products
    if not request.include_attachment_supplements:
        legacy_kwargs["include_attachment_supplements"] = False
    if request.checkpoint_callback is not None:
        legacy_kwargs["checkpoint_callback"] = request.checkpoint_callback
    if request.as_of:
        legacy_kwargs["as_of"] = request.as_of
    if request.strict_johto_temporal:
        legacy_kwargs["strict_johto_temporal"] = request.strict_johto_temporal
    if request.oracle_selector is not None:
        legacy_kwargs["oracle_selector"] = request.oracle_selector
    if sinks.compiled_ops_out is not None:
        legacy_kwargs["compiled_ops_out"] = sinks.compiled_ops_out
    if sinks.replay_meta_out is not None:
        legacy_kwargs["replay_meta_out"] = (
            sinks.replay_meta_out.legacy_mapping
            if isinstance(sinks.replay_meta_out, FiReplayMetadataSink)
            else sinks.replay_meta_out
        )
    if sinks.lo_ops_out is not None:
        legacy_kwargs["lo_ops_out"] = sinks.lo_ops_out
    if sinks.failed_ops_out is not None:
        legacy_kwargs["failed_ops_out"] = sinks.failed_ops_out
    if sinks.temporal_events_out is not None:
        legacy_kwargs["temporal_events_out"] = sinks.temporal_events_out
    if sinks.source_pathologies_out is not None:
        legacy_kwargs["source_pathologies_out"] = sinks.source_pathologies_out
    if sinks.mutation_events_out is not None:
        legacy_kwargs["mutation_events_out"] = sinks.mutation_events_out
    if sinks.migration_ledger is not None:
        legacy_kwargs["migration_ledger"] = sinks.migration_ledger
    if sinks.restructure_plans_out is not None:
        legacy_kwargs["restructure_plans_out"] = sinks.restructure_plans_out
    if sinks.observations_out is not None:
        legacy_kwargs["observations_out"] = sinks.observations_out
    if sinks.findings_out is not None:
        legacy_kwargs["findings_out"] = sinks.findings_out
    if sinks.checkpoint_findings_out is not None:
        legacy_kwargs["checkpoint_findings_out"] = sinks.checkpoint_findings_out
    if sinks.observed_touch_results_out is not None:
        legacy_kwargs["observed_touch_results_out"] = sinks.observed_touch_results_out
    if sinks.write_audits_out is not None:
        legacy_kwargs["write_audits_out"] = sinks.write_audits_out
    if sinks.write_receipts_out is not None:
        legacy_kwargs["write_receipts_out"] = sinks.write_receipts_out

    return replay_xml_func(
        request.parent_id,
        **_filter_legacy_kwargs(replay_xml_func, legacy_kwargs),
    )


def resolve_replay_xml_request(
    *,
    request: ReplayXmlRequest,
    sinks: ReplayXmlSinks | None = None,
) -> ResolvedReplayXmlCall:
    """Resolve the typed replay request/sink boundary into executor inputs."""

    sinks = sinks or ReplayXmlSinks()
    provider = request.fi_transition_account_root_provider
    artifact_sink = sinks.fi_transition_artifacts_out
    residual_sink = sinks.fi_transition_artifact_residuals_out
    if provider is not None and not callable(provider):
        raise TypeError(
            "fi_transition_account_root_provider must be callable or None"
        )
    if provider is None and (artifact_sink is not None or residual_sink is not None):
        raise TypeError(
            "FI transition artifact sinks require the complete typed root provider"
        )
    if provider is not None and (artifact_sink is None or residual_sink is None):
        raise TypeError(
            "FI transition artifact provider requires both typed output sinks"
        )
    routes = request._parent_source_formula_routes
    if type(routes) is not tuple:
        raise TypeError("parent source-formula routes must be an exact tuple")
    if routes and request.build_full_products is not True:
        raise ValueError(
            "FI_PARENT_SOURCE_FORMULA_ROUTES_REQUIRE_FULL_PRODUCTS: "
            "parent source-formula routes require full replay products"
        )
    from lawvm.finland.process_request import _ReplayParentSourceFormulaRoute
    from lawvm.finland.statute_id import engine_statute_id

    route_source_ids: list[str] = []
    canonical_parent_id = engine_statute_id(request.parent_id)
    for route in routes:
        if type(route) is not _ReplayParentSourceFormulaRoute:
            raise TypeError("parent source-formula route has an unsupported type")
        if not route.request.matches_route(
            amendment_id=route.source_work_id,
            parent_id=canonical_parent_id,
        ):
            raise ValueError(
                "parent source-formula route does not bind this replay parent"
            )
        route_source_ids.append(route.source_work_id)
    if len(route_source_ids) != len(set(route_source_ids)):
        raise ValueError("parent source-formula routes contain a duplicate source")
    policy = request.capture_policy
    if (
        policy.source_group_bindings
        and sinks.source_group_binding_results_out is None
    ):
        raise TypeError(
            "source_group_bindings capture requires its typed output sink"
        )
    if policy.ordinary_candidate_dossiers and not any(
        sink is not None
        for sink in (
            sinks.ordinary_candidate_dossiers_out,
            sinks.ordinary_operation_account_results_out,
            sinks.promotion_apply_occurrences_out,
            sinks.ordinary_apply_subject_crosswalk_rejections_out,
            sinks.promotion_apply_terminal_residuals_out,
        )
    ):
        raise TypeError(
            "ordinary_candidate_dossiers capture requires a typed output sink"
        )
    if policy.fi_creation_population and not any(
        sink is not None
        for sink in (
            sinks.fi_creation_observations_out,
            sinks.fi_creation_population_accounts_out,
            sinks.fi_creation_c1_projections_out,
        )
    ):
        raise TypeError(
            "fi_creation_population capture requires a typed output sink"
        )
    for name, sink in (
        ("fi_transition_artifacts_out", artifact_sink),
        ("fi_transition_artifact_residuals_out", residual_sink),
        (
            "source_group_binding_results_out",
            sinks.source_group_binding_results_out,
        ),
        ("ordinary_candidate_dossiers_out", sinks.ordinary_candidate_dossiers_out),
        ("source_witness_projections_out", sinks.source_witness_projections_out),
        ("promotion_apply_occurrences_out", sinks.promotion_apply_occurrences_out),
        (
            "ordinary_operation_account_results_out",
            sinks.ordinary_operation_account_results_out,
        ),
        (
            "ordinary_apply_subject_crosswalk_rejections_out",
            sinks.ordinary_apply_subject_crosswalk_rejections_out,
        ),
        (
            "promotion_apply_terminal_residuals_out",
            sinks.promotion_apply_terminal_residuals_out,
        ),
        ("fi_creation_observations_out", sinks.fi_creation_observations_out),
        (
            "fi_creation_population_accounts_out",
            sinks.fi_creation_population_accounts_out,
        ),
        (
            "fi_creation_c1_projections_out",
            sinks.fi_creation_c1_projections_out,
        ),
        (
            "draft_timeline_pit_inclusions_out",
            sinks.draft_timeline_pit_inclusions_out,
        ),
    ):
        if sink is not None and type(sink) is not list:
            raise TypeError(f"{name} must be an exact list")
    replay_meta_out = (
        FiReplayMetadataSink.wrap(sinks.replay_meta_out)
        if sinks.replay_meta_out is not None
        else None
    )
    return ResolvedReplayXmlCall(
        parent_id=request.parent_id,
        mode=request.mode,
        stop_before=request.stop_before,
        strict_profile=request.strict_profile,
        _ordinary_cli_bound_amendment_policy=request._ordinary_cli_bound_amendment_policy,
        _ordinary_repeal_read=request._ordinary_repeal_read,
        _dated_whole_work_amendment_policy=request._dated_whole_work_amendment_policy,
        _ordinary_dated_section_read=request._ordinary_dated_section_read,
        _stock_section_read=request._stock_section_read,
        corpus=request.corpus,
        quiet=request.quiet,
        build_full_products=request.build_full_products,
        include_attachment_supplements=request.include_attachment_supplements,
        checkpoint_callback=request.checkpoint_callback,
        as_of=request.as_of,
        strict_johto_temporal=request.strict_johto_temporal,
        oracle_selector=request.oracle_selector,
        draft_evidence_inputs=request.draft_evidence_inputs,
        expression_lane=request.expression_lane,
        capture_policy=request.capture_policy,
        fi_transition_account_root_provider=(
            request.fi_transition_account_root_provider
        ),
        compiled_ops_out=sinks.compiled_ops_out,
        replay_meta_out=replay_meta_out,
        lo_ops_out=sinks.lo_ops_out,
        failed_ops_out=sinks.failed_ops_out,
        temporal_events_out=sinks.temporal_events_out,
        source_pathologies_out=sinks.source_pathologies_out,
        mutation_events_out=sinks.mutation_events_out,
        migration_ledger=sinks.migration_ledger,
        restructure_plans_out=sinks.restructure_plans_out,
        observations_out=sinks.observations_out,
        findings_out=sinks.findings_out,
        checkpoint_findings_out=sinks.checkpoint_findings_out,
        observed_touch_results_out=sinks.observed_touch_results_out,
        write_audits_out=sinks.write_audits_out,
        write_receipts_out=sinks.write_receipts_out,
        source_group_binding_results_out=(
            sinks.source_group_binding_results_out
        ),
        ordinary_candidate_dossiers_out=sinks.ordinary_candidate_dossiers_out,
        source_witness_projections_out=sinks.source_witness_projections_out,
        promotion_apply_occurrences_out=sinks.promotion_apply_occurrences_out,
        ordinary_operation_account_results_out=(
            sinks.ordinary_operation_account_results_out
        ),
        ordinary_apply_subject_crosswalk_rejections_out=(
            sinks.ordinary_apply_subject_crosswalk_rejections_out
        ),
        promotion_apply_terminal_residuals_out=(
            sinks.promotion_apply_terminal_residuals_out
        ),
        fi_creation_observations_out=sinks.fi_creation_observations_out,
        fi_creation_population_accounts_out=(
            sinks.fi_creation_population_accounts_out
        ),
        fi_creation_c1_projections_out=(
            sinks.fi_creation_c1_projections_out
        ),
        fi_transition_artifacts_out=sinks.fi_transition_artifacts_out,
        fi_transition_artifact_residuals_out=(
            sinks.fi_transition_artifact_residuals_out
        ),
        draft_timeline_pit_inclusions_out=(
            sinks.draft_timeline_pit_inclusions_out
        ),
        checked_transition_history_input=request.checked_transition_history_input,
        _parent_source_formula_routes=routes,
        transparent_family_expected_binding=(
            request.transparent_family_expected_binding
        ),
    )
