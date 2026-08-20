"""Evidence work graph built from Polish ELI metadata relations."""

from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Iterable

from lawvm.poland.sources import PolandActMetadata


POLAND_WORK_GRAPH_SCHEMA = "lawvm.poland.work_graph.v1"


@dataclass(frozen=True, slots=True)
class PLWorkGraphEdge:
    source_id: str
    category: str
    target_id: str
    article: str
    relation_date: str
    target_present: bool
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if not self.source_id.strip() or not self.category.strip() or not self.target_id.strip():
            raise ValueError("work graph edge identity fields are required")
        if self.replay_authorized:
            raise ValueError("work graph edges are evidence-only")


@dataclass(frozen=True, slots=True)
class PLWorkGraph:
    nodes: tuple[str, ...]
    edges: tuple[PLWorkGraphEdge, ...]
    missing_targets: tuple[str, ...]
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "nodes", tuple(self.nodes))
        object.__setattr__(self, "edges", tuple(self.edges))
        object.__setattr__(self, "missing_targets", tuple(self.missing_targets))
        if self.replay_authorized:
            raise ValueError("work graph is evidence-only")


def build_poland_work_graph(metadata: Iterable[PolandActMetadata]) -> PLWorkGraph:
    rows = tuple(metadata)
    known = {row.act_id.canonical for row in rows}
    edges: list[PLWorkGraphEdge] = []
    missing: set[str] = set()
    for row in sorted(rows, key=lambda value: value.act_id.canonical):
        for reference in row.references:
            present = reference.target_id in known
            if not present:
                missing.add(reference.target_id)
            edges.append(
                PLWorkGraphEdge(
                    source_id=row.act_id.canonical,
                    category=reference.category,
                    target_id=reference.target_id,
                    article=reference.article,
                    relation_date=reference.effective_date,
                    target_present=present,
                )
            )
    return PLWorkGraph(
        nodes=tuple(sorted(known)),
        edges=tuple(edges),
        missing_targets=tuple(sorted(missing)),
    )


__all__ = [
    "PLWorkGraph",
    "PLWorkGraphEdge",
    "POLAND_WORK_GRAPH_SCHEMA",
    "build_poland_work_graph",
]
