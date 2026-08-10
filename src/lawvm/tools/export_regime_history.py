"""Export a branch/merge-capable, projection-only regime-history descriptor.

This exporter composes already-certified transition-graph databases and an
explicit, witnessed edge dossier.  It never infers a regime from titles,
dates, or text similarity, and it never writes a synthetic replay database.
The resulting JSON is intentionally separate from ``statute-family.v1``: the
older artifact remains a compact linear compatibility projection, while this
descriptor preserves many-to-many transition endpoints and scoped effects.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path
from typing import Iterable

from lawvm.core.regime_history import (
    ClaimBoundary,
    RelationAxis,
    RegimeTransition,
    RegimeTransitionEffect,
    RegimeTransitionGraph,
    RegimeWork,
    TransitionDisposition,
    TransitionSubject,
    regime_graph_to_dict,
)
from lawvm.core.statute_family import FamilyTransitionEffect, StatuteFamilyEdge
from lawvm.tools.export_statute_family import (
    BaselineArtifact,
    EdgeIdResolution,
    StatuteFamilyExportError,
    _read_edges,
    _resolve_edge_ids,
    read_baseline,
)


REGIME_GRAPH_SCHEMA_VERSION = "lawvm.regime_transition_graph.v1"
_LEGACY_EFFECT_KINDS = frozenset(
    {
        FamilyTransitionEffect.SAVINGS_RULE,
        FamilyTransitionEffect.LEGACY_EFFECT_CONVERSION,
        FamilyTransitionEffect.DELEGATED_INSTRUMENT_CONTINUATION,
        FamilyTransitionEffect.PERMIT_CONTINUATION,
        FamilyTransitionEffect.DECISION_CONTINUATION,
        FamilyTransitionEffect.PENDING_PROCEEDING_CONTINUATION,
        FamilyTransitionEffect.APPLICATION_TO_OLD_FACTS,
    }
)


def export_regime_history(
    *,
    regime_id: str,
    title: str,
    segment_specs: Iterable[tuple[str, str | Path]],
    edge_path: str | Path,
    out_path: str | Path,
) -> dict[str, object]:
    """Compose explicit segment artifacts into one regime descriptor."""

    if not isinstance(regime_id, str) or not regime_id.strip():
        raise StatuteFamilyExportError("regime_id must be non-empty")
    if not isinstance(title, str) or not title.strip():
        raise StatuteFamilyExportError("regime title must be non-empty")
    specs = tuple((work_id.strip(), Path(path)) for work_id, path in segment_specs)
    if not specs:
        raise StatuteFamilyExportError("at least one --segment WORK_ID=PATH is required")
    baselines = _load_baselines(specs)
    source_edges = _read_edges(edge_path)
    edges, resolutions = _resolve_edge_ids(source_edges, baselines)
    graph = _build_graph(regime_id, title, baselines, edges, resolutions)
    payload = regime_graph_to_dict(graph)
    payload["artifact_kind"] = "regime_history"
    payload["source_schema"] = REGIME_GRAPH_SCHEMA_VERSION
    payload["segment_artifacts"] = [
        {"work_id": baseline.work_id, "artifact": baseline.artifact}
        for baseline in baselines
    ]
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


def _load_baselines(specs: tuple[tuple[str, Path], ...]) -> tuple[BaselineArtifact, ...]:
    baselines: list[BaselineArtifact] = []
    seen: set[str] = set()
    for specified, path in specs:
        if specified in seen:
            raise StatuteFamilyExportError(f"duplicate regime work id {specified!r}")
        baseline = read_baseline(path)
        if specified != baseline.work_id:
            raise StatuteFamilyExportError(
                f"segment id {specified!r} does not match artifact meta.statute_id {baseline.work_id!r}"
            )
        seen.add(specified)
        baselines.append(baseline)
    return tuple(baselines)


def _build_graph(
    regime_id: str,
    title: str,
    baselines: tuple[BaselineArtifact, ...],
    edges: tuple[StatuteFamilyEdge, ...],
    resolutions: tuple[EdgeIdResolution, ...],
) -> RegimeTransitionGraph:
    by_work = {baseline.work_id: baseline for baseline in baselines}
    aliases: dict[str, set[str]] = {baseline.work_id: set() for baseline in baselines}
    for resolution in resolutions:
        if resolution.changed:
            aliases[resolution.predecessor_segment_id].add(resolution.predecessor_source_id)
            aliases[resolution.successor_segment_id].add(resolution.successor_source_id)
    incoming_dates: dict[str, list[dt.date]] = {work_id: [] for work_id in by_work}
    for edge in edges:
        incoming_dates[edge.successor_work_id].append(edge.effective_from)
    works = tuple(
        RegimeWork(
            work_id=baseline.work_id,
            title=baseline.title,
            jurisdiction=baseline.jurisdiction,
            language=baseline.language,
            artifact=baseline.artifact,
            effective_from=min(incoming_dates[baseline.work_id], default=None),
            aliases=tuple(sorted(aliases[baseline.work_id])),
        )
        for baseline in baselines
    )
    transitions: list[RegimeTransition] = []
    for ordinal, edge in enumerate(edges):
        transition_id = (
            f"transition:{ordinal}:{edge.predecessor_work_id}->{edge.successor_work_id}:"
            f"{edge.effective_from.isoformat()}"
        )
        effects = tuple(
            _effect_carrier(
                transition_id=transition_id,
                ordinal=index,
                edge=edge,
                effect_kind=effect_kind,
            )
            for index, effect_kind in enumerate(edge.effects)
        )
        transitions.append(
            RegimeTransition(
                transition_id=transition_id,
                predecessor_work_ids=(edge.predecessor_work_id,),
                successor_work_ids=(edge.successor_work_id,),
                effective_from=edge.effective_from,
                disposition=TransitionDisposition.SOURCE_EXPLICIT,
                witness_ids=(edge.witness_id,),
                witness_text=edge.witness_text,
                rule_id=edge.rule_id,
                effects=effects,
            )
        )
    return RegimeTransitionGraph(
        regime_id=regime_id,
        title=title,
        works=works,
        transitions=tuple(transitions),
    )


def _effect_carrier(
    *,
    transition_id: str,
    ordinal: int,
    edge: StatuteFamilyEdge,
    effect_kind: FamilyTransitionEffect,
) -> RegimeTransitionEffect:
    evidence = tuple(row for row in edge.effect_evidence if row.effect is effect_kind)
    if not evidence:
        # ``StatuteFamilyEdge`` validates this already; keep the exporter
        # diagnostic explicit in case a future adapter bypasses that carrier.
        raise StatuteFamilyExportError(
            f"edge {edge.predecessor_work_id}->{edge.successor_work_id} has no witness for "
            f"declared effect {effect_kind.value}"
        )
    source_subjects = () if effect_kind is FamilyTransitionEffect.WORK_COMMENCEMENT else (
        TransitionSubject(edge.predecessor_work_id, "predecessor_work"),
    )
    target_subjects = () if effect_kind in {
        FamilyTransitionEffect.WORK_REPEAL,
        FamilyTransitionEffect.PARTIAL_REPEAL,
    } else (
        TransitionSubject(edge.successor_work_id, "successor_work"),
    )
    first = evidence[0]
    return RegimeTransitionEffect(
        effect_id=f"{transition_id}:effect:{ordinal}",
        transition_id=transition_id,
        effect=effect_kind,
        source_subjects=source_subjects,
        target_subjects=target_subjects,
        valid_from=edge.effective_from,
        effective_until=first.effective_until,
        disposition=TransitionDisposition.SOURCE_EXPLICIT,
        rule_id=first.rule_id,
        witness_ids=tuple(row.witness_id for row in evidence),
        claim=ClaimBoundary(_claim_axis(effect_kind), _excluded_axes(effect_kind)),
        scope=first.scope,
    )


def _claim_axis(effect: FamilyTransitionEffect) -> RelationAxis:
    if effect is FamilyTransitionEffect.REFERENCE_SUBSTITUTION:
        return RelationAxis.REFERENCE
    if effect in _LEGACY_EFFECT_KINDS:
        return RelationAxis.LEGACY_EFFECT
    # A lifecycle event says when a work commences/ends; it does not establish
    # provision identity or normative continuity with the other work.
    return RelationAxis.COORDINATE


def _excluded_axes(effect: FamilyTransitionEffect) -> tuple[RelationAxis, ...]:
    if effect in _LEGACY_EFFECT_KINDS or effect is FamilyTransitionEffect.REFERENCE_SUBSTITUTION:
        return (RelationAxis.IDENTITY, RelationAxis.NORMATIVE)
    return (RelationAxis.NORMATIVE, RelationAxis.TEXTUAL, RelationAxis.IDENTITY)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--regime-id", required=True, metavar="ID")
    parser.add_argument("--title", required=True)
    parser.add_argument(
        "--segment", action="append", required=True, metavar="WORK_ID=PATH",
        help="certified transition-graph.v1 artifact; repeat for each work",
    )
    parser.add_argument("--edge-path", required=True, metavar="JSONL")
    parser.add_argument("--out", required=True, metavar="PATH")


__all__ = ["REGIME_GRAPH_SCHEMA_VERSION", "add_arguments", "export_regime_history"]
