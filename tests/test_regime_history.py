from datetime import date
from typing import cast

import pytest

from lawvm.core.regime_history import (
    ClaimBoundary,
    ComparisonAccount,
    ComponentSnapshotRef,
    CorrespondenceDisposition,
    CrossWorkComparison,
    CrossWorkCorrespondenceAssertion,
    RelationAxis,
    RegimeTransition,
    RegimeTransitionEffect,
    RegimeTransitionGraph,
    RegimeValidationError,
    RegimeWork,
    TransitionDisposition,
    TransitionSubject,
    regime_at_date,
    regime_at_date_to_dict,
    regime_graph_to_dict,
)
from lawvm.core.statute_family import FamilyTransitionEffect

def _work(work_id: str, *, start: date | None = None) -> RegimeWork:
    return RegimeWork(work_id=work_id, title=work_id, jurisdiction="fi", language="fi", artifact=f"{work_id}.db", effective_from=start)


def _transition(
    transition_id: str,
    predecessor: tuple[str, ...],
    successor: tuple[str, ...],
    effective_from: date,
    *,
    effects: tuple[RegimeTransitionEffect, ...] = (),
) -> RegimeTransition:
    return RegimeTransition(
        transition_id=transition_id,
        predecessor_work_ids=predecessor,
        successor_work_ids=successor,
        effective_from=effective_from,
        disposition=TransitionDisposition.SOURCE_EXPLICIT,
        witness_ids=(f"witness:{transition_id}",),
        witness_text="the source establishes the transition",
        rule_id="test.regime.transition",
        effects=effects,
    )


def test_graph_accepts_branch_and_merge_without_flattening() -> None:
    graph = RegimeTransitionGraph(
        regime_id="fi:test-regime",
        title="Test regime",
        works=(_work("old"), _work("branch-a"), _work("branch-b"), _work("merged")),
        transitions=(
            _transition("t-a", ("old",), ("branch-a",), date(2020, 1, 1)),
            _transition("t-b", ("old",), ("branch-b",), date(2020, 1, 1)),
            _transition("t-merge", ("branch-a", "branch-b"), ("merged",), date(2021, 1, 1)),
        ),
    )
    assert {transition.transition_id for transition in graph.outgoing("old")} == {"t-a", "t-b"}
    assert graph.incoming("merged")[0].predecessor_work_ids == ("branch-a", "branch-b")


def test_graph_rejects_cycles_but_not_same_date_branching() -> None:
    with pytest.raises(RegimeValidationError, match="cycle"):
        RegimeTransitionGraph(
            regime_id="fi:cycle",
            title="Cycle",
            works=(_work("a"), _work("b")),
            transitions=(
                _transition("a-b", ("a",), ("b",), date(2020, 1, 1)),
                _transition("b-a", ("b",), ("a",), date(2021, 1, 1)),
            ),
        )


def test_repeal_closes_only_the_witnessed_source_work_and_saved_effect_stays_legacy() -> None:
    repeal = RegimeTransitionEffect(
        effect_id="effect:repeal",
        transition_id="t:successor",
        effect=FamilyTransitionEffect.WORK_REPEAL,
        source_subjects=(TransitionSubject(work_id="old", role="predecessor_work"),),
        target_subjects=(),
        valid_from=date(2020, 1, 1),
        effective_until=None,
        disposition=TransitionDisposition.SOURCE_EXPLICIT,
        rule_id="test.repeal",
        witness_ids=("witness:repeal",),
        claim=ClaimBoundary(maximum_axis=RelationAxis.LEGACY_EFFECT, excluded_axes=(RelationAxis.IDENTITY,)),
    )
    saved = RegimeTransitionEffect(
        effect_id="effect:saved",
        transition_id="t:successor",
        effect=FamilyTransitionEffect.PERMIT_CONTINUATION,
        source_subjects=(TransitionSubject(work_id="old", role="old_permit"),),
        target_subjects=(TransitionSubject(work_id="new", role="successor_permit"),),
        valid_from=date(2020, 1, 1),
        effective_until=date(2022, 1, 1),
        disposition=TransitionDisposition.SOURCE_EXPLICIT,
        rule_id="test.saved",
        witness_ids=("witness:saved",),
        claim=ClaimBoundary(maximum_axis=RelationAxis.LEGACY_EFFECT, excluded_axes=(RelationAxis.IDENTITY,)),
    )
    graph = RegimeTransitionGraph(
        regime_id="fi:repeal",
        title="Repeal",
        works=(_work("old"), _work("new")),
        transitions=(_transition("t:successor", ("old",), ("new",), date(2020, 1, 1), effects=(repeal, saved)),),
    )
    before = regime_at_date(graph, date(2019, 12, 31))
    during = regime_at_date(graph, date(2021, 1, 1))
    after = regime_at_date(graph, date(2022, 1, 1))
    assert before.primary_work_ids == ("old",)
    assert during.primary_work_ids == ("new",)
    assert during.legacy_relevant_work_ids == ("old",)
    assert during.active_effect_ids == ("effect:repeal", "effect:saved")
    assert after.primary_work_ids == ("new",)
    assert after.legacy_relevant_work_ids == ()


def test_partial_repeal_effect_does_not_close_work_lane() -> None:
    partial = RegimeTransitionEffect(
        effect_id="effect:partial",
        transition_id="t:partial",
        effect=FamilyTransitionEffect.PARTIAL_REPEAL,
        source_subjects=(TransitionSubject(work_id="old", role="scoped_subject"),),
        target_subjects=(),
        valid_from=date(2020, 1, 1),
        effective_until=None,
        disposition=TransitionDisposition.SOURCE_EXPLICIT,
        rule_id="test.partial",
        witness_ids=("witness:partial",),
        claim=ClaimBoundary(maximum_axis=RelationAxis.NORMATIVE, excluded_axes=(RelationAxis.IDENTITY,)),
    )
    graph = RegimeTransitionGraph(
        regime_id="fi:partial",
        title="Partial",
        works=(_work("old"), _work("new")),
        transitions=(_transition("t:partial", ("old",), ("new",), date(2020, 1, 1), effects=(partial,)),),
    )
    assert regime_at_date(graph, date(2021, 1, 1)).primary_work_ids == ("old", "new")


def test_scoped_work_repeal_does_not_close_entire_work_lane() -> None:
    scoped = RegimeTransitionEffect(
        effect_id="effect:scoped-repeal",
        transition_id="t:scoped",
        effect=FamilyTransitionEffect.WORK_REPEAL,
        source_subjects=(TransitionSubject(work_id="old", role="scoped_subject", address="section:10"),),
        target_subjects=(),
        valid_from=date(2020, 1, 1),
        effective_until=None,
        disposition=TransitionDisposition.SOURCE_EXPLICIT,
        rule_id="test.scoped_repeal",
        witness_ids=("witness:scoped",),
        claim=ClaimBoundary(maximum_axis=RelationAxis.NORMATIVE, excluded_axes=(RelationAxis.IDENTITY,)),
        scope="predecessor_work:section:10",
    )
    graph = RegimeTransitionGraph(
        regime_id="fi:scoped-repeal",
        title="Scoped repeal",
        works=(_work("old"), _work("new")),
        transitions=(_transition("t:scoped", ("old",), ("new",), date(2020, 1, 1), effects=(scoped,)),),
    )
    assert regime_at_date(graph, date(2021, 1, 1)).primary_work_ids == ("old", "new")


def test_projection_serialization_has_explicit_schema_and_no_legal_state_claim() -> None:
    graph = RegimeTransitionGraph(regime_id="fi:one", title="One", works=(_work("one"),), transitions=())
    graph_payload = regime_graph_to_dict(graph)
    dated_payload = regime_at_date_to_dict(regime_at_date(graph, date(2025, 1, 1)))
    assert graph_payload["schema"] == "lawvm.regime_transition_graph.v1"
    assert dated_payload["schema"] == "lawvm.regime_at_date.v1"
    assert dated_payload["primary_work_ids"] == ["one"]


def test_many_to_many_correspondence_is_claim_scoped_and_conservative() -> None:
    assertion = CrossWorkCorrespondenceAssertion(
        assertion_id="crosswalk:split",
        predecessor_components=(ComponentSnapshotRef(work_id="old", address="section:1"),),
        successor_components=(
            ComponentSnapshotRef(work_id="new", address="section:10"),
            ComponentSnapshotRef(work_id="new", address="section:11"),
        ),
        claim_axis=RelationAxis.STRUCTURAL,
        relation_kind="split",
        disposition=CorrespondenceDisposition.SOURCE_EXPLICIT,
        evidence_refs=("source:transition:1",),
    )
    comparison = CrossWorkComparison(
        transition_id="t:split",
        comparison_profile="fi.cross_work.atomic_normative_units.v1",
        predecessor_snapshot_date=date(2019, 12, 31),
        successor_snapshot_date=date(2020, 1, 1),
        predecessor_account=ComparisonAccount(total=1, accepted=1),
        successor_account=ComparisonAccount(total=2, accepted=2),
        assertions=(assertion,),
    )
    transition = _transition(
        "t:split", ("old",), ("new",), date(2020, 1, 1)
    )
    transition = RegimeTransition(
        transition_id=transition.transition_id,
        predecessor_work_ids=transition.predecessor_work_ids,
        successor_work_ids=transition.successor_work_ids,
        effective_from=transition.effective_from,
        disposition=transition.disposition,
        witness_ids=transition.witness_ids,
        witness_text=transition.witness_text,
        rule_id=transition.rule_id,
        comparison=comparison,
    )
    graph = RegimeTransitionGraph(regime_id="fi:split", title="Split", works=(_work("old"), _work("new")), transitions=(transition,))
    payload = regime_graph_to_dict(graph)
    transitions = cast(list[dict[str, object]], payload["transitions"])
    encoded = cast(dict[str, object], transitions[0]["comparison"])
    assertions = cast(list[dict[str, object]], encoded["assertions"])
    successors = cast(list[dict[str, object]], assertions[0]["successor_components"])
    assert successors[1]["address"] == "section:11"


def test_non_authoritative_transition_and_effect_remain_residuals() -> None:
    transition = RegimeTransition(
        transition_id="t:candidate",
        predecessor_work_ids=("old",),
        successor_work_ids=("new",),
        effective_from=date(2020, 1, 1),
        disposition=TransitionDisposition.CANDIDATE,
        witness_ids=(),
        witness_text="candidate source claim",
        rule_id="test.candidate",
    )
    graph = RegimeTransitionGraph(regime_id="fi:candidate", title="Candidate", works=(_work("old"), _work("new")), transitions=(transition,))
    result = regime_at_date(graph, date(2021, 1, 1))
    assert result.primary_work_ids == ("old",)
    assert any(residual.code == "transition_non_authoritative" for residual in result.residuals)
