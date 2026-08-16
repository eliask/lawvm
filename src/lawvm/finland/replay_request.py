"""Typed request/sink boundary for Finland single-statute replay."""

from __future__ import annotations

import contextlib
import io
from collections.abc import MutableMapping
from dataclasses import dataclass
from inspect import Parameter, signature
from typing import TYPE_CHECKING, Any, Callable, Literal, Optional

if TYPE_CHECKING:
    from lawvm.core.replay_contracts import ReplayCheckpoint
    from lawvm.core.transition_artifact import ReplayTransitionArtifactV0
    from lawvm.core.phase_result import Finding
    from lawvm.core.stage_result import StageResult
    from lawvm.core.write_receipt import WriteReceipt
    from lawvm.core.promotion_chain_carriers.commitments import (
        TransitionContextDescriptorV2,
    )
    from lawvm.core.promotion_chain_carriers.transition_account_validation import (
        TransitionSelectionCoordinates,
    )
    from lawvm.finland.pilot_authorization_assessment import (
        FiPilotPromotionAssessmentPolicy,
    )
    from lawvm.finland.pilot_closed_label_account import (
        FiPilotClosedLabelAttestation,
        FiPilotLabelTrustPolicy,
    )
    from lawvm.finland.pilot_execution_admission import (
        FiPilotLocalNamespaceHeadOwner,
    )
    from lawvm.finland.pilot_timeline_pit_inclusion import (
        FiPilotReplayEntrypointInclusionResult,
    )
    from lawvm.finland.ops import FailedOp
    from lawvm.finland.process_acquisition import FiSourceWitnessProjection
    from lawvm.finland.source_group_binding import FiSourceGroupBinding
    from lawvm.finland.ordinary_candidate_population import (
        FiOrdinaryCandidateDossierResult,
    )
    from lawvm.finland.fi_s2_member_account import (
        FiS2GroupApplyAccount,
        FiS2MemberSlotScopeAccount,
    )
    from lawvm.finland.promotion_apply_occurrence import (
        FiPromotionApplyOccurrence,
    )
    from lawvm.finland.ordinary_operation_account import (
        FiOrdinaryOperationBatchResult,
    )
    from lawvm.substrate.timeline_selection_account import (
        TimelineSelectionAccount,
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

from lawvm.corpus_store import CorpusStore
from lawvm.core.compile_result import SourcePathology, StrictProfile
from lawvm.core.ir import LegalOperation
from lawvm.core.replay_contracts import ReplayCheckpointCallback
from lawvm.finland.consolidated_artifacts import ConsolidatedArtifactSelector
from lawvm.finland.expression_lane import FinlandExpressionLane
from lawvm.finland.replay_metadata import FiReplayMetadataSink


@dataclass(frozen=True, slots=True)
class FiPilotReplayEvidenceInputs:
    """Caller-owned inputs for the temporary FI production-entrypoint proof.

    This aggregate only transports the already maintained pilot inputs through
    ``replay_xml``. It never supplies defaults or grants authority. Delete it
    when a shared product-inclusion seam has survived the heterogeneous cases
    named in ``pilot_timeline_pit_inclusion``.
    """

    label_trust_policy: "FiPilotLabelTrustPolicy"
    closed_label_attestation: "FiPilotClosedLabelAttestation"
    promotion_assessment_policy: "FiPilotPromotionAssessmentPolicy"
    transition_context: "TransitionContextDescriptorV2"
    transition_selection: "TransitionSelectionCoordinates"
    local_namespace_owner: "FiPilotLocalNamespaceHeadOwner"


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
    fi_s2_member_accounts: bool = False
    fi_r4b_selection_accounts: bool = False
    fi_creation_population: bool = False


@dataclass(frozen=True, slots=True)
class ReplayXmlRequest:
    """Semantic/control inputs for replaying one Finnish statute."""

    parent_id: str
    mode: Literal["official_consolidation", "legal_pit"] = "official_consolidation"
    stop_before: str = ""
    strict_profile: Optional[StrictProfile] = None
    corpus: Optional[CorpusStore] = None
    quiet: bool = False
    build_full_products: bool = True
    include_attachment_supplements: bool = True
    checkpoint_callback: Optional[ReplayCheckpointCallback] = None
    as_of: str = ""
    strict_johto_temporal: bool = False
    oracle_selector: ConsolidatedArtifactSelector | None = None
    pilot_evidence_inputs: FiPilotReplayEvidenceInputs | None = None
    expression_lane: FinlandExpressionLane | None = None
    capture_policy: ReplayCapturePolicy = ReplayCapturePolicy()
    # Optional evidence-only producer for complete FI transition accounts.
    # The provider is admitted only together with both typed output sinks; it
    # never supplies replay authority or a cache hit.
    fi_transition_account_root_provider: (
        Callable[["ReplayCheckpoint"], "FiFiTransitionAccountRootResolution"]
        | None
    ) = None


@dataclass(frozen=True, slots=True)
class ReplayXmlSinks:
    """External artifact/evidence destinations for ``replay_xml``."""

    compiled_ops_out: Optional[list[dict[str, object]]] = None
    replay_meta_out: Optional[MutableMapping[str, object] | FiReplayMetadataSink] = None
    lo_ops_out: Optional[list[LegalOperation]] = None
    failed_ops_out: Optional[list[FailedOp]] = None
    temporal_events_out: Optional[list[Any]] = None
    source_pathologies_out: Optional[list[SourcePathology]] = None
    mutation_events_out: Optional[list[Any]] = None
    migration_ledger: Optional[list[Any]] = None
    restructure_plans_out: Optional[list[Any]] = None
    observations_out: Optional[list[Any]] = None
    findings_out: Optional[list[Any]] = None
    # Live, pre-final-filter signal stream for checkpoint-account observers.
    # This is deliberately separate from ``findings_out`` (the terminal product
    # sink) so a callback cannot confuse a pre-projection prefix with the final
    # replay finding ledger.
    checkpoint_findings_out: Optional[list["Finding"]] = None
    observed_touch_results_out: Optional[list[Any]] = None
    write_audits_out: Optional[list[Any]] = None
    write_receipts_out: Optional[list["WriteReceipt"]] = None
    source_group_binding_results_out: Optional[
        list["StageResult[tuple[FiSourceGroupBinding, ...]]"]
    ] = None
    # Evidence-only FI R4b relative-selection account.  It is built from the
    # completed ReplayResult and never feeds the replay fold or selector.
    fi_r4b_selection_accounts_out: Optional[
        list["TimelineSelectionAccount"]
    ] = None
    # Evidence-only A3b dossier sink. It is never consumed as replay input or
    # interpreted as a resolver/apply authorization.
    ordinary_candidate_dossiers_out: Optional[
        list["FiOrdinaryCandidateDossierResult"]
    ] = None
    # Evidence-only fixed S2 member/slot/scope account sink.
    fi_s2_member_accounts_out: Optional[list["FiS2MemberSlotScopeAccount"]] = None
    # Evidence-only group-local S2 apply account. It composes the existing
    # member account with apply-owned occurrences and never authorizes replay.
    fi_s2_group_apply_accounts_out: Optional[list["FiS2GroupApplyAccount"]] = None
    source_witness_projections_out: Optional[
        list["FiSourceWitnessProjection"]
    ] = None
    promotion_apply_occurrences_out: Optional[
        list["FiPromotionApplyOccurrence"]
    ] = None
    # Evidence-only A6 sequential account derived from the real A3/A5 dossier
    # and apply-owned terminal occurrences. It is never replay input.
    ordinary_operation_account_results_out: Optional[
        list["FiOrdinaryOperationBatchResult"]
    ] = None
    ordinary_apply_subject_crosswalk_rejections_out: Optional[
        list["FiOrdinaryApplySubjectCrosswalkRejection"]
    ] = None
    promotion_apply_terminal_residuals_out: Optional[
        list["FiPromotionApplyTerminalResidual"]
    ] = None
    # FI-C0B evidence-only apply observations and the completed canonical
    # INSERT population account. Neither is replay input or authority.
    fi_creation_observations_out: Optional[
        list["FiCreationApplyObservation"]
    ] = None
    fi_creation_population_accounts_out: Optional[
        list["FiCreationPopulationAccount"]
    ] = None
    fi_creation_c1_projections_out: Optional[
        list["FiCreationC1ObservationProjection"]
    ] = None
    # Inert transition artifacts and fail-closed residuals emitted from the
    # complete replay checkpoint boundary.  These are evidence outputs only;
    # replay never consumes them as state or authorization.
    fi_transition_artifacts_out: Optional[
        list["ReplayTransitionArtifactV0"]
    ] = None
    fi_transition_artifact_residuals_out: Optional[
        list["FiFiReplayTransitionArtifactResidual"]
    ] = None
    pilot_timeline_pit_inclusions_out: Optional[
        list["FiPilotReplayEntrypointInclusionResult"]
    ] = None


@dataclass(frozen=True, slots=True)
class ResolvedReplayXmlCall:
    """Fully resolved replay_xml call boundary.

    Request fields and sink fields have been merged, so the replay executor
    consumes one normalized internal carrier.
    """

    parent_id: str
    mode: Literal["official_consolidation", "legal_pit"]
    stop_before: str
    strict_profile: Optional[StrictProfile]
    corpus: Optional[CorpusStore]
    quiet: bool
    build_full_products: bool
    include_attachment_supplements: bool
    checkpoint_callback: Optional[ReplayCheckpointCallback]
    as_of: str
    strict_johto_temporal: bool
    oracle_selector: ConsolidatedArtifactSelector | None
    pilot_evidence_inputs: FiPilotReplayEvidenceInputs | None
    expression_lane: FinlandExpressionLane | None
    capture_policy: ReplayCapturePolicy
    fi_transition_account_root_provider: (
        Callable[["ReplayCheckpoint"], "FiFiTransitionAccountRootResolution"]
        | None
    )
    compiled_ops_out: Optional[list[dict[str, object]]]
    replay_meta_out: Optional[FiReplayMetadataSink]
    lo_ops_out: Optional[list[LegalOperation]]
    failed_ops_out: Optional[list[FailedOp]]
    temporal_events_out: Optional[list[Any]]
    source_pathologies_out: Optional[list[SourcePathology]]
    mutation_events_out: Optional[list[Any]]
    migration_ledger: Optional[list[Any]]
    restructure_plans_out: Optional[list[Any]]
    observations_out: Optional[list[Any]]
    findings_out: Optional[list[Any]]
    checkpoint_findings_out: Optional[list["Finding"]]
    observed_touch_results_out: Optional[list[Any]]
    write_audits_out: Optional[list[Any]]
    write_receipts_out: Optional[list["WriteReceipt"]]
    source_group_binding_results_out: Optional[
        list["StageResult[tuple[FiSourceGroupBinding, ...]]"]
    ]
    fi_r4b_selection_accounts_out: Optional[
        list["TimelineSelectionAccount"]
    ]
    ordinary_candidate_dossiers_out: Optional[
        list["FiOrdinaryCandidateDossierResult"]
    ]
    fi_s2_member_accounts_out: Optional[list["FiS2MemberSlotScopeAccount"]]
    fi_s2_group_apply_accounts_out: Optional[list["FiS2GroupApplyAccount"]]
    source_witness_projections_out: Optional[
        list["FiSourceWitnessProjection"]
    ]
    promotion_apply_occurrences_out: Optional[
        list["FiPromotionApplyOccurrence"]
    ]
    ordinary_operation_account_results_out: Optional[
        list["FiOrdinaryOperationBatchResult"]
    ]
    ordinary_apply_subject_crosswalk_rejections_out: Optional[
        list["FiOrdinaryApplySubjectCrosswalkRejection"]
    ]
    promotion_apply_terminal_residuals_out: Optional[
        list["FiPromotionApplyTerminalResidual"]
    ]
    fi_creation_observations_out: Optional[
        list["FiCreationApplyObservation"]
    ]
    fi_creation_population_accounts_out: Optional[
        list["FiCreationPopulationAccount"]
    ]
    fi_creation_c1_projections_out: Optional[
        list["FiCreationC1ObservationProjection"]
    ]
    fi_transition_artifacts_out: Optional[list["ReplayTransitionArtifactV0"]]
    fi_transition_artifact_residuals_out: Optional[
        list["FiFiReplayTransitionArtifactResidual"]
    ]
    pilot_timeline_pit_inclusions_out: Optional[
        list["FiPilotReplayEntrypointInclusionResult"]
    ]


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
        request.pilot_evidence_inputs is not None
        or request.expression_lane is not None
        or sinks.pilot_timeline_pit_inclusions_out is not None
        or sinks.source_group_binding_results_out is not None
        or sinks.fi_r4b_selection_accounts_out is not None
        or sinks.ordinary_candidate_dossiers_out is not None
        or sinks.fi_s2_member_accounts_out is not None
        or sinks.fi_s2_group_apply_accounts_out is not None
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
    if policy.fi_s2_member_accounts and not any(
        sink is not None
        for sink in (
            sinks.fi_s2_member_accounts_out,
            sinks.fi_s2_group_apply_accounts_out,
        )
    ):
        raise TypeError(
            "fi_s2_member_accounts capture requires a typed output sink"
        )
    if (
        policy.fi_r4b_selection_accounts
        and sinks.fi_r4b_selection_accounts_out is None
    ):
        raise TypeError(
            "fi_r4b_selection_accounts capture requires its typed output sink"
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
        ("fi_r4b_selection_accounts_out", sinks.fi_r4b_selection_accounts_out),
        ("ordinary_candidate_dossiers_out", sinks.ordinary_candidate_dossiers_out),
        ("fi_s2_member_accounts_out", sinks.fi_s2_member_accounts_out),
        ("fi_s2_group_apply_accounts_out", sinks.fi_s2_group_apply_accounts_out),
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
            "pilot_timeline_pit_inclusions_out",
            sinks.pilot_timeline_pit_inclusions_out,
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
        corpus=request.corpus,
        quiet=request.quiet,
        build_full_products=request.build_full_products,
        include_attachment_supplements=request.include_attachment_supplements,
        checkpoint_callback=request.checkpoint_callback,
        as_of=request.as_of,
        strict_johto_temporal=request.strict_johto_temporal,
        oracle_selector=request.oracle_selector,
        pilot_evidence_inputs=request.pilot_evidence_inputs,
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
        fi_r4b_selection_accounts_out=sinks.fi_r4b_selection_accounts_out,
        ordinary_candidate_dossiers_out=sinks.ordinary_candidate_dossiers_out,
        fi_s2_member_accounts_out=sinks.fi_s2_member_accounts_out,
        fi_s2_group_apply_accounts_out=sinks.fi_s2_group_apply_accounts_out,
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
        pilot_timeline_pit_inclusions_out=(
            sinks.pilot_timeline_pit_inclusions_out
        ),
    )
