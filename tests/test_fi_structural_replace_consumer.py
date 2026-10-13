"""Independent consumption of plan-bound Finland Replace computations."""

import ast
import copy
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, cast

import pytest

from lawvm.core.ir import IRNode
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
)
from lawvm.finland.corpus import get_corpus
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.process_pipeline import process_muutoslaki
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import ProcessAmendmentSinks
from lawvm.finland.source_formula_carriage import (
    FinlandSourceFormulaOccurrenceRequest,
)
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.structural_replace_transition import (
    FinlandStructuralReplaceTransitionContext,
    FinlandStructuralReplaceTransitionSealResult,
    TransitionApplied,
    TransitionContradicted,
    seal_finland_structural_replace_transition_population,
)
from lawvm.finland.structural_replace_transition_consumer import (
    FinlandStructuralReplaceConsumerAccount,
    FinlandStructuralReplaceConsumerBlocked,
    ReplaceBenignHeadPreserved,
    ReplaceContradictedAttempt,
    ReplaceRejectedAttempt,
    ReplaceSuccessorInput,
    ReplaceUnavailableAttempt,
    ReplaceWithheldAttempt,
    consume_finland_structural_replace_transition_outcomes,
)
from lawvm.finland.structural_replace_transition_consumer_check import (
    FinlandStructuralReplaceConsumerAgreement,
    FinlandStructuralReplaceConsumerDisagreement,
    check_finland_structural_replace_consumer_result,
)


@dataclass(slots=True)
class _Captured:
    initial: ReplayState
    seal_kwargs: dict[str, Any]
    seal: FinlandStructuralReplaceTransitionSealResult
    consumer_kwargs: dict[str, Any]
    consumer: FinlandStructuralReplaceConsumerAccount


def _request() -> FinlandSourceFormulaOccurrenceRequest:
    return FinlandSourceFormulaOccurrenceRequest.exact_2026_87_to_2023_127()


def _capture(monkeypatch: pytest.MonkeyPatch) -> _Captured:
    import lawvm.finland.structural_replace_transition as transition
    import lawvm.finland.structural_replace_transition_consumer as consumer

    seal_box: dict[str, object] = {}
    consumer_box: dict[str, object] = {}
    original_seal = cast(
        Callable[..., object],
        transition.seal_finland_structural_replace_transition_population,
    )
    original_consume = cast(
        Callable[..., object],
        consumer.consume_finland_structural_replace_transition_outcomes,
    )

    def capture_seal(**kwargs: object) -> object:
        result = original_seal(**kwargs)
        seal_box.update(kwargs=kwargs, result=result)
        return result

    def capture_consume(**kwargs: object) -> object:
        result = original_consume(**kwargs)
        consumer_box.update(kwargs=kwargs, result=result)
        return result

    monkeypatch.setattr(
        transition,
        "seal_finland_structural_replace_transition_population",
        capture_seal,
    )
    monkeypatch.setattr(
        consumer,
        "consume_finland_structural_replace_transition_outcomes",
        capture_consume,
    )
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    if parent_xml is None:
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    initial = ReplayState(ir=copy.deepcopy(context.base_ir))
    process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=initial,
            ctx=context,
            replay_mode="legal_pit",
            parent_id="2023/127",
            corpus=corpus,
            source_formula_occurrence_request=_request(),
        ),
        ProcessAmendmentSinks(source_formula_occurrence_results_out=[]),
    )
    account = cast(
        FinlandStructuralReplaceConsumerAccount,
        consumer_box["result"],
    )
    assert type(account) is FinlandStructuralReplaceConsumerAccount
    return _Captured(
        initial=initial,
        seal_kwargs=dict(cast(dict[str, Any], seal_box["kwargs"])),
        seal=cast(FinlandStructuralReplaceTransitionSealResult, seal_box["result"]),
        consumer_kwargs=dict(cast(dict[str, Any], consumer_box["kwargs"])),
        consumer=account,
    )


def _snapshot(tree: IRNode) -> ImmutableIRStateSnapshot:
    return ImmutableIRStateSnapshot(exclusively_owned_root=tree)


def _check(
    captured: _Captured,
    *,
    seal: FinlandStructuralReplaceTransitionSealResult | None = None,
    context: FinlandStructuralReplaceTransitionContext | None = None,
    initial: ImmutableIRStateSnapshot | None = None,
    result: (
        FinlandStructuralReplaceConsumerAccount
        | FinlandStructuralReplaceConsumerBlocked
        | None
    ) = None,
    final: ImmutableIRStateSnapshot | None = None,
) -> FinlandStructuralReplaceConsumerAgreement | FinlandStructuralReplaceConsumerDisagreement:
    seal = seal or captured.seal
    context = context or captured.consumer_kwargs["transition_context"]
    initial = initial or _snapshot(captured.seal_kwargs["immediate_state"])
    result = result or captured.consumer
    if final is None and seal.fold_state is not None:
        final = _snapshot(seal.fold_state)
    return check_finland_structural_replace_consumer_result(
        checked_population=seal.checked_population,
        checked_plan=context.checked_plan,
        checked_handoff=captured.seal_kwargs["checked_handoff"],
        attempt_population=seal.attempt_population,
        member_effect_population=captured.seal_kwargs["member_effect_population"],
        transition_context=context,
        initial_snapshot=initial,
        final_private_fold_snapshot=final,
        result=result,
    )


def _blocked(
    captured: _Captured,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[
    FinlandStructuralReplaceTransitionSealResult,
    FinlandStructuralReplaceTransitionContext,
    FinlandStructuralReplaceConsumerBlocked,
]:
    import lawvm.finland.structural_replace_transition as transition

    original = cast(Callable[..., Any], transition.replace_at_witnessed)

    def poisoned(*args: object, **kwargs: object) -> object:
        from lawvm.core.observed_write_audit import build_observed_write_audit

        write = original(*args, **kwargs)
        candidate = replace(write.tree, text="outside-target poison")
        return replace(
            write,
            tree=candidate,
            audit=build_observed_write_audit(
                cast(IRNode, args[0]),
                candidate,
                write.receipt,
            ),
        )

    monkeypatch.setattr(transition, "replace_at_witnessed", poisoned)
    initial_tree = captured.seal_kwargs["immediate_state"]
    context = FinlandStructuralReplaceTransitionContext(
        before_state_root=_snapshot(initial_tree).snapshot_root,
        initial_state_revision=0,
        checked_plan=captured.seal_kwargs["transition_context"].checked_plan,
    )
    seal = seal_finland_structural_replace_transition_population(
        checked_handoff=captured.seal_kwargs["checked_handoff"],
        member_effect_population=captured.seal_kwargs["member_effect_population"],
        immediate_state=initial_tree,
        state_revision=0,
        transition_context=context,
    )
    result = consume_finland_structural_replace_transition_outcomes(
        checked_population=seal.checked_population,
        checked_plan=context.checked_plan,
        checked_handoff=captured.seal_kwargs["checked_handoff"],
        attempt_population=seal.attempt_population,
        fold_state=seal.fold_state,
        expected_before_state_root=context.before_state_root,
        member_effect_population=captured.seal_kwargs["member_effect_population"],
        live_witnesses=seal.live_witnesses,
        transition_context=context,
    )
    assert type(result) is FinlandStructuralReplaceConsumerBlocked
    return seal, context, result


def test_applied_dispositions_carry_checked_detached_landed_content(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = _capture(monkeypatch)
    assert len(captured.consumer.dispositions) == 2
    for computation, disposition in zip(
        captured.seal.population.computations,
        captured.consumer.dispositions,
        strict=True,
    ):
        assert type(computation.result) is TransitionApplied
        assert type(disposition) is ReplaceSuccessorInput
        assert disposition.subject == computation.subject
        assert disposition.transition_instant == computation.subject.transition_instant
        assert disposition.checked_postcondition_root == (
            computation.result.outcome.after_state_root
        )
        assert disposition.landed_section.to_ir_node().to_jsonable_dict() == (
            computation.subject.payload_snapshot.to_ir_node().to_jsonable_dict()
        )
    assert type(_check(captured)) is FinlandStructuralReplaceConsumerAgreement


def test_blocked_consumer_conserves_each_negative_and_every_disposition(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = _capture(monkeypatch)
    seal, context, blocked = _blocked(captured, monkeypatch)
    assert all(
        type(computation.result) is TransitionContradicted
        for computation in seal.population.computations
    )
    assert all(
        type(disposition) is ReplaceContradictedAttempt
        for disposition in blocked.dispositions
    )
    assert len(blocked.dispositions) == len(seal.population.computations)
    assert len(blocked.unresolved_effects) == len(blocked.dispositions)
    assert not hasattr(blocked, "folded_state")
    assert seal.fold_state is not None
    checked = _check(
        captured,
        seal=seal,
        context=context,
        initial=_snapshot(captured.seal_kwargs["immediate_state"]),
        result=blocked,
        final=_snapshot(seal.fold_state),
    )
    assert type(checked) is FinlandStructuralReplaceConsumerAgreement


def test_all_four_negative_results_map_to_their_nominal_dispositions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.core.semantic_types import IRNodeKind
    import lawvm.finland.structural_replace_transition as transition

    captured = _capture(monkeypatch)
    checked_plan = captured.seal_kwargs["transition_context"].checked_plan

    def seal_and_consume(state: IRNode) -> tuple[
        FinlandStructuralReplaceTransitionSealResult,
        FinlandStructuralReplaceTransitionContext,
        FinlandStructuralReplaceConsumerBlocked,
    ]:
        context = FinlandStructuralReplaceTransitionContext(
            before_state_root=_snapshot(state).snapshot_root,
            initial_state_revision=0,
            checked_plan=checked_plan,
        )
        seal = seal_finland_structural_replace_transition_population(
            checked_handoff=captured.seal_kwargs["checked_handoff"],
            member_effect_population=captured.seal_kwargs[
                "member_effect_population"
            ],
            immediate_state=state,
            state_revision=0,
            transition_context=context,
        )
        result = consume_finland_structural_replace_transition_outcomes(
            checked_population=seal.checked_population,
            checked_plan=checked_plan,
            checked_handoff=captured.seal_kwargs["checked_handoff"],
            attempt_population=seal.attempt_population,
            fold_state=seal.fold_state,
            expected_before_state_root=context.before_state_root,
            member_effect_population=captured.seal_kwargs[
                "member_effect_population"
            ],
            live_witnesses=seal.live_witnesses,
            transition_context=context,
        )
        assert type(result) is FinlandStructuralReplaceConsumerBlocked
        return seal, context, result

    empty = IRNode(kind=IRNodeKind.BODY, label=None, text="", children=())
    rejected_seal, rejected_context, rejected = seal_and_consume(empty)
    assert type(rejected.dispositions[0]) is ReplaceRejectedAttempt
    assert type(
        _check(
            captured,
            seal=rejected_seal,
            context=rejected_context,
            initial=_snapshot(empty),
            result=rejected,
            final=_snapshot(empty),
        )
    ) is FinlandStructuralReplaceConsumerAgreement

    payload = (
        captured.seal.population.computations[0]
        .subject.payload_snapshot.to_ir_node()
    )
    duplicate = IRNode(
        kind=IRNodeKind.BODY,
        label=None,
        text="",
        children=(copy.deepcopy(payload), copy.deepcopy(payload)),
    )
    withheld_seal, withheld_context, withheld = seal_and_consume(duplicate)
    assert type(withheld.dispositions[0]) is ReplaceWithheldAttempt
    assert type(
        _check(
            captured,
            seal=withheld_seal,
            context=withheld_context,
            initial=_snapshot(duplicate),
            result=withheld,
            final=_snapshot(duplicate),
        )
    ) is FinlandStructuralReplaceConsumerAgreement

    def unavailable(*_args: object, **_kwargs: object) -> object:
        raise ValueError("synthetic witnessed write unavailable")

    monkeypatch.setattr(transition, "replace_at_witnessed", unavailable)
    live_state = captured.seal_kwargs["immediate_state"]
    unavailable_seal, unavailable_context, unavailable_result = seal_and_consume(
        live_state
    )
    assert type(unavailable_result.dispositions[0]) is ReplaceUnavailableAttempt
    assert type(
        _check(
            captured,
            seal=unavailable_seal,
            context=unavailable_context,
            initial=_snapshot(live_state),
            result=unavailable_result,
            final=_snapshot(live_state),
        )
    ) is FinlandStructuralReplaceConsumerAgreement


@pytest.mark.parametrize(
    "mutation",
    (
        "omit",
        "duplicate",
        "wrong_date",
        "wrong_outcome",
        "wrong_content",
        "wrong_plan_root",
    ),
)
def test_consumer_checker_rejects_wrong_disposition_relation(
    monkeypatch: pytest.MonkeyPatch,
    mutation: str,
) -> None:
    captured = _capture(monkeypatch)
    forged = copy.copy(captured.consumer)
    dispositions = list(forged.dispositions)
    if mutation == "omit":
        object.__setattr__(forged, "dispositions", tuple(dispositions[1:]))
    elif mutation == "duplicate":
        object.__setattr__(
            forged,
            "dispositions",
            (dispositions[0], dispositions[0]),
        )
    elif mutation == "wrong_plan_root":
        object.__setattr__(
            forged,
            "plan_value_root",
            "sha256:" + ("11" * 32),
        )
    else:
        first = copy.copy(dispositions[0])
        if mutation == "wrong_date":
            object.__setattr__(first, "transition_instant", "2026-01-27")
        elif mutation == "wrong_outcome":
            object.__setattr__(first, "outcome_root", dispositions[1].outcome_root)
        elif mutation == "wrong_content":
            assert type(first) is ReplaceSuccessorInput
            second = dispositions[1]
            assert type(second) is ReplaceSuccessorInput
            object.__setattr__(first, "landed_section", second.landed_section)
        object.__setattr__(forged, "dispositions", (first, dispositions[1]))
    checked = _check(captured, result=forged)
    assert type(checked) is FinlandStructuralReplaceConsumerDisagreement
    assert checked.code == "consumer_relation_disagreement"
    assert checked.path == "consumer_result"


def test_consumer_checker_rejects_wrong_final_fold(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = _capture(monkeypatch)
    checked = _check(
        captured,
        final=_snapshot(captured.seal_kwargs["immediate_state"]),
    )
    assert type(checked) is FinlandStructuralReplaceConsumerDisagreement
    assert "final" in checked.detail or "fold" in checked.detail


def test_consumer_checker_rejects_swapped_checked_plan_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = _capture(monkeypatch)
    population = copy.copy(captured.seal.population)
    object.__setattr__(
        population,
        "computations",
        tuple(reversed(population.computations)),
    )
    checked_population = copy.copy(captured.seal.checked_population)
    object.__setattr__(checked_population, "population", population)
    forged_seal = replace(captured.seal, population=population)
    object.__setattr__(forged_seal, "checked_population", checked_population)
    checked = _check(captured, seal=forged_seal)
    assert type(checked) is FinlandStructuralReplaceConsumerDisagreement
    assert "checked population" in checked.detail or "order" in checked.detail


def test_benign_disposition_carries_the_exact_idempotence_proof(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = _capture(monkeypatch)
    landed = captured.seal.fold_state
    assert landed is not None
    context = FinlandStructuralReplaceTransitionContext(
        before_state_root=_snapshot(landed).snapshot_root,
        initial_state_revision=2,
        checked_plan=captured.seal_kwargs["transition_context"].checked_plan,
    )
    seal = seal_finland_structural_replace_transition_population(
        checked_handoff=captured.seal_kwargs["checked_handoff"],
        member_effect_population=captured.seal_kwargs["member_effect_population"],
        immediate_state=landed,
        state_revision=2,
        transition_context=context,
    )
    result = consume_finland_structural_replace_transition_outcomes(
        checked_population=seal.checked_population,
        checked_plan=context.checked_plan,
        checked_handoff=captured.seal_kwargs["checked_handoff"],
        attempt_population=seal.attempt_population,
        fold_state=seal.fold_state,
        expected_before_state_root=context.before_state_root,
        member_effect_population=captured.seal_kwargs["member_effect_population"],
        live_witnesses=seal.live_witnesses,
        transition_context=context,
    )
    assert type(result) is FinlandStructuralReplaceConsumerAccount
    assert all(type(item) is ReplaceBenignHeadPreserved for item in result.dispositions)
    for computation, disposition in zip(
        seal.population.computations,
        result.dispositions,
        strict=True,
    ):
        assert type(disposition) is ReplaceBenignHeadPreserved
        assert disposition.idempotence_account == (
            computation.result.outcome.idempotence_account
        )
    checked = _check(
        captured,
        seal=seal,
        context=context,
        initial=_snapshot(landed),
        result=result,
        final=_snapshot(landed),
    )
    assert type(checked) is FinlandStructuralReplaceConsumerAgreement


def test_consumer_checker_rejects_forged_benign_proof(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.finland.structural_replace_transition_consumer_check import (
        _recompute_disposition_root,
    )

    captured = _capture(monkeypatch)
    landed = captured.seal.fold_state
    assert landed is not None
    context = FinlandStructuralReplaceTransitionContext(
        before_state_root=_snapshot(landed).snapshot_root,
        initial_state_revision=2,
        checked_plan=captured.seal_kwargs["transition_context"].checked_plan,
    )
    seal = seal_finland_structural_replace_transition_population(
        checked_handoff=captured.seal_kwargs["checked_handoff"],
        member_effect_population=captured.seal_kwargs["member_effect_population"],
        immediate_state=landed,
        state_revision=2,
        transition_context=context,
    )
    result = consume_finland_structural_replace_transition_outcomes(
        checked_population=seal.checked_population,
        checked_plan=context.checked_plan,
        checked_handoff=captured.seal_kwargs["checked_handoff"],
        attempt_population=seal.attempt_population,
        fold_state=landed,
        expected_before_state_root=context.before_state_root,
        member_effect_population=captured.seal_kwargs["member_effect_population"],
        live_witnesses=seal.live_witnesses,
        transition_context=context,
    )
    assert type(result) is FinlandStructuralReplaceConsumerAccount
    forged = copy.copy(result)
    first = copy.copy(result.dispositions[0])
    assert type(first) is ReplaceBenignHeadPreserved
    second = result.dispositions[1]
    assert type(second) is ReplaceBenignHeadPreserved
    object.__setattr__(
        first,
        "idempotence_account",
        second.idempotence_account,
    )
    object.__setattr__(
        first,
        "disposition_root",
        _recompute_disposition_root(first),
    )
    object.__setattr__(
        forged,
        "dispositions",
        (first, result.dispositions[1]),
    )
    checked = _check(
        captured,
        seal=seal,
        context=context,
        initial=_snapshot(landed),
        result=forged,
        final=_snapshot(landed),
    )
    assert type(checked) is FinlandStructuralReplaceConsumerDisagreement
    assert "benign" in checked.detail or "idempotence" in checked.detail


def test_consumer_check_guard_is_live_on_the_public_route(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.finland.structural_replace_transition_consumer_check as checker

    calls = 0
    original = cast(
        Callable[..., object],
        checker.check_finland_structural_replace_consumer_result,
    )

    def counted(**kwargs: object) -> object:
        nonlocal calls
        calls += 1
        return original(**kwargs)

    monkeypatch.setattr(
        checker,
        "check_finland_structural_replace_consumer_result",
        counted,
    )
    _capture(monkeypatch)
    assert calls == 1


def _run_foreign_consumer_agreement_probe(
    monkeypatch: pytest.MonkeyPatch,
    *,
    disable_binding_guard: bool,
) -> tuple[int, ValueError | None]:
    import lawvm.finland.process_pipeline as process_pipeline
    import lawvm.finland.structural_replace_transition_consumer_check as checker

    original_with_ir = ReplayState.with_ir
    installation_calls = 0

    def foreign_agreement(**kwargs: object) -> object:
        checked_population = cast(Any, kwargs["checked_population"])
        return FinlandStructuralReplaceConsumerAgreement(
            result_root="sha256:" + ("77" * 32),
            checked_transition_root=checked_population.checked_root,
        )

    def counted_with_ir(self: ReplayState, ir: IRNode) -> ReplayState:
        nonlocal installation_calls
        installation_calls += 1
        return original_with_ir(self, ir)

    monkeypatch.setattr(
        checker,
        "check_finland_structural_replace_consumer_result",
        foreign_agreement,
    )
    if disable_binding_guard:
        monkeypatch.setattr(
            process_pipeline,
            "_require_structural_replace_consumer_agreement_binding",
            lambda **_kwargs: None,
        )
    monkeypatch.setattr(ReplayState, "with_ir", counted_with_ir)
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    if parent_xml is None:
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    public_error: ValueError | None = None
    try:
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
            ProcessAmendmentSinks(source_formula_occurrence_results_out=[]),
        )
    except ValueError as error:
        public_error = error
    return installation_calls, public_error


def test_process_binds_consumer_agreement_to_result_before_installation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    installation_calls, public_error = _run_foreign_consumer_agreement_probe(
        monkeypatch,
        disable_binding_guard=False,
    )
    assert public_error is not None
    assert "FI_STRUCTURAL_REPLACE_CONSUMER_AGREEMENT_UNBOUND" in str(public_error)
    assert installation_calls == 0


def test_process_consumer_agreement_binding_guard_is_live(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    installation_calls, public_error = _run_foreign_consumer_agreement_probe(
        monkeypatch,
        disable_binding_guard=True,
    )
    assert public_error is None
    assert installation_calls == 1


def test_consumer_checker_does_not_call_transition_or_consumer_producers() -> None:
    source = Path(
        "src/lawvm/finland/structural_replace_transition_consumer_check.py"
    ).read_text(encoding="utf-8")
    tree = ast.parse(source)
    calls = {
        node.func.id
        if isinstance(node.func, ast.Name)
        else node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, (ast.Name, ast.Attribute))
    }
    assert calls.isdisjoint(
        {
            "consume_finland_structural_replace_transition_outcomes",
            "_build_disposition",
            "replace_at_witnessed",
        }
    )
    assert "check_finland_structural_replace_transition_sequence" in calls


def test_history_writer_is_not_invoked_by_consumer_source() -> None:
    source = Path(
        "src/lawvm/finland/structural_replace_transition_consumer.py"
    ).read_text(encoding="utf-8")
    assert "ProvisionTimeline" not in source
    assert "history_writer" not in source
    assert "install_version" not in source


def test_selected_resolved_op_reconstruction_guard_is_deleted() -> None:
    """Predecessor reject guard must be absent after eligibility-owned exclusion."""

    source = Path(
        "src/lawvm/finland/structural_replace_transition_consumer.py"
    ).read_text(encoding="utf-8")
    assert "reject_selected_family_resolved_op_reconstruction" not in source
    assert "resolved_op_covered_by_structural_replace_consumer" not in source
    assert "FI_SELECTED_FAMILY_RESOLVEDOP_RECONSTRUCTION" not in source
    process_source = Path(
        "src/lawvm/finland/process_pipeline.py"
    ).read_text(encoding="utf-8")
    assert "reject_selected_family_resolved_op_reconstruction" not in process_source


def test_consumer_result_roots_are_deterministic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = _capture(monkeypatch).consumer
    first_roots = (
        first.account_root,
        tuple(item.disposition_root for item in first.dispositions),
    )
    monkeypatch.undo()
    second = _capture(monkeypatch).consumer
    assert first_roots == (
        second.account_root,
        tuple(item.disposition_root for item in second.dispositions),
    )
