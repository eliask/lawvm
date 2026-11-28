"""core/graph.py — Unified graph model for LawVM.

Phase 9.1: Converges the three separate data paths (amendments via timelines,
delegations, cross-references) into a single queryable container.

Data model:
  StatuteGraph  — all graph data for a single statute
  CorpusGraph   — all graph data for a set of statutes, with cross-statute queries

Entry points:
  Data/query types live here.
  Build orchestration lives in ``lawvm.graph_build``.

API tier
--------
Stable data/query surface. Build orchestration and jurisdiction-specific graph
construction policy are intentionally outside this module.
"""
from dataclasses import dataclass, field
from typing import NamedTuple, Protocol, TypedDict
from collections.abc import Sequence, Mapping

from lawvm.contracts import (
    TransportEnvelope,
    PROCESSING_STATUS_COMPLETE,
    ProcessingStatus,
    to_wire_jsonable,
)
from lawvm.core.branch_authority import BranchGraphEdge, BranchLifecycleEvent, LegalBranch
from lawvm.core.timeline import Timelines
from lawvm.substrate.canonical_json import JsonValue

class DelegationEdgeLike(Protocol):
    @property
    def statute_id(self) -> str: ...
    @property
    def section(self) -> str: ...
    @property
    def delegation_type(self) -> str: ...
    @property
    def eid(self) -> str: ...
    @property
    def match_text(self) -> str: ...
    @property
    def quote(self) -> str: ...


class CitationEdgeLike(Protocol):
    @property
    def source_statute_id(self) -> str: ...
    @property
    def source_section(self) -> str: ...
    @property
    def target_statute_id(self) -> str: ...
    @property
    def target_section(self) -> str: ...
    @property
    def edge_type(self) -> str: ...
    @property
    def count(self) -> int: ...
    @property
    def target_stat_hash(self) -> str: ...
    @property
    def target_kind(self) -> str: ...


class CorpusGraphWire(TypedDict):
    """Named pre-serialization carrier for the stable graph projection.

    The artifact boundary performs the final exact ``to_wire_jsonable`` pass;
    tuple sequences remain here for compatibility with the established graph
    projection API and are converted to arrays only at serialization.
    """

    build_meta: dict[str, JsonValue] | None
    processing_status: dict[str, JsonValue]
    counts: dict[str, int]
    loaded_statutes: tuple[str, ...]
    amendment_index_statutes: tuple[str, ...]
    branches: tuple[JsonValue, ...]
    branch_edges: tuple[JsonValue, ...]
    branch_lifecycle_events: tuple[JsonValue, ...]
    build_failures: tuple[JsonValue, ...]


def _delegation_sort_key(edge: DelegationEdgeLike) -> tuple[str | int | float | None, ...]:
    """Canonical sort key for delegation-like edge rows."""
    return (
        edge.statute_id,
        edge.section,
        edge.delegation_type,
        edge.eid,
        edge.match_text,
        edge.quote,
    )


def _citation_sort_key(edge: CitationEdgeLike) -> tuple[str | int | float | None, ...]:
    """Canonical sort key for citation-like edge rows."""
    return (
        edge.source_statute_id,
        edge.source_section,
        edge.target_statute_id,
        edge.target_section,
        edge.edge_type,
        edge.count,
        edge.target_stat_hash,
    )


def _admit_edge_count[T](value: T) -> int:
    """Admit an edge occurrence count: exact int, or owned digit-string parse."""
    if type(value) is int:
        return value
    if value is None:
        return 0
    if type(value) is str:
        digits = value.strip()
        if not digits:
            return 0
        try:
            return int(digits)
        except ValueError:
            return 0
    return 0


# ---------------------------------------------------------------------------
# Data types
# ---------------------------------------------------------------------------

@dataclass(match_args=False)
class BuildMeta:
    """Reproducibility metadata attached to a CorpusGraph build."""
    built_at: str = ""           # ISO-8601 UTC timestamp
    lawvm_commit: str = ""       # git commit SHA of this lawvm installation
    schema_version: str = "9.5"  # bump when CorpusGraph shape changes
    corpus_size: int = 0         # number of statutes in the input corpus
    failed_statutes: int = 0     # number of statutes that failed to build


@dataclass(match_args=False)
class StatuteGraph:
    """All graph data for a single statute.

    timelines       — provision-level amendment history (from compile_timelines)
    delegations     — outgoing delegation clauses (DelegationEdge list)
    citations       — outgoing cross-reference edges (CrossRefEdge list)
    amendment_chain — statute IDs that have amended this statute
    title           — human-readable title (empty if not loaded)
    statute_type    — act / decree / decision / ... (empty if not loaded)
    """
    statute_id: str
    timelines: Timelines = field(default_factory=dict)
    delegations: Sequence[DelegationEdgeLike] = field(default_factory=tuple)
    citations: Sequence[CitationEdgeLike] = field(default_factory=tuple)
    branches: Sequence[LegalBranch] = field(default_factory=tuple)
    branch_edges: Sequence[BranchGraphEdge] = field(default_factory=tuple)
    branch_lifecycle_events: Sequence[BranchLifecycleEvent] = field(default_factory=tuple)
    amendment_chain: list[str] = field(default_factory=list)
    title: str = ""
    statute_type: str = ""


@dataclass(match_args=False)
class CorpusGraph:
    """All graph data for a set of statutes, with cross-statute query methods.

    timelines       — {statute_id: Timelines} (empty when built with with_timelines=False)
    delegations     — all DelegationEdges across the corpus
    citations       — all CrossRefEdges across the corpus
    amendment_index — {parent_statute_id: [amending_statute_ids]}
    statute_meta    — {statute_id: {title, statute_type}} for all loaded statutes
    """
    timelines: dict[str, Timelines] = field(default_factory=dict)
    delegations: list[DelegationEdgeLike] = field(default_factory=list)
    citations: list[CitationEdgeLike] = field(default_factory=list)
    branches: Sequence[LegalBranch] = field(default_factory=tuple)
    branch_edges: Sequence[BranchGraphEdge] = field(default_factory=tuple)
    branch_lifecycle_events: Sequence[BranchLifecycleEvent] = field(default_factory=tuple)
    amendment_index: dict[str, list[str]] = field(default_factory=dict)
    statute_meta: dict[str, dict[str, JsonValue]] = field(default_factory=dict)
    build_failures: list[dict[str, JsonValue]] = field(default_factory=list)
    build_meta: BuildMeta | None = None
    processing_status: ProcessingStatus = PROCESSING_STATUS_COMPLETE

    def __post_init__(self) -> None:
        """Fail loudly when the build status contradicts the recorded failures."""
        branches = tuple(self.branches)
        branch_edges = tuple(self.branch_edges)
        branch_lifecycle_events = tuple(self.branch_lifecycle_events)
        if not all(isinstance(branch, LegalBranch) for branch in branches):
            raise ValueError("CorpusGraph.branches must contain LegalBranch records")
        if not all(isinstance(edge, BranchGraphEdge) for edge in branch_edges):
            raise ValueError("CorpusGraph.branch_edges must contain BranchGraphEdge records")
        if not all(isinstance(event, BranchLifecycleEvent) for event in branch_lifecycle_events):
            raise ValueError("CorpusGraph.branch_lifecycle_events must contain BranchLifecycleEvent records")
        self.branches = branches
        self.branch_edges = branch_edges
        self.branch_lifecycle_events = branch_lifecycle_events
        failure_count = len(self.build_failures)
        status_kind = self.processing_status.kind
        blockers = tuple(self.processing_status.blockers or ())
        branch_ids = [branch.branch_id for branch in self.branches]
        duplicate_branch_ids = sorted(
            branch_id for branch_id in set(branch_ids) if branch_ids.count(branch_id) > 1
        )
        registered_branch_ids = set(branch_ids)
        branch_scenarios = {branch.branch_id: branch.scenario_id for branch in self.branches}
        branch_authority_status = {
            branch.branch_id: (branch.authority_layer, branch.legal_status)
            for branch in self.branches
        }

        if self.build_meta is not None and self.build_meta.failed_statutes != failure_count:
            raise ValueError(
                "CorpusGraph.build_meta.failed_statutes must match build_failures "
                f"({self.build_meta.failed_statutes!r} != {failure_count!r})"
            )
        if duplicate_branch_ids:
            raise ValueError(
                "CorpusGraph.branches must have unique branch_id values: "
                f"{', '.join(duplicate_branch_ids)}"
            )
        unknown_edge_branches = sorted(
            {edge.branch_id for edge in self.branch_edges if edge.branch_id not in registered_branch_ids}
        )
        if unknown_edge_branches:
            raise ValueError(
                "CorpusGraph.branch_edges reference unknown branch_id values: "
                f"{', '.join(unknown_edge_branches)}"
            )
        scenario_mismatches = sorted(
            {
                edge.branch_id
                for edge in self.branch_edges
                if (
                    edge.branch_id in branch_scenarios
                    and (edge.scenario_id or branch_scenarios[edge.branch_id])
                    and edge.scenario_id != branch_scenarios[edge.branch_id]
                )
            }
        )
        if scenario_mismatches:
            raise ValueError(
                "CorpusGraph.branch_edges scenario_id must match registered branch scenario_id: "
                f"{', '.join(scenario_mismatches)}"
            )
        edge_context_mismatches = sorted(
            {
                edge.branch_id
                for edge in self.branch_edges
                if (
                    edge.branch_id in branch_authority_status
                    and (edge.authority_layer, edge.legal_status)
                    != branch_authority_status[edge.branch_id]
                )
            }
        )
        if edge_context_mismatches:
            raise ValueError(
                "CorpusGraph.branch_edges authority_layer and legal_status must match registered branch: "
                f"{', '.join(edge_context_mismatches)}"
            )
        unknown_lifecycle_branches = sorted(
            {
                event.branch_id
                for event in self.branch_lifecycle_events
                if event.branch_id not in registered_branch_ids
            }
        )
        if unknown_lifecycle_branches:
            raise ValueError(
                "CorpusGraph.branch_lifecycle_events reference unknown branch_id values: "
                f"{', '.join(unknown_lifecycle_branches)}"
            )
        lifecycle_scenario_mismatches = sorted(
            {
                event.branch_id
                for event in self.branch_lifecycle_events
                if (
                    event.branch_id in branch_scenarios
                    and (event.scenario_id or branch_scenarios[event.branch_id])
                    and event.scenario_id != branch_scenarios[event.branch_id]
                )
            }
        )
        if lifecycle_scenario_mismatches:
            raise ValueError(
                "CorpusGraph.branch_lifecycle_events scenario_id must match registered branch scenario_id: "
                f"{', '.join(lifecycle_scenario_mismatches)}"
            )

        if failure_count:
            if status_kind != "partial" or not blockers:
                raise ValueError(
                    "CorpusGraph with build_failures must have a partial processing_status "
                    "with blockers"
                )
        else:
            if status_kind != "complete" or blockers:
                raise ValueError(
                    "CorpusGraph without build_failures must have a complete processing_status "
                    "with no blockers"
                )

    # ── Query methods ────────────────────────────────────────────────────────

    def get_statute(self, sid: str) -> StatuteGraph | None:
        """Return a StatuteGraph view for one statute, or None if not loaded."""
        if sid not in self.timelines and sid not in self.statute_meta:
            return None
        meta = self.statute_meta[sid] if sid in self.statute_meta else {}
        return StatuteGraph(
            statute_id=sid,
            timelines=self.timelines[sid] if sid in self.timelines else {},
            delegations=sorted(
                [d for d in self.delegations if d.statute_id == sid],
                key=_delegation_sort_key,
            ),
            citations=sorted(
                [c for c in self.citations if c.source_statute_id == sid],
                key=_citation_sort_key,
            ),
            branches=sorted(
                [
                    branch
                    for branch in self.branches
                    if branch.source_artifact_id == sid
                    or any(edge.branch_id == branch.branch_id for edge in self.branch_edges_for_statute(sid))
                ],
                key=lambda branch: branch.branch_id,
            ),
            branch_edges=self.branch_edges_for_statute(sid),
            branch_lifecycle_events=self.branch_lifecycle_events_for_statute(sid),
            amendment_chain=sorted(
                self.amendment_index[sid] if sid in self.amendment_index else []
            ),
            title=str(meta.get("title") or ""),
            statute_type=str(meta.get("statute_type") or ""),
        )

    @property
    def is_partial(self) -> bool:
        """True when one or more requested statutes failed during graph build."""
        return self.processing_status.kind == "partial"

    def reverse_citations(self, sid: str) -> list[CitationEdgeLike]:
        """Return all CrossRefEdges whose target is sid (what cites this statute?)."""
        return sorted(
            [c for c in self.citations if c.target_statute_id == sid],
            key=_citation_sort_key,
        )

    def affecting_acts(self, sid: str) -> list[str]:
        """Return statute IDs that have amended sid."""
        return sorted(
            self.amendment_index[sid] if sid in self.amendment_index else []
        )

    def delegation_chain(self, sid: str, section: str = "") -> list[DelegationEdgeLike]:
        """Return DelegationEdges from sid, optionally filtered to a source section."""
        edges = [d for d in self.delegations if d.statute_id == sid]
        if section:
            edges = [d for d in edges if d.section == section]
        return sorted(edges, key=_delegation_sort_key)

    def branch_edges_for_statute(self, sid: str) -> list[BranchGraphEdge]:
        """Return branch/proposal graph edges touching ``sid``."""

        return sorted(
            [
                edge
                for edge in self.branch_edges
                if edge.source_statute_id == sid or edge.target_statute_id == sid
            ],
            key=lambda edge: (
                edge.branch_id,
                edge.edge_kind,
                edge.source_artifact_id,
                edge.source_statute_id,
                edge.source_unit_id,
                edge.target_statute_id,
                edge.target_address,
                edge.operation_id,
            ),
        )

    def branch_lifecycle_events_for_statute(self, sid: str) -> list[BranchLifecycleEvent]:
        """Return branch lifecycle events whose source or enactment touches ``sid``."""

        return sorted(
            [
                event
                for event in self.branch_lifecycle_events
                if event.source_artifact_id == sid or event.derived_enacted_source_id == sid
            ],
            key=lambda event: (
                event.branch_id,
                event.event_date,
                event.event_kind,
                event.event_id,
                event.source_artifact_id,
                event.derived_enacted_source_id,
            ),
        )

    def silent_breakage(
        self,
        sid: str,
        target_section: str = "",
        as_of: str = "",
    ) -> list[dict[str, JsonValue]]:
        """Return provisions that cite sid and may have been silently affected.

        Finds all CITES edges targeting sid (optionally filtered to provisions that
        cite a specific section of sid). For each citing provision, reports whether
        it was active at as_of if timelines are loaded for the citing statute.

        Args:
            sid:            Target statute — the one that changed.
            target_section: Filter to edges where target_section contains this string
                            (e.g. "section/3" or just "3"). Empty = all provisions.
            as_of:          ISO date string. If provided and timelines are loaded for
                            the citing statute, checks whether the citing provision
                            was active at that date. Empty = no temporal filter.

        Returns:
            List of dicts with keys:
                citing_statute  — statute that contains the citing provision
                citing_section  — section number of the citing provision
                target_section  — provision path in sid that is cited
                count           — number of cross-reference occurrences
                active_at_date  — True/False if timelines loaded, None otherwise
        """
        from lawvm.core.timeline import select_active_version_ex

        edges = [
            e for e in self.citations
            if e.target_statute_id == sid and e.edge_type == "CITES"
        ]
        if target_section:
            edges = [e for e in edges if target_section in (e.target_section or "")]

        results: list[dict[str, JsonValue]] = []
        for e in edges:
            active_at_date = None
            selection_status = "absent"
            if as_of and e.source_statute_id in self.timelines:
                tl_for_statute = self.timelines[e.source_statute_id]
                candidate_statuses: list[bool | None] = []
                ambiguity_statuses: set[str] = set()
                for addr, tl in tl_for_statute.items():
                    if any(k == "section" and v == e.source_section for k, v in addr.path):
                        selection = select_active_version_ex(tl, as_of)
                        if selection.is_ambiguous():
                            candidate_statuses.append(None)
                            ambiguity_statuses.add(selection.selection_status)
                        else:
                            version = selection.version
                            candidate_statuses.append(
                                version is not None and version.content is not None
                            )
                            selection_status = "selected"
                if not candidate_statuses:
                    active_at_date = False
                    selection_status = "absent"
                elif any(status is None for status in candidate_statuses):
                    active_at_date = None
                    selection_status = (
                        next(iter(ambiguity_statuses))
                        if len(ambiguity_statuses) == 1
                        else "ambiguous_multiple_selection_reasons"
                    )
                elif len(set(candidate_statuses)) == 1:
                    # All section-label rows agree; unpack the unanimous value
                    # rather than indexing a multi-row status list as a winner.
                    (active_at_date,) = set(candidate_statuses)
                    selection_status = "selected"
                else:
                    # Section-only citation metadata is not precise enough to
                    # distinguish between multiple same-label provisions.
                    active_at_date = None
                    selection_status = "ambiguous_same_label"
            results.append({
                "citing_statute": e.source_statute_id,
                "citing_section": e.source_section,
                "target_section": e.target_section,
                "count": e.count,
                "active_at_date": active_at_date,
                "selection_status": selection_status,
            })

        def _row_count(row: Mapping[str, JsonValue]) -> int:
            return _admit_edge_count(row.get("count"))

        class _BreakageSortKey(NamedTuple):
            citing_statute: str
            citing_section: str
            target_section: str
            count: int
            active_at_date: str

        def _breakage_sort_key(row: Mapping[str, JsonValue]) -> _BreakageSortKey:
            return _BreakageSortKey(
                str(row.get("citing_statute") or ""),
                str(row.get("citing_section") or ""),
                str(row.get("target_section") or ""),
                _row_count(row),
                "" if row.get("active_at_date") is None else str(row.get("active_at_date")),
            )

        return sorted(
            results,
            key=_breakage_sort_key,
        )

    def breakage_report(
        self,
        changed_statutes: list[str],
        as_of: str = "",
    ) -> list[dict[str, JsonValue]]:
        """Push-based breakage detection: given a set of recently-changed statutes,
        return all citation edges that may have been silently invalidated.

        This is the push complement to silent_breakage(): instead of asking
        "who cites X?", the caller provides a batch of X's and gets back a
        unified report of all potentially affected citations.

        Typical use: after a corpus rebuild, pass the set of newly-amended statute
        IDs to get a change-event feed for downstream consumers.

        Args:
            changed_statutes:  Statute IDs that were amended in the latest update.
            as_of:             ISO date string forwarded to silent_breakage() for
                               active-version filtering (empty = no temporal filter).

        Returns:
            List of dicts with keys:
                changed_statute  — the statute that changed (driver of the event)
                citing_statute   — statute that contains the potentially-stale citation
                citing_section   — section in the citing statute
                target_section   — provision path in changed_statute that is cited
                count            — number of cross-reference occurrences
                active_at_date   — True/False if timelines loaded, None otherwise
        """
        results: list[dict[str, JsonValue]] = []
        for sid in changed_statutes:
            for row in self.silent_breakage(sid, as_of=as_of):
                results.append({"changed_statute": sid, **row})
        return sorted(
            results,
            key=lambda row: (
                str(row.get("changed_statute") or ""),
                str(row.get("citing_statute") or ""),
                str(row.get("citing_section") or ""),
                str(row.get("target_section") or ""),
                _admit_edge_count(row.get("count")),
                "" if row.get("active_at_date") is None else str(row.get("active_at_date")),
            ),
        )

    def wire_projection(self) -> CorpusGraphWire:
        """Return a stable summary payload for persisted/reporting use."""
        build_meta_payload: dict[str, JsonValue] | None = None
        if self.build_meta is not None:
            build_meta_payload = {
                "built_at": self.build_meta.built_at,
                "lawvm_commit": self.build_meta.lawvm_commit,
                "schema_version": self.build_meta.schema_version,
                "corpus_size": self.build_meta.corpus_size,
                "failed_statutes": self.build_meta.failed_statutes,
            }
        return {
            "build_meta": build_meta_payload,
            "processing_status": {
                "kind": self.processing_status.kind,
                "blockers": tuple(self.processing_status.blockers),
            },
            "counts": {
                "timeline_statutes": len(self.timelines),
                "delegations": len(self.delegations),
                "citations": len(self.citations),
                "branches": len(self.branches),
                "branch_edges": len(self.branch_edges),
                "branch_lifecycle_events": len(self.branch_lifecycle_events),
                "amendment_index": len(self.amendment_index),
                "statute_meta": len(self.statute_meta),
                "build_failures": len(self.build_failures),
            },
            "loaded_statutes": tuple(sorted(self.statute_meta)),
            "amendment_index_statutes": tuple(sorted(self.amendment_index)),
            "branches": tuple(
                to_wire_jsonable(branch.to_dict())
                for branch in sorted(self.branches, key=lambda branch: branch.branch_id)
            ),
            "branch_edges": tuple(
                to_wire_jsonable(edge.to_dict())
                for edge in sorted(
                    self.branch_edges,
                    key=lambda edge: (
                        edge.branch_id,
                        edge.scenario_id,
                        edge.edge_kind,
                        edge.source_artifact_id,
                        edge.source_statute_id,
                        edge.source_unit_id,
                        edge.target_statute_id,
                        edge.target_address,
                        edge.operation_id,
                    ),
                )
            ),
            "branch_lifecycle_events": tuple(
                to_wire_jsonable(event.to_dict())
                for event in sorted(
                    self.branch_lifecycle_events,
                    key=lambda event: (
                        event.branch_id,
                        event.event_date,
                        event.event_kind,
                        event.event_id,
                        event.source_artifact_id,
                        event.derived_enacted_source_id,
                    ),
                )
            ),
            "build_failures": tuple(
                sorted(
                    (
                        to_wire_jsonable(
                            {
                                "statute_id": str(item.get("statute_id") or ""),
                                "error": str(item.get("error") or ""),
                            }
                        )
                        for item in self.build_failures
                    ),
                    key=lambda item: (item["statute_id"], item["error"]),
                )
            ),
        }

    def to_wire_artifact(
        self,
        *,
        producer: str = "lawvm.core.graph",
        version: str = "1",
    ) -> TransportEnvelope[CorpusGraphWire]:
        """Wrap the graph wire projection in a non-reliance transport envelope."""
        return TransportEnvelope(
            schema="lawvm.corpus_graph",
            producer=producer,
            version=version,
            payload=self.wire_projection(),
            processing_status=self.processing_status,
        )
