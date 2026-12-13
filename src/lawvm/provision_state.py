"""Public provision-state seam API."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date
from types import MappingProxyType
from typing import cast, Any, TextIO, TYPE_CHECKING

from lawvm.core.ir import IRStatute, LegalAddress, LegalOperation, ProvisionTimeline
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
    _CheckedBaseOverride,
    _build_provision_state_response,
    _checked_permanent_section_refusal,
    _checked_permanent_section_response,
    _emit_replay_progress,
    _ordinary_checked_section_response,
    _parse_addr,
    build_provision_state_response as build_provision_state_response,
    invalid_query_payload,
    invalid_provision_selector_payload,
    provision_query_diagnostic,
    provision_selector_diagnostic,
    unsupported_jurisdiction_payload,
)
from lawvm.timeline_integrity import TimelineBreak

if TYPE_CHECKING:
    from lawvm.finland.replay_products import ReplayProducts
    from lawvm.finland.fixed_term_expiry import FixedTermExtraction
    from lawvm.finland.replay_request import ReplayXmlRequest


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
        return _build_provision_state_response(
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
            checked_original_fixed_term_expiry=self._original_expiry_for_query(),
            spec_version=self.spec_version,
            _checked_base_overrides=self._checked_base_overrides,
        )

    def _original_expiry_for_query(self) -> "FixedTermExtraction | None":
        return None


@dataclass(frozen=True, slots=True, init=False)
class _ReplayBoundOriginalExpiry:
    """Keep the original expiry within the runtime built from that replay."""

    _read: Callable[[IRStatute, str], "FixedTermExtraction"] = field(
        init=False, repr=False, compare=False,
    )

    def __init__(self) -> None:
        raise TypeError("original expiry must be received from a checked replay")

    @classmethod
    def _receive(
        cls, products: "ReplayProducts", base: IRStatute,
    ) -> "_ReplayBoundOriginalExpiry | None":
        from lawvm.finland.statute_id import engine_statute_id

        extraction = products._checked_original_fixed_term_expiry
        if extraction is None:
            return None
        receipt = products.genesis_base_seed_projection_receipt
        if (
            receipt is None
            or receipt.base_statute_id != base.statute_id
            or extraction.statute_id != base.statute_id
        ):
            raise ValueError("checked original expiry has a different base seed")

        def read(query_base: IRStatute, statute_id: str) -> "FixedTermExtraction":
            if query_base is not base or engine_statute_id(statute_id) != base.statute_id:
                raise ValueError("checked original expiry has a different replay base")
            return extraction

        result = object.__new__(cls)
        object.__setattr__(result, "_read", read)
        return result


@dataclass(frozen=True, slots=True, kw_only=True)
class _ProvisionStateWithOriginalExpiry(ProvisionStateRuntime):
    _original_expiry: _ReplayBoundOriginalExpiry

    def __post_init__(self) -> None:
        if type(self._original_expiry) is not _ReplayBoundOriginalExpiry:
            raise TypeError("provision runtime must retain its checked original expiry")

    def _original_expiry_for_query(self) -> "FixedTermExtraction":
        return self._original_expiry._read(self.base, self.statute_id)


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
    _stock_governing_section: bool = False,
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

    from lawvm.finland.ordinary_repeal_read import OrdinaryRepealRead
    from lawvm.finland.ordinary_repeal_read import PARENT as ORDINARY_REPEAL_PARENT
    from lawvm.finland.statute_id import engine_statute_id

    repeal_read = None
    compatibility_binding = None
    if (
        (_ordinary_cli_bound_amendment_policy or _stock_governing_section)
        and query_type == "governing"
        and territory is None
        and (address := _parse_addr(provision)) is not None
    ):
        work_id = engine_statute_id(statute_id)
        from lawvm.finland.checked_permanent_section_read import (
            CheckedPermanentSectionUnavailable,
            _BoundOutsidePermanentSectionProfile,
            _is_direct_section,
        )
        from lawvm.finland.replay_entrypoint import supports_checked_dated_whole_work
        from lawvm.finland.replay_request import _OrdinaryDatedSectionRead, _StockSectionRead, _covers_fixed_term_section

        if (
            _ordinary_cli_bound_amendment_policy
            and str(address) == provision
            and _OrdinaryDatedSectionRead.covers(work_id, as_of, address)
        ):
            read = _OrdinaryDatedSectionRead(work_id=work_id, instant=as_of, address=address)
            # The exact qualifiers are reached by the caller's own literal id; a
            # spelling that only normalizes to it keeps its parent compatibility route.
            if not read.requires_literal_cli_id or statute_id == work_id:
                return _ordinary_checked_section_response(
                    statute_id=statute_id, provision=provision, read=read,
                    include_ir=include_ir, status_stream=status_stream,
                )

        # The reviewed whole work and repeal have separate policies. The stock
        # reader accepts only exact direct sections outside those policies and
        # the exact fixed-term qualification.
        if (
            _is_direct_section(address) and work_id != ORDINARY_REPEAL_PARENT
            and not supports_checked_dated_whole_work(work_id)
            and (
                _ordinary_cli_bound_amendment_policy
                or (str(address) == provision and not _covers_fixed_term_section(work_id, as_of, address))
            )
        ):
            stock_read = _StockSectionRead(work_id=work_id, instant=as_of, address=address)
            checked = _checked_permanent_section_response(
                statute_id=statute_id, provision=provision, read=stock_read, include_ir=include_ir,
            )
            if not isinstance(checked, _BoundOutsidePermanentSectionProfile):
                return checked
            # Consume the scope decision here, before either compatibility replay
            # or resolution. An equal selector cannot stand in for this attempt.
            if (
                checked.read is not stock_read
                or checked.read.work_id != work_id
                or checked.read.instant != as_of
                or checked.read.address != address
            ):
                return _checked_permanent_section_refusal(
                    statute_id=statute_id, work_id=work_id, provision=provision,
                    address=address, as_of=as_of, include_ir=include_ir,
                    refusal=CheckedPermanentSectionUnavailable("checked_compatibility_request_binding_unavailable"),
                )
            compatibility_binding = checked.binding
        if _ordinary_cli_bound_amendment_policy and not include_ir:
            intent = OrdinaryRepealRead(address, date.fromisoformat(as_of))
            if intent.names_provision(work_id):
                repeal_read = intent
    if repeal_read is not None or compatibility_binding is not None:
        from lawvm.finland.replay_request import ReplayXmlRequest

        # The undated compatibility replay checks the admitted source revision,
        # digest and profiles before building its serving fold.
        runtime = _compile_provision_state_runtime(
            ReplayXmlRequest(
                parent_id=statute_id,
                quiet=True,
                _ordinary_cli_bound_amendment_policy=_ordinary_cli_bound_amendment_policy,
                _ordinary_repeal_read=repeal_read,
                transparent_family_expected_binding=compatibility_binding,
            ),
            status_stream=status_stream,
            spec_version=SPEC_VERSION,
        )
    else:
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

    from lawvm.finland.replay_request import ReplayXmlRequest

    return _compile_provision_state_runtime(
        ReplayXmlRequest(
            parent_id=statute_id,
            quiet=True,
            checked_transition_history_input=checked_transition_history_input,
            _ordinary_cli_bound_amendment_policy=_ordinary_cli_bound_amendment_policy,
        ),
        status_stream=status_stream,
        spec_version=spec_version,
    )


def _compile_provision_state_runtime(
    request: ReplayXmlRequest, *, status_stream: TextIO | None,
    spec_version: ProvisionStateSpecVersion,
) -> ProvisionStateRuntime:

    from lawvm.finland.replay_entrypoint import replay_xml
    from lawvm.finland.replay_products import checked_replace_source_locator_provider
    from lawvm.finland.replay_request import ReplayXmlSinks, call_replay_xml
    from lawvm.finland.statute_id import engine_statute_id
    from lawvm.timeline_integrity import (
        attach_effective_dates,
        timeline_breaks_from_findings,
    )

    statute_id = request.parent_id
    _emit_replay_progress(statute_id, status_stream)
    replay_meta: dict[str, Any] = {}
    lo_ops: list[LegalOperation] = []
    master = call_replay_xml(
        replay_xml,
        request=request,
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
    if request._ordinary_repeal_read is not None:
        from lawvm.finland.ordinary_repeal_read import OrdinaryRepealReadRefusal, require_locator_revisions

        if master.run_account is None:
            raise OrdinaryRepealReadRefusal("missing replay account for 2016/607 §2")
        if master.run_account.subject.replay_mode == "legal_pit":
            require_locator_revisions(source_xml_provider)
    absence_admission_context = master.products.absence_admission_context
    original_expiry = _ReplayBoundOriginalExpiry._receive(master.products, base_ir)
    if original_expiry is None:
        runtime = ProvisionStateRuntime
    else:
        from functools import partial

        runtime = partial(_ProvisionStateWithOriginalExpiry, _original_expiry=original_expiry)
    return runtime(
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
