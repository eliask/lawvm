"""Dependent-work temporal join regressions for the Japan frontend."""

from __future__ import annotations

from datetime import date

from lawvm.japan.amendment_ast import JPSourceSpan
from lawvm.japan.commencement import (
    JPCommencementRule,
    JPCommencementSourceFact,
    JPTemporalAssessment,
    JPTemporalBranch,
)
from lawvm.japan.temporal_join import (
    JPTemporalDependencyEdge,
    join_japan_temporal_dependency,
)


def _assessment(
    revision_id: str,
    branch_id: str,
    effective_date: date | None,
    *,
    status: str = "admitted",
    kind: str = "fixed_date",
) -> JPTemporalAssessment:
    source_fact = JPCommencementSourceFact(
        kind=kind,
        effective_date=effective_date,
        source_span=JPSourceSpan(f"unit:{revision_id}", 0, 6),
        source_text="施行期日",
        dependency_hint="dependency-law" if kind == "dependent_date" else "",
    )
    branch = JPTemporalBranch(
        branch_id=branch_id,
        kind=kind,
        effective_date=effective_date,
        source_fact=source_fact,
        status=status,
        dependency="dependency-law" if kind == "dependent_date" else "",
        witness_source_locator=f"jp://witness/{branch_id}",
        witness_source_digest="a" * 64,
    )
    return JPTemporalAssessment(
        revision_id=revision_id,
        rule=JPCommencementRule(
            kind=kind,
            effective_date=effective_date,
            source_text="施行期日",
        ),
        admitted_for_replay=status == "admitted",
        coordinate_only=status != "admitted",
        source_facts=(source_fact,),
        branches=(branch,),
        branch_selection="single",
    )


def _edge(
    *,
    dependent_branch_id: str = "dependent-branch",
    dependency_branch_id: str = "dependency-branch",
) -> JPTemporalDependencyEdge:
    return JPTemporalDependencyEdge(
        dependent_work_id="dependent-work",
        dependency_work_id="dependency-law",
        dependent_branch_id=dependent_branch_id,
        dependency_branch_id=dependency_branch_id,
        source_locator="jp://house/dependent-law",
        source_digest="b" * 64,
    )


def test_dependent_work_joins_cited_branch_at_dependent_effective_date() -> None:
    dependent = _assessment(
        "dependent-work",
        "dependent-branch",
        date(2024, 4, 1),
        kind="dependent_date",
    )
    dependency = _assessment(
        "dependency-law",
        "dependency-branch",
        date(2024, 4, 1),
    )
    result = join_japan_temporal_dependency(
        dependent,
        dependency,
        _edge(),
        date(2025, 1, 1),
    )
    assert not result.residuals
    assert result.value.status == "joined"
    assert result.value.dependency_selected_as_of == date(2024, 4, 1)
    assert result.value.replay_authorized is False
    assert result.coverage.owned == 2


def test_dependent_join_blocks_cited_date_disagreement() -> None:
    dependent = _assessment(
        "dependent-work",
        "dependent-branch",
        date(2024, 4, 1),
        kind="dependent_date",
    )
    dependency = _assessment(
        "dependency-law",
        "dependency-branch",
        date(2024, 5, 1),
    )
    result = join_japan_temporal_dependency(
        dependent,
        dependency,
        _edge(),
        date(2025, 1, 1),
    )
    assert result.value.status == "blocked"
    assert any(item.kind == "japan_temporal_dependency_date_mismatch" for item in result.residuals)
    assert result.coverage.owned == 1
    assert result.coverage.residual == 1


def test_dependent_join_retains_pending_cited_branch() -> None:
    dependent = _assessment(
        "dependent-work",
        "dependent-branch",
        date(2024, 4, 1),
        kind="dependent_date",
    )
    dependency = _assessment(
        "dependency-law",
        "dependency-branch",
        None,
        status="pending",
    )
    result = join_japan_temporal_dependency(
        dependent,
        dependency,
        _edge(),
        date(2025, 1, 1),
    )
    assert result.value.status == "blocked"
    assert any(item.kind == "japan_temporal_dependency_cited_selection_unresolved" for item in result.residuals)


def test_dependent_join_requires_exact_branch_identity() -> None:
    dependent = _assessment(
        "dependent-work",
        "other-dependent-branch",
        date(2024, 4, 1),
        kind="dependent_date",
    )
    dependency = _assessment(
        "dependency-law",
        "dependency-branch",
        date(2024, 4, 1),
    )
    result = join_japan_temporal_dependency(
        dependent,
        dependency,
        _edge(dependent_branch_id="dependent-branch"),
        date(2025, 1, 1),
    )
    assert result.value.status == "blocked"
    assert any(
        item.kind == "japan_temporal_dependency_dependent_branch_mismatch"
        for item in result.residuals
    )
