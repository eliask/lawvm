"""Plan-bound Finland structural Replace transition evidence."""

import ast
import copy
import sqlite3
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, cast

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.ir import IRNode
from lawvm.core.apply_seam import PhaseLocalAdmissionMode
from lawvm.core.write_receipt import WriteReceipt
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
)
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.tree_ops import replace_at, resolve_required
from lawvm.finland.corpus import get_corpus
from lawvm.finland.exact_node_replace_seal_adapter import (
    check_finland_exact_replace_structural_frame,
)
from lawvm.finland.exact_prestate_binding import (
    FinlandExactPrestateBindingTerminal,
    FinlandExactPrestateEligibilityTerminal,
    FinlandExactPrestateTargetPredicateDisposition,
    FinlandSnapshotLocalCoordinateStep,
    FinlandExactPrestateSectionLabel,
    bind_finland_exact_prestate,
    occupancy_fact_root,
    plan_equivalent_candidate_root,
    snapshot_native_mutation_path,
)
from lawvm.finland.exact_prestate_binding_check import (
    check_finland_exact_prestate_binding,
    recompute_finland_exact_prestate_binding_root,
    recompute_finland_exact_prestate_operation_identity,
    recompute_finland_exact_prestate_transaction_identity,
)
from lawvm.finland.exact_replace_idempotence_check import (
    check_finland_exact_replace_idempotence_account,
    check_finland_exact_replace_live_witness,
    recompute_finland_exact_replace_idempotence_root,
)
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.phase_local_admission import FinlandPhaseLocalAdmissionDecision
from lawvm.finland.phase_local_admission_check import (
    recompute_finland_replace_attempt_root,
)
from lawvm.finland.process_pipeline import process_muutoslaki
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.core.timeline_results import (
    TimelineCompositionConsumerDisposition,
    TimelineHistoryInputSourceTerminalKind,
    TimelineRequiredEffectUnresolvedInput,
    TimelineSourceCompilationSourceNegativeArm,
)
from lawvm.finland.parser_operation_partition_check import (
    ParserOperationPartitionDisagreement,
)
from lawvm.finland.process_result_builder import (
    FinlandFixedDatePlanRouteBlocked,
    FinlandProcessPhaseResult,
    ProcessAmendmentSinks,
)
from lawvm.finland.source_formula_carriage import (
    FinlandSourceFormulaOccurrenceRequest,
)
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.structural_replace_transition import (
    FinlandStructuralReplaceAdmissionError,
    FinlandStructuralReplaceRollbackDisposition,
    FinlandStructuralReplaceTransitionContext,
    FinlandStructuralReplaceTransitionSealResult,
    TransitionUnavailable,
    TransitionApplied,
    TransitionBenignNoWrite,
    TransitionContradicted,
    TransitionRejected,
    TransitionWithheld,
    seal_finland_structural_replace_transition_population,
    structural_replace_audit_root,
    structural_replace_boundary_root,
    structural_replace_receipt_root,
)
from lawvm.finland.structural_replace_transition_check import (
    FinlandStructuralReplaceTransitionAgreement,
    FinlandStructuralReplaceTransitionDisagreement,
    check_finland_structural_replace_transition_computation,
    check_finland_structural_replace_transition_population,
    check_finland_structural_replace_transition_sequence,
    recompute_finland_structural_replace_transition_outcome_root,
)
from lawvm.finland.structural_replace_transition_consumer import (
    FinlandStructuralReplaceConsumerAccount,
    FinlandStructuralReplaceConsumerBlocked,
)
from lawvm.finland.structural_replace_transition_consumer_check import (
    FinlandStructuralReplaceConsumerAgreement,
    FinlandStructuralReplaceConsumerDisagreement,
)

def _farchive_available() -> bool:
    candidate = resolve_farchive_path("finlex.farchive")[0]
    if not candidate.is_file() or candidate.stat().st_size < 128:
        return False
    try:
        # The pinned archive may be mounted read-only without SQLite sidecars.
        with sqlite3.connect(f"file:{candidate}?mode=ro&immutable=1", uri=True) as connection:
            connection.execute("select name from sqlite_master limit 1").fetchone()
    except sqlite3.Error:
        return False
    return True



def _request_87() -> FinlandSourceFormulaOccurrenceRequest:
    return FinlandSourceFormulaOccurrenceRequest.exact_2026_87_to_2023_127()


def _request_100() -> FinlandSourceFormulaOccurrenceRequest:
    return FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
        affecting_work_id="2026/100",
        affected_work_id="2024/716",
        labels=("1",),
    )


@dataclass(slots=True)
class _RouteCapture:
    initial_state: ReplayState
    result: object
    seal_kwargs: dict[str, Any]
    seal_result: FinlandStructuralReplaceTransitionSealResult
    consumer_kwargs: dict[str, Any]
    consumer_result: (
        FinlandStructuralReplaceConsumerAccount
        | FinlandStructuralReplaceConsumerBlocked
    )
    counts: dict[str, int]


def _wrap_count(
    monkeypatch: pytest.MonkeyPatch,
    owner: object,
    name: str,
    counts: dict[str, int],
) -> None:
    original = getattr(owner, name)

    def counted(*args: object, **kwargs: object) -> object:
        counts[name] = counts.get(name, 0) + 1
        return original(*args, **kwargs)

    monkeypatch.setattr(owner, name, counted)


def _capture_route(
    monkeypatch: pytest.MonkeyPatch,
    *,
    amendment_id: str = "2026/87",
    parent_id: str = "2023/127",
    request: FinlandSourceFormulaOccurrenceRequest | None = None,
    count_edges: bool = False,
) -> _RouteCapture:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    import lawvm.finland.exact_prestate_binding_check as binding_check
    import lawvm.finland.process_pipeline as pipeline
    import lawvm.finland.structural_replace_transition as transition
    import lawvm.finland.structural_replace_transition_check as transition_check
    import lawvm.finland.structural_replace_transition_consumer as consumer
    import lawvm.finland.structural_replace_transition_consumer_check as consumer_check
    from lawvm.finland.compiler_source_selection.construct_process_handoff import (
        construct_selected_compiler_source_process_handoff,
    )
    from lawvm.finland.corpus import get_corpus_store
    from lawvm.finland.strict_profile import default_finland_strict_profile

    request = request or _request_87()
    handoff = construct_selected_compiler_source_process_handoff(
        get_corpus_store(),
        amendment_id=amendment_id,
        parent_id=parent_id,
    )
    assert handoff is not None
    counts: dict[str, int] = {}
    if count_edges:
        for owner, name in (
            (pipeline, "_construct_checked_compiled_exact_section_replace"),
            (pipeline, "_build_checked_fixed_date_plan"),
            (pipeline, "_check_fixed_date_plan_route_entry"),
            (transition, "bind_finland_exact_prestate"),
            (binding_check, "check_finland_exact_prestate_binding"),
            (transition, "_admit_bound_attempt"),
            (transition, "replace_at_witnessed"),
            (
                transition_check,
                "check_finland_structural_replace_transition_computation",
            ),
            (
                transition_check,
                "check_finland_structural_replace_transition_sequence",
            ),
            (consumer, "consume_finland_structural_replace_transition_outcomes"),
            (
                consumer_check,
                "check_finland_structural_replace_consumer_result",
            ),
        ):
            _wrap_count(monkeypatch, owner, name, counts)

    seal_box: dict[str, object] = {}
    original_seal = cast(
        Callable[..., object],
        transition.seal_finland_structural_replace_transition_population,
    )

    def capture_seal(**kwargs: object) -> object:
        counts["seal_finland_structural_replace_transition_population"] = (
            counts.get("seal_finland_structural_replace_transition_population", 0)
            + 1
        )
        result = original_seal(**kwargs)
        seal_box["kwargs"] = kwargs
        seal_box["result"] = result
        return result

    monkeypatch.setattr(
        transition,
        "seal_finland_structural_replace_transition_population",
        capture_seal,
    )

    consumer_box: dict[str, object] = {}
    original_consume = cast(
        Callable[..., object],
        consumer.consume_finland_structural_replace_transition_outcomes,
    )

    def capture_consumer(**kwargs: object) -> object:
        result = original_consume(**kwargs)
        consumer_box["kwargs"] = kwargs
        consumer_box["result"] = result
        return result

    monkeypatch.setattr(
        consumer,
        "consume_finland_structural_replace_transition_outcomes",
        capture_consumer,
    )

    corpus = get_corpus()
    parent_xml = corpus.read_source(parent_id)
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    initial = ReplayState(ir=copy.deepcopy(context.base_ir))
    formula_rows: list = []
    result = process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id=amendment_id,
            state=initial,
            ctx=context,
            replay_mode="legal_pit",
            parent_id=parent_id,
            corpus=corpus,
            strict_profile=default_finland_strict_profile(),
            compiler_source_handoff=handoff,
            source_formula_occurrence_request=request,
        ),
        ProcessAmendmentSinks(
            source_formula_occurrence_results_out=formula_rows,
        ),
    )
    assert formula_rows
    return _RouteCapture(
        initial_state=initial,
        result=result,
        seal_kwargs=dict(cast(dict[str, Any], seal_box["kwargs"])),
        seal_result=cast(
            FinlandStructuralReplaceTransitionSealResult,
            seal_box["result"],
        ),
        consumer_kwargs=dict(cast(dict[str, Any], consumer_box["kwargs"])),
        consumer_result=cast(
            FinlandStructuralReplaceConsumerAccount
            | FinlandStructuralReplaceConsumerBlocked,
            consumer_box["result"],
        ),
        counts=counts,
    )


def _root(tree: IRNode) -> str:
    return ImmutableIRStateSnapshot(exclusively_owned_root=tree).snapshot_root


def test_archived_checked_wave_installs_the_written_occurrences(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present")
    from lawvm.core.phase_result import PhaseResult
    from lawvm.finland import process_pipeline
    from lawvm.finland._receipt_path_norm import _qualify_canonical_receipt_storage_path
    from lawvm.finland.replay_entrypoint import (
        FinlandParentCompositionReceivingOutcomeRefusal,
        replay_xml,
    )
    from lawvm.finland.replay_request import ReplayXmlRequest
    from lawvm.finland.strict_profile import FINLAND_INGESTION_V1

    cited_path = (("part", "2"), ("chapter", "4"), ("section", "26a"))
    written_path = (("part", "2"), ("chapter", "6"), ("section", "56"))
    inserted: list[IRNode] = []
    installed: list[tuple[ReplayState, FinlandProcessPhaseResult]] = []

    def observe(
        request: ProcessAmendmentRequest, sinks: ProcessAmendmentSinks | None = None,
    ) -> PhaseResult[ReplayState]:
        result = process_muutoslaki(request, sinks)
        if request.amendment_id == "2017/590":
            assert type(result) is FinlandProcessPhaseResult
            (evidence,) = result.composition_process_evidence
            (member,) = (
                member for member in evidence.applied_members
                if member.write_receipt is not None
                and member.write_receipt.created_paths == (cited_path,)
            )
            assert member.full_tree_after is not None
            storage = _qualify_canonical_receipt_storage_path(member.full_tree_after, cited_path)
            assert storage is not None
            inserted.append(resolve_required(member.full_tree_after, storage))
        elif request.amendment_id == "2019/236":
            assert type(result) is FinlandProcessPhaseResult
            installed.append((request.state, result))
        return result

    monkeypatch.setattr(process_pipeline, "process_muutoslaki", observe)
    try:
        replay_xml(request=ReplayXmlRequest(
            parent_id="2013/588", as_of="2021-07-31", mode="legal_pit", quiet=True,
            strict_profile=FINLAND_INGESTION_V1,
        ))
    except FinlandParentCompositionReceivingOutcomeRefusal:
        # The local installation is observable even when parent receiving refuses.
        pass

    (original,) = inserted
    ((before, result),) = installed
    after = result.output
    path = _qualify_canonical_receipt_storage_path(before.ir, cited_path)
    assert path is not None
    assert resolve_required(before.ir, path) is original
    assert resolve_required(after.ir, path) is original

    (wave,) = result.checked_transition_history_evidence
    bodies = wave.ingress.transition_bodies
    assert bodies is not None
    account = bodies.consumer_result
    assert type(account) is FinlandStructuralReplaceConsumerAccount
    assert account.covered_target_paths == (written_path,)
    (computation,) = bodies.checked_population.population.computations
    witness = computation.live_witness
    assert witness is not None and type(computation.result) is TransitionApplied
    assert witness.audit.audit_status == "clean"
    assert witness.receipt.declared_footprint() == (witness.native_mutation_path,)
    assert computation.result.outcome.receipt_root == structural_replace_receipt_root(witness.receipt)
    assert after.ir == account.folded_state.to_ir_node()

    # The section number has the same value, but the enclosing section was
    # replaced as a unit. That number belongs to the new payload occurrence.
    number_path = (*witness.native_mutation_path, ("num", ""))
    old_number = resolve_required(before.ir, number_path)
    new_number = resolve_required(after.ir, number_path)
    assert new_number == old_number
    assert new_number is not old_number


@pytest.mark.parametrize(
    ("parent_id", "amendment_id", "stop_before", "as_of", "instant", "path"),
    [
        (
            "2002/672", "2009/1407", "2011/816", "", "2010-01-01",
            (("chapter", "4"), ("section", "42")),
        ),
        (
            "2013/588", "2013/1212", "", "2021-07-31", "2014-06-13",
            (("part", "5"), ("chapter", "13"), ("section", "88")),
        ),
    ],
)
def test_archived_bare_section_replace_carries_base_scope_to_checked_writer(
    monkeypatch: pytest.MonkeyPatch,
    parent_id: str,
    amendment_id: str,
    stop_before: str,
    as_of: str,
    instant: str,
    path: tuple[tuple[str, str], ...],
) -> None:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present")
    from lawvm.finland import structural_replace_transition as transition
    from lawvm.finland.replay_entrypoint import (
        FinlandParentCompositionProcessAbort,
        FinlandParentCompositionReceivingOutcomeRefusal,
        replay_xml,
    )
    from lawvm.finland.replay_request import ReplayXmlRequest, call_replay_xml
    from lawvm.finland.strict_profile import default_finland_strict_profile

    captures: list[tuple[dict[str, Any], FinlandStructuralReplaceTransitionSealResult]] = []

    def capture_seal(**kwargs: Any) -> FinlandStructuralReplaceTransitionSealResult:
        result = seal_finland_structural_replace_transition_population(**kwargs)
        if kwargs["member_effect_population"].request.affecting_work_id == amendment_id:
            captures.append((kwargs, result))
        return result

    monkeypatch.setattr(transition, "seal_finland_structural_replace_transition_population", capture_seal)
    try:
        replay = call_replay_xml(
            replay_xml,
            request=ReplayXmlRequest(
                parent_id=parent_id, mode="legal_pit", stop_before=stop_before, as_of=as_of,
                build_full_products=False, quiet=True, strict_profile=default_finland_strict_profile(),
            ),
        )
    except (FinlandParentCompositionProcessAbort, FinlandParentCompositionReceivingOutcomeRefusal) as error:
        terminals = (
            error.source_terminals if isinstance(error, FinlandParentCompositionProcessAbort)
            else error.finland_disagreement.candidate.source_terminals
        )
        (terminal,) = (
            row for row in terminals if row.source_work_id == amendment_id
        )
        assert terminal.checked_wave_evidence is not None
        assert terminal.returned_state is not None
        folded_tree = terminal.returned_state.to_ir_node()
    else:
        folded_tree = replay.replay_fold_state.ir
    ((inputs, sealed),) = captures
    (computation,) = sealed.population.computations
    (witness,) = sealed.live_witnesses.witnesses
    native_path = (("hcontainer", ""), *path)
    assert type(computation.result) is TransitionApplied
    assert computation.subject.transition_instant == instant
    assert computation.subject.plan_member.write_region.address.path == path
    source = computation.subject.compiled_occurrence.source
    assert source.payload_binding_observation.operation_address.path == path[-1:]
    assert witness.canonical_legal_path == path
    selected = witness.attempt.binding.selected_candidate
    assert selected is not None and selected.resolved_path == path
    assert witness.native_mutation_path == native_path
    assert witness.receipt.bound_target_path == native_path
    assert witness.audit.audit_status == "clean"
    before = witness.before_snapshot.to_ir_node()
    after = witness.after_snapshot.to_ir_node()
    old_section = resolve_required(before, native_path)
    new_section = resolve_required(after, native_path)
    assert new_section == computation.subject.payload_snapshot.to_ir_node()
    assert replace_at(after, native_path, old_section) == before
    assert resolve_required(folded_tree, native_path) == new_section

    context = inputs["transition_context"]
    handoff = inputs["checked_handoff"]
    writes: dict[str, int] = {}
    _wrap_count(monkeypatch, transition, "replace_at_witnessed", writes)

    def reseal(state: IRNode) -> FinlandStructuralReplaceTransitionSealResult:
        return seal_finland_structural_replace_transition_population(
            checked_handoff=handoff,
            member_effect_population=inputs["member_effect_population"],
            immediate_state=state,
            state_revision=context.initial_state_revision,
            transition_context=replace(context, before_state_root=_root(state)),
            admission_mode="block",
        )

    assert handoff.account.scope_base is context.scope_base
    assert context.scope_base is not None
    if path[0][0] == "part":
        chapter = IRNode(kind=IRNodeKind.CHAPTER, label=path[1][1], children=(old_section,))
        wrong_container = IRNode(kind=IRNodeKind.PART, label="6", children=(chapter,))
    else:
        wrong_container = IRNode(kind=IRNodeKind.CHAPTER, label="5", children=(old_section,))
    wrong_scope = IRNode(kind=IRNodeKind.BODY, children=(wrong_container,))
    absent = IRNode(kind=IRNodeKind.BODY)
    attempts: list = []
    before_root = _root(before)
    ambiguous_base = replace(before, children=(*before.children, old_section))
    for offered_base, trusted_base in (
        (None, context.scope_base),
        (copy.deepcopy(context.scope_base), context.scope_base),
        (absent, absent),
        (wrong_scope, wrong_scope),
        (ambiguous_base, ambiguous_base),
    ):
        # Bypass construction to check the writer's own refusal of forged input.
        forged_account = copy.copy(handoff.account)
        object.__setattr__(forged_account, "scope_base", offered_base)
        offered = replace(handoff, account=forged_account)
        with pytest.raises(FinlandStructuralReplaceAdmissionError, match="checked_base_scope_mismatch"):
            seal_finland_structural_replace_transition_population(
                checked_handoff=offered,
                member_effect_population=inputs["member_effect_population"],
                immediate_state=before,
                state_revision=context.initial_state_revision,
                transition_context=replace(context, scope_base=trusted_base),
                replace_attempt_populations_out=attempts,
            )
    assert not attempts and _root(before) == before_root

    competing = replace(before, children=(*before.children, old_section))
    with pytest.raises(ValueError, match="transition context root does not join immediate state"):
        seal_finland_structural_replace_transition_population(
            checked_handoff=handoff,
            member_effect_population=inputs["member_effect_population"],
            immediate_state=competing,
            state_revision=context.initial_state_revision,
            transition_context=context,
            replace_attempt_populations_out=attempts,
        )
    assert not attempts
    root_only = IRNode(kind=IRNodeKind.BODY, children=(old_section,))
    placeholder = replace_at(before, native_path, replace(old_section, attrs={"lawvm_repeal_placeholder": "1"}))
    for state, expected in (
        (competing, TransitionWithheld),
        (absent, TransitionRejected),
        (root_only, TransitionRejected),
        (wrong_scope, TransitionRejected),
        (placeholder, TransitionUnavailable),
    ):
        refused = reseal(state)
        (result,) = refused.population.computations
        assert type(result.result) is expected
        assert result.attempt.admission_attempt is None
        assert result.result.outcome.receipt_root is None
        assert result.failure_evidence is not None
        assert result.failure_evidence.committed_receipt_count == 0
        assert refused.fold_state == state
        assert not refused.live_witnesses.witnesses
    assert writes == {}

    # Same scoped payload at the live slot is a checked no-write.
    unchanged = reseal(after)
    assert type(unchanged.population.computations[0].result) is TransitionBenignNoWrite
    assert unchanged.fold_state == after
    assert writes == {"replace_at_witnessed": 1}

    annex = IRNode(kind=IRNodeKind.APPENDIX, children=(old_section,))
    with_annex = replace(before, children=(*before.children, annex))
    applied = reseal(with_annex)
    assert type(applied.population.computations[0].result) is TransitionApplied
    assert applied.fold_state is not None
    assert applied.fold_state.children[-1] == annex
    assert writes == {"replace_at_witnessed": 2}


def _nested_only_replication_state(capture: _RouteCapture) -> IRNode:
    witness = capture.seal_result.population.computations[0].live_witness
    assert witness is not None
    section = resolve_required(
        witness.before_snapshot.to_ir_node(),
        witness.native_mutation_path,
    )
    return IRNode(
        kind=IRNodeKind.BODY,
        label=None,
        text="",
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="9",
                text="",
                children=(copy.deepcopy(section),),
            ),
        ),
    )


def _forge_selected_binding_at_nested_scope(binding: Any) -> Any:
    selected = binding.selected_candidate
    if selected is None:
        assert len(binding.candidate_population) == 1
        selected = binding.candidate_population[0]
    nested_path = (("chapter", "9"), ("section", binding.label))
    forged_candidate = copy.copy(selected)
    object.__setattr__(forged_candidate, "resolved_path", nested_path)
    nested_coordinate = selected.snapshot_local_coordinate
    if selected.resolved_path == binding.declared_target_path:
        nested_coordinate = (
            FinlandSnapshotLocalCoordinateStep(
                kind="chapter",
                label=FinlandExactPrestateSectionLabel("9"),
                sibling_ordinal=1,
            ),
            *selected.snapshot_local_coordinate,
        )
    object.__setattr__(
        forged_candidate,
        "snapshot_local_coordinate",
        nested_coordinate,
    )
    object.__setattr__(
        forged_candidate,
        "source_target_predicate_disposition",
        FinlandExactPrestateTargetPredicateDisposition.EXACT_MATCH,
    )
    object.__setattr__(
        forged_candidate,
        "eligibility_terminal",
        FinlandExactPrestateEligibilityTerminal.ELIGIBLE,
    )
    object.__setattr__(
        forged_candidate,
        "eligibility_reason",
        "candidate canonical address equals the declared target",
    )
    object.__setattr__(
        forged_candidate,
        "candidate_root",
        plan_equivalent_candidate_root(
            section_label=forged_candidate.section_label,
            declared_target_path=forged_candidate.declared_target_path,
            resolved_path=forged_candidate.resolved_path,
            target_subtree_root=forged_candidate.target_subtree_root,
            prestate_snapshot_root=forged_candidate.prestate_snapshot_root,
            planning_envelope_root=forged_candidate.planning_envelope_root,
            snapshot_local_coordinate=forged_candidate.snapshot_local_coordinate,
            target_kind_disposition=forged_candidate.target_kind_disposition,
            scope_disposition=forged_candidate.scope_disposition,
            source_target_predicate_disposition=(
                forged_candidate.source_target_predicate_disposition
            ),
            eligibility_terminal=forged_candidate.eligibility_terminal,
            eligibility_reason=forged_candidate.eligibility_reason,
        ),
    )
    selected_index = tuple(
        candidate.candidate_root for candidate in binding.candidate_population
    ).index(selected.candidate_root)
    population = list(binding.candidate_population)
    population[selected_index] = forged_candidate
    forged_binding = copy.copy(binding)
    object.__setattr__(forged_binding, "candidate_population", tuple(population))
    object.__setattr__(forged_binding, "selected_candidate", forged_candidate)
    object.__setattr__(
        forged_binding,
        "terminal",
        FinlandExactPrestateBindingTerminal.BINDING_EXACTLY_ONE,
    )
    object.__setattr__(
        forged_binding,
        "detail",
        "exact prestate bound; one eligible row selected from complete denominator",
    )
    object.__setattr__(
        forged_binding,
        "occupancy_root",
        occupancy_fact_root(
            label=binding.label,
            affected_work_id=binding.affected_work_id,
            occupancy_class=forged_candidate.occupancy_class,
            resolved_path=nested_path,
        ),
    )
    object.__setattr__(
        forged_binding,
        "binding_root",
        recompute_finland_exact_prestate_binding_root(forged_binding),
    )
    return forged_binding


def _forge_candidate_resolved_path_while_keeping_coordinate(
    binding: Any,
    *,
    resolved_path: tuple[tuple[str, str], ...],
) -> Any:
    selected = binding.selected_candidate
    if selected is None:
        assert len(binding.candidate_population) == 1
        selected = binding.candidate_population[0]
    forged_candidate = copy.copy(selected)
    object.__setattr__(forged_candidate, "resolved_path", resolved_path)
    object.__setattr__(
        forged_candidate,
        "candidate_root",
        plan_equivalent_candidate_root(
            section_label=forged_candidate.section_label,
            declared_target_path=forged_candidate.declared_target_path,
            resolved_path=forged_candidate.resolved_path,
            target_subtree_root=forged_candidate.target_subtree_root,
            prestate_snapshot_root=forged_candidate.prestate_snapshot_root,
            planning_envelope_root=forged_candidate.planning_envelope_root,
            snapshot_local_coordinate=forged_candidate.snapshot_local_coordinate,
            target_kind_disposition=forged_candidate.target_kind_disposition,
            scope_disposition=forged_candidate.scope_disposition,
            source_target_predicate_disposition=(
                forged_candidate.source_target_predicate_disposition
            ),
            eligibility_terminal=forged_candidate.eligibility_terminal,
            eligibility_reason=forged_candidate.eligibility_reason,
        ),
    )
    selected_index = tuple(
        candidate.candidate_root for candidate in binding.candidate_population
    ).index(selected.candidate_root)
    population = list(binding.candidate_population)
    population[selected_index] = forged_candidate
    forged_binding = copy.copy(binding)
    object.__setattr__(forged_binding, "candidate_population", tuple(population))
    if binding.selected_candidate is not None:
        object.__setattr__(forged_binding, "selected_candidate", forged_candidate)
    object.__setattr__(
        forged_binding,
        "binding_root",
        recompute_finland_exact_prestate_binding_root(forged_binding),
    )
    return forged_binding


def _reroot_positive_computation_to_nested_scope(computation: Any) -> Any:
    forged_binding = _forge_selected_binding_at_nested_scope(
        computation.attempt.binding
    )
    admission = computation.attempt.admission_attempt
    assert admission is not None
    forged_admission = replace(
        admission,
        binding_root=forged_binding.binding_root,
    )
    forged_attempt = copy.copy(computation.attempt)
    object.__setattr__(forged_attempt, "binding", forged_binding)
    object.__setattr__(forged_attempt, "admission_attempt", forged_admission)
    object.__setattr__(
        forged_attempt,
        "attempt_root",
        recompute_finland_replace_attempt_root(forged_attempt),
    )
    nested_path = forged_binding.selected_candidate.resolved_path
    assert nested_path is not None
    witness = computation.live_witness
    assert witness is not None
    forged_witness = copy.copy(witness)
    object.__setattr__(forged_witness, "attempt", forged_attempt)
    object.__setattr__(
        forged_witness,
        "selected_candidate_root",
        forged_binding.selected_candidate.candidate_root,
    )
    object.__setattr__(forged_witness, "canonical_legal_path", nested_path)
    object.__setattr__(forged_witness, "native_mutation_path", nested_path)
    forged_outcome = copy.copy(computation.result.outcome)
    object.__setattr__(forged_outcome, "attempt_root", forged_attempt.attempt_root)
    object.__setattr__(forged_outcome, "resolved_target_path", nested_path)
    object.__setattr__(
        forged_outcome,
        "outcome_root",
        recompute_finland_structural_replace_transition_outcome_root(
            forged_outcome
        ),
    )
    forged_result = replace(computation.result, outcome=forged_outcome)
    return replace(
        computation,
        result=forged_result,
        attempt=forged_attempt,
        live_witness=forged_witness,
    )


def _reseal(
    capture: _RouteCapture,
    *,
    state: IRNode | None,
    revision: int = 0,
    mode: PhaseLocalAdmissionMode = "observe",
) -> FinlandStructuralReplaceTransitionSealResult:
    checked_plan = capture.seal_kwargs["transition_context"].checked_plan
    context = FinlandStructuralReplaceTransitionContext(
        before_state_root=("sha256:" + ("00" * 32)) if state is None else _root(state),
        initial_state_revision=revision,
        checked_plan=checked_plan,
    )
    return seal_finland_structural_replace_transition_population(
        checked_handoff=capture.seal_kwargs["checked_handoff"],
        member_effect_population=capture.seal_kwargs["member_effect_population"],
        immediate_state=state,
        state_revision=revision,
        transition_context=context,
        admission_mode=mode,
    )


def _reroot_first_computation_to_foreign_plan(
    sealed: FinlandStructuralReplaceTransitionSealResult,
    *,
    foreign_closed_input_root: str,
    foreign_plan_value_root: str,
    foreign_plan_account_root: str,
) -> FinlandStructuralReplaceTransitionSealResult:
    first = sealed.population.computations[0]
    subject = replace(
        first.subject,
        closed_input_root=foreign_closed_input_root,
        plan_value_root=foreign_plan_value_root,
        plan_account_root=foreign_plan_account_root,
    )
    binding = first.attempt.binding
    envelope = binding.planning_envelope
    assert envelope is not None
    operation_identity = recompute_finland_exact_prestate_operation_identity(
        subject
    )
    changed_envelope = replace(
        envelope,
        subject=subject,
        operation_identity=operation_identity,
    )
    changed_candidates = tuple(
        replace(
            candidate,
            planning_envelope_root=changed_envelope.envelope_root,
        )
        for candidate in binding.candidate_population
    )
    selected = binding.selected_candidate
    assert selected is not None
    selected_index = tuple(
        candidate.candidate_root for candidate in binding.candidate_population
    ).index(selected.candidate_root)
    transaction_identity = recompute_finland_exact_prestate_transaction_identity(
        subject=subject,
        state_revision=binding.state_revision,
        prestate_snapshot_root=binding.prestate_snapshot_root,
        attempt_order=binding.attempt_order,
    )
    changed_binding = replace(
        binding,
        subject=subject,
        planning_envelope=changed_envelope,
        candidate_population=changed_candidates,
        selected_candidate=changed_candidates[selected_index],
        operation_identity=operation_identity,
        transaction_identity=transaction_identity,
    )
    admission = first.attempt.admission_attempt
    assert admission is not None
    decision = FinlandPhaseLocalAdmissionDecision(
        subject=subject,
        terminal=admission.terminal,
        rule_id=admission.rule_id,
        reason_code=admission.reason_code,
        required_proofs=admission.required_proofs,
        mode=admission.mode,
    )
    changed_admission = replace(
        admission,
        subject=subject,
        binding_root=changed_binding.binding_root,
        operation_identity=operation_identity,
        transaction_identity=transaction_identity,
        decision_root=decision.decision_root,
    )
    changed_attempt = replace(
        first.attempt,
        subject=subject,
        binding=changed_binding,
        admission_attempt=changed_admission,
    )
    witness = first.live_witness
    assert witness is not None
    changed_witness = replace(
        witness,
        subject=subject,
        attempt=changed_attempt,
        operation_identity=operation_identity,
        transaction_identity=transaction_identity,
        selected_candidate_root=changed_candidates[selected_index].candidate_root,
    )
    changed_outcome = replace(
        first.result.outcome,
        subject=subject,
        attempt_root=changed_attempt.attempt_root,
        admission_decision_root=changed_attempt.admission_decision_root,
        operation_identity=operation_identity,
        transaction_identity=transaction_identity,
    )
    changed_result = replace(first.result, outcome=changed_outcome)
    changed_computation = replace(
        first,
        subject=subject,
        result=changed_result,
        attempt=changed_attempt,
        live_witness=changed_witness,
    )
    changed_agreement = replace(
        sealed.checked_population.agreements[0],
        computation_root=changed_computation.computation_root,
        subject_root=subject.subject_root,
    )
    changed_attempt_population = replace(
        sealed.attempt_population,
        attempts=(changed_attempt, *sealed.attempt_population.attempts[1:]),
    )
    changed_population = replace(
        sealed.population,
        attempt_population_root=changed_attempt_population.population_root,
        computations=(changed_computation, *sealed.population.computations[1:]),
    )
    changed_checked_population = replace(
        sealed.checked_population,
        population=changed_population,
        agreements=(
            changed_agreement,
            *sealed.checked_population.agreements[1:],
        ),
    )
    changed_live_witnesses = replace(
        sealed.live_witnesses,
        witnesses=(changed_witness, *sealed.live_witnesses.witnesses[1:]),
    )
    return replace(
        sealed,
        population=changed_population,
        checked_population=changed_checked_population,
        attempt_population=changed_attempt_population,
        live_witnesses=changed_live_witnesses,
    )


@dataclass(slots=True)
class _ConsumerJoinProbe:
    transition_check: object
    consumer_check: object
    installation_calls: int
    public_error: ValueError | None


def _run_public_route_with_install_count(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[Exception | None, int, object | None]:
    original_with_ir = ReplayState.with_ir
    installation_calls = 0

    def counted_with_ir(self: ReplayState, ir: IRNode) -> ReplayState:
        nonlocal installation_calls
        installation_calls += 1
        return original_with_ir(self, ir)

    monkeypatch.setattr(ReplayState, "with_ir", counted_with_ir)
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    initial = ReplayState(ir=copy.deepcopy(context.base_ir))
    public_error: Exception | None = None
    process_result: object | None = None
    try:
        process_result = process_muutoslaki(
            ProcessAmendmentRequest(
                amendment_id="2026/87",
                state=initial,
                ctx=context,
                replay_mode="legal_pit",
                parent_id="2023/127",
                corpus=corpus,
                source_formula_occurrence_request=_request_87(),
            ),
            ProcessAmendmentSinks(source_formula_occurrence_results_out=[]),
        )
    except (FinlandFixedDatePlanRouteBlocked, ValueError) as error:
        public_error = error
    return public_error, installation_calls, process_result


def _run_consistently_rerooted_consumer_probe(
    monkeypatch: pytest.MonkeyPatch,
    *,
    disable_subject_join: bool,
) -> _ConsumerJoinProbe:
    replication = _capture_route(
        monkeypatch,
        amendment_id="2026/100",
        parent_id="2024/716",
        request=_request_100(),
    )
    foreign_plan = replication.seal_kwargs["transition_context"].checked_plan
    foreign_product = foreign_plan.product
    foreign_roots = (
        foreign_plan.closed_input.closed_input_root,
        foreign_product.plan.plan_value_root,
        foreign_product.account.account_root,
    )
    monkeypatch.undo()

    import lawvm.finland.structural_replace_transition as transition
    import lawvm.finland.structural_replace_transition_consumer_check as consumer_check

    original_seal = transition.seal_finland_structural_replace_transition_population
    original_consumer_check = (
        consumer_check.check_finland_structural_replace_consumer_result
    )
    original_with_ir = ReplayState.with_ir
    probe_box: dict[str, object] = {}
    installation_calls = 0

    def forged_seal(**kwargs: Any) -> FinlandStructuralReplaceTransitionSealResult:
        sealed = original_seal(**kwargs)
        forged = _reroot_first_computation_to_foreign_plan(
            sealed,
            foreign_closed_input_root=foreign_roots[0],
            foreign_plan_value_root=foreign_roots[1],
            foreign_plan_account_root=foreign_roots[2],
        )
        probe_box["transition_check"] = (
            check_finland_structural_replace_transition_computation(
                computation=forged.population.computations[0],
                member=kwargs["member_effect_population"].members[0],
                checked_plan=kwargs["transition_context"].checked_plan,
                checked_handoff=kwargs["checked_handoff"],
            )
        )
        return forged

    def captured_consumer_check(**kwargs: Any) -> object:
        checked = original_consumer_check(**kwargs)
        probe_box["consumer_check"] = checked
        return checked

    def counted_with_ir(self: ReplayState, ir: IRNode) -> ReplayState:
        nonlocal installation_calls
        installation_calls += 1
        return original_with_ir(self, ir)

    monkeypatch.setattr(
        transition,
        "seal_finland_structural_replace_transition_population",
        forged_seal,
    )
    monkeypatch.setattr(
        consumer_check,
        "check_finland_structural_replace_consumer_result",
        captured_consumer_check,
    )
    monkeypatch.setattr(ReplayState, "with_ir", counted_with_ir)
    if disable_subject_join:
        monkeypatch.setattr(
            consumer_check,
            "_check_subject_against_upstream",
            lambda **_kwargs: None,
        )
        monkeypatch.setattr(
            consumer_check,
            "_rederive_transition_agreement",
            lambda **kwargs: kwargs["carried_agreement"],
        )

    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    initial = ReplayState(ir=copy.deepcopy(context.base_ir))
    public_error: ValueError | None = None
    try:
        process_muutoslaki(
            ProcessAmendmentRequest(
                amendment_id="2026/87",
                state=initial,
                ctx=context,
                replay_mode="legal_pit",
                parent_id="2023/127",
                corpus=corpus,
                source_formula_occurrence_request=_request_87(),
            ),
            ProcessAmendmentSinks(source_formula_occurrence_results_out=[]),
        )
    except ValueError as error:
        public_error = error
    if "transition_check" not in probe_box:
        raise AssertionError(
            "consistently rerooted probe did not reach transition seal: "
            f"{public_error}"
        )
    return _ConsumerJoinProbe(
        transition_check=probe_box["transition_check"],
        consumer_check=probe_box["consumer_check"],
        installation_calls=installation_calls,
        public_error=public_error,
    )


def _reroot_first_outcome_commitment(
    sealed: FinlandStructuralReplaceTransitionSealResult,
    *,
    variant: str,
) -> FinlandStructuralReplaceTransitionSealResult:
    first = sealed.population.computations[0]
    if first.live_witness is None:
        raise AssertionError("probe requires a positive live witness")
    changed_witness = first.live_witness
    if variant == "receipt_commitment":
        changed_outcome = replace(
            first.result.outcome,
            receipt_root="sha256:" + ("91" * 32),
        )
    elif variant == "audit_body":
        changed_audit = replace(
            first.live_witness.audit,
            audit_status="qualified",
            matched_rule_ids=("fi.synthetic.foreign_audit",),
        )
        changed_witness = replace(first.live_witness, audit=changed_audit)
        changed_outcome = replace(
            first.result.outcome,
            audit_root=structural_replace_audit_root(changed_audit),
            audit_status=changed_audit.audit_status,
        )
    elif variant == "boundary_body":
        changed_boundary = replace(
            first.live_witness.boundary,
            allowed_prefixes=(),
        )
        changed_witness = replace(first.live_witness, boundary=changed_boundary)
        changed_outcome = replace(
            first.result.outcome,
            boundary_root=structural_replace_boundary_root(changed_boundary),
        )
    else:
        raise AssertionError(f"unknown transition probe variant: {variant}")
    changed_result = replace(first.result, outcome=changed_outcome)
    changed_computation = replace(
        first,
        result=changed_result,
        live_witness=changed_witness,
    )
    changed_agreement = replace(
        sealed.checked_population.agreements[0],
        computation_root=changed_computation.computation_root,
    )
    changed_population = replace(
        sealed.population,
        computations=(
            changed_computation,
            *sealed.population.computations[1:],
        ),
    )
    changed_checked_population = replace(
        sealed.checked_population,
        population=changed_population,
        agreements=(
            changed_agreement,
            *sealed.checked_population.agreements[1:],
        ),
    )
    return replace(
        sealed,
        population=changed_population,
        checked_population=changed_checked_population,
    )


def _run_consistently_rerooted_outcome_probe(
    monkeypatch: pytest.MonkeyPatch,
    *,
    variant: str,
    disable_transition_rederivation: bool,
) -> _ConsumerJoinProbe:
    import lawvm.finland.structural_replace_transition as transition
    import lawvm.finland.structural_replace_transition_consumer_check as consumer_check

    original_seal = transition.seal_finland_structural_replace_transition_population
    original_consumer_check = (
        consumer_check.check_finland_structural_replace_consumer_result
    )
    original_with_ir = ReplayState.with_ir
    probe_box: dict[str, object] = {}
    installation_calls = 0

    def forged_seal(**kwargs: Any) -> FinlandStructuralReplaceTransitionSealResult:
        sealed = original_seal(**kwargs)
        forged = _reroot_first_outcome_commitment(
            sealed,
            variant=variant,
        )
        probe_box["transition_check"] = (
            check_finland_structural_replace_transition_computation(
                computation=forged.population.computations[0],
                member=kwargs["member_effect_population"].members[0],
                checked_plan=kwargs["transition_context"].checked_plan,
                checked_handoff=kwargs["checked_handoff"],
            )
        )
        return forged

    def captured_consumer_check(**kwargs: Any) -> object:
        checked = original_consumer_check(**kwargs)
        probe_box["consumer_check"] = checked
        return checked

    def counted_with_ir(self: ReplayState, ir: IRNode) -> ReplayState:
        nonlocal installation_calls
        installation_calls += 1
        return original_with_ir(self, ir)

    monkeypatch.setattr(
        transition,
        "seal_finland_structural_replace_transition_population",
        forged_seal,
    )
    monkeypatch.setattr(
        consumer_check,
        "check_finland_structural_replace_consumer_result",
        captured_consumer_check,
    )
    monkeypatch.setattr(ReplayState, "with_ir", counted_with_ir)
    if disable_transition_rederivation:
        monkeypatch.setattr(
            consumer_check,
            "_rederive_transition_agreement",
            lambda **kwargs: kwargs["carried_agreement"],
        )

    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    initial = ReplayState(ir=copy.deepcopy(context.base_ir))
    public_error: ValueError | None = None
    try:
        process_muutoslaki(
            ProcessAmendmentRequest(
                amendment_id="2026/87",
                state=initial,
                ctx=context,
                replay_mode="legal_pit",
                parent_id="2023/127",
                corpus=corpus,
                source_formula_occurrence_request=_request_87(),
            ),
            ProcessAmendmentSinks(source_formula_occurrence_results_out=[]),
        )
    except ValueError as error:
        public_error = error
    return _ConsumerJoinProbe(
        transition_check=probe_box["transition_check"],
        consumer_check=probe_box["consumer_check"],
        installation_calls=installation_calls,
        public_error=public_error,
    )


@pytest.mark.parametrize(
    ("amendment_id", "parent_id", "source_request", "expected_attempts"),
    (
        ("2026/87", "2023/127", _request_87(), 2),
        ("2026/100", "2024/716", _request_100(), 1),
    ),
)
def test_real_checked_plan_produces_one_subject_bound_computation_per_member(
    monkeypatch: pytest.MonkeyPatch,
    amendment_id: str,
    parent_id: str,
    source_request: FinlandSourceFormulaOccurrenceRequest,
    expected_attempts: int,
) -> None:
    capture = _capture_route(
        monkeypatch,
        amendment_id=amendment_id,
        parent_id=parent_id,
        request=source_request,
    )
    sealed = capture.seal_result.population
    assert len(sealed.computations) == expected_attempts
    assert all(type(row.result) is TransitionApplied for row in sealed.computations)
    assert tuple(
        row.subject.plan_member for row in sealed.computations
    ) == capture.seal_kwargs["transition_context"].checked_plan.product.plan.members
    for row in sealed.computations:
        assert row.subject == row.attempt.subject == row.result.outcome.subject
        assert row.attempt.binding.selected_candidate is not None
        assert (
            row.attempt.binding.selected_candidate.resolved_path
            == row.subject.target.address.path
            == row.result.outcome.declared_target_path
            == row.result.outcome.resolved_target_path
        )
        assert row.live_witness is not None
        assert row.live_witness.subject == row.subject
        assert (
            row.live_witness.exact_node_replace_postcondition.postcondition_root
            == row.result.outcome.exact_node_replace_postcondition_root
        )
        assert row.subject.payload_snapshot.snapshot_root == (
            row.subject.payload_snapshot.recompute_root()
        )
        assert (
            row.result.outcome.transition_instant
            == row.subject.transition_instant
            == row.subject.plan_member.effective_date
        )
    check_finland_structural_replace_transition_population(sealed)
    assert type(capture.consumer_result) is FinlandStructuralReplaceConsumerAccount


@pytest.mark.parametrize(
    ("amendment_id", "parent_id", "source_request", "attempts"),
    (
        ("2026/87", "2023/127", _request_87(), 2),
        ("2026/100", "2024/716", _request_100(), 1),
    ),
)
def test_extended_call_edge_census(
    monkeypatch: pytest.MonkeyPatch,
    amendment_id: str,
    parent_id: str,
    source_request: FinlandSourceFormulaOccurrenceRequest,
    attempts: int,
) -> None:
    capture = _capture_route(
        monkeypatch,
        amendment_id=amendment_id,
        parent_id=parent_id,
        request=source_request,
        count_edges=True,
    )
    expected = {
        "_construct_checked_compiled_exact_section_replace": 1,
        "_build_checked_fixed_date_plan": 1,
        "_check_fixed_date_plan_route_entry": 1,
        "seal_finland_structural_replace_transition_population": 1,
        "bind_finland_exact_prestate": attempts,
        "check_finland_exact_prestate_binding": attempts * 3,
        "_admit_bound_attempt": attempts,
        "replace_at_witnessed": attempts,
        "check_finland_structural_replace_transition_computation": attempts * 2,
        "check_finland_structural_replace_transition_sequence": 2,
        "consume_finland_structural_replace_transition_outcomes": 1,
        "check_finland_structural_replace_consumer_result": 1,
    }
    assert capture.counts == expected


def test_six_nominal_species_are_reached_at_the_plan_bound_lower_boundary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _capture_route(monkeypatch)
    applied = capture.seal_result.population.computations
    assert {type(row.result) for row in applied} == {TransitionApplied}

    benign = _reseal(
        capture,
        state=capture.seal_result.fold_state,
        revision=len(applied),
    )
    assert {type(row.result) for row in benign.population.computations} == {
        TransitionBenignNoWrite
    }

    empty = IRNode(kind=IRNodeKind.BODY, label=None, text="", children=())
    rejected = _reseal(capture, state=empty)
    assert type(rejected.population.computations[0].result) is TransitionRejected

    before_snapshot = capture.seal_result.population.computations[0].before_snapshot
    assert before_snapshot is not None
    target = before_snapshot.to_ir_node()
    candidate = capture.seal_result.population.computations[0].attempt.binding
    selected = candidate.selected_candidate
    assert selected is not None
    from lawvm.core.tree_ops import resolve_required

    native = snapshot_native_mutation_path(
        selected.snapshot_local_coordinate,
        legal_path=selected.resolved_path,
    )
    assert native is not None
    section = resolve_required(target, native.native_path)
    duplicate = IRNode(
        kind=IRNodeKind.BODY,
        label=None,
        text="",
        children=(copy.deepcopy(section), copy.deepcopy(section)),
    )
    withheld = _reseal(capture, state=duplicate)
    assert type(withheld.population.computations[0].result) is TransitionWithheld

    unavailable = _reseal(capture, state=None)
    assert type(unavailable.population.computations[0].result) is TransitionUnavailable

    import lawvm.finland.structural_replace_transition as transition

    original_write = cast(Callable[..., Any], transition.replace_at_witnessed)

    def poisoned_write(*args: object, **kwargs: object) -> object:
        from lawvm.core.observed_write_audit import build_observed_write_audit

        write = original_write(*args, **kwargs)
        poisoned = replace(write.tree, text="outside-target poison")
        return replace(
            write,
            tree=poisoned,
            audit=build_observed_write_audit(
                cast(IRNode, args[0]),
                poisoned,
                write.receipt,
            ),
        )

    monkeypatch.setattr(transition, "replace_at_witnessed", poisoned_write)
    contradicted = _reseal(
        capture,
        state=capture.seal_kwargs["immediate_state"],
    )
    first = contradicted.population.computations[0]
    assert type(first.result) is TransitionContradicted
    assert first.failure_evidence is not None
    assert first.failure_evidence.candidate_snapshot is not None
    assert first.failure_evidence.returned_snapshot == first.before_snapshot
    assert (
        first.failure_evidence.committed_receipt_count,
        first.failure_evidence.committed_consequence_count,
        first.failure_evidence.successor_count,
    ) == (0, 0, 0)
    for computation in (
        *rejected.population.computations,
        *withheld.population.computations,
        *unavailable.population.computations,
        *contradicted.population.computations,
    ):
        assert computation.result.unresolved is not None


@pytest.mark.parametrize(
    ("relation", "expected_detail"),
    (
        ("foreign_receipt_identity", "receipt operation identity"),
        ("wrong_helper", "receipt helper"),
        ("wrong_action", "receipt action"),
        ("wrong_path", "receipt bound target"),
        ("receipt_audit_mismatch", "receipt/audit operation identity"),
    ),
)
def test_no_candidate_after_write_contradictions_retain_evidence_and_rollback(
    monkeypatch: pytest.MonkeyPatch,
    relation: str,
    expected_detail: str,
) -> None:
    capture = _capture_route(monkeypatch)
    import lawvm.finland.structural_replace_transition as transition

    original_write = cast(Callable[..., Any], transition.replace_at_witnessed)
    foreign_identity = "sha256:" + ("31" * 32)

    def poisoned_write(*args: object, **kwargs: object) -> object:
        write = original_write(*args, **kwargs)
        receipt = write.receipt
        audit = write.audit
        if relation == "foreign_receipt_identity":
            receipt = replace(receipt, op_id=foreign_identity)
        elif relation == "wrong_helper":
            receipt = replace(receipt, helper="foreign.replace_helper")
        elif relation == "wrong_action":
            receipt = replace(receipt, action="remove")
        elif relation == "wrong_path":
            receipt = replace(
                receipt,
                bound_target_path=(("section", "999"),),
            )
        else:
            audit = replace(audit, op_id=foreign_identity)
        return replace(
            write,
            tree="returned-tree-unavailable",
            receipt=receipt,
            audit=audit,
        )

    monkeypatch.setattr(transition, "replace_at_witnessed", poisoned_write)
    initial = capture.seal_kwargs["immediate_state"]
    initial_root = _root(initial)
    sealed = _reseal(capture, state=initial)
    first = sealed.population.computations[0]
    assert type(first.result) is TransitionContradicted
    assert first.result.reason_codes == ("write_evidence_contradicted",)
    assert first.result.outcome.before_state_root == initial_root
    assert first.result.outcome.after_state_root == initial_root
    assert first.result.outcome.candidate_after_state_root is None
    assert first.live_witness is None
    evidence = first.failure_evidence
    assert evidence is not None
    assert evidence.failure_stage == "write_evidence_contradicted"
    assert evidence.before_snapshot == first.before_snapshot
    assert evidence.returned_snapshot == first.before_snapshot
    assert evidence.candidate_snapshot is None
    assert evidence.receipt is not None
    assert evidence.audit is not None
    assert evidence.boundary is None
    assert evidence.rollback_root == initial_root
    assert (
        evidence.rollback_disposition
        is FinlandStructuralReplaceRollbackDisposition.ROLLED_BACK_NO_COMMITTED_OUTPUTS
    )
    assert (
        evidence.committed_receipt_count,
        evidence.committed_consequence_count,
        evidence.successor_count,
    ) == (0, 0, 0)
    assert expected_detail in evidence.detail
    assert sealed.fold_state is not None
    assert _root(sealed.fold_state) == initial_root
    assert not sealed.live_witnesses.witnesses


def test_malformed_witnessed_write_result_fails_loud_without_state_change(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _capture_route(monkeypatch)
    import lawvm.finland.structural_replace_transition as transition

    monkeypatch.setattr(
        transition,
        "replace_at_witnessed",
        lambda *_args, **_kwargs: object(),
    )
    initial = capture.seal_kwargs["immediate_state"]
    before = _root(initial)
    with pytest.raises(
        TypeError,
        match="FI_STRUCTURAL_REPLACE_WITNESSED_WRITE_RESULT_MALFORMED",
    ):
        _reseal(capture, state=initial)
    assert _root(initial) == before


def test_no_candidate_write_evidence_producer_precedence_guard_is_live(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _capture_route(monkeypatch)
    import lawvm.finland.structural_replace_transition as transition

    original_write = cast(Callable[..., Any], transition.replace_at_witnessed)

    def poisoned_write(*args: object, **kwargs: object) -> object:
        write = original_write(*args, **kwargs)
        return replace(
            write,
            tree="returned-tree-unavailable",
            receipt=replace(write.receipt, helper="foreign.replace_helper"),
        )

    monkeypatch.setattr(transition, "replace_at_witnessed", poisoned_write)
    monkeypatch.setattr(
        transition,
        "_detached_write_evidence_contradiction",
        lambda **_kwargs: None,
    )
    with pytest.raises(
        ValueError,
        match="FI_STRUCTURAL_REPLACE_TRANSITION_DISAGREEMENT",
    ):
        _reseal(capture, state=capture.seal_kwargs["immediate_state"])


def test_no_candidate_write_evidence_checker_guard_is_live(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _capture_route(monkeypatch)
    import lawvm.finland.structural_replace_transition as transition
    import lawvm.finland.structural_replace_transition_check as checker

    original_write = cast(Callable[..., Any], transition.replace_at_witnessed)

    def poisoned_write(*args: object, **kwargs: object) -> object:
        write = original_write(*args, **kwargs)
        return replace(
            write,
            tree="returned-tree-unavailable",
            receipt=replace(write.receipt, helper="foreign.replace_helper"),
        )

    monkeypatch.setattr(transition, "replace_at_witnessed", poisoned_write)
    sealed = _reseal(capture, state=capture.seal_kwargs["immediate_state"])
    contradicted = sealed.population.computations[0]
    unresolved = contradicted.result.unresolved
    evidence = contradicted.failure_evidence
    assert unresolved is not None
    assert evidence is not None
    forged_unresolved = replace(
        unresolved,
        reason_codes=("after_state_snapshot_unavailable",),
    )
    forged_evidence = replace(
        evidence,
        failure_stage="after_state_snapshot_unavailable",
    )
    forged_result = TransitionUnavailable(
        outcome=contradicted.result.outcome,
        unresolved=forged_unresolved,
        reason_codes=("after_state_snapshot_unavailable",),
    )
    forged_computation = replace(
        contradicted,
        result=forged_result,
        failure_evidence=forged_evidence,
    )
    member = capture.seal_kwargs["member_effect_population"].members[0]
    checked = check_finland_structural_replace_transition_computation(
        computation=forged_computation,
        member=member,
        checked_plan=capture.seal_kwargs["transition_context"].checked_plan,
        checked_handoff=capture.seal_kwargs["checked_handoff"],
    )
    assert type(checked) is FinlandStructuralReplaceTransitionDisagreement
    assert checked.code == "transition_relation_disagreement"
    assert checked.path == "computation"

    monkeypatch.setattr(
        checker,
        "_actual_write_contradictions",
        lambda _computation: (),
    )
    unchecked = check_finland_structural_replace_transition_computation(
        computation=forged_computation,
        member=member,
        checked_plan=capture.seal_kwargs["transition_context"].checked_plan,
        checked_handoff=capture.seal_kwargs["checked_handoff"],
    )
    assert type(unchecked) is FinlandStructuralReplaceTransitionAgreement


def _forge_coherent_receipt_hash_values(receipt: WriteReceipt) -> WriteReceipt:
    if type(receipt) is not WriteReceipt:
        raise TypeError("receipt must be exactly WriteReceipt")
    pre_hashes = dict(receipt.pre_hashes)
    post_hashes = dict(receipt.post_hashes)
    key = next(iter(pre_hashes))
    pre_hashes[key] = "sha256:" + ("ab" * 32)
    post_hashes[key] = "sha256:" + ("cd" * 32)
    return replace(receipt, pre_hashes=pre_hashes, post_hashes=post_hashes)


def test_candidate_receipt_forged_hash_values_contradict_write_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _capture_route(monkeypatch)
    import lawvm.finland.structural_replace_transition as transition
    import lawvm.finland.structural_replace_transition_check as checker

    original_write = cast(Callable[..., Any], transition.replace_at_witnessed)

    def poisoned_write(*args: object, **kwargs: object) -> object:
        write = original_write(*args, **kwargs)
        receipt = _forge_coherent_receipt_hash_values(write.receipt)
        receipt = replace(receipt, helper="foreign.replace_helper")
        return replace(write, receipt=receipt)

    monkeypatch.setattr(transition, "replace_at_witnessed", poisoned_write)
    sealed = _reseal(capture, state=capture.seal_kwargs["immediate_state"])
    first = sealed.population.computations[0]
    assert type(first.result) is TransitionContradicted
    assert first.result.reason_codes == ("write_evidence_contradicted",)
    evidence = first.failure_evidence
    assert evidence is not None
    assert evidence.failure_stage == "write_evidence_contradicted"
    assert evidence.candidate_snapshot is not None
    assert evidence.before_snapshot is not None
    assert evidence.receipt is not None
    before = evidence.before_snapshot.to_ir_node()
    candidate = evidence.candidate_snapshot.to_ir_node()
    tags = checker._candidate_receipt_hash_value_contradictions(
        before=before,
        candidate=candidate,
        receipt=evidence.receipt,
    )
    assert "candidate receipt pre-hash" in tags
    assert "candidate receipt post-hash" in tags
    assert checker._check_failure_evidence(first)


def test_candidate_receipt_hash_recompute_checker_guard_is_live(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _capture_route(monkeypatch)
    import lawvm.finland.structural_replace_transition as transition
    import lawvm.finland.structural_replace_transition_check as checker

    monkeypatch.setattr(
        checker,
        "_actual_write_contradictions",
        lambda _computation: (),
    )
    original_write = cast(Callable[..., Any], transition.replace_at_witnessed)

    def poisoned_write(*args: object, **kwargs: object) -> object:
        write = original_write(*args, **kwargs)
        receipt = _forge_coherent_receipt_hash_values(write.receipt)
        receipt = replace(receipt, helper="foreign.replace_helper")
        return replace(write, receipt=receipt)

    monkeypatch.setattr(transition, "replace_at_witnessed", poisoned_write)
    sealed = _reseal(capture, state=capture.seal_kwargs["immediate_state"])
    contradicted = sealed.population.computations[0]
    unresolved = contradicted.result.unresolved
    evidence = contradicted.failure_evidence
    assert unresolved is not None
    assert evidence is not None
    forged_unresolved = replace(
        unresolved,
        reason_codes=("after_state_snapshot_unavailable",),
    )
    forged_evidence = replace(
        evidence,
        failure_stage="after_state_snapshot_unavailable",
    )
    forged_result = TransitionUnavailable(
        outcome=contradicted.result.outcome,
        unresolved=forged_unresolved,
        reason_codes=("after_state_snapshot_unavailable",),
    )
    forged_computation = replace(
        contradicted,
        result=forged_result,
        failure_evidence=forged_evidence,
    )
    member = capture.seal_kwargs["member_effect_population"].members[0]
    checked = check_finland_structural_replace_transition_computation(
        computation=forged_computation,
        member=member,
        checked_plan=capture.seal_kwargs["transition_context"].checked_plan,
        checked_handoff=capture.seal_kwargs["checked_handoff"],
    )
    assert type(checked) is FinlandStructuralReplaceTransitionDisagreement
    assert checked.code == "transition_relation_disagreement"
    assert checked.path == "computation"

    monkeypatch.setattr(
        checker,
        "_candidate_receipt_hash_value_contradictions",
        lambda **_kwargs: (),
    )
    unchecked = check_finland_structural_replace_transition_computation(
        computation=forged_computation,
        member=member,
        checked_plan=capture.seal_kwargs["transition_context"].checked_plan,
        checked_handoff=capture.seal_kwargs["checked_handoff"],
    )
    assert type(unchecked) is FinlandStructuralReplaceTransitionAgreement


def test_applied_receipt_forged_hash_values_contradict_write_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _capture_route(monkeypatch)
    import lawvm.finland.structural_replace_transition_check as checker

    sealed = _reseal(capture, state=capture.seal_kwargs["immediate_state"])
    applied = sealed.population.computations[0]
    assert type(applied.result) is TransitionApplied
    witness = applied.live_witness
    assert witness is not None
    assert applied.before_snapshot is not None
    assert applied.returned_snapshot is not None
    forged_receipt = _forge_coherent_receipt_hash_values(witness.receipt)
    forged_witness = replace(witness, receipt=forged_receipt)
    forged_outcome = copy.copy(applied.result.outcome)
    object.__setattr__(
        forged_outcome,
        "receipt_root",
        structural_replace_receipt_root(forged_receipt),
    )
    object.__setattr__(
        forged_outcome,
        "outcome_root",
        recompute_finland_structural_replace_transition_outcome_root(forged_outcome),
    )
    forged_result = replace(applied.result, outcome=forged_outcome)
    forged_computation = replace(
        applied,
        result=forged_result,
        live_witness=forged_witness,
    )
    before = applied.before_snapshot.to_ir_node()
    after = applied.returned_snapshot.to_ir_node()
    tags = checker._candidate_receipt_hash_value_contradictions(
        before=before,
        candidate=after,
        receipt=forged_receipt,
    )
    assert "candidate receipt pre-hash" in tags
    assert "candidate receipt post-hash" in tags
    with pytest.raises(ValueError, match="applied write evidence contradicts"):
        checker._check_applied_write_evidence(forged_computation)
    member = capture.seal_kwargs["member_effect_population"].members[0]
    checked = check_finland_structural_replace_transition_computation(
        computation=forged_computation,
        member=member,
        checked_plan=capture.seal_kwargs["transition_context"].checked_plan,
        checked_handoff=capture.seal_kwargs["checked_handoff"],
    )
    assert type(checked) is FinlandStructuralReplaceTransitionDisagreement
    assert checked.code == "transition_relation_disagreement"
    assert checked.path == "computation"


def test_applied_receipt_hash_recompute_checker_guard_is_live(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _capture_route(monkeypatch)
    import lawvm.finland.structural_replace_transition_check as checker

    monkeypatch.setattr(
        checker,
        "_candidate_receipt_hash_value_contradictions",
        lambda **_kwargs: (),
    )
    sealed = _reseal(capture, state=capture.seal_kwargs["immediate_state"])
    applied = sealed.population.computations[0]
    witness = applied.live_witness
    assert witness is not None
    forged_receipt = _forge_coherent_receipt_hash_values(witness.receipt)
    forged_witness = replace(witness, receipt=forged_receipt)
    forged_outcome = copy.copy(applied.result.outcome)
    object.__setattr__(
        forged_outcome,
        "receipt_root",
        structural_replace_receipt_root(forged_receipt),
    )
    object.__setattr__(
        forged_outcome,
        "outcome_root",
        recompute_finland_structural_replace_transition_outcome_root(forged_outcome),
    )
    forged_result = replace(applied.result, outcome=forged_outcome)
    forged_computation = replace(
        applied,
        result=forged_result,
        live_witness=forged_witness,
    )
    member = capture.seal_kwargs["member_effect_population"].members[0]
    checked = check_finland_structural_replace_transition_computation(
        computation=forged_computation,
        member=member,
        checked_plan=capture.seal_kwargs["transition_context"].checked_plan,
        checked_handoff=capture.seal_kwargs["checked_handoff"],
    )
    assert type(checked) is FinlandStructuralReplaceTransitionDisagreement
    assert checked.code == "transition_relation_disagreement"

    assert applied.before_snapshot is not None
    assert applied.returned_snapshot is not None
    before_node = applied.before_snapshot.to_ir_node()
    after_node = applied.returned_snapshot.to_ir_node()

    monkeypatch.setattr(
        checker,
        "check_finland_exact_replace_live_witness",
        lambda **_kwargs: (before_node, after_node),
    )
    monkeypatch.setattr(checker, "_check_applied_write_evidence", lambda _computation: None)
    unchecked = check_finland_structural_replace_transition_computation(
        computation=forged_computation,
        member=member,
        checked_plan=capture.seal_kwargs["transition_context"].checked_plan,
        checked_handoff=capture.seal_kwargs["checked_handoff"],
    )
    assert type(unchecked) is FinlandStructuralReplaceTransitionAgreement


@pytest.mark.parametrize("mode", ("observe", "block"))
def test_genuine_idempotence_is_benign_in_ordinary_and_strict_modes(
    monkeypatch: pytest.MonkeyPatch,
    mode: PhaseLocalAdmissionMode,
) -> None:
    capture = _capture_route(monkeypatch)
    replayed = _reseal(
        capture,
        state=capture.seal_result.fold_state,
        revision=2,
        mode=mode,
    )
    for computation in replayed.population.computations:
        assert type(computation.result) is TransitionBenignNoWrite
        assert computation.result.outcome.idempotence_account is not None
        assert computation.result.outcome.before_state_root == (
            computation.result.outcome.after_state_root
        )


def test_fixed_applied_validator_result_blocks_public_installation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.finland.exact_node_replace_seal_adapter as adapter

    calls = 0

    def fixed_none(**_kwargs: object) -> None:
        nonlocal calls
        calls += 1

    monkeypatch.setattr(
        adapter,
        "require_checked_exact_node_replace_for_applied_seal",
        fixed_none,
    )
    public_error, installation_calls, process_result = (
        _run_public_route_with_install_count(monkeypatch)
    )
    assert calls == 2
    assert public_error is None
    assert type(process_result) is FinlandProcessPhaseResult
    assert len(process_result.checked_transition_history_evidence) == 1
    evidence = process_result.checked_transition_history_evidence[0]
    assert (
        evidence.wave_evidence.consumer_disposition
        is TimelineCompositionConsumerDisposition.BLOCKED
    )
    assert evidence.account.influence_count > 0
    assert installation_calls == 0


def test_fixed_no_write_validator_result_blocks_benign_fold(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.finland.exact_node_replace_seal_adapter as adapter

    capture = _capture_route(monkeypatch)
    landed = capture.seal_result.fold_state
    assert landed is not None
    monkeypatch.undo()
    calls = 0
    installation_calls = 0
    original_with_ir = ReplayState.with_ir

    def fixed_none(**_kwargs: object) -> None:
        nonlocal calls
        calls += 1

    def counted_with_ir(self: ReplayState, ir: IRNode) -> ReplayState:
        nonlocal installation_calls
        installation_calls += 1
        return original_with_ir(self, ir)

    monkeypatch.setattr(
        adapter,
        "require_checked_exact_node_replace_for_no_write_seal",
        fixed_none,
    )
    monkeypatch.setattr(ReplayState, "with_ir", counted_with_ir)
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    process_result = process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=ReplayState(ir=copy.deepcopy(landed), revision=2),
            ctx=context,
            replay_mode="legal_pit",
            parent_id="2023/127",
            corpus=corpus,
            source_formula_occurrence_request=_request_87(),
        ),
        ProcessAmendmentSinks(source_formula_occurrence_results_out=[]),
    )
    assert calls == 2
    assert type(process_result) is FinlandProcessPhaseResult
    assert len(process_result.checked_transition_history_evidence) == 1
    evidence = process_result.checked_transition_history_evidence[0]
    assert (
        evidence.wave_evidence.consumer_disposition
        is TimelineCompositionConsumerDisposition.BLOCKED
    )
    assert installation_calls == 0


def test_fixed_no_write_validator_result_is_transition_disagreement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _capture_route(monkeypatch)
    landed = capture.seal_result.fold_state
    assert landed is not None
    benign = _reseal(capture, state=landed, revision=2)
    computation = benign.population.computations[0]
    assert type(computation.result) is TransitionBenignNoWrite

    import lawvm.finland.exact_node_replace_seal_adapter as adapter

    monkeypatch.setattr(
        adapter,
        "require_checked_exact_node_replace_for_no_write_seal",
        lambda **_kwargs: None,
    )
    checked = check_finland_structural_replace_transition_computation(
        computation=computation,
        member=capture.seal_kwargs["member_effect_population"].members[0],
        checked_plan=capture.seal_kwargs["transition_context"].checked_plan,
        checked_handoff=capture.seal_kwargs["checked_handoff"],
    )
    assert type(checked) is FinlandStructuralReplaceTransitionDisagreement
    assert "checked postcondition carrier" in checked.detail


def test_foreign_checked_validator_result_blocks_public_installation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _capture_route(monkeypatch)
    foreign_witness = capture.seal_result.population.computations[1].live_witness
    assert foreign_witness is not None
    foreign = foreign_witness.exact_node_replace_postcondition
    monkeypatch.undo()

    import lawvm.finland.exact_node_replace_seal_adapter as adapter

    monkeypatch.setattr(
        adapter,
        "require_checked_exact_node_replace_for_applied_seal",
        lambda **_kwargs: foreign,
    )
    public_error, installation_calls, process_result = (
        _run_public_route_with_install_count(monkeypatch)
    )
    assert public_error is None
    assert type(process_result) is FinlandProcessPhaseResult
    assert len(process_result.checked_transition_history_evidence) == 1
    evidence = process_result.checked_transition_history_evidence[0]
    assert (
        evidence.wave_evidence.consumer_disposition
        is TimelineCompositionConsumerDisposition.BLOCKED
    )
    assert installation_calls == 0


def test_producer_validator_result_binding_guard_is_live(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _capture_route(monkeypatch)
    foreign_witness = capture.seal_result.population.computations[1].live_witness
    assert foreign_witness is not None
    foreign = foreign_witness.exact_node_replace_postcondition
    monkeypatch.undo()

    import lawvm.finland.exact_node_replace_seal_adapter as adapter

    monkeypatch.setattr(
        adapter,
        "require_checked_exact_node_replace_for_applied_seal",
        lambda **_kwargs: foreign,
    )
    monkeypatch.setattr(
        adapter,
        "check_finland_exact_node_replace_checked_postcondition",
        lambda **_kwargs: foreign,
    )
    public_error, installation_calls, _process_result = (
        _run_public_route_with_install_count(monkeypatch)
    )
    assert public_error is None
    assert installation_calls == 1


def test_live_witness_validator_result_binding_guard_is_live(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _capture_route(monkeypatch)
    computation = capture.seal_result.population.computations[0]
    witness = computation.live_witness
    before_snapshot = computation.before_snapshot
    returned_snapshot = computation.returned_snapshot
    assert witness is not None
    assert before_snapshot is not None
    assert returned_snapshot is not None
    member = capture.seal_kwargs["member_effect_population"].members[0]

    import lawvm.finland.exact_node_replace_seal_adapter as adapter

    monkeypatch.setattr(
        adapter,
        "require_checked_exact_node_replace_for_applied_seal",
        lambda **_kwargs: None,
    )
    with pytest.raises(TypeError, match="checked postcondition carrier"):
        check_finland_exact_replace_live_witness(
            subject=computation.subject,
            member=member,
            result=cast(TransitionApplied, computation.result),
            before_tree=before_snapshot.to_ir_node(),
            after_tree=returned_snapshot.to_ir_node(),
            live_witness=witness,
        )
    monkeypatch.setattr(
        adapter,
        "check_finland_exact_node_replace_checked_postcondition",
        lambda **_kwargs: witness.exact_node_replace_postcondition,
    )
    checked_nodes = check_finland_exact_replace_live_witness(
        subject=computation.subject,
        member=member,
        result=cast(TransitionApplied, computation.result),
        before_tree=before_snapshot.to_ir_node(),
        after_tree=returned_snapshot.to_ir_node(),
        live_witness=witness,
    )
    assert len(checked_nodes) == 2


@pytest.mark.parametrize(
    "poison",
    ("payload", "subject", "receipt", "audit", "footprint", "missing_receipt"),
)
def test_equal_roots_do_not_discharge_a_poisoned_benign_relation(
    monkeypatch: pytest.MonkeyPatch,
    poison: str,
) -> None:
    capture = _capture_route(monkeypatch)
    replayed = _reseal(
        capture,
        state=capture.seal_result.fold_state,
        revision=2,
    )
    first, second = replayed.population.computations
    account = first.result.outcome.idempotence_account
    assert account is not None
    if poison == "missing_receipt":
        live_witness = copy.copy(first.live_witness)
        assert live_witness is not None
        object.__setattr__(live_witness, "receipt", None)
        with pytest.raises((TypeError, ValueError)):
            check_finland_exact_replace_live_witness(
                subject=first.subject,
                member=capture.seal_kwargs["member_effect_population"].members[0],
                result=cast(
                    TransitionApplied | TransitionBenignNoWrite,
                    first.result,
                ),
                before_tree=live_witness.before_snapshot.to_ir_node(),
                after_tree=live_witness.after_snapshot.to_ir_node(),
                live_witness=live_witness,
            )
        return
    forged = copy.copy(account)
    checked_subject = first.subject
    if poison == "payload":
        object.__setattr__(forged, "requested_payload_root", "sha256:" + ("11" * 32))
    elif poison == "subject":
        checked_subject = second.subject
    elif poison == "receipt":
        object.__setattr__(forged, "receipt_op_id", second.attempt.member_identity)
    elif poison == "audit":
        object.__setattr__(forged, "audit_status", "violation")
    else:
        object.__setattr__(forged, "unexplained_boundary_path_count", 1)
    if poison != "subject":
        object.__setattr__(
            forged,
            "account_root",
            recompute_finland_exact_replace_idempotence_root(forged),
        )
    with pytest.raises(ValueError):
        check_finland_exact_replace_idempotence_account(
            forged,
            subject=checked_subject,
        )


@pytest.mark.parametrize("mode", ("observe", "block"))
def test_no_candidate_is_rejected_without_write_in_both_modes(
    monkeypatch: pytest.MonkeyPatch,
    mode: PhaseLocalAdmissionMode,
) -> None:
    capture = _capture_route(monkeypatch)
    empty = IRNode(kind=IRNodeKind.BODY, label=None, text="", children=())
    result = _reseal(capture, state=empty, mode=mode)
    assert all(
        type(computation.result) is TransitionRejected
        for computation in result.population.computations
    )
    assert not result.live_witnesses.witnesses


@pytest.mark.parametrize("mode", ("observe", "block"))
def test_nested_only_same_label_scope_is_rejected_without_write_in_both_modes(
    monkeypatch: pytest.MonkeyPatch,
    mode: PhaseLocalAdmissionMode,
) -> None:
    capture = _capture_route(
        monkeypatch,
        amendment_id="2026/100",
        parent_id="2024/716",
        request=_request_100(),
    )
    nested_only = _nested_only_replication_state(capture)
    computation = capture.seal_result.population.computations[0]
    member = capture.seal_kwargs["member_effect_population"].members[0]
    binding = bind_finland_exact_prestate(
        subject=computation.subject,
        member=member,
        affected_work_id=computation.subject.plan_member.affected_work_id,
        immediate_state=nested_only,
        state_revision=0,
        attempt_order=0,
    )
    assert (
        binding.terminal
        is FinlandExactPrestateBindingTerminal.BINDING_NO_ELIGIBLE_CANDIDATE
    )
    assert len(binding.candidate_population) == 1
    row = binding.candidate_population[0]
    assert row.resolved_path == (("chapter", "9"), ("section", "1"))
    assert (
        row.source_target_predicate_disposition
        is FinlandExactPrestateTargetPredicateDisposition
        .REJECTED_CANONICAL_SCOPE_MISMATCH
    )
    assert (
        row.eligibility_terminal
        is FinlandExactPrestateEligibilityTerminal.REJECTED_BY_EXACT_PREDICATE
    )
    sealed = _reseal(capture, state=nested_only, mode=mode)
    assert type(sealed.population.computations[0].result) is TransitionRejected
    assert (
        sealed.population.computations[0].result.reason_codes
        == ("binding_no_eligible_candidate",)
    )
    assert not sealed.live_witnesses.witnesses


def test_producer_exact_address_predicate_guard_is_live(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _capture_route(
        monkeypatch,
        amendment_id="2026/100",
        parent_id="2024/716",
        request=_request_100(),
    )
    nested_only = _nested_only_replication_state(capture)
    computation = capture.seal_result.population.computations[0]
    member = capture.seal_kwargs["member_effect_population"].members[0]
    import lawvm.finland.exact_prestate_binding_check as binding_checker

    monkeypatch.setattr(
        binding_checker,
        "finland_exact_prestate_candidate_matches_declared_target",
        lambda *, canonical_address, declared_target_path: (
            canonical_address is not None
            and canonical_address[-1] == declared_target_path[-1]
        ),
    )
    with pytest.raises(ValueError, match="canonical address"):
        bind_finland_exact_prestate(
            subject=computation.subject,
            member=member,
            affected_work_id=computation.subject.plan_member.affected_work_id,
            immediate_state=nested_only,
            state_revision=0,
            attempt_order=0,
        )


def test_binding_checker_exact_address_reconstruction_guard_is_live(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _capture_route(
        monkeypatch,
        amendment_id="2026/100",
        parent_id="2024/716",
        request=_request_100(),
    )
    nested_only = _nested_only_replication_state(capture)
    computation = capture.seal_result.population.computations[0]
    member = capture.seal_kwargs["member_effect_population"].members[0]
    binding = bind_finland_exact_prestate(
        subject=computation.subject,
        member=member,
        affected_work_id=computation.subject.plan_member.affected_work_id,
        immediate_state=nested_only,
        state_revision=0,
        attempt_order=0,
    )
    forged = _forge_selected_binding_at_nested_scope(binding)
    snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=nested_only)
    with pytest.raises(ValueError, match="canonical address"):
        check_finland_exact_prestate_binding(
            forged,
            prestate_snapshot=snapshot,
            planning_envelope=forged.planning_envelope,
        )

    import lawvm.finland.exact_prestate_binding_check as binding_checker

    monkeypatch.setattr(
        binding_checker,
        "_candidate_address_joins_declared_target",
        lambda **_kwargs: True,
    )
    with pytest.raises(ValueError, match="canonical address"):
        check_finland_exact_prestate_binding(
            forged,
            prestate_snapshot=snapshot,
            planning_envelope=forged.planning_envelope,
        )


def test_binding_checker_coordinate_resolved_path_join_guard_is_live(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _capture_route(
        monkeypatch,
        amendment_id="2026/100",
        parent_id="2024/716",
        request=_request_100(),
    )
    nested_only = _nested_only_replication_state(capture)
    computation = capture.seal_result.population.computations[0]
    member = capture.seal_kwargs["member_effect_population"].members[0]
    binding = bind_finland_exact_prestate(
        subject=computation.subject,
        member=member,
        affected_work_id=computation.subject.plan_member.affected_work_id,
        immediate_state=nested_only,
        state_revision=0,
        attempt_order=0,
    )
    forged = _forge_candidate_resolved_path_while_keeping_coordinate(
        binding,
        resolved_path=binding.declared_target_path,
    )
    snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=nested_only)
    with pytest.raises(ValueError, match="snapshot-local coordinate"):
        check_finland_exact_prestate_binding(
            forged,
            prestate_snapshot=snapshot,
            planning_envelope=forged.planning_envelope,
        )

    import lawvm.finland.exact_prestate_binding_check as binding_checker

    monkeypatch.setattr(
        binding_checker,
        "_candidate_address_joins_declared_target",
        lambda **_kwargs: True,
    )
    with pytest.raises(ValueError, match="snapshot-local coordinate"):
        check_finland_exact_prestate_binding(forged)

    with pytest.raises(ValueError, match="snapshot-local coordinate"):
        check_finland_exact_prestate_binding(
            forged,
            prestate_snapshot=snapshot,
            planning_envelope=forged.planning_envelope,
        )


def test_transition_checker_exact_address_reconstruction_guard_is_live(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _capture_route(
        monkeypatch,
        amendment_id="2026/100",
        parent_id="2024/716",
        request=_request_100(),
    )
    computation = _reroot_positive_computation_to_nested_scope(
        capture.seal_result.population.computations[0]
    )
    checked = check_finland_structural_replace_transition_computation(
        computation=computation,
        member=capture.seal_kwargs["member_effect_population"].members[0],
        checked_plan=capture.seal_kwargs["transition_context"].checked_plan,
        checked_handoff=capture.seal_kwargs["checked_handoff"],
    )
    assert type(checked) is FinlandStructuralReplaceTransitionDisagreement
    assert checked.code == "transition_relation_disagreement"
    assert checked.path == "computation"
    assert (
        checked.detail
        == "selected candidate canonical address does not equal declared target"
    )

    import lawvm.finland.structural_replace_transition_check as transition_checker

    monkeypatch.setattr(
        transition_checker,
        "_check_selected_candidate_declared_target_relation",
        lambda **_kwargs: None,
    )
    without_guard = check_finland_structural_replace_transition_computation(
        computation=computation,
        member=capture.seal_kwargs["member_effect_population"].members[0],
        checked_plan=capture.seal_kwargs["transition_context"].checked_plan,
        checked_handoff=capture.seal_kwargs["checked_handoff"],
    )
    assert type(without_guard) is FinlandStructuralReplaceTransitionDisagreement
    assert without_guard.detail != checked.detail


def test_consumer_checker_exact_address_reconstruction_guard_is_live(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _capture_route(
        monkeypatch,
        amendment_id="2026/100",
        parent_id="2024/716",
        request=_request_100(),
    )
    account = capture.consumer_result
    assert type(account) is FinlandStructuralReplaceConsumerAccount
    disposition = copy.copy(account.dispositions[0])
    nested_path = (("chapter", "9"), ("section", "1"))
    object.__setattr__(disposition, "resolved_target_path", nested_path)

    import lawvm.finland.structural_replace_transition_consumer_check as consumer_checker

    object.__setattr__(
        disposition,
        "disposition_root",
        consumer_checker._recompute_disposition_root(disposition),
    )
    forged_account = copy.copy(account)
    object.__setattr__(forged_account, "dispositions", (disposition,))
    object.__setattr__(forged_account, "covered_target_paths", (nested_path,))
    object.__setattr__(
        forged_account,
        "account_root",
        consumer_checker._recompute_account_root(forged_account),
    )
    final_fold = capture.seal_result.fold_state
    assert final_fold is not None
    kwargs = {
        "checked_population": capture.seal_result.checked_population,
        "checked_plan": capture.seal_kwargs["transition_context"].checked_plan,
        "checked_handoff": capture.seal_kwargs["checked_handoff"],
        "attempt_population": capture.seal_result.attempt_population,
        "member_effect_population": capture.seal_kwargs[
            "member_effect_population"
        ],
        "transition_context": capture.seal_kwargs["transition_context"],
        "initial_snapshot": ImmutableIRStateSnapshot(
            exclusively_owned_root=capture.seal_kwargs["immediate_state"]
        ),
        "final_private_fold_snapshot": ImmutableIRStateSnapshot(
            exclusively_owned_root=final_fold
        ),
        "result": forged_account,
    }
    checked = consumer_checker.check_finland_structural_replace_consumer_result(
        **kwargs
    )
    assert type(checked) is FinlandStructuralReplaceConsumerDisagreement
    assert "canonical address" in checked.detail

    monkeypatch.setattr(
        consumer_checker,
        "_check_successor_declared_target_relation",
        lambda **_kwargs: None,
    )
    unchecked = consumer_checker.check_finland_structural_replace_consumer_result(
        **kwargs
    )
    assert type(unchecked) is FinlandStructuralReplaceConsumerAgreement


def test_nested_only_same_label_scope_blocks_public_route_without_installation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _capture_route(
        monkeypatch,
        amendment_id="2026/100",
        parent_id="2024/716",
        request=_request_100(),
    )
    nested_only = _nested_only_replication_state(capture)
    monkeypatch.undo()
    original_with_ir = ReplayState.with_ir
    installation_calls = 0

    def counted_with_ir(self: ReplayState, ir: IRNode) -> ReplayState:
        nonlocal installation_calls
        installation_calls += 1
        return original_with_ir(self, ir)

    monkeypatch.setattr(ReplayState, "with_ir", counted_with_ir)
    corpus = get_corpus()
    parent_xml = corpus.read_source("2024/716")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    process_result = process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id="2026/100",
            state=ReplayState(ir=nested_only),
            ctx=context,
            replay_mode="legal_pit",
            parent_id="2024/716",
            corpus=corpus,
            source_formula_occurrence_request=_request_100(),
        ),
        ProcessAmendmentSinks(source_formula_occurrence_results_out=[]),
    )
    # Nested-only same-label host state disagrees the parser-operation
    # partition before the checked seal/consumer waist; public installation
    # must still remain withheld (no with_ir fold). Required-effect history
    # ownership is the source-compilation unresolved arm, not a checked wave.
    assert type(process_result) is FinlandProcessPhaseResult
    assert process_result.checked_transition_history_evidence == ()
    assert len(process_result.source_compilation_history_accounts) == 1
    account = process_result.source_compilation_history_accounts[0]
    provenance = account.source_compilation_provenance
    assert provenance is not None
    assert provenance.retained_source_negative_count >= 1
    assert all(
        type(row.disposition) is TimelineSourceCompilationSourceNegativeArm
        for row in provenance.unit_rows
    )
    unresolved = tuple(
        terminal
        for terminal in account.member_terminals
        if type(terminal) is TimelineRequiredEffectUnresolvedInput
    )
    assert unresolved
    assert all(
        terminal.source_terminal_kind
        is TimelineHistoryInputSourceTerminalKind.SOURCE_COMPILATION_UNIT_UNRESOLVED
        and terminal.compiled_occurrence_root is None
        and terminal.plan_member_ref is None
        and terminal.checked_transition_outcome_root is None
        for terminal in unresolved
    )
    assert len(process_result.parser_operation_partition_results) == 1
    assert type(process_result.parser_operation_partition_results[0]) is (
        ParserOperationPartitionDisagreement
    )
    assert installation_calls == 0


def test_failed_first_attempt_then_successful_second_remains_publicly_blocked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    import lawvm.finland.structural_replace_transition as transition

    original_write = cast(Callable[..., object], transition.replace_at_witnessed)
    calls = 0

    def fail_first(*args: object, **kwargs: object) -> object:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ValueError("synthetic first private write failure")
        return original_write(*args, **kwargs)

    monkeypatch.setattr(transition, "replace_at_witnessed", fail_first)
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    initial = ReplayState(ir=copy.deepcopy(context.base_ir))
    before = _root(initial.ir)
    process_result = process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=initial,
            ctx=context,
            replay_mode="legal_pit",
            parent_id="2023/127",
            corpus=corpus,
            source_formula_occurrence_request=_request_87(),
        ),
        ProcessAmendmentSinks(
            source_formula_occurrence_results_out=[],
        ),
    )
    assert type(process_result) is FinlandProcessPhaseResult
    assert len(process_result.checked_transition_history_evidence) == 1
    evidence = process_result.checked_transition_history_evidence[0]
    assert (
        evidence.wave_evidence.consumer_disposition
        is TimelineCompositionConsumerDisposition.BLOCKED
    )
    bodies = evidence.ingress.transition_bodies
    assert bodies is not None
    assert type(bodies.consumer_result) is FinlandStructuralReplaceConsumerBlocked
    assert tuple(
        type(item).__name__ for item in bodies.consumer_result.dispositions
    ) == ("ReplaceUnavailableAttempt", "ReplaceSuccessorInput")
    assert _root(initial.ir) == before
    assert bodies.checked_population.population.computations[0].failure_evidence is not None
    assert bodies.checked_population.population.computations[1].live_witness is not None


def test_wrong_occurrence_attachment_is_a_typed_checker_disagreement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _capture_route(monkeypatch)
    first, second = capture.seal_result.population.computations
    forged = copy.copy(first)
    object.__setattr__(forged, "subject", second.subject)
    member = capture.seal_kwargs["member_effect_population"].members[0]
    checked = check_finland_structural_replace_transition_computation(
        computation=forged,
        member=member,
        checked_plan=capture.seal_kwargs["transition_context"].checked_plan,
        checked_handoff=capture.seal_kwargs["checked_handoff"],
    )
    assert type(checked) is FinlandStructuralReplaceTransitionDisagreement
    assert checked.code == "transition_relation_disagreement"
    assert checked.path == "computation"
    assert "subject" in checked.detail or "source occurrence" in checked.detail


@pytest.mark.parametrize(
    ("field_name", "value"),
    (
        ("transition_instant", "2026-01-27"),
        ("before_state_root", "sha256:" + ("22" * 32)),
        ("state_revision", 7),
    ),
)
def test_wrong_instant_prestate_or_revision_is_a_checker_disagreement(
    monkeypatch: pytest.MonkeyPatch,
    field_name: str,
    value: object,
) -> None:
    capture = _capture_route(monkeypatch)
    computation = copy.copy(capture.seal_result.population.computations[0])
    result = copy.copy(computation.result)
    outcome = copy.copy(result.outcome)
    object.__setattr__(outcome, field_name, value)
    object.__setattr__(result, "outcome", outcome)
    object.__setattr__(computation, "result", result)
    checked = check_finland_structural_replace_transition_computation(
        computation=computation,
        member=capture.seal_kwargs["member_effect_population"].members[0],
        checked_plan=capture.seal_kwargs["transition_context"].checked_plan,
        checked_handoff=capture.seal_kwargs["checked_handoff"],
    )
    assert type(checked) is FinlandStructuralReplaceTransitionDisagreement
    assert checked.path == "computation"


def test_wrong_checked_plan_and_swapped_member_order_are_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    primary = _capture_route(monkeypatch)
    monkeypatch.undo()
    replication = _capture_route(
        monkeypatch,
        amendment_id="2026/100",
        parent_id="2024/716",
        request=_request_100(),
    )
    computation = primary.seal_result.population.computations[0]
    wrong_plan = check_finland_structural_replace_transition_computation(
        computation=computation,
        member=primary.seal_kwargs["member_effect_population"].members[0],
        checked_plan=replication.seal_kwargs["transition_context"].checked_plan,
        checked_handoff=replication.seal_kwargs["checked_handoff"],
    )
    assert type(wrong_plan) is FinlandStructuralReplaceTransitionDisagreement

    population = copy.copy(primary.seal_result.population)
    object.__setattr__(
        population,
        "computations",
        tuple(reversed(population.computations)),
    )
    with pytest.raises(ValueError, match="order"):
        check_finland_structural_replace_transition_sequence(
            population=population,
            agreements=primary.seal_result.checked_population.agreements,
            attempt_population=primary.seal_result.attempt_population,
            context=primary.seal_kwargs["transition_context"],
            checked_handoff=primary.seal_kwargs["checked_handoff"],
            member_effect_population=primary.seal_kwargs[
                "member_effect_population"
            ],
            initial_snapshot=ImmutableIRStateSnapshot(
                exclusively_owned_root=primary.seal_kwargs["immediate_state"]
            ),
        )


def test_wrong_occurrence_attachment_cannot_cross_the_public_receiving_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    baseline = _capture_route(monkeypatch)
    wrong_subject = baseline.seal_result.population.computations[1].subject
    monkeypatch.undo()
    import lawvm.finland.structural_replace_transition as transition

    original = cast(
        Callable[..., tuple[object, IRNode | None]],
        transition._build_finland_structural_replace_transition,
    )

    def attach_wrong_subject(
        **kwargs: Any,
    ) -> tuple[object, IRNode | None]:
        computation, state = original(**kwargs)
        if kwargs["attempt_order"] == 0:
            forged = copy.copy(computation)
            object.__setattr__(forged, "subject", wrong_subject)
            return forged, state
        return computation, state

    monkeypatch.setattr(
        transition,
        "_build_finland_structural_replace_transition",
        attach_wrong_subject,
    )
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    initial = ReplayState(ir=copy.deepcopy(context.base_ir))
    before = _root(initial.ir)
    with pytest.raises(
        ValueError,
        match="FI_STRUCTURAL_REPLACE_TRANSITION_DISAGREEMENT",
    ):
        process_muutoslaki(
            ProcessAmendmentRequest(
                amendment_id="2026/87",
                state=initial,
                ctx=context,
                replay_mode="legal_pit",
                parent_id="2023/127",
                corpus=corpus,
                source_formula_occurrence_request=_request_87(),
            ),
            ProcessAmendmentSinks(source_formula_occurrence_results_out=[]),
        )
    assert _root(initial.ir) == before


def test_consumer_checker_joins_consistently_rerooted_subject_to_supplied_plan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    probe = _run_consistently_rerooted_consumer_probe(
        monkeypatch,
        disable_subject_join=False,
    )
    assert type(probe.transition_check) is FinlandStructuralReplaceTransitionDisagreement
    assert probe.transition_check.code == "transition_relation_disagreement"
    assert probe.transition_check.path == "computation"
    assert type(probe.consumer_check) is FinlandStructuralReplaceConsumerDisagreement
    assert probe.consumer_check.code == "consumer_relation_disagreement"
    assert probe.consumer_check.path == "consumer_result"
    assert probe.public_error is not None
    assert "FI_STRUCTURAL_REPLACE_CONSUMER_DISAGREEMENT" in str(
        probe.public_error
    )
    assert probe.installation_calls == 0


def test_consumer_subject_plan_join_guard_is_live_before_installation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    probe = _run_consistently_rerooted_consumer_probe(
        monkeypatch,
        disable_subject_join=True,
    )
    assert type(probe.transition_check) is FinlandStructuralReplaceTransitionDisagreement
    assert type(probe.consumer_check) is FinlandStructuralReplaceConsumerAgreement
    assert probe.public_error is None
    assert probe.installation_calls == 1


@pytest.mark.parametrize(
    "variant",
    ("receipt_commitment", "audit_body", "boundary_body"),
)
def test_consumer_rederives_consistently_rerooted_transition_bodies(
    monkeypatch: pytest.MonkeyPatch,
    variant: str,
) -> None:
    probe = _run_consistently_rerooted_outcome_probe(
        monkeypatch,
        variant=variant,
        disable_transition_rederivation=False,
    )
    assert type(probe.transition_check) is FinlandStructuralReplaceTransitionDisagreement
    assert probe.transition_check.path == "computation"
    assert type(probe.consumer_check) is FinlandStructuralReplaceConsumerDisagreement
    assert probe.consumer_check.path == "consumer_result"
    assert probe.public_error is not None
    assert "FI_STRUCTURAL_REPLACE_CONSUMER_DISAGREEMENT" in str(
        probe.public_error
    )
    assert probe.installation_calls == 0


def test_consumer_transition_rederivation_guard_is_live_before_installation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    probe = _run_consistently_rerooted_outcome_probe(
        monkeypatch,
        variant="receipt_commitment",
        disable_transition_rederivation=True,
    )
    assert type(probe.transition_check) is FinlandStructuralReplaceTransitionDisagreement
    assert type(probe.consumer_check) is FinlandStructuralReplaceConsumerAgreement
    assert probe.public_error is None
    assert probe.installation_calls == 1


def test_complete_denominator_keeps_distinct_equal_occurrences_and_checker_detects_drop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _capture_route(monkeypatch)
    computation = capture.seal_result.population.computations[0]
    subject = computation.subject
    member = capture.seal_kwargs["member_effect_population"].members[0]
    payload = subject.payload_snapshot.to_ir_node()
    duplicate = IRNode(
        kind=IRNodeKind.BODY,
        label=None,
        text="",
        children=(copy.deepcopy(payload), copy.deepcopy(payload)),
    )
    binding = bind_finland_exact_prestate(
        subject=subject,
        member=member,
        affected_work_id=subject.plan_member.affected_work_id,
        immediate_state=duplicate,
        state_revision=0,
        attempt_order=0,
    )
    assert binding.terminal is FinlandExactPrestateBindingTerminal.BINDING_WITHHELD_AMBIGUOUS
    assert len(binding.candidate_population) == 2
    assert (
        binding.candidate_population[0].target_subtree_root
        == binding.candidate_population[1].target_subtree_root
    )
    assert (
        binding.candidate_population[0].snapshot_local_coordinate
        != binding.candidate_population[1].snapshot_local_coordinate
    )

    forged = copy.copy(binding)
    object.__setattr__(forged, "candidate_population", binding.candidate_population[:1])
    object.__setattr__(
        forged,
        "binding_root",
        recompute_finland_exact_prestate_binding_root(forged),
    )
    with pytest.raises(ValueError, match="candidate denominator"):
        check_finland_exact_prestate_binding(
            forged,
            prestate_snapshot=ImmutableIRStateSnapshot(
                exclusively_owned_root=duplicate
            ),
            planning_envelope=forged.planning_envelope,
        )


def test_empty_body_is_a_computed_zero_denominator_not_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _capture_route(monkeypatch)
    computation = capture.seal_result.population.computations[0]
    subject = computation.subject
    member = capture.seal_kwargs["member_effect_population"].members[0]
    empty = IRNode(kind=IRNodeKind.BODY, label=None, text="", children=())
    binding = bind_finland_exact_prestate(
        subject=subject,
        member=member,
        affected_work_id=subject.plan_member.affected_work_id,
        immediate_state=empty,
        state_revision=0,
        attempt_order=0,
    )
    assert binding.terminal is FinlandExactPrestateBindingTerminal.BINDING_NO_ELIGIBLE_CANDIDATE
    assert binding.candidate_population == ()
    assert binding.planning_envelope is not None


def test_structural_frame_allows_complete_payload_descendant_change_only() -> None:
    before_target = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        text="before",
        children=(
            IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="a", children=()),
            IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="b", children=()),
        ),
    )
    after_target = replace(
        before_target,
        text="after",
        children=(
            IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="changed", children=()),
            IRNode(kind=IRNodeKind.SUBSECTION, label="3", text="inserted", children=()),
        ),
    )
    sibling = IRNode(kind=IRNodeKind.SECTION, label="2", text="stable", children=())
    before = IRNode(
        kind=IRNodeKind.BODY,
        label=None,
        text="body",
        children=(before_target, sibling),
    )
    after = replace(before, children=(after_target, sibling))
    coordinate = (
        FinlandSnapshotLocalCoordinateStep(
            kind="section",
            label=FinlandExactPrestateSectionLabel("1"),
            sibling_ordinal=1,
        ),
    )
    check_finland_exact_replace_structural_frame(
        before_tree=before,
        after_tree=after,
        subject_path=(("section", "1"),),
        subject_coordinate=coordinate,
    )
    with pytest.raises(ValueError, match="own fields"):
        check_finland_exact_replace_structural_frame(
            before_tree=before,
            after_tree=replace(after, text="changed body"),
            subject_path=(("section", "1"),),
            subject_coordinate=coordinate,
        )
    with pytest.raises(ValueError, match="unrelated"):
        check_finland_exact_replace_structural_frame(
            before_tree=before,
            after_tree=replace(
                after,
                children=(after_target, replace(sibling, text="smuggled")),
            ),
            subject_path=(("section", "1"),),
            subject_coordinate=coordinate,
        )


def test_no_topology_or_identity_authority_is_claimed() -> None:
    source = Path(
        "src/lawvm/finland/structural_replace_transition.py"
    ).read_text(encoding="utf-8")
    consumer = Path(
        "src/lawvm/finland/structural_replace_transition_consumer.py"
    ).read_text(encoding="utf-8")
    assert "TopologyPreserved" not in source + consumer
    assert "LegalTopologyRoot" not in source + consumer
    assert "provision_identity" not in source + consumer


def test_deleted_planless_transition_rails_remain_absent() -> None:
    import lawvm.finland.structural_replace_transition as transition

    for name in (
        "FinlandStructuralReplaceTransitionTerminal",
        "build_finland_structural_replace_transition",
        "build_finland_structural_replace_transition_population",
        "observe_finland_structural_replace_transition_population",
    ):
        assert not hasattr(transition, name)
    pipeline = Path("src/lawvm/finland/process_pipeline.py").read_text(
        encoding="utf-8"
    )
    assert "def _check_fixed_date_plan_route_realization" not in pipeline
    assert "_dry_run_after_state" not in pipeline


def test_checker_modules_do_not_call_producer_decision_helpers() -> None:
    forbidden = {
        "bind_finland_exact_prestate",
        "_admit_bound_attempt",
        "replace_at",
        "replace_at_witnessed",
        "_build_finland_structural_replace_transition",
        "_build_disposition",
    }
    for path in (
        Path("src/lawvm/finland/structural_replace_transition_check.py"),
        Path("src/lawvm/finland/structural_replace_transition_consumer_check.py"),
    ):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        called = {
            node.func.id
            for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        }
        assert called.isdisjoint(forbidden)


def test_transition_full_check_guard_is_live_before_successor_advance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _capture_route(monkeypatch)
    import lawvm.finland.structural_replace_transition_check as checker

    calls: list[int] = []
    original = cast(
        Callable[..., object],
        checker.check_finland_structural_replace_transition_computation,
    )

    def counted(**kwargs: Any) -> object:
        calls.append(kwargs["computation"].result.outcome.attempt_order)
        return original(**kwargs)

    monkeypatch.setattr(
        checker,
        "check_finland_structural_replace_transition_computation",
        counted,
    )
    result = _reseal(
        capture,
        state=capture.seal_kwargs["immediate_state"],
    )
    assert calls == [0, 1]
    first, second = result.population.computations
    assert second.result.outcome.before_state_root == first.result.outcome.after_state_root


def test_transition_sequence_guard_is_live_once_per_population(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _capture_route(monkeypatch)
    import lawvm.finland.structural_replace_transition_check as checker

    calls = 0
    original = cast(
        Callable[..., object],
        checker.check_finland_structural_replace_transition_sequence,
    )

    def counted(**kwargs: object) -> object:
        nonlocal calls
        calls += 1
        return original(**kwargs)

    monkeypatch.setattr(
        checker,
        "check_finland_structural_replace_transition_sequence",
        counted,
    )
    _reseal(capture, state=capture.seal_kwargs["immediate_state"])
    assert calls == 1


def test_subject_and_transition_roots_are_deterministic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = _capture_route(monkeypatch)
    assert type(first.consumer_result) is FinlandStructuralReplaceConsumerAccount
    roots = (
        tuple(row.subject.subject_root for row in first.seal_result.population.computations),
        first.seal_result.population.population_root,
        first.consumer_result.account_root,
    )
    monkeypatch.undo()
    second = _capture_route(monkeypatch)
    assert type(second.consumer_result) is FinlandStructuralReplaceConsumerAccount
    assert roots == (
        tuple(row.subject.subject_root for row in second.seal_result.population.computations),
        second.seal_result.population.population_root,
        second.consumer_result.account_root,
    )


def test_validator_binding_root_recipe_versions_are_explicit() -> None:
    adapter = Path(
        "src/lawvm/finland/exact_node_replace_seal_adapter.py"
    ).read_text(encoding="utf-8")
    transition = Path(
        "src/lawvm/finland/structural_replace_transition.py"
    ).read_text(encoding="utf-8")
    checker = Path(
        "src/lawvm/finland/structural_replace_transition_check.py"
    ).read_text(encoding="utf-8")
    consumer_checker = Path(
        "src/lawvm/finland/structural_replace_transition_consumer_check.py"
    ).read_text(encoding="utf-8")
    binding = Path(
        "src/lawvm/finland/exact_prestate_binding.py"
    ).read_text(encoding="utf-8")
    binding_checker = Path(
        "src/lawvm/finland/exact_prestate_binding_check.py"
    ).read_text(encoding="utf-8")
    assert 'fi.exact_prestate_plan_equivalent_candidate.v4"' in binding
    assert 'fi.exact_prestate_plan_equivalent_candidate.v4"' in binding_checker
    assert 'fi.exact_prestate_binding.v4"' in binding
    assert 'fi.exact_prestate_binding.v4"' in binding_checker
    assert (
        "fi.exact_prestate_binding.complete_denominator_exact_address.v3"
        in binding
    )
    assert "fi.exact_node_replace_checked_postcondition.v1" in adapter
    assert 'fi.structural_replace_transition_outcome.v4"' in transition
    assert 'fi.structural_replace_transition_outcome.v4"' in checker
    assert 'fi.structural_replace_transition_check.v2"' in checker
    assert 'fi.checked_structural_replace_transition_population.v2"' in checker
    assert (
        'fi.checked_structural_replace_transition_population.v2"'
        in consumer_checker
    )


def test_top_level_target_wins_while_nested_same_label_row_is_retained_nonmatching(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _capture_route(
        monkeypatch,
        amendment_id="2026/100",
        parent_id="2024/716",
        request=_request_100(),
    )
    computation = capture.seal_result.population.computations[0]
    subject = computation.subject
    member = capture.seal_kwargs["member_effect_population"].members[0]
    assert subject.target.address.path == (("section", "1"),)
    section = subject.payload_snapshot.to_ir_node()
    nested = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="9",
        text="",
        children=(copy.deepcopy(section),),
    )
    prestate = IRNode(
        kind=IRNodeKind.BODY,
        label=None,
        text="",
        children=(copy.deepcopy(section), nested),
    )
    binding = bind_finland_exact_prestate(
        subject=subject,
        member=member,
        affected_work_id=subject.plan_member.affected_work_id,
        immediate_state=prestate,
        state_revision=0,
        attempt_order=0,
    )
    eligible = tuple(
        candidate
        for candidate in binding.candidate_population
        if candidate.eligibility_terminal
        is FinlandExactPrestateEligibilityTerminal.ELIGIBLE
    )
    assert binding.terminal is FinlandExactPrestateBindingTerminal.BINDING_EXACTLY_ONE
    assert binding.selected_candidate is not None
    assert len(eligible) == 1
    assert eligible[0].resolved_path == (("section", "1"),)
    nested_row = binding.candidate_population[1]
    assert nested_row.resolved_path == (
        ("chapter", "9"),
        ("section", "1"),
    )
    assert (
        nested_row.eligibility_terminal
        is FinlandExactPrestateEligibilityTerminal.REJECTED_BY_EXACT_PREDICATE
    )
    assert (
        nested_row.source_target_predicate_disposition
        is FinlandExactPrestateTargetPredicateDisposition
        .REJECTED_CANONICAL_SCOPE_MISMATCH
    )
    assert "outside the declared target scope" in nested_row.eligibility_reason
    check_finland_exact_prestate_binding(
        binding,
        prestate_snapshot=ImmutableIRStateSnapshot(
            exclusively_owned_root=prestate
        ),
        planning_envelope=binding.planning_envelope,
    )


def test_rollback_enum_conversion_preserves_explicit_value_root_codec(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _capture_route(monkeypatch)
    empty = IRNode(kind=IRNodeKind.BODY, label=None, text="", children=())
    sealed = _reseal(capture, state=empty)
    evidence = sealed.population.computations[0].failure_evidence
    assert evidence is not None
    assert evidence.rollback_disposition.value == (
        "rolled_back_no_committed_outputs"
    )
    assert str(evidence.rollback_disposition) != evidence.rollback_disposition.value
    assert evidence.evidence_root == (
        "sha256:272453b647a30a3824d29da03056b25fcb9d51efe8a1e5613698099b309e656a"
    )


def test_transition_production_files_exclude_cast_strenum_and_reflection() -> None:
    production_files = (
        "e2_shadow_history.py",
        "exact_node_replace_seal_adapter.py",
        "exact_prestate_binding.py",
        "exact_prestate_binding_check.py",
        "exact_replace_idempotence.py",
        "exact_replace_idempotence_check.py",
        "phase_local_admission.py",
        "phase_local_admission_check.py",
        "process_pipeline.py",
        "process_result_builder.py",
        "structural_replace_transition.py",
        "structural_replace_transition_check.py",
        "structural_replace_transition_consumer.py",
        "structural_replace_transition_consumer_check.py",
    )
    reflection_calls = {
        "getattr",
        "hasattr",
        "setattr",
        "delattr",
        "vars",
        "globals",
        "locals",
    }
    reflection_attributes = {
        "__dict__",
        "__dataclass_fields__",
        "__match_args__",
    }
    for filename in production_files:
        path = Path("src/lawvm/finland") / filename
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                imported = {alias.name for alias in node.names}
                assert "cast" not in imported, path
                assert "StrEnum" not in imported, path
            if isinstance(node, ast.Name):
                assert node.id not in {"cast", "StrEnum"}, path
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in reflection_calls, path
            if isinstance(node, ast.Attribute):
                assert node.attr not in reflection_attributes, path


def test_transition_validator_calls_are_bound_not_bare_expressions() -> None:
    production_files = (
        "e2_shadow_history.py",
        "exact_node_replace_seal_adapter.py",
        "exact_prestate_binding.py",
        "exact_prestate_binding_check.py",
        "exact_replace_idempotence.py",
        "exact_replace_idempotence_check.py",
        "phase_local_admission.py",
        "phase_local_admission_check.py",
        "process_pipeline.py",
        "process_result_builder.py",
        "structural_replace_transition.py",
        "structural_replace_transition_check.py",
        "structural_replace_transition_consumer.py",
        "structural_replace_transition_consumer_check.py",
    )
    bare_validators: list[str] = []
    for filename in production_files:
        path = Path("src/lawvm/finland") / filename
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Expr) or not isinstance(
                node.value,
                ast.Call,
            ):
                continue
            function = node.value.func
            name = (
                function.id
                if isinstance(function, ast.Name)
                else function.attr
                if isinstance(function, ast.Attribute)
                else ""
            )
            if name.startswith(("require_checked_", "check_")):
                bare_validators.append(f"{filename}::{name}")
    assert bare_validators == []
