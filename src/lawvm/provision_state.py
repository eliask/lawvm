"""Public provision-state seam API."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import cast, Any, TextIO, TYPE_CHECKING

from lawvm.core.ir import IRStatute, LegalAddress, LegalOperation, ProvisionTimeline, version_source_grouping_key
from lawvm.core.phase_result import Finding
from lawvm.core.provenance import MigrationEvent
from lawvm.core.temporal_scheduler import TemporalScheduleDelta
from lawvm.core.timeline_results import (
    TimelineAbsenceAdmissionContext,
    TimelineCheckedTransitionHistoryInputAccount,
    TimelineRequiredEffectInfluenceAccount,
)
from lawvm.provision_state_response import (
    DRAFT_SPEC_VERSION,
    SPEC_VERSION,
    CommittedSourceLocatorProvider,
    ProvisionStateSpecVersion,
    build_provision_state_response,
    invalid_query_payload,
    invalid_provision_selector_payload,
    provision_query_diagnostic,
    provision_selector_diagnostic,
    unsupported_jurisdiction_payload,
)
from lawvm.timeline_integrity import TimelineBreak

if TYPE_CHECKING:
    from lawvm.core.timeline_occurrence import TimelineProducedVersionRow
    from lawvm.finland.replay_products import ReplayProducts


@dataclass(frozen=True, slots=True)
class _CheckedBaseOverride:
    contribution: "TimelineProducedVersionRow"
    superseded: "TimelineProducedVersionRow"


@dataclass(frozen=True, slots=True)
class ProvisionStateRuntime:
    """Replay-backed provision-state read model for repeated queries."""

    statute_id: str
    title: str
    timelines: Mapping[LegalAddress, ProvisionTimeline]
    migration_events: tuple[MigrationEvent, ...]
    absence_admission_context: TimelineAbsenceAdmissionContext | None
    base: IRStatute
    timeline_breaks: tuple[TimelineBreak, ...]
    temporal_schedule_deltas: tuple[TemporalScheduleDelta, ...]
    findings: tuple[Finding, ...]
    source_xml_provider: Callable[[str], bytes | None]
    required_effect_influence_account: TimelineRequiredEffectInfluenceAccount | None = None
    committed_source_locator_provider: CommittedSourceLocatorProvider | None = None
    spec_version: ProvisionStateSpecVersion = SPEC_VERSION
    _checked_base_overrides: tuple[_CheckedBaseOverride, ...] = ()

    def resolve(
        self,
        *,
        provision: str,
        as_of: str,
        jurisdiction: str = "fi",
        query_type: str = "governing",
        territory: str | None = None,
        include_ir: bool = False,
    ) -> dict[str, Any]:
        """Resolve one provision query from this precompiled statute runtime."""

        if jurisdiction != "fi":
            return unsupported_jurisdiction_payload(
                jurisdiction=jurisdiction,
                statute_id=self.statute_id,
                provision=provision,
                as_of=as_of,
                query_type=query_type,
                spec_version=self.spec_version,
            )
        selection_breaks = ()
        if self._checked_base_overrides and provision_query_diagnostic(as_of=as_of, query_type=query_type) is None:
            selection_breaks = _legacy_base_override_breaks(
                self._checked_base_overrides,
                self.timelines,
                as_of=as_of,
                query_type=query_type,
                territory=territory,
            )
        return build_provision_state_response(
            timelines=self.timelines,
            migration_events=self.migration_events,
            statute_id=self.statute_id,
            jurisdiction=jurisdiction,
            provision=provision,
            as_of=as_of,
            query_type=query_type,
            territory=territory,
            include_ir=include_ir,
            title=self.title,
            base=self.base,
            timeline_breaks=self.timeline_breaks,
            temporal_schedule_deltas=self.temporal_schedule_deltas,
            findings=self.findings,
            source_xml_provider=self.source_xml_provider,
            committed_source_locator_provider=self.committed_source_locator_provider,
            admission_context=self.absence_admission_context,
            required_effect_influence_account=self.required_effect_influence_account,
            spec_version=self.spec_version,
            _selection_breaks=selection_breaks,
        )


def resolve_provision_state(
    *,
    statute_id: str,
    provision: str,
    as_of: str,
    jurisdiction: str = "fi",
    query_type: str = "governing",
    territory: str | None = None,
    include_ir: bool = False,
    status_stream: TextIO | None = None,
    _ordinary_cli_bound_amendment_policy: bool = False,
) -> dict[str, Any]:
    """Resolve one PIT provision state into the stable seam JSON shape."""

    if jurisdiction != "fi":
        return unsupported_jurisdiction_payload(
            jurisdiction=jurisdiction,
            statute_id=statute_id,
            provision=provision,
            as_of=as_of,
            query_type=query_type,
        )
    query_diagnostic = provision_query_diagnostic(as_of=as_of, query_type=query_type)
    if query_diagnostic is not None:
        return invalid_query_payload(
            jurisdiction=jurisdiction,
            statute_id=statute_id,
            provision=provision,
            as_of=as_of,
            query_type=query_type,
            territory=territory,
            diagnostic=query_diagnostic,
        )
    selector_diagnostic = provision_selector_diagnostic(
        jurisdiction=jurisdiction,
        provision=provision,
    )
    if selector_diagnostic is not None:
        return invalid_provision_selector_payload(
            jurisdiction=jurisdiction,
            statute_id=statute_id,
            provision=provision,
            as_of=as_of,
            query_type=query_type,
            territory=territory,
            diagnostic=selector_diagnostic,
        )

    runtime = compile_provision_state_runtime(
        statute_id=statute_id,
        status_stream=status_stream,
        _ordinary_cli_bound_amendment_policy=_ordinary_cli_bound_amendment_policy,
    )
    return runtime.resolve(
        provision=provision,
        as_of=as_of,
        jurisdiction=jurisdiction,
        query_type=query_type,
        territory=territory,
        include_ir=include_ir,
    )


def compile_provision_state_runtime(
    *,
    statute_id: str,
    status_stream: TextIO | None = None,
    checked_transition_history_input: (
        TimelineCheckedTransitionHistoryInputAccount | None
    ) = None,
    _ordinary_cli_bound_amendment_policy: bool = False,
    spec_version: ProvisionStateSpecVersion = SPEC_VERSION,
) -> ProvisionStateRuntime:
    """Replay one FI statute into a reusable provision-state read model."""

    from lawvm.finland.replay_entrypoint import replay_xml
    from lawvm.finland.replay_products import checked_replace_source_locator_provider
    from lawvm.finland.replay_request import ReplayXmlRequest, ReplayXmlSinks, call_replay_xml
    from lawvm.finland.statute_id import engine_statute_id
    from lawvm.timeline_integrity import (
        attach_effective_dates,
        timeline_breaks_from_findings,
    )

    if status_stream is not None:
        print(f"Replaying {statute_id}...", file=status_stream)
    replay_meta: dict[str, Any] = {}
    lo_ops: list[LegalOperation] = []
    master = call_replay_xml(
        replay_xml,
        request=ReplayXmlRequest(
            parent_id=statute_id,
            quiet=True,
            checked_transition_history_input=checked_transition_history_input,
            _ordinary_cli_bound_amendment_policy=_ordinary_cli_bound_amendment_policy,
        ),
        sinks=ReplayXmlSinks(
            replay_meta_out=replay_meta,
            lo_ops_out=lo_ops,
        ),
    )
    # Replay-produced timelines and influence accounts name the engine id
    # (``year/number``). The public runtime may be requested with the canonical
    # ``number/year`` id, so keep the base IR on the same work id the influence
    # account uses; the response selector remains the caller's id.
    base_ir = IRStatute(
        statute_id=engine_statute_id(statute_id),
        title=master.title,
        body=master.ctx.base_ir,
    )
    timeline_breaks = timeline_breaks_from_findings(master.findings or ())
    from lawvm.core.temporal_scheduler import materialize_temporal_write_windows

    scheduled = materialize_temporal_write_windows(
        master.timelines,
        lo_ops,
        timeline_breaks,
        include_identity=spec_version == DRAFT_SPEC_VERSION,
    )
    unresolved_breaks = attach_effective_dates(
        cast(tuple[TimelineBreak, ...], scheduled.unresolved_breaks),
        replay_meta.get("lineage") or (),
        occupancy_date_from_lineage=spec_version == SPEC_VERSION,
    )
    source_xml_provider = _source_xml_provider(
        statute_id=statute_id, timelines=scheduled.timelines,
    )
    absence_admission_context = master.products.absence_admission_context
    return ProvisionStateRuntime(
        statute_id=statute_id,
        title=master.title,
        timelines=scheduled.timelines,
        migration_events=tuple(master.migration_events or ()),
        absence_admission_context=absence_admission_context,
        base=base_ir,
        timeline_breaks=unresolved_breaks,
        temporal_schedule_deltas=scheduled.deltas,
        findings=tuple(getattr(master, "findings", ()) or ()),
        source_xml_provider=source_xml_provider,
        spec_version=spec_version,
        committed_source_locator_provider=checked_replace_source_locator_provider(
            master.products, master.source_read_results,
        ),
        _checked_base_overrides=_checked_base_overrides(master.products, base_ir.statute_id),
        required_effect_influence_account=(
            master.products.required_effect_influence_account
        ),
    )


def _checked_base_overrides(products: "ReplayProducts", work_id: str) -> tuple[_CheckedBaseOverride, ...]:
    """Retain only same-instant precedence actually established by this cut."""
    from lawvm.core.selected_legal_state_cut import (
        FI_SELECTED_CUT_COMMITTED_CONTRIBUTION_OVERRIDES_BASE_V1,
        CandidateDisposition,
        MaterializationCompleted,
        _check_selected_legal_state_admitted,
    )

    outcome = products.selected_legal_state
    if type(outcome) is not MaterializationCompleted:
        return ()
    rule = FI_SELECTED_CUT_COMMITTED_CONTRIBUTION_OVERRIDES_BASE_V1
    loci = tuple(
        locus for locus in outcome.cut.loci
        if any(rule in candidate.reasons for candidate in locus.candidates)
    )
    if not loci:
        return ()
    request = products._selected_legal_state_request
    receiving = products.verified_parent_receiving_subject
    spec = products.materialization_spec
    if (
        request is None or receiving is None or spec is None
        or request.receiving_subject is not receiving
        or request.history is not receiving.compiled
        or request.work_id != work_id or request.instant != spec.as_of
        or _check_selected_legal_state_admitted(request, outcome)
    ):
        return ()
    outputs = {
        row.output_key.key_root: row
        for row in receiving.compiled.finish_bundle.produced_version_population.rows
    }
    overrides = []
    for locus in loci:
        pair = {
            candidate.disposition: outputs[candidate.output_occurrence_id]
            for candidate in locus.candidates if rule in candidate.reasons
        }
        overrides.append(_CheckedBaseOverride(
            contribution=pair[CandidateDisposition.ELIGIBLE_SELECTED],
            superseded=pair[CandidateDisposition.SUPERSEDED_BY_EXPLICIT_RELATION],
        ))
    return tuple(overrides)


def _legacy_base_override_breaks(
    overrides: tuple[_CheckedBaseOverride, ...],
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    *,
    as_of: str,
    query_type: str,
    territory: str | None,
) -> tuple[TimelineBreak, ...]:
    from lawvm.core.timeline_selection import eligible, select_active_version_ex

    breaks = []
    for override in overrides:
        address = override.superseded.address
        superseded = override.superseded.final_version
        contribution = override.contribution.final_version
        timeline = timelines.get(address)
        if (
            timeline is None or not eligible(contribution, as_of, query_type)
            or contribution.content == superseded.content
            or contribution not in timeline.versions
            or select_active_version_ex(timeline, as_of=as_of, query_type=query_type, territory=territory).version
            != superseded
        ):
            continue
        breaks.append(TimelineBreak(
            amendment_id=version_source_grouping_key(contribution),
            diagnostic_code="selection.checked_same_instant_override_unverified",
            scope="address",
            target_address=address,
            target_unit_kind=address.path[-1][0],
            target_section=address.leaf_label(),
            effective=contribution.effective,
            reason="The amendment replaces the original wording at commencement, but this reader selected the original.",
        ))
    return tuple(breaks)


def _source_xml_provider(
    *, statute_id: str, timelines: Mapping[LegalAddress, ProvisionTimeline],
) -> Callable[[str], bytes | None]:
    """Capture this runtime's complete source lookup population, then close it.

    The runtime can outlive its compiling thread and its archive context. Its
    source locator reads either the base or a retained version's source; future
    and nonwinning versions therefore belong to this population too. This is
    source evidence custody, not source-horizon or legal-state admission.
    """
    from lawvm.corpus_store import get_corpus_store
    from lawvm.finland.statute_id import engine_statute_id

    # The corpus is engine-id keyed (``year/number``); the public runtime may be
    # requested with the canonical ordering. Keep both forms in the closed
    # population so a canonical base lookup cannot silently lose its bytes.
    source_ids = {statute_id, engine_statute_id(statute_id)}
    for timeline in timelines.values():
        for version in timeline.versions:
            if version.source is not None and version.source.statute_id:
                source_sid = version.source.statute_id
                source_ids.add(source_sid)
                source_ids.add(engine_statute_id(source_sid))
    corpus = get_corpus_store(readonly=True)
    try:
        sources = MappingProxyType({sid: corpus.read_source(sid) for sid in sorted(source_ids)})
    finally:
        corpus.close()

    def read_source(sid: str) -> bytes | None:
        engine_sid = engine_statute_id(sid)
        if engine_sid in sources:
            return sources[engine_sid]
        if sid not in sources:
            raise ValueError(
                f"source outside runtime population: {sid!r}; "
                "rule_id=provision_state.source_population"
            )
        return sources[sid]

    return read_source
