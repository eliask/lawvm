from __future__ import annotations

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
    return RegimeWork(work_id, work_id, "fi", "fi", f"{work_id}.db", start)


def _transition(
    transition_id: str,
    predecessor: tuple[str, ...],
    successor: tuple[str, ...],
    effective_from: date,
    *,
    effects: tuple[RegimeTransitionEffect, ...] = (),
) -> RegimeTransition:
    return RegimeTransition(
        transition_id,
        predecessor,
        successor,
        effective_from,
        TransitionDisposition.SOURCE_EXPLICIT,
        (f"witness:{transition_id}",),
        "the source establishes the transition",
        "test.regime.transition",
        effects,
    )


def test_graph_accepts_branch_and_merge_without_flattening() -> None:
    graph = RegimeTransitionGraph(
        "fi:test-regime",
        "Test regime",
        (_work("old"), _work("branch-a"), _work("branch-b"), _work("merged")),
        (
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
            "fi:cycle",
            "Cycle",
            (_work("a"), _work("b")),
            (
                _transition("a-b", ("a",), ("b",), date(2020, 1, 1)),
                _transition("b-a", ("b",), ("a",), date(2021, 1, 1)),
            ),
        )


def test_repeal_closes_only_the_witnessed_source_work_and_saved_effect_stays_legacy() -> None:
    repeal = RegimeTransitionEffect(
        "effect:repeal",
        "t:successor",
        FamilyTransitionEffect.WORK_REPEAL,
        (TransitionSubject("old", "predecessor_work"),),
        (),
        date(2020, 1, 1),
        None,
        TransitionDisposition.SOURCE_EXPLICIT,
        "test.repeal",
        ("witness:repeal",),
        ClaimBoundary(RelationAxis.LEGACY_EFFECT, (RelationAxis.IDENTITY,)),
    )
    saved = RegimeTransitionEffect(
        "effect:saved",
        "t:successor",
        FamilyTransitionEffect.PERMIT_CONTINUATION,
        (TransitionSubject("old", "old_permit"),),
        (TransitionSubject("new", "successor_permit"),),
        date(2020, 1, 1),
        date(2022, 1, 1),
        TransitionDisposition.SOURCE_EXPLICIT,
        "test.saved",
        ("witness:saved",),
        ClaimBoundary(RelationAxis.LEGACY_EFFECT, (RelationAxis.IDENTITY,)),
    )
    graph = RegimeTransitionGraph(
        "fi:repeal",
        "Repeal",
        (_work("old"), _work("new")),
        (_transition("t:successor", ("old",), ("new",), date(2020, 1, 1), effects=(repeal, saved)),),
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
        "effect:partial",
        "t:partial",
        FamilyTransitionEffect.PARTIAL_REPEAL,
        (TransitionSubject("old", "scoped_subject"),),
        (),
        date(2020, 1, 1),
        None,
        TransitionDisposition.SOURCE_EXPLICIT,
        "test.partial",
        ("witness:partial",),
        ClaimBoundary(RelationAxis.NORMATIVE, (RelationAxis.IDENTITY,)),
    )
    graph = RegimeTransitionGraph(
        "fi:partial",
        "Partial",
        (_work("old"), _work("new")),
        (_transition("t:partial", ("old",), ("new",), date(2020, 1, 1), effects=(partial,)),),
    )
    assert regime_at_date(graph, date(2021, 1, 1)).primary_work_ids == ("old", "new")


def test_scoped_work_repeal_does_not_close_entire_work_lane() -> None:
    scoped = RegimeTransitionEffect(
        "effect:scoped-repeal",
        "t:scoped",
        FamilyTransitionEffect.WORK_REPEAL,
        (TransitionSubject("old", "scoped_subject", "section:10"),),
        (),
        date(2020, 1, 1),
        None,
        TransitionDisposition.SOURCE_EXPLICIT,
        "test.scoped_repeal",
        ("witness:scoped",),
        ClaimBoundary(RelationAxis.NORMATIVE, (RelationAxis.IDENTITY,)),
        scope="predecessor_work:section:10",
    )
    graph = RegimeTransitionGraph(
        "fi:scoped-repeal",
        "Scoped repeal",
        (_work("old"), _work("new")),
        (_transition("t:scoped", ("old",), ("new",), date(2020, 1, 1), effects=(scoped,)),),
    )
    assert regime_at_date(graph, date(2021, 1, 1)).primary_work_ids == ("old", "new")


def test_projection_serialization_has_explicit_schema_and_no_legal_state_claim() -> None:
    graph = RegimeTransitionGraph("fi:one", "One", (_work("one"),), ())
    graph_payload = regime_graph_to_dict(graph)
    dated_payload = regime_at_date_to_dict(regime_at_date(graph, date(2025, 1, 1)))
    assert graph_payload["schema"] == "lawvm.regime_transition_graph.v1"
    assert dated_payload["schema"] == "lawvm.regime_at_date.v1"
    assert dated_payload["primary_work_ids"] == ["one"]


def test_many_to_many_correspondence_is_claim_scoped_and_conservative() -> None:
    assertion = CrossWorkCorrespondenceAssertion(
        assertion_id="crosswalk:split",
        predecessor_components=(ComponentSnapshotRef("old", "section:1"),),
        successor_components=(
            ComponentSnapshotRef("new", "section:10"),
            ComponentSnapshotRef("new", "section:11"),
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
    graph = RegimeTransitionGraph("fi:split", "Split", (_work("old"), _work("new")), (transition,))
    payload = regime_graph_to_dict(graph)
    transitions = cast(list[dict[str, object]], payload["transitions"])
    encoded = cast(dict[str, object], transitions[0]["comparison"])
    assertions = cast(list[dict[str, object]], encoded["assertions"])
    successors = cast(list[dict[str, object]], assertions[0]["successor_components"])
    assert successors[1]["address"] == "section:11"


def test_non_authoritative_transition_and_effect_remain_residuals() -> None:
    transition = RegimeTransition(
        "t:candidate",
        ("old",),
        ("new",),
        date(2020, 1, 1),
        TransitionDisposition.CANDIDATE,
        (),
        "candidate source claim",
        "test.candidate",
    )
    graph = RegimeTransitionGraph("fi:candidate", "Candidate", (_work("old"), _work("new")), (transition,))
    result = regime_at_date(graph, date(2021, 1, 1))
    assert result.primary_work_ids == ("old",)
    assert any(residual.code == "transition_non_authoritative" for residual in result.residuals)
