"""Focused Finland compiled exact-section Replace tests."""

import copy
import dataclasses
import inspect
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from lawvm.core.canonical_intent import IntentKind, NodeTarget
from lawvm.core.effect_lifecycle import EffectLifecycleEvent, EffectRef, EffectRelation
from lawvm.core.expression_account import LanguageTag
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation
from lawvm.core.phase_result import Finding
from lawvm.core.provenance import MigrationEvent
from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
from lawvm.core.semantic_types import FacetKind, IRNodeKind
from lawvm.core.stage_result import StageResult
from lawvm.core.temporal import TemporalEvent
from lawvm.finland import amendment_member_effect as member_effect_owner
from lawvm.finland.amendment_member_effect import (
    FinlandAmendmentMemberDisposition,
    FinlandAmendmentMemberEffect,
    FinlandAmendmentMemberEffectPopulation,
    FinlandMemberEffectCompileInputs,
    FinlandMemberInvalidInputCode,
    FinlandMemberInvalidInputCommitment,
    FinlandMemberInvalidInputKind,
    FinlandMemberPayloadLookupAccount,
    FinlandMemberPayloadLookupAttempt,
    FinlandMemberPayloadLookupFailure,
    FinlandMemberPayloadLookupPhase,
    FinlandMemberPayloadLookupTerminal,
    build_finland_amendment_member_effect_population,
    build_finland_member_payload_lookup_account,
)
from lawvm.finland.amendment_member_effect_check import (
    check_finland_amendment_member_effect_population,
)
from lawvm.finland.corpus import get_corpus
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.johtolause import parse_clause
from lawvm.finland.johtolause.source_expression_population import (
    SourceExpressionScope,
    SourceExpressionScopeKind,
    SourceExpressionSubReference,
    source_expression_member_root,
)
from lawvm.finland.metadata import (
    get_johtolause_from_tree,
    get_johtolause_source_selection,
)
from lawvm.finland.ops import ResolvedOp
from lawvm.finland.process_acquisition import FiSourceWitnessProjection
from lawvm.finland.process_pipeline import process_muutoslaki
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import (
    FinlandCheckedCompiledExactSectionReplace,
    FinlandCompiledExactSectionReplaceHandoffAlreadyConsumed,
    FinlandCompiledExactSectionReplaceHandoffAlreadyRetained,
    FinlandCompiledExactSectionReplaceHandoffAbsent,
    FinlandCompiledExactSectionReplaceHandoffDisagreement,
    FinlandCompiledExactSectionReplaceHandoffSlotReassignment,
    FinlandCompiledExactSectionReplaceUnknownVerificationResult,
    ProcessAmendmentSinks,
    ProcessResultBuilder,
    _CheckedCompiledExactSectionReplaceHandoffState,
)
from lawvm.finland.source_coordinate_provenance import (
    build_finland_source_coordinate_provenance,
)
from lawvm.finland.source_formula_carriage import (
    FinlandSourceFormulaOccurrenceRequest,
    FinlandSourceFormulaOccurrenceResult,
)
from lawvm.finland.source_verb import SourceVerb
from lawvm.finland.source_revision_physical_occurrence import (
    FinlandPhysicalOccurrenceDisposition,
    build_finland_source_formula_occurrence_terminal_account,
)
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.structural_replace_transition import (
    FinlandStructuralReplaceTransitionPopulation,
)
from lawvm.finland.structural_replace_transition_consumer import (
    FinlandStructuralReplaceConsumerAccount,
)
from lawvm.finland.compiled_exact_section_replace import (
    CompiledExactSectionReplace,
    ConservedUpstreamResidual,
    ConservedUpstreamResidualKind,
    FinlandCompiledApplicabilityStatus,
    FinlandCompiledContextualBindingNeed,
    FinlandCompiledExactSectionReplaceAccount,
    FinlandCompiledExactSectionReplaceConstruction,
    FinlandCompiledExactSectionReplaceOccurrence,
    FinlandCompiledExactSectionReplaceSource,
    FinlandCompiledExactSectionReplaceSourceClaims,
    FinlandCompiledLineageStatus,
    FinlandCompiledMemberSourceRelation,
    FinlandCompiledOccurrenceCoverage,
    FinlandCompiledOccurrenceIntrinsicCollision,
    FinlandCompiledSourceTemporalStatus,
    NonPositiveMember,
    _compile_positive_terminal,
    _success_pairs,
    adapt_finland_amendment_member_effect_population,
)
from lawvm.finland.compiled_exact_section_replace_verification import (
    FinlandCompiledExactSectionReplaceDisagreementCode,
    FinlandCompiledExactSectionReplaceVerificationAgreement,
    FinlandCompiledExactSectionReplaceVerificationDisagreement,
    verify_finland_compiled_exact_section_replace,
)
from tests.test_fi_compiled_exact_section_replace_determinism import (
    _synthetic_population,
)


def _farchive_available() -> bool:
    configured = os.environ.get("LAWVM_FARCHIVE_DB")
    candidate = (
        Path(configured)
        if configured
        else Path(os.environ.get("LAWVM_CANONICAL_DATA_ROOT", ""), "data/finlex.farchive")
        if os.environ.get("LAWVM_CANONICAL_DATA_ROOT")
        else Path("data/finlex.farchive")
    )
    if not candidate.is_file() or candidate.stat().st_size < 128:
        return False
    try:
        with sqlite3.connect(f"file:{candidate}?mode=ro", uri=True) as connection:
            connection.execute("select name from sqlite_master limit 1").fetchone()
    except sqlite3.Error:
        return False
    return True


def _request() -> FinlandSourceFormulaOccurrenceRequest:
    return FinlandSourceFormulaOccurrenceRequest.exact_2026_87_to_2023_127()


@dataclasses.dataclass(frozen=True, slots=True)
class _ProcessRouteSurface:
    """Incumbent process outputs that the private checked rail cannot change."""

    canonical_stages: tuple[StageResult[list[ResolvedOp]], ...]
    legal_operations: tuple[LegalOperation, ...]
    transition_populations: tuple[FinlandStructuralReplaceTransitionPopulation, ...]
    transition_consumers: tuple[FinlandStructuralReplaceConsumerAccount, ...]
    state_root: str
    state_revision: int
    findings: tuple[Finding, ...]
    temporal_events: tuple[TemporalEvent, ...]
    migration_events: tuple[MigrationEvent, ...]
    source_effects: tuple[EffectRef, ...]
    effect_relations: tuple[EffectRelation, ...]
    effect_lifecycle_events: tuple[EffectLifecycleEvent, ...]


@dataclasses.dataclass(frozen=True, slots=True)
class _ProcessRouteFailureSurface:
    """Visible prefix-state when the incumbent direct consumer refuses."""

    canonical_stages: tuple[StageResult[list[ResolvedOp]], ...]
    legal_operations: tuple[LegalOperation, ...]
    transition_populations: tuple[FinlandStructuralReplaceTransitionPopulation, ...]
    initial_state_root: str
    final_state_root: str
    state_revision: int
    exception_type: type[Exception]
    exception_detail: str


def _run_process_route(
    *,
    amendment_id: str,
    parent_id: str,
    request: FinlandSourceFormulaOccurrenceRequest | None,
    member_sink_present: bool,
    source_witness_projections_out: list[FiSourceWitnessProjection] | None = None,
) -> tuple[_ProcessRouteSurface, tuple[FinlandAmendmentMemberEffectPopulation, ...]]:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    corpus = get_corpus()
    parent_xml = corpus.read_source(parent_id)
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    formula_rows: list[FinlandSourceFormulaOccurrenceResult] = []
    canonical_stages: list[StageResult[list[ResolvedOp]]] = []
    legal_operations: list[LegalOperation] = []
    member_populations: list[FinlandAmendmentMemberEffectPopulation] | None = (
        [] if member_sink_present else None
    )
    transition_populations: list[FinlandStructuralReplaceTransitionPopulation] = []
    transition_consumers: list[FinlandStructuralReplaceConsumerAccount] = []
    result = process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id=amendment_id,
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id=parent_id,
            corpus=corpus,
            source_formula_occurrence_request=request,
        ),
        ProcessAmendmentSinks(
            source_formula_occurrence_results_out=(
                formula_rows if request is not None else None
            ),
            canonical_op_stages=canonical_stages,
            lo_ops_out=legal_operations,
            member_effect_populations_out=member_populations,
            structural_replace_transition_populations_out=transition_populations,
            structural_replace_consumer_accounts_out=transition_consumers,
            source_witness_projections_out=source_witness_projections_out,
        ),
    )
    if request is not None:
        assert len(formula_rows) == 1
    state_root = ImmutableIRStateSnapshot(
        exclusively_owned_root=result.output.ir
    ).snapshot_root
    return (
        _ProcessRouteSurface(
            canonical_stages=tuple(canonical_stages),
            legal_operations=tuple(legal_operations),
            transition_populations=tuple(transition_populations),
            transition_consumers=tuple(transition_consumers),
            state_root=state_root,
            state_revision=result.output.revision,
            findings=result.findings(),
            temporal_events=result.temporal_events,
            migration_events=result.migration_events,
            source_effects=result.source_effects,
            effect_relations=result.effect_relations,
            effect_lifecycle_events=result.effect_lifecycle_events,
        ),
        tuple(member_populations or ()),
    )


def _run_failing_primary_route() -> _ProcessRouteFailureSurface:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    state = ReplayState(ir=copy.deepcopy(context.base_ir))
    initial_state_root = ImmutableIRStateSnapshot(
        exclusively_owned_root=state.ir
    ).snapshot_root
    formula_rows: list[FinlandSourceFormulaOccurrenceResult] = []
    canonical_stages: list[StageResult[list[ResolvedOp]]] = []
    legal_operations: list[LegalOperation] = []
    transition_populations: list[FinlandStructuralReplaceTransitionPopulation] = []
    try:
        process_muutoslaki(
            ProcessAmendmentRequest(
                amendment_id="2026/87",
                state=state,
                ctx=context,
                replay_mode="legal_pit",
                parent_id="2023/127",
                corpus=corpus,
                source_formula_occurrence_request=_request(),
            ),
            ProcessAmendmentSinks(
                source_formula_occurrence_results_out=formula_rows,
                canonical_op_stages=canonical_stages,
                lo_ops_out=legal_operations,
                structural_replace_transition_populations_out=transition_populations,
            ),
        )
    except ValueError as error:
        assert len(formula_rows) == 1
        assert "consumer refuses residual sealed terminals" in str(error)
        final_state_root = ImmutableIRStateSnapshot(
            exclusively_owned_root=state.ir
        ).snapshot_root
        assert final_state_root == initial_state_root
        assert state.revision == 0
        return _ProcessRouteFailureSurface(
            canonical_stages=tuple(canonical_stages),
            legal_operations=tuple(legal_operations),
            transition_populations=tuple(transition_populations),
            initial_state_root=initial_state_root,
            final_state_root=final_state_root,
            state_revision=state.revision,
            exception_type=type(error),
            exception_detail=str(error),
        )
    raise AssertionError("incumbent residual transition consumer must refuse")


def _run_before_and_after_checked_route(
    monkeypatch: pytest.MonkeyPatch,
    *,
    amendment_id: str,
    parent_id: str,
    request: FinlandSourceFormulaOccurrenceRequest,
) -> tuple[_ProcessRouteSurface, _ProcessRouteSurface]:
    import lawvm.finland.process_pipeline as process_pipeline

    installer = process_pipeline._retain_checked_compiled_exact_section_replace
    monkeypatch.setattr(
        process_pipeline,
        "_retain_checked_compiled_exact_section_replace",
        lambda **_kwargs: None,
    )
    before, _ = _run_process_route(
        amendment_id=amendment_id,
        parent_id=parent_id,
        request=request,
        member_sink_present=False,
    )
    monkeypatch.setattr(
        process_pipeline,
        "_retain_checked_compiled_exact_section_replace",
        installer,
    )
    after, _ = _run_process_route(
        amendment_id=amendment_id,
        parent_id=parent_id,
        request=request,
        member_sink_present=False,
    )
    return before, after


def test_process_route_constructs_checks_and_carries_one_exact_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Production liveness covers construction, checking, and owned carriage."""

    import lawvm.finland.process_pipeline as process_pipeline

    assert (
        "checked_compiled_exact_section_replace"
        not in inspect.signature(ProcessResultBuilder).parameters
    )
    constructed: list[FinlandCompiledExactSectionReplaceAccount] = []
    checked: list[FinlandCompiledExactSectionReplaceVerificationAgreement] = []
    retain_inputs: list[FinlandCheckedCompiledExactSectionReplace] = []
    retaining_builders: list[ProcessResultBuilder] = []
    original_adapter = process_pipeline.adapt_finland_amendment_member_effect_population
    original_checker = process_pipeline.verify_finland_compiled_exact_section_replace
    original_retain = ProcessResultBuilder.retain_checked_compiled_exact_section_replace

    def recording_adapter(
        *,
        checked_population: FinlandAmendmentMemberEffectPopulation,
    ) -> FinlandCompiledExactSectionReplaceAccount:
        account = original_adapter(checked_population=checked_population)
        constructed.append(account)
        return account

    def recording_checker(
        *,
        checked_population: FinlandAmendmentMemberEffectPopulation,
        product: FinlandCompiledExactSectionReplaceAccount,
    ) -> (
        FinlandCompiledExactSectionReplaceVerificationAgreement
        | FinlandCompiledExactSectionReplaceVerificationDisagreement
    ):
        result = original_checker(
            checked_population=checked_population,
            product=product,
        )
        assert type(result) is FinlandCompiledExactSectionReplaceVerificationAgreement
        checked.append(result)
        return result

    def recording_retain(
        self: ProcessResultBuilder,
        checked_result: FinlandCheckedCompiledExactSectionReplace,
    ) -> None:
        original_retain(self, checked_result)
        retain_inputs.append(checked_result)
        retaining_builders.append(self)

    monkeypatch.setattr(
        process_pipeline,
        "adapt_finland_amendment_member_effect_population",
        recording_adapter,
    )
    monkeypatch.setattr(
        process_pipeline,
        "verify_finland_compiled_exact_section_replace",
        recording_checker,
    )
    monkeypatch.setattr(
        ProcessResultBuilder,
        "retain_checked_compiled_exact_section_replace",
        recording_retain,
    )
    surface, member_sink = _run_process_route(
        amendment_id="2026/87",
        parent_id="2023/127",
        request=_request(),
        member_sink_present=False,
    )

    assert member_sink == ()
    assert len(constructed) == len(checked) == len(retain_inputs) == 1
    assert len(retaining_builders) == 1
    assert "checked_compiled_exact_section_replace" not in vars(ProcessResultBuilder)
    carried = retaining_builders[0]._consume_checked_compiled_exact_section_replace()
    assert type(carried) is FinlandCheckedCompiledExactSectionReplace
    assert carried is retain_inputs[0]
    assert carried.account is constructed[0]
    assert carried.agreement is checked[0]
    assert carried.agreement.checked_population_root == (
        carried.account.source_population.population_root
    )
    assert len(surface.transition_populations) == 1
    assert len(surface.transition_consumers) == 1


def test_checked_handoff_consume_once_diagnostics_are_distinct() -> None:
    population = _all_unavailable_population()
    product = adapt_finland_amendment_member_effect_population(
        checked_population=population
    )
    verification = verify_finland_compiled_exact_section_replace(
        checked_population=population,
        product=product,
    )
    assert type(verification) is FinlandCompiledExactSectionReplaceVerificationAgreement
    checked = FinlandCheckedCompiledExactSectionReplace(
        account=product,
        agreement=verification,
    )
    builder = object.__new__(ProcessResultBuilder)
    object.__setattr__(
        builder,
        "_checked_compiled_exact_section_replace_state",
        _CheckedCompiledExactSectionReplaceHandoffState.EMPTY,
    )

    with pytest.raises(FinlandCompiledExactSectionReplaceHandoffAbsent):
        builder._consume_checked_compiled_exact_section_replace()
    builder.retain_checked_compiled_exact_section_replace(checked)
    with pytest.raises(FinlandCompiledExactSectionReplaceHandoffSlotReassignment):
        builder._checked_compiled_exact_section_replace_state = (
            _CheckedCompiledExactSectionReplaceHandoffState.EMPTY
        )
    with pytest.raises(FinlandCompiledExactSectionReplaceHandoffSlotReassignment):
        del builder._checked_compiled_exact_section_replace
    with pytest.raises(FinlandCompiledExactSectionReplaceHandoffSlotReassignment):
        del builder._checked_compiled_exact_section_replace_state
    with pytest.raises(FinlandCompiledExactSectionReplaceHandoffAlreadyRetained):
        builder.retain_checked_compiled_exact_section_replace(checked)
    with pytest.raises(FinlandCompiledExactSectionReplaceHandoffSlotReassignment):
        builder._checked_compiled_exact_section_replace = checked
    assert builder._consume_checked_compiled_exact_section_replace() is checked
    with pytest.raises(FinlandCompiledExactSectionReplaceHandoffAlreadyConsumed):
        builder._consume_checked_compiled_exact_section_replace()
    with pytest.raises(FinlandCompiledExactSectionReplaceHandoffSlotReassignment):
        builder._checked_compiled_exact_section_replace = checked
    with pytest.raises(FinlandCompiledExactSectionReplaceHandoffSlotReassignment):
        builder._checked_compiled_exact_section_replace_state = (
            _CheckedCompiledExactSectionReplaceHandoffState.EMPTY
        )
    with pytest.raises(FinlandCompiledExactSectionReplaceHandoffAlreadyRetained):
        builder.retain_checked_compiled_exact_section_replace(checked)


def test_primary_route_is_output_identical_and_sink_independent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[FinlandCheckedCompiledExactSectionReplace] = []
    original_retain = ProcessResultBuilder.retain_checked_compiled_exact_section_replace

    def recording_retain(
        self: ProcessResultBuilder,
        checked_result: FinlandCheckedCompiledExactSectionReplace,
    ) -> None:
        captured.append(checked_result)
        original_retain(self, checked_result)

    monkeypatch.setattr(
        ProcessResultBuilder,
        "retain_checked_compiled_exact_section_replace",
        recording_retain,
    )
    before, after = _run_before_and_after_checked_route(
        monkeypatch,
        amendment_id="2026/87",
        parent_id="2023/127",
        request=_request(),
    )
    with_sink, observed_members = _run_process_route(
        amendment_id="2026/87",
        parent_id="2023/127",
        request=_request(),
        member_sink_present=True,
    )

    assert before == after == with_sink
    assert len(observed_members) == 1
    assert len(captured) == 2
    assert captured[0] == captured[1]
    assert captured[0].agreement.positive_terminal_total == 2
    assert captured[0].agreement.non_positive_terminal_total == 0


def test_replication_route_is_output_identical(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
        affecting_work_id="2026/100",
        affected_work_id="2024/716",
        labels=("1",),
    )
    before, after = _run_before_and_after_checked_route(
        monkeypatch,
        amendment_id="2026/100",
        parent_id="2024/716",
        request=request,
    )
    assert before == after


def test_observer_failure_non_positive_route_is_output_identical(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.finland.process_pipeline as process_pipeline

    def fail_population_builder(**_kwargs):
        raise RuntimeError("synthetic member-effect observer failure")

    monkeypatch.setattr(
        member_effect_owner,
        "build_finland_amendment_member_effect_population",
        fail_population_builder,
    )
    captured: list[FinlandCheckedCompiledExactSectionReplace] = []
    original_retain = ProcessResultBuilder.retain_checked_compiled_exact_section_replace

    def recording_retain(
        self: ProcessResultBuilder,
        checked_result: FinlandCheckedCompiledExactSectionReplace,
    ) -> None:
        captured.append(checked_result)
        original_retain(self, checked_result)

    monkeypatch.setattr(
        ProcessResultBuilder,
        "retain_checked_compiled_exact_section_replace",
        recording_retain,
    )
    installer = process_pipeline._retain_checked_compiled_exact_section_replace
    monkeypatch.setattr(
        process_pipeline,
        "_retain_checked_compiled_exact_section_replace",
        lambda **_kwargs: None,
    )
    before = _run_failing_primary_route()
    monkeypatch.setattr(
        process_pipeline,
        "_retain_checked_compiled_exact_section_replace",
        installer,
    )
    after = _run_failing_primary_route()

    assert before == after
    assert len(captured) == 1
    assert captured[0].agreement.positive_terminal_total == 0
    assert captured[0].agreement.non_positive_terminal_total == 2


def test_mixed_terminal_route_is_output_identical(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.finland.process_pipeline as process_pipeline
    from lawvm.finland.source_model import AmendmentSourceModel

    original_binding = AmendmentSourceModel.payload_realization_binding

    def fail_second_binding(self, *args, **kwargs):
        if args[1] == "4":
            raise RuntimeError("synthetic second-member binding failure")
        return original_binding(self, *args, **kwargs)

    monkeypatch.setattr(
        AmendmentSourceModel,
        "payload_realization_binding",
        fail_second_binding,
    )
    captured: list[FinlandCheckedCompiledExactSectionReplace] = []
    original_retain = ProcessResultBuilder.retain_checked_compiled_exact_section_replace

    def recording_retain(
        self: ProcessResultBuilder,
        checked_result: FinlandCheckedCompiledExactSectionReplace,
    ) -> None:
        captured.append(checked_result)
        original_retain(self, checked_result)

    monkeypatch.setattr(
        ProcessResultBuilder,
        "retain_checked_compiled_exact_section_replace",
        recording_retain,
    )
    installer = process_pipeline._retain_checked_compiled_exact_section_replace
    monkeypatch.setattr(
        process_pipeline,
        "_retain_checked_compiled_exact_section_replace",
        lambda **_kwargs: None,
    )
    before = _run_failing_primary_route()
    monkeypatch.setattr(
        process_pipeline,
        "_retain_checked_compiled_exact_section_replace",
        installer,
    )
    after = _run_failing_primary_route()

    assert before == after
    assert len(captured) == 1
    assert captured[0].agreement.positive_terminal_total == 1
    assert captured[0].agreement.non_positive_terminal_total == 1


def test_near_miss_route_does_not_construct_or_carry_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.finland.process_pipeline as process_pipeline

    calls: list[FinlandAmendmentMemberEffectPopulation] = []
    original_installer = process_pipeline._retain_checked_compiled_exact_section_replace

    def recording_installer(
        *,
        population: FinlandAmendmentMemberEffectPopulation,
        result_builder: ProcessResultBuilder,
    ) -> None:
        calls.append(population)
        original_installer(population=population, result_builder=result_builder)

    monkeypatch.setattr(
        process_pipeline,
        "_retain_checked_compiled_exact_section_replace",
        recording_installer,
    )
    first, _ = _run_process_route(
        amendment_id="2026/100",
        parent_id="2024/716",
        request=_request(),
        member_sink_present=False,
    )
    second, _ = _run_process_route(
        amendment_id="2026/100",
        parent_id="2024/716",
        request=_request(),
        member_sink_present=True,
    )

    assert first == second
    assert calls == []


def test_unrelated_process_activity_cannot_change_checked_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[FinlandCheckedCompiledExactSectionReplace] = []
    original_retain = ProcessResultBuilder.retain_checked_compiled_exact_section_replace

    def recording_retain(
        self: ProcessResultBuilder,
        checked_result: FinlandCheckedCompiledExactSectionReplace,
    ) -> None:
        captured.append(checked_result)
        original_retain(self, checked_result)

    monkeypatch.setattr(
        ProcessResultBuilder,
        "retain_checked_compiled_exact_section_replace",
        recording_retain,
    )
    _run_process_route(
        amendment_id="2026/87",
        parent_id="2023/127",
        request=_request(),
        member_sink_present=False,
    )
    _run_process_route(
        amendment_id="2026/87",
        parent_id="2023/127",
        request=None,
        member_sink_present=False,
    )
    _run_process_route(
        amendment_id="2026/87",
        parent_id="2023/127",
        request=_request(),
        member_sink_present=False,
    )

    assert len(captured) == 2
    assert captured[0] == captured[1]


@pytest.mark.parametrize(
    ("checker_result", "expected_exception"),
    (
        (
            FinlandCompiledExactSectionReplaceVerificationDisagreement(
                code=FinlandCompiledExactSectionReplaceDisagreementCode.ROOT_MISMATCH,
                path="product.account_root",
                detail="synthetic disagreement",
            ),
            FinlandCompiledExactSectionReplaceHandoffDisagreement,
        ),
        (None, FinlandCompiledExactSectionReplaceUnknownVerificationResult),
    ),
)
def test_non_agreement_is_loud_non_retaining_and_pre_execution(
    monkeypatch: pytest.MonkeyPatch,
    checker_result,
    expected_exception: type[Exception],
) -> None:
    import lawvm.finland.process_pipeline as process_pipeline
    import lawvm.finland.structural_replace_transition as transition

    retained: list[FinlandCheckedCompiledExactSectionReplace] = []
    sealed: list[FinlandAmendmentMemberEffectPopulation] = []
    original_retain = ProcessResultBuilder.retain_checked_compiled_exact_section_replace

    def recording_retain(
        self: ProcessResultBuilder,
        checked_result: FinlandCheckedCompiledExactSectionReplace,
    ) -> None:
        retained.append(checked_result)
        original_retain(self, checked_result)

    def forbidden_seal(*_args, **_kwargs):
        sealed.append(_kwargs["member_effect_population"])
        raise AssertionError("transition seal must remain unreachable")

    monkeypatch.setattr(
        process_pipeline,
        "verify_finland_compiled_exact_section_replace",
        lambda **_kwargs: checker_result,
    )
    monkeypatch.setattr(
        ProcessResultBuilder,
        "retain_checked_compiled_exact_section_replace",
        recording_retain,
    )
    monkeypatch.setattr(
        transition,
        "seal_finland_structural_replace_transition_population",
        forbidden_seal,
    )

    with pytest.raises(expected_exception):
        _run_process_route(
            amendment_id="2026/87",
            parent_id="2023/127",
            request=_request(),
            member_sink_present=True,
        )
    assert retained == []
    assert sealed == []


def _real_components():
    """Return the checked source components used by the existing FI route."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    import lxml.etree as etree

    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    amendment_xml = corpus.read_source("2026/87")
    assert parent_xml is not None
    assert amendment_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    formula_rows = []
    projections: list[FiSourceWitnessProjection] = []
    process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id="2023/127",
            corpus=corpus,
            source_formula_occurrence_request=_request(),
        ),
        ProcessAmendmentSinks(
            source_formula_occurrence_results_out=formula_rows,
            source_witness_projections_out=projections,
        ),
    )
    assert len(formula_rows) == 1
    assert formula_rows[0].account.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED
    assert projections and projections[0].record is not None

    tree = etree.fromstring(amendment_xml)
    parsed = parse_clause(
        get_johtolause_from_tree(tree),
        statute_id="2026/87",
        source_expression_request=_request().source_expression_request,
    )
    assert parsed.source_expression_population is not None
    assert parsed.parser_evidence is not None
    coordinate = build_finland_source_coordinate_provenance(
        raw_bytes=amendment_xml,
        statute_id="2026/87",
        source_witness=projections[0].record,
        selection=get_johtolause_source_selection(amendment_xml),
        parser_evidence=parsed.parser_evidence,
        source_expression_population=parsed.source_expression_population,
    )
    from lawvm.finland.source_model import AmendmentSourceModel

    source_model = AmendmentSourceModel.from_tree(
        tree,
        source_ref="2026/87",
        source_bytes=amendment_xml,
        payload_tree=etree.fromstring(amendment_xml),
        payload_source_bytes=amendment_xml,
        payload_language=LanguageTag(value="sv"),
    )
    account = formula_rows[0].account
    lookup_account = build_finland_member_payload_lookup_account(
        member_effect_inputs=FinlandMemberEffectCompileInputs(
            request=_request(),
            formula_account=account,
            source_expression_population=parsed.source_expression_population,
            coordinate_observation=coordinate,
        ),
        source_model=source_model,
    )
    population = build_finland_amendment_member_effect_population(
        request=_request(),
        formula_account=account,
        source_expression_population=parsed.source_expression_population,
        coordinate_observation=coordinate,
        payload_lookup_account=lookup_account,
    )
    check_finland_amendment_member_effect_population(population)
    return account, parsed.source_expression_population, coordinate, lookup_account, population


@pytest.fixture(scope="module")
def real_population() -> FinlandAmendmentMemberEffectPopulation:
    """Use the existing process sink for the primary 2026/87 witness."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    amendment_xml = corpus.read_source("2026/87")
    assert parent_xml is not None
    assert amendment_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    formula_rows = []
    populations: list[FinlandAmendmentMemberEffectPopulation] = []
    process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id="2023/127",
            corpus=corpus,
            source_formula_occurrence_request=_request(),
        ),
        ProcessAmendmentSinks(
            source_formula_occurrence_results_out=formula_rows,
            member_effect_populations_out=populations,
        ),
    )
    assert len(formula_rows) == 1
    assert len(populations) == 1
    population = populations[0]
    check_finland_amendment_member_effect_population(population)
    return population


def _all_unavailable_population() -> FinlandAmendmentMemberEffectPopulation:
    request = _request()
    formula_account = build_finland_source_formula_occurrence_terminal_account(
        disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD,
        detail="synthetic formula account is unavailable",
    )
    population = build_finland_amendment_member_effect_population(
        request=request,
        formula_account=formula_account,
        source_expression_population=None,
        coordinate_observation=None,
    )
    check_finland_amendment_member_effect_population(population)
    return population


def _binding_failure_attempt(attempt):
    return dataclasses.replace(
        attempt,
        payload_binding_observation=None,
        detached_payload=None,
        payload_value_root=None,
        failure=FinlandMemberPayloadLookupFailure(
            phase=FinlandMemberPayloadLookupPhase.BINDING,
            exception_type="SyntheticBindingFailure",
            detail="synthetic binding refusal remains a typed residual",
        ),
        terminal=FinlandMemberPayloadLookupTerminal.BINDING_FAILURE,
    )


def _excess_attempt(attempt, *, order: int):
    assert attempt.member_reference is not None
    return dataclasses.replace(
        attempt,
        source_order=order,
        member_reference=dataclasses.replace(attempt.member_reference, source_order=order),
        terminal=FinlandMemberPayloadLookupTerminal.EXCESS,
        detached_payload=None,
        payload_value_root=None,
        failure=FinlandMemberPayloadLookupFailure(
            phase=FinlandMemberPayloadLookupPhase.PAYLOAD_LOOKUP,
            exception_type="SyntheticExcessLookup",
            detail="synthetic excess lookup remains an account residual",
        ),
    )


def test_primary_process_sink_adapts_every_member_to_one_terminal(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    account = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    )
    assert tuple(member.label for member in real_population.members) == ("3", "4")
    assert len(account.member_terminals) == len(real_population.members) == 2
    assert all(type(terminal) is CompiledExactSectionReplace for terminal in account.member_terminals)
    assert account.upstream_residuals == ()
    assert account.coverage == FinlandCompiledOccurrenceCoverage(
        input_member_total=2,
        member_terminal_total=2,
        positive_terminal_total=2,
        non_positive_terminal_total=0,
        upstream_residual_input_total=0,
        upstream_residual_terminal_total=0,
        output_terminal_total=2,
    )
    first_terminal = account.member_terminals[0]
    assert type(first_terminal) is CompiledExactSectionReplace
    occurrence = first_terminal.occurrence
    roots = {
        occurrence.occurrence_id,
        occurrence.construction.replace_action_root,
        account.successful_population_root,
        account.account_root,
    }
    assert len(roots) == 4
    assert all(root.startswith("sha256:") for root in roots)


def test_primary_source_member_payload_action_and_claim_joins_are_exact(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    account = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    )
    for terminal, member, attempt in zip(
        account.member_terminals,
        real_population.members,
        real_population.payload_lookup_account.attempts,
        strict=True,
    ):
        assert type(terminal) is CompiledExactSectionReplace
        occurrence = terminal.occurrence
        construction = occurrence.construction
        source = occurrence.source
        assert terminal.source_relation.member_effect is member
        assert terminal.source_relation.lookup_attempt is attempt
        assert source.request is real_population.request
        assert source.formula_account is real_population.formula_account
        assert source.member is member.member_reference
        assert source.coordinate is member.coordinate_member
        assert source.payload_binding_observation is member.payload_binding_observation
        assert construction.affected_work_id == real_population.request.affected_work_id
        assert construction.payload is member.payload
        assert construction.payload_value_root == member.payload_value_root
        assert construction.replace_value is member.replace_intent
        assert construction.replace_value.kind is IntentKind.REPLACE
        assert type(construction.replace_value.target) is NodeTarget
        assert construction.replace_value.target.address == LegalAddress(path=(("section", member.label),))
        assert construction.replace_action_root == member.replace_action_root
        assert source.payload_binding_observation.binding.legal_target == (construction.replace_value.target.address)
        assert occurrence.source_claims == FinlandCompiledExactSectionReplaceSourceClaims(
            temporal=FinlandCompiledSourceTemporalStatus.NOT_COMPUTED,
            applicability=FinlandCompiledApplicabilityStatus.NOT_COMPUTED,
            lineage=FinlandCompiledLineageStatus.NOT_ASSERTED,
            contextual_binding_need=FinlandCompiledContextualBindingNeed.NOT_REQUIRED,
        )
        assert real_population.authorizes_mutation is False
        assert not hasattr(occurrence, "authorizes_mutation")


def test_all_unavailable_population_is_total_non_positive_account() -> None:
    account = adapt_finland_amendment_member_effect_population(
        checked_population=_all_unavailable_population(),
    )
    assert len(account.member_terminals) == 2
    assert all(type(terminal) is NonPositiveMember for terminal in account.member_terminals)
    dispositions: list[FinlandAmendmentMemberDisposition] = []
    for terminal in account.member_terminals:
        assert type(terminal) is NonPositiveMember
        dispositions.append(terminal.disposition)
    assert dispositions == [
        FinlandAmendmentMemberDisposition.UNAVAILABLE,
        FinlandAmendmentMemberDisposition.UNAVAILABLE,
    ]
    assert account.coverage.positive_terminal_total == 0
    assert account.coverage.non_positive_terminal_total == 2
    assert account.coverage.output_terminal_total == 2
    assert account.successful_population_root.startswith("sha256:")
    assert all(
        not hasattr(terminal, "occurrence")
        for terminal in account.member_terminals
        if type(terminal) is NonPositiveMember
    )


def test_mixed_positive_and_binding_failure_conserves_both_member_terminals() -> None:
    formula_account, source_population, coordinate, lookup_account, _population = _real_components()
    mixed_lookup = FinlandMemberPayloadLookupAccount(
        expected_count=2,
        supplied_count=2,
        missing_count=0,
        attempts=(lookup_account.attempts[0], _binding_failure_attempt(lookup_account.attempts[1])),
    )
    mixed = build_finland_amendment_member_effect_population(
        request=_request(),
        formula_account=formula_account,
        source_expression_population=source_population,
        coordinate_observation=coordinate,
        payload_lookup_account=mixed_lookup,
    )
    check_finland_amendment_member_effect_population(mixed)
    account = adapt_finland_amendment_member_effect_population(checked_population=mixed)
    assert [type(terminal) for terminal in account.member_terminals] == [
        CompiledExactSectionReplace,
        NonPositiveMember,
    ]
    positive_terminal, non_positive_terminal = account.member_terminals
    assert type(positive_terminal) is CompiledExactSectionReplace
    assert type(non_positive_terminal) is NonPositiveMember
    assert non_positive_terminal.disposition is FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_BINDING_UNAVAILABLE
    assert account.coverage.positive_terminal_total == 1
    assert account.coverage.non_positive_terminal_total == 1
    assert account.coverage.output_terminal_total == 2
    assert positive_terminal.occurrence is not None


def test_excess_lookup_attempt_is_one_account_residual_and_no_occurrence() -> None:
    population = _synthetic_population(labels=("7", "8"), with_excess=True)
    check_finland_amendment_member_effect_population(population)
    account = adapt_finland_amendment_member_effect_population(checked_population=population)
    _assert_complete_non_positive_account(
        account=account,
        population=population,
        expected_dispositions=(
            FinlandAmendmentMemberDisposition.CONTRADICTION,
            FinlandAmendmentMemberDisposition.CONTRADICTION,
        ),
        upstream_residual_total=1,
    )
    assert len(account.upstream_residuals) == 1
    residual = account.upstream_residuals[0]
    assert type(residual) is ConservedUpstreamResidual
    assert residual.residual_kind is ConservedUpstreamResidualKind.EXCESS_LOOKUP_ATTEMPT
    assert residual.excess_lookup_attempt is population.payload_lookup_account.attempts[2]
    assert residual.invalid_input_commitment is None
    assert account.coverage.upstream_residual_input_total == 1
    assert account.coverage.upstream_residual_terminal_total == 1
    assert account.coverage.output_terminal_total == 3


def test_builder_integrity_residualization_precedes_excess_selection() -> None:
    baseline = _synthetic_population(labels=("7", "8"))
    formula_account = baseline.formula_account
    assert formula_account is not None
    parsed = parse_clause(
        "muutetaan asetuksen (11/2098) 7 ja 8 § seuraavasti:",
        statute_id=baseline.request.affecting_work_id,
        source_expression_request=baseline.request.source_expression_request,
    )
    source_population = parsed.source_expression_population
    assert source_population is not None
    observed_attempts = baseline.payload_lookup_account.attempts
    lookup_account = FinlandMemberPayloadLookupAccount(
        expected_count=2,
        supplied_count=3,
        missing_count=0,
        attempts=(
            *observed_attempts,
            _excess_attempt(observed_attempts[0], order=2),
        ),
    )
    assert tuple(attempt.terminal for attempt in lookup_account.attempts) == (
        FinlandMemberPayloadLookupTerminal.OBSERVED,
        FinlandMemberPayloadLookupTerminal.OBSERVED,
        FinlandMemberPayloadLookupTerminal.EXCESS,
    )

    population = build_finland_amendment_member_effect_population(
        request=baseline.request,
        formula_account=formula_account,
        source_expression_population=source_population,
        coordinate_observation=None,
        payload_lookup_account=lookup_account,
    )
    assert tuple(attempt.terminal for attempt in population.payload_lookup_account.attempts) == (
        FinlandMemberPayloadLookupTerminal.OBSERVATION_FAILURE,
        FinlandMemberPayloadLookupTerminal.OBSERVATION_FAILURE,
        FinlandMemberPayloadLookupTerminal.EXCESS,
    )
    for attempt in population.payload_lookup_account.attempts[:2]:
        assert attempt.failure is not None
        assert attempt.failure.exception_type == "SourceAccountIntegrity"
    check_finland_amendment_member_effect_population(population)

    account = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )
    _assert_complete_non_positive_account(
        account=account,
        population=population,
        expected_dispositions=(
            FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY,
            FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY,
        ),
        upstream_residual_total=1,
    )
    for terminal, member, attempt in zip(
        account.member_terminals,
        population.members,
        population.payload_lookup_account.attempts[:2],
        strict=True,
    ):
        assert type(terminal) is NonPositiveMember
        assert terminal.source_relation.member_effect is member
        assert terminal.source_relation.lookup_attempt is attempt
    residual = account.upstream_residuals[0]
    assert residual.residual_kind is ConservedUpstreamResidualKind.EXCESS_LOOKUP_ATTEMPT
    assert residual.excess_lookup_attempt is population.payload_lookup_account.attempts[2]


def test_non_verified_formula_precedes_excess_selection() -> None:
    baseline = _synthetic_population(labels=("7", "8"))
    formula_account = baseline.formula_account
    assert formula_account is not None
    occurrence = formula_account.occurrence
    assert occurrence is not None
    parsed = parse_clause(
        "muutetaan asetuksen (11/2098) 7 ja 8 § seuraavasti:",
        statute_id=baseline.request.affecting_work_id,
        source_expression_request=baseline.request.source_expression_request,
    )
    source_population = parsed.source_expression_population
    assert source_population is not None
    unverified_formula_account = dataclasses.replace(
        formula_account,
        occurrence=dataclasses.replace(
            occurrence,
            disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD,
            detail="synthetic formula occurrence is withheld",
        ),
        disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD,
        coverage=dataclasses.replace(
            formula_account.coverage,
            owned=0,
            residual=1,
        ),
        detail="synthetic formula account is not verified",
    )
    observed_attempts = baseline.payload_lookup_account.attempts
    lookup_account = FinlandMemberPayloadLookupAccount(
        expected_count=2,
        supplied_count=3,
        missing_count=0,
        attempts=(
            _binding_failure_attempt(observed_attempts[0]),
            _binding_failure_attempt(observed_attempts[1]),
            _excess_attempt(observed_attempts[0], order=2),
        ),
    )
    population = build_finland_amendment_member_effect_population(
        request=baseline.request,
        formula_account=unverified_formula_account,
        source_expression_population=source_population,
        coordinate_observation=None,
        payload_lookup_account=lookup_account,
    )
    check_finland_amendment_member_effect_population(population)

    account = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )
    _assert_complete_non_positive_account(
        account=account,
        population=population,
        expected_dispositions=(
            FinlandAmendmentMemberDisposition.UNAVAILABLE,
            FinlandAmendmentMemberDisposition.UNAVAILABLE,
        ),
        upstream_residual_total=1,
    )
    residual = account.upstream_residuals[0]
    assert residual.residual_kind is ConservedUpstreamResidualKind.EXCESS_LOOKUP_ATTEMPT
    assert residual.excess_lookup_attempt is population.payload_lookup_account.attempts[2]


def test_invalid_input_commitment_drives_integrity_terminals_and_residual() -> None:
    commitment = FinlandMemberInvalidInputCommitment(
        input_kind=FinlandMemberInvalidInputKind.SOURCE_EXPRESSION_POPULATION,
        failure_code=FinlandMemberInvalidInputCode.SOURCE_EXPRESSION_POPULATION_INVALID,
        supplied_root="sha256:" + "1" * 64,
        recomputed_root="sha256:" + "2" * 64,
    )
    population = _synthetic_population(
        labels=("7", "8"),
        invalid_input_commitments=(commitment,),
    )
    check_finland_amendment_member_effect_population(population)
    account = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )
    _assert_complete_non_positive_account(
        account=account,
        population=population,
        expected_dispositions=(
            FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY,
            FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY,
        ),
        upstream_residual_total=1,
    )
    residual = account.upstream_residuals[0]
    assert type(residual) is ConservedUpstreamResidual
    assert residual.residual_kind is ConservedUpstreamResidualKind.INVALID_INPUT
    assert residual.invalid_input_commitment is commitment
    assert residual.excess_lookup_attempt is None


def test_attrs_are_part_of_payload_value_commitment(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    member = real_population.members[0]
    assert member.payload is not None
    assert member.payload_value_root == member_effect_owner._payload_value_root(member.payload)
    altered_payload = dataclasses.replace(
        member.payload,
        attrs={**dict(member.payload.attrs), "w2a_test_attribute": "retained"},
    )
    assert altered_payload.to_jsonable_dict()["attrs"]["w2a_test_attribute"] == "retained"
    assert member_effect_owner._payload_value_root(altered_payload) != member.payload_value_root


def test_reordered_terminals_have_the_same_canonical_account_roots(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    baseline = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    )
    reordered = dataclasses.replace(
        baseline,
        member_terminals=tuple(reversed(baseline.member_terminals)),
    )
    assert reordered.successful_population_root == baseline.successful_population_root
    assert reordered.account_root == baseline.account_root


def test_account_and_carrier_roots_are_stable_across_hash_seeds() -> None:
    code = """
from lawvm.finland.compiled_exact_section_replace import adapt_finland_amendment_member_effect_population
from lawvm.finland.amendment_member_effect import build_finland_amendment_member_effect_population
from lawvm.finland.source_formula_carriage import FinlandSourceFormulaOccurrenceRequest
from lawvm.finland.source_revision_physical_occurrence import FinlandPhysicalOccurrenceDisposition, build_finland_source_formula_occurrence_terminal_account
request = FinlandSourceFormulaOccurrenceRequest.exact_2026_87_to_2023_127()
population = build_finland_amendment_member_effect_population(
    request=request,
    formula_account=build_finland_source_formula_occurrence_terminal_account(
        disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD,
        detail='hash-seed fixture',
    ),
    source_expression_population=None,
    coordinate_observation=None,
)
account = adapt_finland_amendment_member_effect_population(checked_population=population)
print(account.successful_population_root)
print(account.account_root)
"""
    outputs = []
    for seed in ("1", "2", "random"):
        environment = dict(os.environ)
        environment["PYTHONHASHSEED"] = seed
        completed = subprocess.run(
            [sys.executable, "-c", code],
            cwd=Path(__file__).resolve().parents[1],
            env=environment,
            check=True,
            capture_output=True,
            text=True,
        )
        outputs.append(completed.stdout.splitlines())
    assert outputs[0] == outputs[1] == outputs[2]


def test_family_generic_request_does_not_key_eligibility_to_primary_ids() -> None:
    request = FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
        affecting_work_id="2026/100",
        affected_work_id="2024/716",
        labels=("1",),
    )
    assert request.affecting_work_id == "2026/100"
    assert request.affected_work_id == "2024/716"
    assert request.source_expression_request.expected_labels == ("1",)
    assert request.profile.construction_family == _request().profile.construction_family


def test_equal_action_distinct_source_members_have_distinct_occurrence_ids(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    """W2A-OPEN-EQUAL-ACTION-SOURCE-MEMBERS witness."""

    baseline = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    ).member_terminals[0]
    assert type(baseline) is CompiledExactSectionReplace
    source = baseline.occurrence.source
    distinct_coordinate = dataclasses.replace(
        source.coordinate,
        quote_hash="sha256:" + "3" * 64,
    )
    distinct_source = dataclasses.replace(
        source,
        coordinate=distinct_coordinate,
    )
    distinct_occurrence = dataclasses.replace(
        baseline.occurrence,
        source=distinct_source,
        construction=dataclasses.replace(baseline.occurrence.construction),
    )
    assert distinct_coordinate != source.coordinate
    assert distinct_occurrence.construction.replace_value == baseline.occurrence.construction.replace_value
    assert distinct_occurrence.construction.replace_action_root == baseline.occurrence.construction.replace_action_root
    assert distinct_occurrence.occurrence_id != baseline.occurrence.occurrence_id
    assert distinct_occurrence.occurrence_id.startswith("sha256:")


def test_duplicate_intrinsic_occurrence_id_is_a_collision_not_an_ordinal_repair(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    positive = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    ).member_terminals[0]
    assert type(positive) is CompiledExactSectionReplace
    duplicate = dataclasses.replace(positive)
    with pytest.raises(FinlandCompiledOccurrenceIntrinsicCollision, match="ordinal"):
        _success_pairs((positive, duplicate))


def test_constructor_rejects_target_payload_and_work_join_violations(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    positive = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    ).member_terminals[0]
    assert type(positive) is CompiledExactSectionReplace
    construction = positive.occurrence.construction
    with pytest.raises(TypeError, match="NodeTarget"):
        dataclasses.replace(construction, target=object())
    with pytest.raises(ValueError, match="section node"):
        dataclasses.replace(
            construction,
            target=NodeTarget(LegalAddress(path=(("subsection", "3"),))),
        )
    body = IRNode(kind=IRNodeKind.BODY, label="3", text="not a section")
    with pytest.raises(ValueError, match="payload must be a section"):
        dataclasses.replace(
            construction,
            payload=body,
            payload_value_root=member_effect_owner._payload_value_root(body),
        )
    other_payload = real_population.members[1].payload
    assert other_payload is not None
    with pytest.raises(ValueError, match="labels differ"):
        dataclasses.replace(
            construction,
            payload=other_payload,
            payload_value_root=member_effect_owner._payload_value_root(other_payload),
        )
    with pytest.raises(ValueError, match="affected work"):
        dataclasses.replace(
            positive.occurrence,
            construction=dataclasses.replace(
                construction,
                affected_work_id="fi:unrelated-work",
            ),
        )


def test_constructor_rejects_stale_roots_and_forged_action_join(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    positive = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    ).member_terminals[0]
    assert type(positive) is CompiledExactSectionReplace
    construction = positive.occurrence.construction
    zero_root = "sha256:" + "0" * 64
    with pytest.raises(ValueError, match="payload value root is stale"):
        dataclasses.replace(construction, payload_value_root=zero_root)
    with pytest.raises(ValueError, match="action root is stale"):
        dataclasses.replace(construction, replace_action_root=zero_root)
    forged = dataclasses.replace(
        construction.replace_value,
        target=NodeTarget(LegalAddress(path=(("section", "4"),))),
    )
    with pytest.raises(ValueError, match="forged Replace join"):
        dataclasses.replace(construction, replace_value=forged)


def test_constructor_rejects_mixed_positive_non_positive_fields(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    positive = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    ).member_terminals[0]
    assert type(positive) is CompiledExactSectionReplace
    with pytest.raises(ValueError, match="accepted disposition"):
        NonPositiveMember(
            source_relation=positive.source_relation,
            disposition=FinlandAmendmentMemberDisposition.ACCEPTED,
        )
    unavailable = _all_unavailable_population()
    relation = FinlandCompiledMemberSourceRelation(
        source_order=0,
        member_effect=unavailable.members[0],
        lookup_attempt=unavailable.payload_lookup_account.attempts[0],
        invalid_input_commitments=(),
    )
    with pytest.raises(ValueError, match="positive terminal requires an accepted"):
        CompiledExactSectionReplace(
            source_relation=relation,
            occurrence=positive.occurrence,
        )


def test_source_constructor_rejects_member_shape_and_unbounded_dynamic_values(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    positive = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    ).member_terminals[0]
    assert type(positive) is CompiledExactSectionReplace
    source = positive.occurrence.source
    with pytest.raises(TypeError, match="source member must be exactly typed"):
        dataclasses.replace(source, member=object())
    with pytest.raises(TypeError, match="payload binding must be exactly typed"):
        dataclasses.replace(source, payload_binding_observation=object())
    coverage = positive.occurrence.construction
    account = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    )
    with pytest.raises(TypeError, match="terminals must be a tuple"):
        FinlandCompiledExactSectionReplaceAccount(
            source_population=real_population,
            member_terminals=list(account.member_terminals),  # ty: ignore[invalid-argument-type]
            upstream_residuals=account.upstream_residuals,
            coverage=account.coverage,
        )
    with pytest.raises(ValueError, match="terminals exceed the bound"):
        FinlandCompiledExactSectionReplaceAccount(
            source_population=real_population,
            member_terminals=(positive,) * 65,
            upstream_residuals=account.upstream_residuals,
            coverage=account.coverage,
        )
    carriers = (
        FinlandCompiledExactSectionReplaceSource,
        FinlandCompiledExactSectionReplaceConstruction,
        FinlandCompiledExactSectionReplaceSourceClaims,
        FinlandCompiledExactSectionReplaceOccurrence,
        FinlandCompiledMemberSourceRelation,
        CompiledExactSectionReplace,
        NonPositiveMember,
        ConservedUpstreamResidual,
        FinlandCompiledOccurrenceCoverage,
        FinlandCompiledExactSectionReplaceAccount,
    )
    assert all("__dict__" not in cls.__slots__ for cls in carriers)
    assert coverage is positive.occurrence.construction


def _checked_disposition_population(
    *,
    disposition: FinlandAmendmentMemberDisposition,
) -> FinlandAmendmentMemberEffectPopulation:
    """Build checker-accepted rows for one existing non-positive disposition."""

    population = _synthetic_population(labels=("7", "8"))
    members: list[FinlandAmendmentMemberEffect] = []
    attempts: list[FinlandMemberPayloadLookupAttempt] = []
    for member, attempt in zip(
        population.members,
        population.payload_lookup_account.attempts,
        strict=True,
    ):
        failure = FinlandMemberPayloadLookupFailure(
            phase=FinlandMemberPayloadLookupPhase.PAYLOAD_LOOKUP,
            exception_type="SyntheticNonPositiveDisposition",
            detail="checked member retains an existing non-positive disposition",
        )
        members.append(
            dataclasses.replace(
                member,
                payload_binding_observation=None,
                payload=None,
                payload_value_root=None,
                replace_intent=None,
                disposition=disposition,
                detail=f"checked non-positive disposition {disposition.value}",
                idempotence_proposition=None,
            )
        )
        attempts.append(
            dataclasses.replace(
                attempt,
                payload_binding_observation=None,
                detached_payload=None,
                payload_value_root=None,
                failure=failure,
                terminal=FinlandMemberPayloadLookupTerminal.OBSERVATION_FAILURE,
            )
        )
    lookup_account = dataclasses.replace(
        population.payload_lookup_account,
        attempts=tuple(attempts),
    )
    return dataclasses.replace(
        population,
        members=tuple(members),
        coverage_owned=0,
        coverage_residual=len(members),
        payload_lookup_account=lookup_account,
    )


def _checked_action_family_population(
    *,
    clause: str,
    source_action: SourceVerb,
    labels: tuple[str, ...],
) -> FinlandAmendmentMemberEffectPopulation:
    """Build the checked boundary from a typed outside-profile source action."""

    baseline = _synthetic_population(labels=labels)
    formula_account = baseline.formula_account
    assert formula_account is not None
    parsed = parse_clause(
        clause,
        statute_id=baseline.request.affecting_work_id,
        source_expression_request=baseline.request.source_expression_request,
    )
    source_population = parsed.source_expression_population
    assert source_population is not None
    assert source_population.observed_actions == (source_action,)
    population = build_finland_amendment_member_effect_population(
        request=baseline.request,
        formula_account=formula_account,
        source_expression_population=source_population,
        coordinate_observation=None,
    )
    check_finland_amendment_member_effect_population(population)
    return population


def _checked_source_shape_population(
    *,
    family_name: str,
) -> FinlandAmendmentMemberEffectPopulation:
    """Retain accepted rows while changing only a checked source shape."""

    population = _synthetic_population(labels=("7", "8"))
    formula_account = population.formula_account
    assert formula_account is not None
    members: list[FinlandAmendmentMemberEffect] = []
    attempts: list[FinlandMemberPayloadLookupAttempt] = []
    for member, attempt in zip(
        population.members,
        population.payload_lookup_account.attempts,
        strict=True,
    ):
        reference = member.member_reference
        assert reference is not None
        if family_name == "descendant":
            changed_reference = dataclasses.replace(
                reference,
                subreferences=(SourceExpressionSubReference(item="1"),),
            )
        elif family_name == "facet":
            changed_reference = dataclasses.replace(
                reference,
                subreferences=(SourceExpressionSubReference(facet=FacetKind.HEADING),),
            )
        elif family_name == "ambiguous_scope":
            changed_reference = dataclasses.replace(
                reference,
                chapter_scope=SourceExpressionScope(
                    SourceExpressionScopeKind.EXPLICIT,
                    "synthetic-chapter",
                ),
            )
        else:
            raise AssertionError(f"unknown source shape family: {family_name}")
        binding_observation = member.payload_binding_observation
        assert binding_observation is not None
        if family_name == "ambiguous_scope":
            changed_query = dataclasses.replace(
                binding_observation.lookup.query,
                chapter=changed_reference.chapter_scope.value,
            )
            changed_lookup = dataclasses.replace(
                binding_observation.lookup,
                query=changed_query,
            )
            changed_binding_observation = dataclasses.replace(
                binding_observation,
                lookup=changed_lookup,
            )
        else:
            changed_binding_observation = binding_observation
        changed_identity = member_effect_owner._member_identity_digest(
            request=population.request,
            label=member.label,
            byte_span=member.source_byte_span,
            quote_hash=member.quote_hash,
            formula_account_root=formula_account.evidence_root,
            member_reference=changed_reference,
            source_expression_observation_root=(member.source_expression_observation_root),
            coordinate_observation_root=member.coordinate_observation_root,
            coordinate_member_root=member.coordinate_member_root,
        )
        idempotence_proposition = member.idempotence_proposition
        assert idempotence_proposition is not None
        members.append(
            dataclasses.replace(
                member,
                member_reference=changed_reference,
                payload_binding_observation=changed_binding_observation,
                member_identity=changed_identity,
                detail=f"accepted row has checked {family_name} source shape",
                idempotence_proposition=dataclasses.replace(
                    idempotence_proposition,
                    member_identity=changed_identity,
                    source_expression_member_root=source_expression_member_root(changed_reference),
                ),
            )
        )
        attempts.append(
            dataclasses.replace(
                attempt,
                chapter_scope=changed_reference.chapter_scope.value,
                part_scope=changed_reference.part_scope.value,
                member_reference=changed_reference,
                payload_binding_observation=(
                    changed_binding_observation
                    if family_name == "ambiguous_scope"
                    else attempt.payload_binding_observation
                ),
            )
        )
    lookup_account = dataclasses.replace(
        population.payload_lookup_account,
        attempts=tuple(attempts),
    )
    return dataclasses.replace(
        population,
        members=tuple(members),
        payload_lookup_account=lookup_account,
    )


def _checked_uncomputed_payload_population() -> FinlandAmendmentMemberEffectPopulation:
    """Retain binding evidence while withholding every detached payload value."""

    population = _synthetic_population(labels=("7", "8"))
    members = tuple(
        dataclasses.replace(
            member,
            payload=None,
            payload_value_root=None,
            replace_intent=None,
            disposition=(FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_VALUE_NOT_COMPUTED),
            detail="checked payload value is deliberately not computed",
            idempotence_proposition=None,
        )
        for member in population.members
    )
    return dataclasses.replace(
        population,
        members=members,
        coverage_owned=0,
        coverage_residual=len(members),
    )


def _assert_complete_non_positive_account(
    *,
    account: FinlandCompiledExactSectionReplaceAccount,
    population: FinlandAmendmentMemberEffectPopulation,
    expected_dispositions: tuple[FinlandAmendmentMemberDisposition, ...] | None = None,
    upstream_residual_total: int = 0,
) -> None:
    """Assert the adapter's complete negative account, including cardinalities."""

    member_count = len(population.members)
    assert len(account.member_terminals) == member_count
    assert all(type(terminal) is NonPositiveMember for terminal in account.member_terminals)
    assert not any(type(terminal) is CompiledExactSectionReplace for terminal in account.member_terminals)
    assert all(not hasattr(terminal, "occurrence") for terminal in account.member_terminals)
    if expected_dispositions is not None:
        assert (
            tuple(terminal.disposition for terminal in account.member_terminals if type(terminal) is NonPositiveMember)
            == expected_dispositions
        )
    assert account.coverage == FinlandCompiledOccurrenceCoverage(
        input_member_total=member_count,
        member_terminal_total=member_count,
        positive_terminal_total=0,
        non_positive_terminal_total=member_count,
        upstream_residual_input_total=upstream_residual_total,
        upstream_residual_terminal_total=upstream_residual_total,
        output_terminal_total=member_count + upstream_residual_total,
    )
    assert len(account.upstream_residuals) == upstream_residual_total


@pytest.mark.parametrize(
    "disposition",
    (
        FinlandAmendmentMemberDisposition.REJECTED,
        FinlandAmendmentMemberDisposition.UNSUPPORTED,
        FinlandAmendmentMemberDisposition.AMBIGUOUS,
        FinlandAmendmentMemberDisposition.UNAVAILABLE,
        FinlandAmendmentMemberDisposition.UNACCOUNTED,
        FinlandAmendmentMemberDisposition.CONTRADICTION,
        FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY,
        FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_BINDING_UNAVAILABLE,
        FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_VALUE_UNAVAILABLE,
    ),
)
def test_checked_non_positive_disposition_crosswalk_is_adapter_total(
    disposition: FinlandAmendmentMemberDisposition,
) -> None:
    population = _checked_disposition_population(
        disposition=disposition,
    )
    check_finland_amendment_member_effect_population(population)
    account = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )
    _assert_complete_non_positive_account(
        account=account,
        population=population,
        expected_dispositions=(disposition, disposition),
    )
    assert all(
        terminal.source_relation.member_effect.disposition is disposition
        for terminal in account.member_terminals
        if type(terminal) is NonPositiveMember
    )


@pytest.mark.parametrize(
    ("family_name", "source_action", "clause", "labels"),
    (
        (
            "insert",
            SourceVerb.LISATA,
            "lisätään asetukseen (11/2098) 7 ja 8 § seuraavasti:",
            ("7", "8"),
        ),
        (
            "repeal",
            SourceVerb.KUMOTA,
            "kumotaan asetuksen (11/2098) 7 ja 8 §:",
            ("7", "8"),
        ),
        (
            "text_patch",
            SourceVerb.MUUTTAA,
            "muutetaan asetuksen (11/2098) 7 §:n 1 momentti seuraavasti:",
            ("7",),
        ),
        (
            "move",
            SourceVerb.SIIRTAA,
            "siirretään asetuksen (11/2098) 7 ja 8 § seuraavasti:",
            ("7", "8"),
        ),
    ),
    ids=("insert", "repeal", "text_patch", "move"),
)
def test_checked_outside_action_family_is_adapter_total(
    family_name: str,
    source_action: SourceVerb,
    clause: str,
    labels: tuple[str, ...],
) -> None:
    population = _checked_action_family_population(
        clause=clause,
        source_action=source_action,
        labels=labels,
    )
    assert population.invalid_input_commitments
    account = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )
    _assert_complete_non_positive_account(
        account=account,
        population=population,
        expected_dispositions=(FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY,) * len(labels),
        upstream_residual_total=len(population.invalid_input_commitments),
    )
    assert all(
        residual.residual_kind is ConservedUpstreamResidualKind.INVALID_INPUT for residual in account.upstream_residuals
    ), family_name


@pytest.mark.parametrize(
    "family_name",
    ("descendant", "facet", "ambiguous_scope"),
    ids=("descendant", "facet", "ambiguous_scope"),
)
def test_checked_descendant_facet_and_scope_rows_are_adapter_non_positive(
    family_name: str,
) -> None:
    population = _checked_source_shape_population(family_name=family_name)
    check_finland_amendment_member_effect_population(population)
    assert all(member.disposition is FinlandAmendmentMemberDisposition.ACCEPTED for member in population.members)
    account = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )
    _assert_complete_non_positive_account(account=account, population=population)
    assert all(
        terminal.disposition is not FinlandAmendmentMemberDisposition.ACCEPTED
        for terminal in account.member_terminals
        if type(terminal) is NonPositiveMember
    )
    expected_disposition = (
        FinlandAmendmentMemberDisposition.AMBIGUOUS
        if family_name == "ambiguous_scope"
        else FinlandAmendmentMemberDisposition.UNSUPPORTED
    )
    assert all(
        terminal.disposition is expected_disposition
        for terminal in account.member_terminals
        if type(terminal) is NonPositiveMember
    )


@pytest.mark.parametrize(
    "family_name",
    ("descendant", "facet", "ambiguous_scope"),
    ids=("descendant", "facet", "ambiguous_scope"),
)
def test_positive_source_constructor_keeps_shape_invariants_as_backstops(
    family_name: str,
) -> None:
    account = adapt_finland_amendment_member_effect_population(
        checked_population=_synthetic_population(),
    )
    terminal = account.member_terminals[0]
    assert type(terminal) is CompiledExactSectionReplace
    source = terminal.occurrence.source
    if family_name == "descendant":
        changed_member = dataclasses.replace(
            source.member,
            subreferences=(SourceExpressionSubReference(item="1"),),
        )
        message = "cannot have subreferences"
    elif family_name == "facet":
        changed_member = dataclasses.replace(
            source.member,
            subreferences=(SourceExpressionSubReference(facet=FacetKind.HEADING),),
        )
        message = "cannot have subreferences"
    else:
        changed_member = dataclasses.replace(
            source.member,
            chapter_scope=SourceExpressionScope(
                SourceExpressionScopeKind.EXPLICIT,
                "synthetic-chapter",
            ),
        )
        message = "requires unspecified scope"
    with pytest.raises(ValueError, match=message):
        dataclasses.replace(source, member=changed_member)


def test_checked_uncomputed_payload_is_adapter_non_positive() -> None:
    population = _checked_uncomputed_payload_population()
    check_finland_amendment_member_effect_population(population)
    account = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )
    _assert_complete_non_positive_account(
        account=account,
        population=population,
        expected_dispositions=(
            FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_VALUE_NOT_COMPUTED,
            FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_VALUE_NOT_COMPUTED,
        ),
    )


def test_no_plan_state_admission_outcome_authorization_or_public_codec_fields() -> None:
    forbidden = {
        "plan",
        "state",
        "admission",
        "outcome",
        "authorization",
        "permit",
        "mutation_authority",
        "serving",
        "timeline",
        "pit",
    }
    carriers = (
        FinlandCompiledExactSectionReplaceSource,
        FinlandCompiledExactSectionReplaceConstruction,
        FinlandCompiledExactSectionReplaceSourceClaims,
        FinlandCompiledExactSectionReplaceOccurrence,
        FinlandCompiledMemberSourceRelation,
        CompiledExactSectionReplace,
        NonPositiveMember,
        ConservedUpstreamResidual,
        FinlandCompiledOccurrenceCoverage,
        FinlandCompiledExactSectionReplaceAccount,
    )
    assert all(field.name not in forbidden for cls in carriers for field in dataclasses.fields(cls))
    assert not any(
        any(token in name.lower() for token in ("serialize", "codec", "to_json", "to_dict"))
        for name in dir(FinlandCompiledExactSectionReplaceAccount)
        if not name.startswith("_")
    )


def test_positive_adapter_is_source_waist_only_and_has_no_semantic_reach_back() -> None:
    compilation_source = "\n".join(
        (
            inspect.getsource(_compile_positive_terminal),
            inspect.getsource(adapt_finland_amendment_member_effect_population),
        )
    )
    for forbidden in (
        "LegalOperation",
        "ResolvedOp",
        "parse_clause",
        "target_resolver",
        "current_state",
        "direct_transition",
        "compile_timelines",
        "materialize_pit",
        "oracle",
    ):
        assert forbidden not in compilation_source
    assert "source_model" not in compilation_source
    assert "json.dumps" not in compilation_source
    assert "sqlite3" not in compilation_source


def test_member_and_account_authorization_properties_are_non_authorizing(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    account = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    )
    assert real_population.authorizes_mutation is False
    for member in real_population.members:
        assert member.authorizes_mutation is False
    assert not hasattr(account, "authorizes_mutation")
