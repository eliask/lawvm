"""Transitive dependency graph regressions for the Japan temporal rail."""

from __future__ import annotations

from datetime import date

from lawvm.japan.amendment_ast import JPSourceSpan
from lawvm.japan.commencement import (
    JPCommencementRule,
    JPCommencementSourceFact,
    JPTemporalAssessment,
    JPTemporalBranch,
)
from lawvm.japan.temporal_graph import (
    JPTemporalDependencyGraph,
    join_japan_temporal_dependency_graph,
)
from lawvm.japan.temporal_join import JPTemporalDependencyEdge


def _assessment(
    work_id: str,
    branch_id: str,
    effective_date: date,
    *,
    dependent_work: str = "",
) -> JPTemporalAssessment:
    kind = "dependent_date" if dependent_work else "fixed_date"
    source_fact = JPCommencementSourceFact(
        kind=kind,
        effective_date=effective_date,
        source_span=JPSourceSpan(f"unit:{work_id}", 0, 8),
        source_text="施行期日",
        dependency_hint=dependent_work,
    )
    branch = JPTemporalBranch(
        branch_id=branch_id,
        kind=kind,
        effective_date=effective_date,
        source_fact=source_fact,
        status="admitted",
        dependency=dependent_work,
        witness_source_locator=f"jp://witness/{branch_id}",
        witness_source_digest="a" * 64,
    )
    return JPTemporalAssessment(
        revision_id=work_id,
        rule=JPCommencementRule(
            kind=kind,
            effective_date=effective_date,
            source_text="施行期日",
        ),
        admitted_for_replay=False,
        coordinate_only=True,
        source_facts=(source_fact,),
        branches=(branch,),
        branch_selection="single",
    )


def _edge(
    dependent_work: str,
    dependency_work: str,
    dependent_branch: str,
    dependency_branch: str,
    marker: str,
) -> JPTemporalDependencyEdge:
    return JPTemporalDependencyEdge(
        dependent_work_id=dependent_work,
        dependency_work_id=dependency_work,
        dependent_branch_id=dependent_branch,
        dependency_branch_id=dependency_branch,
        source_locator=f"jp://house/{marker}",
        source_digest=(marker[0] * 64),
    )


def test_transitive_dependency_graph_joins_each_exact_edge() -> None:
    effective = date(2024, 4, 1)
    assessments = (
        _assessment("dependent-work", "dependent-branch", effective, dependent_work="middle-work"),
        _assessment("middle-work", "middle-branch", effective, dependent_work="base-law"),
        _assessment("base-law", "base-branch", effective),
    )
    graph = JPTemporalDependencyGraph(
        edges=(
            _edge("dependent-work", "middle-work", "dependent-branch", "middle-branch", "dm"),
            _edge("middle-work", "base-law", "middle-branch", "base-branch", "mb"),
        )
    )
    result = join_japan_temporal_dependency_graph(
        assessments,
        graph,
        "dependent-work",
        date(2025, 1, 1),
    )
    assert not result.residuals
    assert result.value.status == "joined"
    assert len(result.value.selected_nodes) == 3
    assert len(result.value.joins) == 2
    assert result.coverage.total == 3
    assert result.coverage.owned == 3
    assert result.value.replay_authorized is False


def test_dependency_graph_retains_cycle_and_blocks_both_edges() -> None:
    effective = date(2024, 4, 1)
    assessments = (
        _assessment("dependent-work", "dependent-branch", effective, dependent_work="middle-work"),
        _assessment("middle-work", "middle-branch", effective, dependent_work="dependent-work"),
    )
    graph = JPTemporalDependencyGraph(
        edges=(
            _edge("dependent-work", "middle-work", "dependent-branch", "middle-branch", "dm"),
            _edge("middle-work", "dependent-work", "middle-branch", "dependent-branch", "md"),
        )
    )
    result = join_japan_temporal_dependency_graph(
        assessments,
        graph,
        "dependent-work",
        date(2025, 1, 1),
    )
    assert result.value.status == "blocked"
    assert any(item.kind == "japan_temporal_dependency_cycle" for item in result.residuals)
    assert result.coverage.total == 3
    assert result.coverage.owned == 1
    assert len(result.value.joins) == 2


def test_dependency_graph_does_not_drop_unreached_edges() -> None:
    effective = date(2024, 4, 1)
    assessments = (
        _assessment("root-work", "root-branch", effective),
        _assessment("other-work", "other-branch", effective, dependent_work="missing-law"),
    )
    graph = JPTemporalDependencyGraph(
        edges=(
            _edge("other-work", "missing-law", "other-branch", "missing-branch", "om"),
        )
    )
    result = join_japan_temporal_dependency_graph(
        assessments,
        graph,
        "root-work",
        date(2025, 1, 1),
    )
    assert result.value.status == "blocked"
    assert any(item.kind == "japan_temporal_dependency_edge_unreached" for item in result.residuals)
    assert result.coverage.total == 2
    assert result.coverage.owned == 1
    assert result.coverage.residual == 1


def test_dependency_graph_requires_the_exact_cited_branch() -> None:
    effective = date(2024, 4, 1)
    assessments = (
        _assessment("dependent-work", "dependent-branch", effective, dependent_work="base-law"),
        _assessment("base-law", "actual-branch", effective),
    )
    graph = JPTemporalDependencyGraph(
        edges=(
            _edge("dependent-work", "base-law", "dependent-branch", "expected-branch", "db"),
        )
    )
    result = join_japan_temporal_dependency_graph(
        assessments,
        graph,
        "dependent-work",
        date(2025, 1, 1),
    )
    assert result.value.status == "blocked"
    assert any(item.kind == "japan_temporal_dependency_branch_mismatch" for item in result.residuals)
    assert result.coverage.owned == 1
    assert result.coverage.residual == 1


def test_dependency_graph_rejects_competing_edges_without_iteration_precedence() -> None:
    effective = date(2024, 4, 1)
    assessments = (
        _assessment("dependent-work", "dependent-branch", effective, dependent_work="base-law"),
        _assessment("base-law", "base-branch", effective),
    )
    graph = JPTemporalDependencyGraph(
        edges=(
            _edge("dependent-work", "base-law", "dependent-branch", "base-branch", "db1"),
            _edge("dependent-work", "base-law", "dependent-branch", "base-branch", "db2"),
        )
    )
    result = join_japan_temporal_dependency_graph(
        assessments,
        graph,
        "dependent-work",
        date(2025, 1, 1),
    )
    assert result.value.status == "blocked"
    assert sum(item.kind == "japan_temporal_dependency_edge_ambiguous" for item in result.residuals) == 2
    assert result.coverage.total == 3
    assert result.coverage.owned == 1
    assert result.coverage.residual == 2
