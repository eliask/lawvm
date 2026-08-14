"""Typed transitive dependency joins for the Japan temporal observation rail.

``temporal_join`` proves one dependent-work edge.  This module composes those
edges over a finite, explicitly supplied graph.  It selects a branch only from
typed temporal assessments, follows a dependency at the selected parent's
effective date, and retains every cycle, missing edge, unreachable edge and
branch/date disagreement as a residual.  The graph is evidence only:
``replay_authorized`` is permanently false.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import ClassVar, Literal

from lawvm.core.stage_result import CoverageCertificate, Residual, StageResult
from lawvm.japan.commencement import JPTemporalAssessment, JPTemporalBranch
from lawvm.japan.temporal_join import (
    JPTemporalDependencyEdge,
    JPTemporalDependencyJoin,
)
from lawvm.japan.temporal_selection import (
    JPTemporalPITSelection,
    JPTemporalPrecedenceWitness,
    select_japan_temporal_branch,
)


JAPAN_TEMPORAL_DEPENDENCY_GRAPH_RULE_ID = "japan.temporal.dependency_graph.v1"
JPTemporalDependencyGraphStatus = Literal["joined", "blocked"]


@dataclass(frozen=True, slots=True)
class JPTemporalDependencyGraph:
    """An explicit set of typed dependency edges.

    Duplicate or competing edges are retained here and become blocking
    residuals during evaluation.  The carrier therefore cannot make malformed
    source input disappear merely by rejecting it at construction time.
    """

    edges: tuple[JPTemporalDependencyEdge, ...]
    rule_id: str = JAPAN_TEMPORAL_DEPENDENCY_GRAPH_RULE_ID

    def __post_init__(self) -> None:
        edges = tuple(self.edges)
        if any(type(edge) is not JPTemporalDependencyEdge for edge in edges):
            raise TypeError("edges must contain JPTemporalDependencyEdge values")
        object.__setattr__(self, "edges", edges)
        if type(self.rule_id) is not str or not self.rule_id.strip():
            raise ValueError("rule_id must be non-empty text")
        if self.rule_id != JAPAN_TEMPORAL_DEPENDENCY_GRAPH_RULE_ID:
            raise ValueError("rule_id is not caller-selectable")

    def as_dict(self) -> dict[str, object]:
        return {
            "edges": [edge.as_dict() for edge in self.edges],
            "rule_id": self.rule_id,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class JPTemporalDependencyNodeSelection:
    """One branch selected for one work at one dependency-query date."""

    work_id: str
    branch_id: str
    selected_as_of: date
    effective_date: date
    rule_id: str = JAPAN_TEMPORAL_DEPENDENCY_GRAPH_RULE_ID

    def __post_init__(self) -> None:
        for name in ("work_id", "branch_id", "rule_id"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"{name} must be non-empty text")
        for name in ("selected_as_of", "effective_date"):
            if type(getattr(self, name)) is not date:
                raise TypeError(f"{name} must be datetime.date")
        if self.rule_id != JAPAN_TEMPORAL_DEPENDENCY_GRAPH_RULE_ID:
            raise ValueError("rule_id is not caller-selectable")

    def as_dict(self) -> dict[str, object]:
        return {
            "work_id": self.work_id,
            "branch_id": self.branch_id,
            "selected_as_of": self.selected_as_of.isoformat(),
            "effective_date": self.effective_date.isoformat(),
            "rule_id": self.rule_id,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class JPTemporalDependencyGraphResult:
    """Observation result for one root query over a dependency graph."""

    graph: JPTemporalDependencyGraph
    root_work_id: str
    as_of: date
    status: JPTemporalDependencyGraphStatus
    selected_nodes: tuple[JPTemporalDependencyNodeSelection, ...] = ()
    joins: tuple[JPTemporalDependencyJoin, ...] = ()
    reason_code: str = ""
    rule_id: str = JAPAN_TEMPORAL_DEPENDENCY_GRAPH_RULE_ID
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.graph) is not JPTemporalDependencyGraph:
            raise TypeError("graph must be exactly JPTemporalDependencyGraph")
        if type(self.root_work_id) is not str or not self.root_work_id.strip():
            raise ValueError("root_work_id must be non-empty text")
        if type(self.as_of) is not date:
            raise TypeError("as_of must be datetime.date")
        if self.status not in {"joined", "blocked"}:
            raise ValueError("status must be joined or blocked")
        for name, values, expected in (
            ("selected_nodes", self.selected_nodes, JPTemporalDependencyNodeSelection),
            ("joins", self.joins, JPTemporalDependencyJoin),
        ):
            normalized = tuple(values)
            object.__setattr__(self, name, normalized)
            if any(type(value) is not expected for value in normalized):
                raise TypeError(f"{name} contains an unexpected typed value")
        if type(self.reason_code) is not str:
            raise TypeError("reason_code must be text")
        if self.rule_id != JAPAN_TEMPORAL_DEPENDENCY_GRAPH_RULE_ID:
            raise ValueError("rule_id is not caller-selectable")

    def as_dict(self) -> dict[str, object]:
        return {
            "graph": self.graph.as_dict(),
            "root_work_id": self.root_work_id,
            "as_of": self.as_of.isoformat(),
            "status": self.status,
            "selected_nodes": [node.as_dict() for node in self.selected_nodes],
            "joins": [join.as_dict() for join in self.joins],
            "reason_code": self.reason_code,
            "rule_id": self.rule_id,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class _WalkResult:
    node: JPTemporalDependencyNodeSelection | None
    nodes: tuple[JPTemporalDependencyNodeSelection, ...]
    joins: tuple[JPTemporalDependencyJoin, ...]
    residuals: tuple[Residual, ...]
    visited_edge_keys: frozenset[tuple[str, ...]]
    joined_edge_keys: frozenset[tuple[str, ...]]
    complete: bool


def join_japan_temporal_dependency_graph(
    assessments: Sequence[JPTemporalAssessment],
    graph: JPTemporalDependencyGraph,
    root_work_id: str,
    as_of: date,
    *,
    precedence_witnesses: Sequence[JPTemporalPrecedenceWitness] = (),
) -> StageResult[JPTemporalDependencyGraphResult]:
    """Evaluate a finite dependency graph from one root at one PIT.

    An edge ``A -> B`` is evaluated by selecting ``A`` at the caller's PIT,
    selecting ``B`` at ``A``'s effective date, and then recursively evaluating
    any edge whose dependent branch is the selected ``B`` branch.  A graph is
    clean only when every supplied edge is reached and joined; unrelated edges
    are explicitly residualized instead of being silently ignored.
    """

    if type(graph) is not JPTemporalDependencyGraph:
        raise TypeError("graph must be exactly JPTemporalDependencyGraph")
    if type(root_work_id) is not str or not root_work_id.strip():
        raise ValueError("root_work_id must be non-empty text")
    if type(as_of) is not date:
        raise TypeError("as_of must be datetime.date")
    normalized_witnesses = tuple(precedence_witnesses)
    if any(type(witness) is not JPTemporalPrecedenceWitness for witness in normalized_witnesses):
        raise TypeError("precedence_witnesses must contain typed precedence witnesses")

    assessment_map: dict[str, JPTemporalAssessment] = {}
    duplicate_assessment_ids: set[str] = set()
    for assessment in assessments:
        if type(assessment) is not JPTemporalAssessment:
            raise TypeError("assessments must contain JPTemporalAssessment values")
        if assessment.revision_id in assessment_map:
            duplicate_assessment_ids.add(assessment.revision_id)
        else:
            assessment_map[assessment.revision_id] = assessment

    outgoing: dict[tuple[str, str], list[JPTemporalDependencyEdge]] = {}
    for edge in graph.edges:
        outgoing.setdefault((edge.dependent_work_id, edge.dependent_branch_id), []).append(edge)

    def walk(
        work_id: str,
        query_as_of: date,
        expected_branch_id: str | None,
        active_work_ids: frozenset[str],
    ) -> _WalkResult:
        if work_id in active_work_ids:
            return _WalkResult(
                node=None,
                nodes=(),
                joins=(),
                residuals=(
                    _residual(
                        "japan_temporal_dependency_cycle",
                        "dependency graph returns to an active work; no branch was selected",
                        work_id,
                    ),
                ),
                visited_edge_keys=frozenset(),
                joined_edge_keys=frozenset(),
                complete=False,
            )
        if work_id in duplicate_assessment_ids:
            return _WalkResult(
                node=None,
                nodes=(),
                joins=(),
                residuals=(
                    _residual(
                        "japan_temporal_dependency_duplicate_assessment",
                        "more than one temporal assessment has the same work identity",
                        work_id,
                    ),
                ),
                visited_edge_keys=frozenset(),
                joined_edge_keys=frozenset(),
                complete=False,
            )
        assessment = assessment_map.get(work_id)
        if assessment is None:
            return _WalkResult(
                node=None,
                nodes=(),
                joins=(),
                residuals=(
                    _residual(
                        "japan_temporal_dependency_assessment_missing",
                        "dependency graph names a work with no typed temporal assessment",
                        work_id,
                    ),
                ),
                visited_edge_keys=frozenset(),
                joined_edge_keys=frozenset(),
                complete=False,
            )

        selection = _select_with_witnesses(
            assessment,
            query_as_of,
            normalized_witnesses,
        )
        if selection.residuals:
            return _WalkResult(
                node=None,
                nodes=(),
                joins=(),
                residuals=selection.residuals,
                visited_edge_keys=frozenset(),
                joined_edge_keys=frozenset(),
                complete=False,
            )
        selected_branch = _selected_branch(
            assessment,
            selection.value.selected_branch_ids,
        )
        if selected_branch is None:
            return _WalkResult(
                node=None,
                nodes=(),
                joins=(),
                residuals=(
                    _residual(
                        "japan_temporal_dependency_selected_branch_missing",
                        "temporal selector returned an unknown branch identity",
                        work_id,
                    ),
                ),
                visited_edge_keys=frozenset(),
                joined_edge_keys=frozenset(),
                complete=False,
            )
        if expected_branch_id is not None and selected_branch.branch_id != expected_branch_id:
            return _WalkResult(
                node=None,
                nodes=(),
                joins=(),
                residuals=(
                    _residual(
                        "japan_temporal_dependency_branch_mismatch",
                        "selected dependency branch does not match the typed graph edge",
                        work_id,
                        text=f"selected={selected_branch.branch_id}; expected={expected_branch_id}",
                    ),
                ),
                visited_edge_keys=frozenset(),
                joined_edge_keys=frozenset(),
                complete=False,
            )
        if selected_branch.effective_date is None:
            return _WalkResult(
                node=None,
                nodes=(),
                joins=(),
                residuals=(
                    _residual(
                        "japan_temporal_dependency_effective_date_missing",
                        "selected temporal branch has no effective date",
                        work_id,
                    ),
                ),
                visited_edge_keys=frozenset(),
                joined_edge_keys=frozenset(),
                complete=False,
            )

        node = JPTemporalDependencyNodeSelection(
            work_id=work_id,
            branch_id=selected_branch.branch_id,
            selected_as_of=query_as_of,
            effective_date=selected_branch.effective_date,
        )
        branch_edges = tuple(outgoing.get((work_id, selected_branch.branch_id), ()))
        needs_dependency = bool(
            selected_branch.kind == "dependent_date"
            or selected_branch.dependency.strip()
            or selected_branch.source_fact.dependency_hint.strip()
        )
        if not branch_edges:
            if needs_dependency:
                return _WalkResult(
                    node=node,
                    nodes=(node,),
                    joins=(),
                    residuals=(
                        _residual(
                            "japan_temporal_dependency_edge_missing",
                            "dependent temporal branch has no typed graph edge",
                            work_id,
                        ),
                    ),
                    visited_edge_keys=frozenset(),
                    joined_edge_keys=frozenset(),
                    complete=False,
                )
            return _WalkResult(
                node=node,
                nodes=(node,),
                joins=(),
                residuals=(),
                visited_edge_keys=frozenset(),
                joined_edge_keys=frozenset(),
                complete=True,
            )
        edge_keys = frozenset(_edge_key(edge) for edge in branch_edges)
        if len(branch_edges) != 1:
            return _WalkResult(
                node=node,
                nodes=(node,),
                joins=(),
                residuals=tuple(
                    _residual(
                        "japan_temporal_dependency_edge_ambiguous",
                        "selected branch has multiple competing dependency edges",
                        edge.dependent_work_id,
                        text=edge.source_locator,
                    )
                    for edge in branch_edges
                ),
                visited_edge_keys=edge_keys,
                joined_edge_keys=frozenset(),
                complete=False,
            )

        edge = branch_edges[0]
        edge_key = _edge_key(edge)
        child = walk(
            edge.dependency_work_id,
            selected_branch.effective_date,
            edge.dependency_branch_id,
            active_work_ids | frozenset((work_id,)),
        )
        child_visited = child.visited_edge_keys | frozenset((edge_key,))
        if child.node is None:
            step = _blocked_join(
                edge,
                query_as_of,
                selected_branch.effective_date,
                "japan_temporal_dependency_child_unresolved",
            )
            return _WalkResult(
                node=node,
                nodes=(node,) + child.nodes,
                joins=child.joins + (step,),
                residuals=child.residuals
                + (
                    _residual(
                        "japan_temporal_dependency_child_unresolved",
                        "dependency graph could not select the cited work branch",
                        edge.dependency_work_id,
                        text=edge.source_locator,
                    ),
                ),
                visited_edge_keys=child_visited,
                joined_edge_keys=child.joined_edge_keys,
                complete=False,
            )
        if not child.complete:
            step = _blocked_join(
                edge,
                query_as_of,
                selected_branch.effective_date,
                "japan_temporal_dependency_descendant_blocked",
                selected_dependency_branch_id=child.node.branch_id,
            )
            return _WalkResult(
                node=node,
                nodes=(node,) + child.nodes,
                joins=child.joins + (step,),
                residuals=child.residuals
                + (
                    _residual(
                        "japan_temporal_dependency_descendant_blocked",
                        "a cited work branch selected, but its own dependency graph is unresolved",
                        edge.dependency_work_id,
                        text=edge.source_locator,
                    ),
                ),
                visited_edge_keys=child_visited,
                joined_edge_keys=child.joined_edge_keys,
                complete=False,
            )
        if child.node.effective_date != selected_branch.effective_date:
            step = _blocked_join(
                edge,
                query_as_of,
                selected_branch.effective_date,
                "japan_temporal_dependency_date_mismatch",
                selected_dependency_branch_id=child.node.branch_id,
            )
            return _WalkResult(
                node=node,
                nodes=(node,) + child.nodes,
                joins=child.joins + (step,),
                residuals=child.residuals
                + (
                    _residual(
                        "japan_temporal_dependency_date_mismatch",
                        "cited branch effective date does not equal dependent branch date",
                        edge.dependency_work_id,
                        text=edge.source_locator,
                    ),
                ),
                visited_edge_keys=child_visited,
                joined_edge_keys=child.joined_edge_keys,
                complete=False,
            )
        joined = JPTemporalDependencyJoin(
            edge=edge,
            as_of=query_as_of,
            status="joined",
            dependent_effective_date=selected_branch.effective_date,
            selected_dependent_branch_id=selected_branch.branch_id,
            selected_dependency_branch_id=child.node.branch_id,
            dependency_selected_as_of=selected_branch.effective_date,
            reason_code="japan_temporal_dependency_subject_date_and_descendants_joined",
        )
        return _WalkResult(
            node=node,
            nodes=(node,) + child.nodes,
            joins=child.joins + (joined,),
            residuals=child.residuals,
            visited_edge_keys=child_visited,
            joined_edge_keys=child.joined_edge_keys | frozenset((edge_key,)),
            complete=True,
        )

    root = walk(root_work_id, as_of, None, frozenset())
    all_edge_keys = tuple(_edge_key(edge) for edge in graph.edges)
    residuals = list(root.residuals)
    visited = root.visited_edge_keys
    for edge in graph.edges:
        edge_key = _edge_key(edge)
        if edge_key not in visited:
            residuals.append(
                _residual(
                    "japan_temporal_dependency_edge_unreached",
                    "graph edge was not on the selected root dependency path",
                    edge.dependent_work_id,
                    text=edge.source_locator,
                )
            )
    root_owned = root.node is not None
    joined_keys = root.joined_edge_keys
    owned = (1 if root_owned else 0) + sum(
        1 for edge_key in all_edge_keys if edge_key in joined_keys
    )
    total = len(graph.edges) + 1
    complete = root.complete and not residuals and owned == total
    status: JPTemporalDependencyGraphStatus = "joined" if complete else "blocked"
    reason_code = (
        "japan_temporal_dependency_graph_joined"
        if complete
        else (residuals[0].kind if residuals else "japan_temporal_dependency_graph_blocked")
    )
    result = JPTemporalDependencyGraphResult(
        graph=graph,
        root_work_id=root_work_id,
        as_of=as_of,
        status=status,
        selected_nodes=root.nodes,
        joins=root.joins,
        reason_code=reason_code,
    )
    return StageResult(
        value=result,
        residuals=tuple(residuals),
        coverage=CoverageCertificate(
            unit="japan_temporal_dependency_graph",
            total=total,
            owned=owned,
            residual=total - owned,
            totality_claimed=True,
        ),
    )


def _select_with_witnesses(
    assessment: JPTemporalAssessment,
    as_of: date,
    witnesses: tuple[JPTemporalPrecedenceWitness, ...],
) -> StageResult[JPTemporalPITSelection]:
    initial = select_japan_temporal_branch((assessment,), as_of)
    if not initial.residuals:
        return initial
    if initial.value.status != "same_date_unresolved":
        return initial
    candidate_ids = initial.value.candidate_branch_ids
    candidate_dates = {
        branch.effective_date
        for branch in assessment.branches
        if branch.branch_id in candidate_ids and branch.effective_date is not None
    }
    if len(candidate_dates) != 1:
        return initial
    effective_date = next(iter(candidate_dates))
    matches = tuple(
        witness
        for witness in witnesses
        if witness.matches(effective_date, candidate_ids)
    )
    if len(matches) == 1:
        return select_japan_temporal_branch(
            (assessment,),
            as_of,
            precedence_witness=matches[0],
        )
    if len(matches) <= 1:
        return initial
    residual = _residual(
        "japan_temporal_dependency_precedence_ambiguous",
        "more than one precedence witness binds the same temporal branch group",
        assessment.revision_id,
        text=", ".join(witness.source_locator for witness in matches),
    )
    return StageResult(
        value=initial.value,
        residuals=initial.residuals + (residual,),
        coverage=CoverageCertificate(
            unit="japan_temporal_pit_selection",
            total=1,
            residual=1,
            totality_claimed=True,
        ),
    )


def _selected_branch(
    assessment: JPTemporalAssessment,
    branch_ids: tuple[str, ...],
) -> JPTemporalBranch | None:
    if len(branch_ids) != 1:
        return None
    matches = tuple(
        branch for branch in assessment.branches if branch.branch_id == branch_ids[0]
    )
    return matches[0] if len(matches) == 1 else None


def _blocked_join(
    edge: JPTemporalDependencyEdge,
    as_of: date,
    dependent_effective_date: date,
    reason_code: str,
    *,
    selected_dependency_branch_id: str = "",
) -> JPTemporalDependencyJoin:
    return JPTemporalDependencyJoin(
        edge=edge,
        as_of=as_of,
        status="blocked",
        dependent_effective_date=dependent_effective_date,
        selected_dependent_branch_id=edge.dependent_branch_id,
        selected_dependency_branch_id=selected_dependency_branch_id,
        dependency_selected_as_of=dependent_effective_date
        if selected_dependency_branch_id
        else None,
        reason_code=reason_code,
    )


def _edge_key(edge: JPTemporalDependencyEdge) -> tuple[str, ...]:
    return (
        edge.dependent_work_id,
        edge.dependency_work_id,
        edge.dependent_branch_id,
        edge.dependency_branch_id,
        edge.source_locator,
        edge.source_digest,
    )


def _residual(
    kind: str,
    reason: str,
    scope: str,
    *,
    text: str = "",
) -> Residual:
    return Residual(
        kind=kind,
        reason=reason,
        scope=scope,
        text=text[:400],
        blocking=True,
    )


__all__ = [
    "JAPAN_TEMPORAL_DEPENDENCY_GRAPH_RULE_ID",
    "JPTemporalDependencyGraph",
    "JPTemporalDependencyGraphResult",
    "JPTemporalDependencyGraphStatus",
    "JPTemporalDependencyNodeSelection",
    "join_japan_temporal_dependency_graph",
]
