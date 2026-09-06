"""Plan-bound Finland structural Replace transition evidence."""

from __future__ import annotations

import ast
import copy
import os
import sqlite3
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, cast

import pytest

from lawvm.core.ir import IRNode
from lawvm.core.apply_seam import PhaseLocalAdmissionMode
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
)
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.corpus import get_corpus
from lawvm.finland.exact_node_replace_seal_adapter import (
    check_finland_exact_replace_structural_frame,
)
from lawvm.finland.exact_prestate_binding import (
    FinlandExactPrestateBindingTerminal,
    FinlandSnapshotLocalCoordinateStep,
    FinlandExactPrestateSectionLabel,
    bind_finland_exact_prestate,
    snapshot_native_mutation_path,
)
from lawvm.finland.exact_prestate_binding_check import (
    check_finland_exact_prestate_binding,
    recompute_finland_exact_prestate_binding_root,
)
from lawvm.finland.exact_replace_idempotence_check import (
    check_finland_exact_replace_idempotence_account,
    check_finland_exact_replace_live_witness,
    recompute_finland_exact_replace_idempotence_root,
)
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.process_pipeline import process_muutoslaki
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import (
    FinlandFixedDatePlanRouteBlocked,
    FinlandFixedDatePlanRouteBlockReason,
    ProcessAmendmentSinks,
)
from lawvm.finland.source_formula_carriage import (
    FinlandSourceFormulaOccurrenceRequest,
)
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.structural_replace_transition import (
    FinlandStructuralReplaceTransitionContext,
    FinlandStructuralReplaceTransitionSealResult,
    TransitionApplied,
    TransitionBenignNoWrite,
    TransitionContradicted,
    TransitionRejected,
    TransitionUnavailable,
    TransitionWithheld,
    seal_finland_structural_replace_transition_population,
)
from lawvm.finland.structural_replace_transition_check import (
    FinlandStructuralReplaceTransitionDisagreement,
    check_finland_structural_replace_transition_computation,
    check_finland_structural_replace_transition_population,
    check_finland_structural_replace_transition_sequence,
)
from lawvm.finland.structural_replace_transition_consumer import (
    FinlandStructuralReplaceConsumerAccount,
    FinlandStructuralReplaceConsumerBlocked,
)


def _farchive_available() -> bool:
    configured = os.environ.get("LAWVM_FARCHIVE_DB")
    candidate = (
        Path(configured)
        if configured
        else Path(
            os.environ.get("LAWVM_CANONICAL_DATA_ROOT", ""),
            "data/finlex.farchive",
        )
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

    request = request or _request_87()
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
        assert row.live_witness is not None
        assert row.live_witness.subject == row.subject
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
        "check_finland_exact_prestate_binding": attempts * 2,
        "_admit_bound_attempt": attempts,
        "replace_at_witnessed": attempts,
        "check_finland_structural_replace_transition_computation": attempts,
        "check_finland_structural_replace_transition_sequence": 1,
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
    with pytest.raises(FinlandFixedDatePlanRouteBlocked) as raised:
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
            ProcessAmendmentSinks(
                source_formula_occurrence_results_out=[],
            ),
        )
    error = raised.value
    assert error.reason is FinlandFixedDatePlanRouteBlockReason.TRANSITION_RESIDUALS
    assert type(error.consumer_blocked) is FinlandStructuralReplaceConsumerBlocked
    assert tuple(
        type(item).__name__ for item in error.consumer_blocked.dispositions
    ) == ("ReplaceUnavailableAttempt", "ReplaceSuccessorInput")
    assert _root(initial.ir) == before
    assert error.sealed_population is not None
    assert error.sealed_population.computations[0].failure_evidence is not None
    assert error.sealed_population.computations[1].live_witness is not None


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
