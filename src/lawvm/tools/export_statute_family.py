"""Build an auditable, viewer-facing statutory-regime projection.

The input boundary is intentionally narrow: callers provide explicit segment
artifacts and an explicit witnessed successor-edge JSONL.  Amendment-parent
indexes, matching titles, and Finlex ``repealedBy`` candidates are not accepted
as family authority here.  Each segment remains an independently validated
transition-graph evidence projection; this module only joins their metadata and
emits conservative baseline comparison rows for navigation.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sqlite3
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast
from collections.abc import Iterable

from lawvm.core.statute_family import (
    FamilyMatch,
    FamilyTransitionEffect,
    FamilyTransitionEffectEvidence,
    FamilyValidationError,
    NodeSnapshot,
    StatuteFamily,
    StatuteFamilyEdge,
    StatuteFamilySegment,
    compare_segment_nodes,
    rank_cross_work_correspondence,
    text_hash,
)
from lawvm.tools.export_transition_graph import reproducible_tree_hash


SCHEMA_VERSION = "statute-family.v1"
TRANSITION_GRAPH_SCHEMA_VERSION = "transition-graph.v2"
INITIAL_STATE_KIND = "snapshot_genesis_unamended_baseline"
_LEGACY_INITIAL_STATE_KIND = "original_unamended_baseline"
DEFAULT_EDGE_RULE_ID = "fi.reference_successor.witnessed_edge"
EDGE_ID_ALIAS_RULE_ID = "core.statute_family.explicit_segment_id_alias_v1"
FAMILY_GRAPH_SCHEMA_VERSION = "statute-family-graph.v2"
LEGACY_FAMILY_GRAPH_SCHEMA_VERSION = "statute-family-graph.v1"
FAMILY_BOUNDARY_RULE_ID = "core.statute_family.legislative_transition_projection_v2"
_PROMOTION_CLAIM_FIELDS = frozenset(
    {
        "repealing_work_id",
        "promotion_witness_id",
        "promotion_witness_text",
        "promotion_rule_id",
        "candidate_status",
        "promotion_status",
        "claim_status",
        "validator_status",
    }
)
_REQUIRED_TRANSITION_TABLES = frozenset(
    {"active_at", "checkpoints", "content_blobs", "initial_state", "meta"}
)
_REQUIRED_V2_TRANSITION_TABLES = _REQUIRED_TRANSITION_TABLES | frozenset(
    {"derivation_edges", "derivation_assessments", "derivation_residuals"}
)

# The family artifact deliberately keeps the independently validated segment
# graphs namespaced instead of concatenating their act-local transition ids and
# dates.  The outer axis is a projection over those copies; the segment rows
# remain replay-derived evidence and can be folded exactly as their source
# transition-graph.v2 artifacts are folded today.
_FAMILY_GRAPH_SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE family_segments (
    segment_id TEXT PRIMARY KEY,
    ordinal INTEGER NOT NULL UNIQUE,
    work_id TEXT NOT NULL,
    title TEXT NOT NULL,
    lang TEXT NOT NULL,
    jurisdiction TEXT NOT NULL,
    effective_from TEXT,
    effective_to TEXT,
    artifact TEXT NOT NULL,
    source_schema TEXT NOT NULL,
    baseline_tree_hash TEXT NOT NULL,
    baseline_count INTEGER NOT NULL,
    change_dates TEXT NOT NULL
);
CREATE TABLE family_boundaries (
    boundary_id TEXT PRIMARY KEY,
    predecessor_segment_id TEXT NOT NULL,
    successor_segment_id TEXT NOT NULL,
    effective_from TEXT NOT NULL,
    witness_id TEXT NOT NULL,
    witness_text TEXT NOT NULL,
    rule_id TEXT NOT NULL,
    relation_status TEXT NOT NULL,
    effects_json TEXT NOT NULL
);
CREATE TABLE family_boundary_effects (
    boundary_id TEXT NOT NULL,
    effect_ordinal INTEGER NOT NULL,
    effect TEXT NOT NULL,
    witness_id TEXT NOT NULL,
    witness_text TEXT NOT NULL,
    rule_id TEXT NOT NULL,
    source_locator TEXT NOT NULL,
    scope TEXT NOT NULL,
    effective_until TEXT,
    PRIMARY KEY (boundary_id, effect_ordinal)
);
CREATE TABLE family_timeline_points (
    point_id TEXT PRIMARY KEY,
    axis_ordinal INTEGER NOT NULL UNIQUE,
    axis_date TEXT,
    segment_id TEXT NOT NULL,
    point_kind TEXT NOT NULL,
    local_checkpoint_date TEXT,
    verification_kind TEXT NOT NULL,
    tree_hash TEXT NOT NULL,
    active_node_count INTEGER NOT NULL,
    boundary_id TEXT
);
CREATE TABLE family_matches (
    boundary_id TEXT NOT NULL,
    row_ordinal INTEGER NOT NULL,
    predecessor_address TEXT,
    successor_address TEXT,
    status TEXT NOT NULL,
    raw_status TEXT NOT NULL,
    rule_id TEXT NOT NULL,
    evidence_json TEXT NOT NULL,
    candidates_json TEXT NOT NULL,
    predecessor_text TEXT,
    successor_text TEXT,
    PRIMARY KEY (boundary_id, row_ordinal)
);
CREATE TABLE family_correspondence_candidates (
    boundary_id TEXT NOT NULL,
    row_ordinal INTEGER NOT NULL,
    predecessor_address TEXT NOT NULL,
    successor_address TEXT NOT NULL,
    rank INTEGER NOT NULL,
    score REAL NOT NULL,
    text_similarity REAL NOT NULL,
    token_overlap REAL NOT NULL,
    rule_id TEXT NOT NULL,
    evidence_json TEXT NOT NULL,
    predecessor_text TEXT NOT NULL,
    successor_text TEXT NOT NULL,
    PRIMARY KEY (boundary_id, row_ordinal)
);
CREATE TABLE family_findings (
    finding_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    severity TEXT NOT NULL,
    rule_id TEXT NOT NULL,
    detail_json TEXT NOT NULL
);
CREATE TABLE content_blobs (
    content_hash TEXT PRIMARY KEY,
    content_json BLOB
);
CREATE TABLE segment_content_blobs (
    segment_id TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    content_json BLOB,
    PRIMARY KEY (segment_id, content_hash)
);
CREATE TABLE segment_meta (
    segment_id TEXT NOT NULL,
    key TEXT NOT NULL,
    value TEXT,
    PRIMARY KEY (segment_id, key)
);
CREATE TABLE segment_initial_state (
    segment_id TEXT NOT NULL,
    address TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    source_id TEXT NOT NULL,
    effective_date TEXT NOT NULL,
    document_order INTEGER NOT NULL,
    PRIMARY KEY (segment_id, address)
);
CREATE TABLE segment_transitions (
    segment_id TEXT NOT NULL,
    transition_id TEXT NOT NULL,
    sequence INTEGER,
    effective_date TEXT,
    expires_date TEXT,
    action TEXT,
    target_address TEXT,
    pre_hash TEXT,
    post_hash TEXT,
    payload_hash TEXT,
    legal_op_kind TEXT,
    legal_op_summary TEXT,
    source_id TEXT,
    he_ref TEXT,
    source_ref TEXT,
    flags TEXT,
    PRIMARY KEY (segment_id, transition_id)
);
CREATE TABLE segment_edges (
    segment_id TEXT NOT NULL,
    edge_id TEXT NOT NULL,
    kind TEXT,
    from_id TEXT,
    to_id TEXT,
    payload TEXT,
    PRIMARY KEY (segment_id, edge_id)
);
CREATE TABLE segment_checkpoints (
    segment_id TEXT NOT NULL,
    date TEXT NOT NULL,
    address_prefix TEXT,
    tree_hash TEXT,
    active_node_count INTEGER,
    PRIMARY KEY (segment_id, date)
);
CREATE TABLE segment_active_at (
    segment_id TEXT NOT NULL,
    date TEXT NOT NULL,
    address TEXT NOT NULL,
    content_hash TEXT,
    transition_id TEXT,
    PRIMARY KEY (segment_id, date, address)
);
CREATE TABLE segment_display_nodes (
    segment_id TEXT NOT NULL,
    date TEXT NOT NULL,
    address TEXT NOT NULL,
    kind TEXT,
    label TEXT,
    num TEXT,
    heading TEXT,
    PRIMARY KEY (segment_id, date, address)
);
CREATE TABLE segment_evidence_events (
    segment_id TEXT NOT NULL,
    event_id TEXT NOT NULL,
    surface TEXT,
    kind TEXT,
    role TEXT,
    severity TEXT,
    phase TEXT,
    source_id TEXT,
    effective_date TEXT,
    target_address TEXT,
    rule_id TEXT,
    title TEXT,
    detail_json TEXT,
    PRIMARY KEY (segment_id, event_id)
);
CREATE TABLE segment_source_artifacts (
    segment_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    kind TEXT,
    canonical_id TEXT,
    title TEXT,
    url TEXT,
    content_hash TEXT,
    date TEXT,
    PRIMARY KEY (segment_id, source_id)
);
CREATE TABLE segment_derivation_edges (
    segment_id TEXT NOT NULL,
    edge_id TEXT NOT NULL,
    derivation_kind TEXT,
    relation_kind TEXT,
    authority_plane TEXT,
    verification_level TEXT,
    assessment_id TEXT,
    source_ref TEXT,
    target_ref TEXT NOT NULL,
    edge_status TEXT,
    edge_json TEXT,
    PRIMARY KEY (segment_id, edge_id, target_ref)
);
CREATE TABLE segment_derivation_assessments (
    segment_id TEXT NOT NULL,
    assessment_id TEXT NOT NULL,
    status TEXT NOT NULL,
    basis_ref TEXT NOT NULL,
    derived_ref TEXT NOT NULL,
    assessment_json TEXT NOT NULL,
    PRIMARY KEY (segment_id, assessment_id)
);
CREATE TABLE segment_derivation_residuals (
    segment_id TEXT NOT NULL,
    residual_id TEXT NOT NULL,
    occurrence_index INTEGER NOT NULL,
    kind TEXT NOT NULL,
    residual_json TEXT NOT NULL,
    PRIMARY KEY (segment_id, residual_id, occurrence_index)
);
CREATE TABLE segment_lawvm_interlinks (
    segment_id TEXT NOT NULL,
    interlink_id TEXT NOT NULL,
    source_jurisdiction TEXT,
    source_work_kind TEXT,
    source_local_id TEXT,
    source_work_id TEXT,
    source_locator TEXT,
    surface_text TEXT,
    surface_kind TEXT,
    role TEXT,
    target_jurisdiction TEXT,
    target_work_kind TEXT,
    target_local_id TEXT,
    target_work_id TEXT,
    target_locator TEXT,
    target_url TEXT,
    candidate_work_ids TEXT,
    resolution_status TEXT,
    confidence TEXT,
    resolver_id TEXT,
    source_artifact_id TEXT,
    source_span_byte_offset INTEGER,
    source_span_byte_len INTEGER,
    rendered_statute_id TEXT,
    rendered_effective_date TEXT,
    rendered_address TEXT,
    rendered_segment_index INTEGER,
    rendered_char_start INTEGER,
    rendered_char_end INTEGER,
    valid_at_start TEXT,
    valid_at_end TEXT,
    detail_json TEXT,
    PRIMARY KEY (segment_id, interlink_id)
);
CREATE TABLE segment_lawvm_interlink_targets (
    segment_id TEXT NOT NULL,
    target_key TEXT NOT NULL,
    target_jurisdiction TEXT,
    target_work_kind TEXT,
    target_local_id TEXT,
    target_work_id TEXT,
    target_locator TEXT,
    target_url TEXT,
    target_links_json TEXT,
    preview_status TEXT,
    preview_source TEXT,
    title TEXT,
    locator_label TEXT,
    hierarchy_json TEXT,
    preview_text TEXT,
    detail_json TEXT,
    PRIMARY KEY (segment_id, target_key)
);
CREATE TABLE segment_lawvm_surface_overlays (
    segment_id TEXT NOT NULL,
    overlay_id TEXT NOT NULL,
    statute_id TEXT,
    kind TEXT,
    node_id TEXT,
    label TEXT,
    payload_json TEXT,
    links_json TEXT,
    overlay_status TEXT,
    source_span_byte_offset INTEGER,
    source_span_byte_len INTEGER,
    rendered_statute_id TEXT,
    rendered_effective_date TEXT,
    rendered_address TEXT,
    rendered_segment_index INTEGER,
    rendered_char_start INTEGER,
    rendered_char_end INTEGER,
    PRIMARY KEY (segment_id, overlay_id)
);
"""


class StatuteFamilyExportError(ValueError):
    """An explicit family input cannot be exported safely."""


@dataclass(frozen=True, slots=True)
class BaselineArtifact:
    work_id: str
    title: str
    jurisdiction: str
    language: str
    artifact: str
    initial_state_effective: str
    change_dates: tuple[str, ...]
    initial_state: tuple[NodeSnapshot, ...]
    dated_states: tuple[tuple[str, tuple[NodeSnapshot, ...]], ...] = ()

    def snapshot_before(self, effective_from: dt.date) -> tuple[str, tuple[NodeSnapshot, ...]]:
        """Return the latest validated state strictly before a boundary date."""
        selected_date = "0000-00-00"
        selected = self.initial_state
        for date_value, nodes in self.dated_states:
            if date_value >= effective_from.isoformat():
                break
            selected_date = date_value
            selected = nodes
        return selected_date, selected


@dataclass(frozen=True, slots=True)
class EdgeIdResolution:
    """Projection-only record for an edge endpoint representation adapter.

    Successor witnesses are often authored in a source-facing work-id form,
    while a validated transition artifact may expose the same work in its
    canonical display form.  The family join may bridge that representation
    only when the endpoint resolves exactly (or to one explicit reciprocal
    ``a/b`` segment id).  Keeping the source spelling here makes that adapter
    auditable instead of silently relabelling an edge.
    """

    predecessor_source_id: str
    successor_source_id: str
    predecessor_segment_id: str
    successor_segment_id: str

    @property
    def changed(self) -> bool:
        return (
            self.predecessor_source_id != self.predecessor_segment_id
            or self.successor_source_id != self.successor_segment_id
        )


def parse_segment_spec(value: str) -> tuple[str, Path]:
    """Parse one explicit ``WORK_ID=PATH`` CLI segment specification."""
    if "=" not in value:
        raise StatuteFamilyExportError("segment must be WORK_ID=PATH")
    work_id, raw_path = value.split("=", 1)
    work_id = work_id.strip()
    raw_path = raw_path.strip()
    if not work_id or not raw_path:
        raise StatuteFamilyExportError("segment must have non-empty WORK_ID and PATH")
    return work_id, Path(raw_path)


def read_baseline(
    path: str | Path, *, allow_legacy_v1: bool = False
) -> BaselineArtifact:
    """Read only the validated baseline/hash lane from one transition DB.

    Family repacking requires v2 because it copies the typed derivation tables.
    The regime-history reader can opt into the narrower v1 baseline/hash lane,
    which does not consume those tables and therefore remains a legacy reader.
    """
    artifact = Path(path)
    if not artifact.is_file():
        raise StatuteFamilyExportError(f"transition artifact does not exist: {artifact}")
    try:
        conn = sqlite3.connect(artifact)
        conn.row_factory = sqlite3.Row
    except sqlite3.Error as exc:
        raise StatuteFamilyExportError(f"cannot open transition artifact {artifact}: {exc}") from exc
    try:
        tables = {
            row["name"]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        meta = {str(row["key"]): row["value"] for row in conn.execute("SELECT key, value FROM meta")}
        schema_version = _meta_text(meta, "schema_version", artifact)
        if schema_version != TRANSITION_GRAPH_SCHEMA_VERSION and not (
            allow_legacy_v1 and schema_version == "transition-graph.v1"
        ):
            if schema_version == "transition-graph.v1":
                raise StatuteFamilyExportError(
                    f"{artifact} is a legacy transition-graph.v1 artifact; API and "
                    "parallel-lint readers remain v1-compatible, but family "
                    "repacking requires transition-graph.v2 because the segment "
                    "derivation assessment/residual tables are v2"
                )
            raise StatuteFamilyExportError(
                f"{artifact} meta.schema_version must be {TRANSITION_GRAPH_SCHEMA_VERSION!r}, "
                f"got {schema_version!r}"
            )
        required_tables = (
            _REQUIRED_V2_TRANSITION_TABLES
            if schema_version == TRANSITION_GRAPH_SCHEMA_VERSION
            else _REQUIRED_TRANSITION_TABLES
        )
        missing_tables = sorted(required_tables - tables)
        if missing_tables:
            raise StatuteFamilyExportError(
                f"{artifact} is not a complete transition-graph export; missing tables: "
                + ", ".join(missing_tables)
            )
        initial_state_kind = _meta_text(meta, "initial_state_kind", artifact)
        accepted_initial_state_kinds = {INITIAL_STATE_KIND}
        if schema_version == "transition-graph.v1":
            # The compatibility reader may consume pre-v2 artifacts that used
            # the old label; no newly emitted v2 artifact may repeat it.
            accepted_initial_state_kinds.add(_LEGACY_INITIAL_STATE_KIND)
        if initial_state_kind not in accepted_initial_state_kinds:
            raise StatuteFamilyExportError(
                f"{artifact} meta.initial_state_kind must be one of "
                f"{sorted(accepted_initial_state_kinds)!r}, "
                f"got {initial_state_kind!r}"
            )
        initial_state_effective = _meta_text(meta, "initial_state_effective", artifact)
        if initial_state_effective != "0000-00-00":
            raise StatuteFamilyExportError(
                f"{artifact} meta.initial_state_effective must be the snapshot-genesis "
                f"sentinel '0000-00-00', got {initial_state_effective!r}"
            )
        work_id = _meta_text(meta, "statute_id", artifact)
        title = _meta_text(meta, "title", artifact)
        jurisdiction = _meta_text(meta, "jurisdiction", artifact)
        language = _meta_text(meta, "lang", artifact)
        change_dates_value = _meta_json(meta.get("change_dates"))
        if not isinstance(change_dates_value, list) or not all(
            isinstance(item, str) for item in change_dates_value
        ):
            raise StatuteFamilyExportError(
                f"{artifact} meta.change_dates must be a JSON array of ISO dates"
            )
        change_dates = tuple(change_dates_value)
        _validate_ordered_dates(change_dates, artifact, "meta.change_dates")
        rows = conn.execute(
            "SELECT address, content_hash FROM initial_state ORDER BY document_order, address"
        ).fetchall()
        if not rows:
            raise StatuteFamilyExportError(f"{artifact} has no initial_state rows")
        initial_state_count = _meta_json(meta.get("initial_state_count"))
        if not isinstance(initial_state_count, int) or initial_state_count != len(rows):
            raise StatuteFamilyExportError(
                f"{artifact} meta.initial_state_count does not match initial_state rows"
            )
        blobs = _load_blobs(conn)
        snapshots = _snapshot_rows(rows, blobs)
        dated_states: list[tuple[str, tuple[NodeSnapshot, ...]]] = []
        checkpoint_rows = conn.execute(
            "SELECT date, active_node_count FROM checkpoints ORDER BY date"
        ).fetchall()
        checkpoint_dates = tuple(_required_db_text(row["date"], "checkpoints.date") for row in checkpoint_rows)
        _validate_ordered_dates(checkpoint_dates, artifact, "checkpoints.date")
        if checkpoint_dates != change_dates:
            raise StatuteFamilyExportError(
                f"{artifact} checkpoint dates do not match meta.change_dates"
            )
        for checkpoint in checkpoint_rows:
            date_value = _required_db_text(checkpoint["date"], "checkpoints.date")
            dated_rows = conn.execute(
                "SELECT address, content_hash FROM active_at WHERE date = ? ORDER BY address",
                (date_value,),
            ).fetchall()
            active_node_count = checkpoint["active_node_count"]
            if not isinstance(active_node_count, int) or active_node_count != len(dated_rows):
                raise StatuteFamilyExportError(
                    f"{artifact} checkpoint {date_value} active_node_count does not match active_at rows"
                )
            # Iterating checkpoints rather than DISTINCT active_at dates is
            # load-bearing: a validated empty/repealed state has zero active_at
            # rows but must still replace the previous state.
            dated_states.append((date_value, _snapshot_rows(dated_rows, blobs)))
        return BaselineArtifact(
            work_id=work_id,
            title=title,
            jurisdiction=jurisdiction,
            language=language,
            artifact=str(artifact),
            initial_state_effective=initial_state_effective,
            change_dates=change_dates,
            initial_state=snapshots,
            dated_states=tuple(dated_states),
        )
    except sqlite3.Error as exc:
        raise StatuteFamilyExportError(f"cannot read transition artifact {artifact}: {exc}") from exc
    finally:
        conn.close()


def build_family_projection(
    family: StatuteFamily,
    baselines: Iterable[BaselineArtifact],
    *,
    edge_id_resolutions: Iterable[EdgeIdResolution] = (),
) -> dict[str, Any]:
    """Return a deterministic JSON-ready family projection.

    ``family`` is validated before any comparison.  Every edge is represented
    as a legislative-transition boundary, and every adjacent pair gets all comparison
    rows, including ambiguous/unmatched residuals.
    """
    by_id = {baseline.work_id: baseline for baseline in baselines}
    missing = [segment.work_id for segment in family.segments if segment.work_id not in by_id]
    if missing:
        raise StatuteFamilyExportError(f"missing baseline artifacts for family segments: {', '.join(missing)}")

    segment_rows: list[dict[str, Any]] = []
    for segment in family.ordered_segments:
        baseline = by_id[segment.work_id]
        segment_rows.append(
            {
                "statute_id": segment.work_id,
                "work_id": segment.work_id,
                "title": segment.title,
                "jurisdiction": segment.jurisdiction,
                "artifact": segment.artifact,
                "effective_from": segment.effective_from.isoformat() if segment.effective_from else None,
                "language": baseline.language,
                "change_dates": list(baseline.change_dates),
                "initial_state_count": len(baseline.initial_state),
                "initial_state_kind": INITIAL_STATE_KIND,
            }
        )

    edge_by_pair = {(edge.predecessor_work_id, edge.successor_work_id): edge for edge in family.edges}
    resolutions_by_pair = {
        (resolution.predecessor_segment_id, resolution.successor_segment_id): resolution
        for resolution in edge_id_resolutions
    }
    comparisons: list[dict[str, Any]] = []
    boundaries: list[dict[str, Any]] = []
    ordered = family.ordered_segments
    for predecessor, successor in zip(ordered, ordered[1:], strict=False):
        edge = edge_by_pair[(predecessor.work_id, successor.work_id)]
        predecessor_snapshot_date, predecessor_snapshot = by_id[predecessor.work_id].snapshot_before(
            edge.effective_from
        )
        successor_snapshot_date = "0000-00-00"
        rows = compare_segment_nodes(
            predecessor_snapshot,
            by_id[successor.work_id].initial_state,
        )
        comparison_rows = [_match_to_dict(row) for row in rows]
        correspondence_rows = [
            {
                "predecessor_address": row.predecessor_address,
                "successor_address": row.successor_address,
                "rank": row.rank,
                "score": row.score,
                "text_similarity": row.text_similarity,
                "token_overlap": row.token_overlap,
                "rule_id": row.rule_id,
                "evidence": row.evidence,
                "predecessor_text": row.predecessor_text,
                "successor_text": row.successor_text,
            }
            for row in rank_cross_work_correspondence(
                predecessor_snapshot,
                by_id[successor.work_id].initial_state,
            )
        ]
        comparisons.append(
            {
                "predecessor_work_id": predecessor.work_id,
                "successor_work_id": successor.work_id,
                "effective_from": edge.effective_from.isoformat(),
                "matches": comparison_rows,
                "correspondence_candidates": correspondence_rows,
                "predecessor_snapshot_date": predecessor_snapshot_date,
                "successor_snapshot_date": successor_snapshot_date,
            }
        )
        boundaries.append(
            {
                "predecessor_id": edge.predecessor_work_id,
                "successor_id": edge.successor_work_id,
                "predecessor_work_id": edge.predecessor_work_id,
                "successor_work_id": edge.successor_work_id,
                "effective_from": edge.effective_from.isoformat(),
                # Successor Acts are separate works.  The old ``major_version``
                # flag was a misleading identity claim and is intentionally
                # no longer emitted by the projection.  Legacy consumers may
                # still accept it as input, but new artifacts use the typed
                # transition vocabulary below.
                "boundary_kind": "legislative_transition",
                "relation_status": "accepted",
                "witness_id": edge.witness_id,
                "witness_text": edge.witness_text,
                "rule_id": edge.rule_id,
                "relation": "successor_of",
                "effects": [effect.value for effect in edge.effects],
                "effect_evidence": [
                    {
                        "effect": item.effect.value,
                        "witness_id": item.witness_id,
                        "witness_text": item.witness_text,
                        "rule_id": item.rule_id,
                        "source_locator": item.source_locator,
                        "scope": item.scope,
                        "effective_until": (
                            item.effective_until.isoformat()
                            if item.effective_until else None
                        ),
                    }
                    for item in edge.effect_evidence
                ],
                "ends_predecessor_work": edge.ends_predecessor_work,
                "predecessor_snapshot_date": predecessor_snapshot_date,
                "successor_snapshot_date": successor_snapshot_date,
            }
        )
        resolution = resolutions_by_pair.get(
            (edge.predecessor_work_id, edge.successor_work_id)
        )
        if resolution is not None and resolution.changed:
            boundaries[-1]["source_predecessor_work_id"] = resolution.predecessor_source_id
            boundaries[-1]["source_successor_work_id"] = resolution.successor_source_id
            boundaries[-1]["work_id_normalization"] = {
                "rule_id": EDGE_ID_ALIAS_RULE_ID,
                "basis": "exact_segment_id_or_unique_reciprocal_slash_alias",
                "predecessor_source_id": resolution.predecessor_source_id,
                "predecessor_segment_id": resolution.predecessor_segment_id,
                "successor_source_id": resolution.successor_source_id,
                "successor_segment_id": resolution.successor_segment_id,
            }

    return {
        "schema": SCHEMA_VERSION,
        "family_id": family.family_id,
        "segments": segment_rows,
        "boundaries": boundaries,
        "comparisons": comparisons,
        "authority_note": (
            "Each segment remains an independently validated transition-graph evidence projection. "
            "Boundaries are explicit witnessed successor edges; same-address/hash matches are observations, "
            "while cross-address matches are candidates only. This family projection does not assert "
            "identity continuity, legal lineage, normative continuity, publication normativity, or replay authority."
        ),
    }


def export_statute_family(
    *,
    family_id: str,
    segment_specs: Iterable[tuple[str, str | Path]],
    edge_path: str | Path,
    out_path: str | Path,
) -> dict[str, Any]:
    """Export ``statute-family.v1`` from explicit DBs and edge witnesses."""
    specs = tuple((work_id.strip(), Path(path)) for work_id, path in segment_specs)
    if not specs:
        raise StatuteFamilyExportError("at least one --segment WORK_ID=PATH is required")
    baselines_list: list[BaselineArtifact] = []
    # The DB's own canonical statute id is authoritative; an accidental CLI
    # alias must not silently relabel a segment.
    for specified, path in specs:
        baseline = read_baseline(path)
        if specified != baseline.work_id:
            raise StatuteFamilyExportError(
                f"segment id {specified!r} does not match artifact meta.statute_id {baseline.work_id!r}"
            )
        baselines_list.append(baseline)
    baselines = tuple(baselines_list)

    source_edges = _read_edges(edge_path)
    edges, edge_id_resolutions = _resolve_edge_ids(source_edges, baselines)
    undated_segments = tuple(
        StatuteFamilySegment(
            work_id=baseline.work_id,
            title=baseline.title,
            jurisdiction=baseline.jurisdiction,
            artifact=baseline.artifact,
            effective_from=None,
        )
        for baseline in baselines
    )
    validated_undated_family = StatuteFamily(
        family_id=family_id,
        segments=undated_segments,
        edges=tuple(edges),
    )
    incoming_by_successor = {edge.successor_work_id: edge for edge in edges}
    segments = tuple(
        StatuteFamilySegment(
            work_id=segment.work_id,
            title=segment.title,
            jurisdiction=segment.jurisdiction,
            artifact=segment.artifact,
            effective_from=(
                incoming_by_successor[segment.work_id].effective_from
                if segment.work_id in incoming_by_successor
                else None
            ),
        )
        for segment in validated_undated_family.ordered_segments
    )
    family = StatuteFamily(family_id=family_id, segments=segments, edges=tuple(edges))
    projection = build_family_projection(
        family,
        baselines,
        edge_id_resolutions=edge_id_resolutions,
    )
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(projection, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return projection


@dataclass(frozen=True, slots=True)
class FamilyGraphExportStats:
    """Counts and identity for one namespaced continuous-family artifact."""

    family_id: str
    out_path: str
    segment_count: int
    boundary_count: int
    timeline_point_count: int
    match_count: int
    copied_transition_count: int
    copied_checkpoint_count: int


_SEGMENT_TABLE_COLUMNS: dict[str, tuple[str, ...]] = {
    "meta": ("key", "value"),
    "initial_state": ("address", "content_hash", "source_id", "effective_date", "document_order"),
    "transitions": (
        "transition_id",
        "sequence",
        "effective_date",
        "expires_date",
        "action",
        "target_address",
        "pre_hash",
        "post_hash",
        "payload_hash",
        "legal_op_kind",
        "legal_op_summary",
        "source_id",
        "he_ref",
        "source_ref",
        "flags",
    ),
    "edges": ("edge_id", "kind", "from_id", "to_id", "payload"),
    "checkpoints": ("date", "address_prefix", "tree_hash", "active_node_count"),
    "active_at": ("date", "address", "content_hash", "transition_id"),
    "display_nodes": ("date", "address", "kind", "label", "num", "heading"),
    "evidence_events": (
        "event_id",
        "surface",
        "kind",
        "role",
        "severity",
        "phase",
        "source_id",
        "effective_date",
        "target_address",
        "rule_id",
        "title",
        "detail_json",
    ),
    "source_artifacts": (
        "source_id",
        "kind",
        "canonical_id",
        "title",
        "url",
        "content_hash",
        "date",
    ),
    "derivation_edges": (
        "edge_id",
        "derivation_kind",
        "relation_kind",
        "authority_plane",
        "verification_level",
        "assessment_id",
        "source_ref",
        "target_ref",
        "edge_status",
        "edge_json",
    ),
    "derivation_assessments": (
        "assessment_id",
        "status",
        "basis_ref",
        "derived_ref",
        "assessment_json",
    ),
    "derivation_residuals": (
        "residual_id",
        "occurrence_index",
        "kind",
        "residual_json",
    ),
    "lawvm_interlinks": (
        "interlink_id",
        "source_jurisdiction",
        "source_work_kind",
        "source_local_id",
        "source_work_id",
        "source_locator",
        "surface_text",
        "surface_kind",
        "role",
        "target_jurisdiction",
        "target_work_kind",
        "target_local_id",
        "target_work_id",
        "target_locator",
        "target_url",
        "candidate_work_ids",
        "resolution_status",
        "confidence",
        "resolver_id",
        "source_artifact_id",
        "source_span_byte_offset",
        "source_span_byte_len",
        "rendered_statute_id",
        "rendered_effective_date",
        "rendered_address",
        "rendered_segment_index",
        "rendered_char_start",
        "rendered_char_end",
        "valid_at_start",
        "valid_at_end",
        "detail_json",
    ),
    "lawvm_interlink_targets": (
        "target_key",
        "target_jurisdiction",
        "target_work_kind",
        "target_local_id",
        "target_work_id",
        "target_locator",
        "target_url",
        "target_links_json",
        "preview_status",
        "preview_source",
        "title",
        "locator_label",
        "hierarchy_json",
        "preview_text",
        "detail_json",
    ),
    "lawvm_surface_overlays": (
        "overlay_id",
        "statute_id",
        "kind",
        "node_id",
        "label",
        "payload_json",
        "links_json",
        "overlay_status",
        "source_span_byte_offset",
        "source_span_byte_len",
        "rendered_statute_id",
        "rendered_effective_date",
        "rendered_address",
        "rendered_segment_index",
        "rendered_char_start",
        "rendered_char_end",
    ),
}
_SEGMENT_DEST_TABLE = {
    "meta": "segment_meta",
    "initial_state": "segment_initial_state",
    "transitions": "segment_transitions",
    "edges": "segment_edges",
    "checkpoints": "segment_checkpoints",
    "active_at": "segment_active_at",
    "display_nodes": "segment_display_nodes",
    "evidence_events": "segment_evidence_events",
    "source_artifacts": "segment_source_artifacts",
    "derivation_edges": "segment_derivation_edges",
    "derivation_assessments": "segment_derivation_assessments",
    "derivation_residuals": "segment_derivation_residuals",
    "lawvm_interlinks": "segment_lawvm_interlinks",
    "lawvm_interlink_targets": "segment_lawvm_interlink_targets",
    "lawvm_surface_overlays": "segment_lawvm_surface_overlays",
}


def export_statute_family_db(
    *,
    family_id: str,
    segment_specs: Iterable[tuple[str, str | Path]],
    edge_path: str | Path,
    out_path: str | Path,
) -> FamilyGraphExportStats:
    """Export one namespaced SQLite graph for an explicitly witnessed chain.

    This is intentionally a different schema from ``transition-graph.v2``.
    Segment transitions/checkpoints remain independently validated evidence and are
    copied under a segment namespace; ``family_timeline_points`` is the one
    continuous navigation axis.  No act-local transition is reinterpreted or
    concatenated with another act's state.
    """
    family, baselines, edge_resolutions = _prepare_family_inputs(
        family_id=family_id,
        segment_specs=segment_specs,
        edge_path=edge_path,
    )
    if not family.ordered_segments:
        raise StatuteFamilyExportError("family must contain at least one segment")
    if len({(baseline.jurisdiction, baseline.language) for baseline in baselines}) != 1:
        raise StatuteFamilyExportError(
            "family segments must share jurisdiction and language for one viewer artifact"
        )

    by_id = {baseline.work_id: baseline for baseline in baselines}
    incoming = {edge.successor_work_id: edge for edge in family.edges}
    outgoing = {edge.predecessor_work_id: edge for edge in family.edges}
    ordered = family.ordered_segments
    segment_ids = {segment.work_id: f"segment:{segment.work_id}" for segment in ordered}

    # A segment's local checkpoints are already validated in its own date
    # axis.  The family axis uses half-open intervals at witnessed boundaries;
    # accepting a pre-boundary successor checkpoint would silently reposition
    # operative state, so reject it explicitly.
    for segment in ordered:
        baseline = by_id[segment.work_id]
        incoming_edge = incoming.get(segment.work_id)
        outgoing_edge = outgoing.get(segment.work_id)
        if incoming_edge is not None:
            if any(date_value < incoming_edge.effective_from.isoformat() for date_value in baseline.change_dates):
                raise StatuteFamilyExportError(
                    f"segment {segment.work_id} has a checkpoint before its successor boundary "
                    f"{incoming_edge.effective_from.isoformat()}"
                )
        if outgoing_edge is not None:
            if any(date_value >= outgoing_edge.effective_from.isoformat() for date_value in baseline.change_dates):
                raise StatuteFamilyExportError(
                    f"segment {segment.work_id} has a checkpoint at/after its successor boundary "
                    f"{outgoing_edge.effective_from.isoformat()}"
                )

    projection = build_family_projection(
        family,
        baselines,
        edge_id_resolutions=edge_resolutions,
    )
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp_handle = tempfile.NamedTemporaryFile(
        prefix=f".{target.name}.", suffix=".tmp", dir=target.parent, delete=False
    )
    temp_name = Path(temp_handle.name)
    temp_handle.close()
    try:
        conn = sqlite3.connect(temp_name)
        try:
            conn.executescript(_FAMILY_GRAPH_SCHEMA)
            copied_transition_count = 0
            copied_checkpoint_count = 0
            content_blob_collisions: list[str] = []
            for segment in ordered:
                segment_id = segment_ids[segment.work_id]
                baseline = by_id[segment.work_id]
                source = sqlite3.connect(baseline.artifact)
                source.row_factory = sqlite3.Row
                try:
                    copy_result = _copy_segment_graph(
                        source,
                        conn,
                        segment_id=segment_id,
                    )
                    content_blob_collisions.extend(copy_result["content_blob_collisions"])
                    copied_transition_count += _count_rows(source, "transitions")
                    copied_checkpoint_count += _count_rows(source, "checkpoints")
                finally:
                    source.close()

            _write_family_projection(
                conn,
                family=family,
                baselines=baselines,
                segment_ids=segment_ids,
                projection=projection,
                content_blob_collisions=tuple(sorted(set(content_blob_collisions))),
            )
            conn.commit()
            conn.execute("VACUUM")
            conn.commit()
        finally:
            conn.close()
        temp_name.replace(target)
        # NamedTemporaryFile is intentionally private while the export is
        # being built; published viewer artifacts must be readable by the
        # static HTTP server and packaging tools.
        target.chmod(0o644)
    except Exception:
        temp_name.unlink(missing_ok=True)
        raise

    match_count = sum(len(item["matches"]) for item in projection["comparisons"])
    return FamilyGraphExportStats(
        family_id=family.family_id,
        out_path=str(target),
        segment_count=len(ordered),
        boundary_count=len(family.edges),
        timeline_point_count=_count_sqlite_rows(target, "family_timeline_points"),
        match_count=match_count,
        copied_transition_count=copied_transition_count,
        copied_checkpoint_count=copied_checkpoint_count,
    )


def _prepare_family_inputs(
    *,
    family_id: str,
    segment_specs: Iterable[tuple[str, str | Path]],
    edge_path: str | Path,
) -> tuple[StatuteFamily, tuple[BaselineArtifact, ...], tuple[EdgeIdResolution, ...]]:
    specs = tuple((work_id.strip(), Path(path)) for work_id, path in segment_specs)
    if not specs:
        raise StatuteFamilyExportError("at least one --segment WORK_ID=PATH is required")
    baselines: list[BaselineArtifact] = []
    for specified, path in specs:
        baseline = read_baseline(path)
        if specified != baseline.work_id:
            raise StatuteFamilyExportError(
                f"segment id {specified!r} does not match artifact meta.statute_id {baseline.work_id!r}"
            )
        baselines.append(baseline)
    source_edges = _read_edges(edge_path)
    edges, resolutions = _resolve_edge_ids(source_edges, baselines)
    undated = tuple(
        StatuteFamilySegment(
            work_id=baseline.work_id,
            title=baseline.title,
            jurisdiction=baseline.jurisdiction,
            artifact=baseline.artifact,
            effective_from=None,
        )
        for baseline in baselines
    )
    initial_family = StatuteFamily(family_id=family_id, segments=undated, edges=edges)
    incoming = {edge.successor_work_id: edge for edge in edges}
    dated_segments = tuple(
        StatuteFamilySegment(
            work_id=segment.work_id,
            title=segment.title,
            jurisdiction=segment.jurisdiction,
            artifact=segment.artifact,
            effective_from=incoming[segment.work_id].effective_from
            if segment.work_id in incoming
            else None,
        )
        for segment in initial_family.ordered_segments
    )
    family = StatuteFamily(family_id=family_id, segments=dated_segments, edges=edges)
    return family, tuple(baselines), resolutions


def _copy_segment_graph(
    source: sqlite3.Connection,
    target: sqlite3.Connection,
    *,
    segment_id: str,
) -> dict[str, Any]:
    """Copy one transition graph under a segment namespace, strictly."""
    tables = {
        str(row["name"])
        for row in source.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    missing_tables = sorted(_REQUIRED_V2_TRANSITION_TABLES - tables)
    if missing_tables:
        raise StatuteFamilyExportError(
            "segment repacking requires complete transition-graph.v2 tables; "
            "missing: " + ", ".join(missing_tables)
        )
    for table, columns in _SEGMENT_TABLE_COLUMNS.items():
        if table not in tables:
            continue
        destination = _SEGMENT_DEST_TABLE[table]
        placeholders = ", ".join("?" for _ in range(len(columns) + 1))
        target_columns = ", ".join(("segment_id", *columns))
        rows = source.execute(
            f"SELECT {', '.join(columns)} FROM {table}"
        ).fetchall()
        target.executemany(
            f"INSERT INTO {destination} ({target_columns}) VALUES ({placeholders})",
            [(segment_id, *tuple(row)) for row in rows],
        )
    collisions: list[str] = []
    for row in source.execute("SELECT content_hash, content_json FROM content_blobs"):
        content_hash, content_json = row[0], row[1]
        target.execute(
            "INSERT INTO segment_content_blobs(segment_id, content_hash, content_json) VALUES (?, ?, ?)",
            (segment_id, content_hash, content_json),
        )
        existing = target.execute(
            "SELECT content_json FROM content_blobs WHERE content_hash = ?",
            (content_hash,),
        ).fetchone()
        if existing is None:
            target.execute(
                "INSERT INTO content_blobs(content_hash, content_json) VALUES (?, ?)",
                (content_hash, content_json),
            )
        elif existing[0] != content_json:
            # The v1 hash is deliberately a subtree/content identity used by
            # fold verification, not a byte-address of its JSON payload.  Two
            # acts can therefore share a hash while carrying different eId
            # attributes. Keep exact bytes in segment_content_blobs and record
            # the collision instead of silently choosing one representation.
            collisions.append(content_hash)
    result = {
        str(row["key"]): _meta_json(row["value"])
        for row in source.execute("SELECT key, value FROM meta")
    }
    result["content_blob_collisions"] = collisions
    return result


def _write_family_projection(
    conn: sqlite3.Connection,
    *,
    family: StatuteFamily,
    baselines: tuple[BaselineArtifact, ...],
    segment_ids: dict[str, str],
    projection: dict[str, Any],
    content_blob_collisions: tuple[str, ...],
) -> None:
    by_id = {baseline.work_id: baseline for baseline in baselines}
    incoming = {edge.successor_work_id: edge for edge in family.edges}
    outgoing = {edge.predecessor_work_id: edge for edge in family.edges}
    ordered = family.ordered_segments
    for ordinal, segment in enumerate(ordered):
        baseline = by_id[segment.work_id]
        incoming_edge = incoming.get(segment.work_id)
        outgoing_edge = outgoing.get(segment.work_id)
        baseline_hash = reproducible_tree_hash(
            [(node.address, node.content_hash) for node in baseline.initial_state]
        )
        conn.execute(
            "INSERT INTO family_segments VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                segment_ids[segment.work_id],
                ordinal,
                segment.work_id,
                baseline.title,
                baseline.language,
                baseline.jurisdiction,
                incoming_edge.effective_from.isoformat() if incoming_edge else None,
                (
                    outgoing_edge.effective_from.isoformat()
                    if outgoing_edge is not None and outgoing_edge.ends_predecessor_work
                    else None
                ),
                baseline.artifact,
                TRANSITION_GRAPH_SCHEMA_VERSION,
                baseline_hash,
                len(baseline.initial_state),
                json.dumps(list(baseline.change_dates), ensure_ascii=False),
            ),
        )

    for edge in family.edges:
        boundary_id = _boundary_id(edge)
        conn.execute(
            "INSERT INTO family_boundaries VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                boundary_id,
                segment_ids[edge.predecessor_work_id],
                segment_ids[edge.successor_work_id],
                edge.effective_from.isoformat(),
                edge.witness_id,
                edge.witness_text,
                edge.rule_id,
                "accepted",
                json.dumps([effect.value for effect in edge.effects], ensure_ascii=False),
            ),
        )
        for effect_ordinal, item in enumerate(edge.effect_evidence):
            conn.execute(
                "INSERT INTO family_boundary_effects VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    boundary_id,
                    effect_ordinal,
                    item.effect.value,
                    item.witness_id,
                    item.witness_text,
                    item.rule_id,
                    item.source_locator,
                    item.scope,
                    item.effective_until.isoformat() if item.effective_until else None,
                ),
            )
        comparison = next(
            item
            for item in projection["comparisons"]
            if item["predecessor_work_id"] == edge.predecessor_work_id
            and item["successor_work_id"] == edge.successor_work_id
        )
        for row_ordinal, row in enumerate(comparison["matches"]):
            conn.execute(
                "INSERT INTO family_matches VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    boundary_id,
                    row_ordinal,
                    row.get("predecessor_address"),
                    row.get("successor_address"),
                    row["status"],
                    row["raw_status"],
                    row["rule_id"],
                    json.dumps(row.get("evidence", {}), ensure_ascii=False, sort_keys=True),
                    json.dumps(row.get("candidate_addresses", []), ensure_ascii=False),
                    row.get("predecessor_text"),
                    row.get("successor_text"),
                ),
            )
        for row_ordinal, row in enumerate(comparison.get("correspondence_candidates", ())):
            conn.execute(
                "INSERT INTO family_correspondence_candidates VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    boundary_id,
                    row_ordinal,
                    row["predecessor_address"],
                    row["successor_address"],
                    row["rank"],
                    row["score"],
                    row["text_similarity"],
                    row["token_overlap"],
                    row["rule_id"],
                    json.dumps(
                        {"summary": row["evidence"], "identity_status": "unmapped_across_works"},
                        ensure_ascii=False,
                        sort_keys=True,
                    ),
                    row["predecessor_text"],
                    row["successor_text"],
                ),
            )

    for index, content_hash in enumerate(content_blob_collisions):
        conn.execute(
            "INSERT INTO family_findings VALUES (?, ?, ?, ?, ?)",
            (
                f"finding:segment_blob_hash_collision:{index:04d}",
                "content_blob_hash_collision",
                "warning",
                "core.statute_family.segment_blob_hash_collision_v1",
                json.dumps(
                    {
                        "content_hash": content_hash,
                        "basis": "same v1 content hash carried different segment JSON bytes",
                        "disposition": "segment_content_blobs_preserved_exactly",
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                ),
            ),
        )

    axis_rows: list[tuple[Any, ...]] = []
    axis_ordinal = 0
    # Every work owns an explicit origin.  The first work's original baseline
    # is intentionally undated: a checkpoint date is a verification snapshot,
    # not evidence that the source enactment took effect on that date.  Keep a
    # same-day baseline checkpoint as a second conceptual point when it exists;
    # the viewer presents the origin as all-added and the checkpoint as the
    # independently validated dated state.
    first = ordered[0]
    first_baseline = by_id[first.work_id]
    first_baseline_hash = reproducible_tree_hash(
        [(node.address, node.content_hash) for node in first_baseline.initial_state]
    )
    axis_rows.append(
        _timeline_point_row(
            axis_ordinal,
            segment_ids[first.work_id],
            point_kind="origin",
            axis_date=None,
            local_checkpoint_date=None,
            verification_kind="baseline_hash",
            tree_hash=first_baseline_hash,
            active_node_count=len(first_baseline.initial_state),
            boundary_id=None,
        )
    )
    axis_ordinal += 1
    for segment in ordered:
        baseline = by_id[segment.work_id]
        incoming_edge = incoming.get(segment.work_id)
        outgoing_edge = outgoing.get(segment.work_id)
        lower = incoming_edge.effective_from.isoformat() if incoming_edge else None
        upper = outgoing_edge.effective_from.isoformat() if outgoing_edge else None
        baseline_hash = reproducible_tree_hash(
            [(node.address, node.content_hash) for node in baseline.initial_state]
        )
        if incoming_edge is not None:
            axis_rows.append(
                _timeline_point_row(
                    axis_ordinal,
                    segment_ids[segment.work_id],
                    point_kind="origin",
                    axis_date=lower,
                    local_checkpoint_date=None,
                    verification_kind="baseline_hash",
                    tree_hash=baseline_hash,
                    active_node_count=len(baseline.initial_state),
                    boundary_id=_boundary_id(incoming_edge),
                )
            )
            axis_ordinal += 1
        # ``read_baseline`` has already validated this order; use its dated
        # state sequence for counts, while retaining the source checkpoint's
        # exact tree hash as the verification value.
        for date_value, nodes in baseline.dated_states:
            if lower is not None and date_value < lower:
                continue
            if upper is not None and date_value >= upper:
                continue
            checkpoint = _checkpoint_for_date(baseline.artifact, date_value)
            axis_rows.append(
                _timeline_point_row(
                    axis_ordinal,
                    segment_ids[segment.work_id],
                    point_kind="checkpoint",
                    axis_date=date_value,
                    local_checkpoint_date=date_value,
                    verification_kind="segment_checkpoint",
                    tree_hash=checkpoint[0],
                    active_node_count=checkpoint[1],
                    boundary_id=None,
                )
            )
            axis_ordinal += 1
    conn.executemany(
        "INSERT INTO family_timeline_points VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        axis_rows,
    )
    axis_dates = sorted(
        {row[2] for row in axis_rows if isinstance(row[2], str) and row[2]}
    )
    aliases = sorted(
        {
            alias
            for baseline in baselines
            for alias in (baseline.work_id, _reciprocal_slash_alias(baseline.work_id))
            if alias
        }
    )
    jurisdiction = baselines[0].jurisdiction
    language = baselines[0].language
    meta = {
        # ``schema`` is the family-artifact discriminator used by the viewer;
        # ``schema_version`` stays explicit for generic catalog consumers.
        "schema": FAMILY_GRAPH_SCHEMA_VERSION,
        "schema_version": FAMILY_GRAPH_SCHEMA_VERSION,
        "family_id": family.family_id,
        "statute_id": family.family_id,
        "title": ordered[0].title,
        "jurisdiction": jurisdiction,
        "lang": language,
        "family_aliases": aliases,
        "change_dates": axis_dates,
        "initial_state_kind": INITIAL_STATE_KIND,
        "initial_state_effective": first_baseline.initial_state_effective,
        "initial_state_source_id": ordered[0].work_id,
        "initial_state_count": len(first_baseline.initial_state),
        "family_boundary_rule_id": FAMILY_BOUNDARY_RULE_ID,
        "content_blob_collisions": list(content_blob_collisions),
        "family_segments": [segment_ids[segment.work_id] for segment in ordered],
        "generated_note": (
            "Namespaced successor-family navigation projection. Segment transition graphs and checkpoints remain "
            "independently validated evidence; family_timeline_points is navigation only and boundary witnesses "
            "are not enacted amendment operations. This artifact does not assert identity continuity, legal lineage, "
            "normative continuity, publication normativity, or replay authority."
        ),
    }
    conn.executemany(
        "INSERT INTO meta(key, value) VALUES (?, ?)",
        [(key, json.dumps(value, ensure_ascii=False)) for key, value in meta.items()],
    )


def _timeline_point_row(
    axis_ordinal: int,
    segment_id: str,
    *,
    point_kind: str,
    axis_date: str | None,
    local_checkpoint_date: str | None,
    verification_kind: str,
    tree_hash: str,
    active_node_count: int,
    boundary_id: str | None,
) -> tuple[Any, ...]:
    return (
        f"point:{axis_ordinal:06d}",
        axis_ordinal,
        axis_date,
        segment_id,
        point_kind,
        local_checkpoint_date,
        verification_kind,
        tree_hash,
        active_node_count,
        boundary_id,
    )


def _boundary_id(edge: StatuteFamilyEdge) -> str:
    return f"boundary:{edge.predecessor_work_id}->{edge.successor_work_id}:{edge.effective_from.isoformat()}"


def _checkpoint_for_date(path: str, date_value: str) -> tuple[str, int]:
    conn = sqlite3.connect(path)
    try:
        row = conn.execute(
            "SELECT tree_hash, active_node_count FROM checkpoints WHERE date = ?",
            (date_value,),
        ).fetchone()
    finally:
        conn.close()
    if row is None or not isinstance(row[0], str) or not isinstance(row[1], int):
        raise StatuteFamilyExportError(
            f"{path} missing a validated checkpoint row for {date_value}"
        )
    return row[0], row[1]


def _count_rows(conn: sqlite3.Connection, table: str) -> int:
    try:
        row = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
    except sqlite3.Error:
        return 0
    return int(row[0]) if row else 0


def _count_sqlite_rows(path: Path, table: str) -> int:
    conn = sqlite3.connect(path)
    try:
        return _count_rows(conn, table)
    finally:
        conn.close()


def _read_edges(path: str | Path) -> tuple[StatuteFamilyEdge, ...]:
    edge_path = Path(path)
    if not edge_path.is_file():
        raise StatuteFamilyExportError(f"successor-edge JSONL does not exist: {edge_path}")
    try:
        lines = edge_path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise StatuteFamilyExportError(f"cannot read successor-edge JSONL {edge_path}: {exc}") from exc
    edges: list[StatuteFamilyEdge] = []
    for line_no, raw in enumerate(lines, 1):
        if not raw.strip():
            continue
        try:
            row = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise StatuteFamilyExportError(f"edge JSONL line {line_no} is invalid: {exc.msg}") from exc
        if not isinstance(row, dict):
            raise StatuteFamilyExportError(f"edge JSONL line {line_no} must be an object")
        if _PROMOTION_CLAIM_FIELDS.intersection(row):
            raise StatuteFamilyExportError(
                "edge JSONL must contain promoted StatuteSuccessorEdge rows; "
                "promotion claims/candidates need the FI promotion gate first "
                f"(line {line_no})"
            )
        effective_raw = _required_json_text(row, "effective_from", line_no)
        try:
            effective = dt.date.fromisoformat(effective_raw)
        except ValueError as exc:
            raise StatuteFamilyExportError(
                f"edge JSONL line {line_no} field 'effective_from' must be an ISO date"
            ) from exc
        effects = _edge_effects(row, line_no)
        try:
            edges.append(
                StatuteFamilyEdge(
                    predecessor_work_id=_required_json_text(
                        row, "predecessor_work_id", line_no
                    ),
                    successor_work_id=_required_json_text(
                        row, "successor_work_id", line_no
                    ),
                    effective_from=effective,
                    witness_id=_required_json_text(row, "witness_id", line_no),
                    witness_text=_required_json_text(row, "witness_text", line_no),
                    rule_id=(
                        _required_json_text(row, "rule_id", line_no)
                        if "rule_id" in row
                        else DEFAULT_EDGE_RULE_ID
                    ),
                    effects=effects,
                    effect_evidence=_edge_effect_evidence(row, line_no, effects),
                )
            )
        except FamilyValidationError as exc:
            raise StatuteFamilyExportError(f"edge JSONL line {line_no} lacks a valid witnessed edge") from exc
    return tuple(edges)


def read_successor_edges(path: str | Path) -> tuple[StatuteFamilyEdge, ...]:
    """Read the promoted successor-edge dossier for projection orchestration.

    The public wrapper keeps callers from depending on the implementation
    name of the strict JSONL validator.  It does not widen the input contract:
    candidate/promotion rows are still rejected by ``_read_edges``.
    """

    return _read_edges(path)


def _edge_effects(row: dict[str, Any], line_no: int) -> tuple[FamilyTransitionEffect, ...]:
    """Parse explicit transition effects; dates and rule names never infer them."""

    if "effects" not in row:
        return ()
    raw = row["effects"]
    if not isinstance(raw, list):
        raise StatuteFamilyExportError(
            f"edge JSONL line {line_no} field 'effects' must be a JSON array"
        )
    effects: list[FamilyTransitionEffect] = []
    for value in raw:
        if not isinstance(value, str):
            raise StatuteFamilyExportError(
                f"edge JSONL line {line_no} field 'effects' contains a non-string value"
            )
        try:
            effect = FamilyTransitionEffect(value)
        except ValueError as exc:
            raise StatuteFamilyExportError(
                f"edge JSONL line {line_no} field 'effects' contains unknown effect {value!r}"
            ) from exc
        if effect not in effects:
            effects.append(effect)
    return tuple(effects)


def _edge_effect_evidence(
    row: dict[str, Any],
    line_no: int,
    effects: tuple[FamilyTransitionEffect, ...],
) -> tuple[FamilyTransitionEffectEvidence, ...]:
    """Parse optional per-effect witnesses carried by an explicit edge."""

    raw_records = row.get("effect_evidence", [])
    if not isinstance(raw_records, list):
        raise StatuteFamilyExportError(
            f"edge JSONL line {line_no} field 'effect_evidence' must be a JSON array"
        )
    records: list[FamilyTransitionEffectEvidence] = []
    for index, candidate in enumerate(raw_records):
        if not isinstance(candidate, dict):
            raise StatuteFamilyExportError(
                f"edge JSONL line {line_no} effect_evidence[{index}] must be an object"
            )
        raw = cast(dict[str, Any], candidate)
        effect_value = raw.get("effect")
        if not isinstance(effect_value, str):
            raise StatuteFamilyExportError(
                f"edge JSONL line {line_no} effect_evidence[{index}].effect must be text"
            )
        try:
            effect = FamilyTransitionEffect(effect_value)
        except ValueError as exc:
            raise StatuteFamilyExportError(
                f"edge JSONL line {line_no} effect_evidence[{index}] has unknown effect"
            ) from exc
        if effect not in effects:
            raise StatuteFamilyExportError(
                f"edge JSONL line {line_no} effect_evidence[{index}] is not listed in effects"
            )
        until_value = raw.get("effective_until")
        effective_until = None
        if until_value is not None:
            if not isinstance(until_value, str):
                raise StatuteFamilyExportError(
                    f"edge JSONL line {line_no} effect_evidence[{index}].effective_until must be an ISO date"
                )
            try:
                effective_until = dt.date.fromisoformat(until_value)
            except ValueError as exc:
                raise StatuteFamilyExportError(
                    f"edge JSONL line {line_no} effect_evidence[{index}].effective_until must be an ISO date"
                ) from exc
        for field in ("witness_id", "witness_text", "rule_id"):
            if not isinstance(raw.get(field), str) or not raw[field].strip():
                raise StatuteFamilyExportError(
                    f"edge JSONL line {line_no} effect_evidence[{index}].{field} must be non-empty text"
                )
        source_locator = raw.get("source_locator", "")
        scope = raw.get("scope", "")
        if not isinstance(source_locator, str) or not isinstance(scope, str):
            raise StatuteFamilyExportError(
                f"edge JSONL line {line_no} effect_evidence[{index}] scope fields must be text"
            )
        records.append(
            FamilyTransitionEffectEvidence(
                effect=effect,
                witness_id=raw["witness_id"],
                witness_text=raw["witness_text"],
                rule_id=raw["rule_id"],
                source_locator=source_locator,
                scope=scope,
                effective_until=effective_until,
            )
        )
    return tuple(records)


def _resolve_edge_ids(
    edges: Iterable[StatuteFamilyEdge],
    baselines: Iterable[BaselineArtifact],
) -> tuple[tuple[StatuteFamilyEdge, ...], tuple[EdgeIdResolution, ...]]:
    """Bind witnessed edge ids to the explicit artifact ids.

    The edge loader deliberately preserves the witness' original spelling.
    At the family join boundary we permit one narrow representation adapter:
    an endpoint written as ``a/b`` may resolve to the unique explicit segment
    ``b/a``.  This covers the Finnish source-facing ``year/number`` form and
    the transition export's ``number/year`` display form without accepting a
    title, date, or fuzzy match.  Ambiguous or unrecognised endpoints remain a
    load-bearing export error.
    """
    segment_ids = tuple(baseline.work_id for baseline in baselines)
    segment_id_set = set(segment_ids)
    resolved_edges: list[StatuteFamilyEdge] = []
    resolutions: list[EdgeIdResolution] = []
    for edge in edges:
        predecessor_id = _resolve_edge_endpoint(
            edge.predecessor_work_id,
            segment_id_set,
            endpoint="predecessor_work_id",
        )
        successor_id = _resolve_edge_endpoint(
            edge.successor_work_id,
            segment_id_set,
            endpoint="successor_work_id",
        )
        resolved_edges.append(
            StatuteFamilyEdge(
                predecessor_work_id=predecessor_id,
                successor_work_id=successor_id,
                effective_from=edge.effective_from,
                witness_id=edge.witness_id,
                witness_text=edge.witness_text,
                rule_id=edge.rule_id,
                effects=edge.effects,
                effect_evidence=edge.effect_evidence,
            )
        )
        resolutions.append(
            EdgeIdResolution(
                predecessor_source_id=edge.predecessor_work_id,
                successor_source_id=edge.successor_work_id,
                predecessor_segment_id=predecessor_id,
                successor_segment_id=successor_id,
            )
        )
    return tuple(resolved_edges), tuple(resolutions)


def _resolve_edge_endpoint(
    source_id: str,
    segment_ids: set[str],
    *,
    endpoint: str,
) -> str:
    if source_id in segment_ids:
        return source_id
    alias = _reciprocal_slash_alias(source_id)
    if alias is not None and alias in segment_ids:
        return alias
    raise StatuteFamilyExportError(
        f"successor edge {endpoint} {source_id!r} does not match an explicit "
        "segment artifact id; pass the artifact's canonical id or provide an "
        "explicit crosswalk"
    )


def _reciprocal_slash_alias(value: str) -> str | None:
    parts = value.split("/")
    if len(parts) != 2 or not all(part.strip() for part in parts):
        return None
    left, right = (part.strip() for part in parts)
    if left == right:
        return None
    return f"{right}/{left}"


def _load_blobs(conn: sqlite3.Connection) -> dict[str, tuple[str | None, str | None]]:
    rows = conn.execute("SELECT content_hash, content_json FROM content_blobs").fetchall()
    return {
        _required_db_text(row[0], "content_blobs.content_hash"): _blob_text_info(row[1])
        for row in rows
        if row[1] is not None
    }


def _snapshot_rows(rows: Iterable[Any], blobs: dict[str, tuple[str | None, str | None]]) -> tuple[NodeSnapshot, ...]:
    snapshots: list[NodeSnapshot] = []
    for row in rows:
        content_hash = _required_db_text(row["content_hash"], "snapshot.content_hash")
        if content_hash not in blobs:
            raise StatuteFamilyExportError(
                "validated transition artifact snapshot references missing content blob "
                f"{content_hash!r}"
            )
        text_info = blobs[content_hash]
        snapshots.append(
            NodeSnapshot(
                address=_required_db_text(row["address"], "snapshot.address"),
                content_hash=content_hash,
                text_hash=text_info[0],
                text=text_info[1],
            )
        )
    return tuple(snapshots)


def _blob_text_info(raw: bytes | str) -> tuple[str | None, str | None]:
    try:
        value = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return (None, None)
    chunks: list[str] = []

    def visit(node: Any) -> None:
        if isinstance(node, dict):
            text = node.get("text")
            if isinstance(text, str) and text.strip():
                chunks.append(text)
            for child in node.get("children", ()):
                visit(child)
        elif isinstance(node, list):
            for child in node:
                visit(child)

    visit(value)
    text = " ".join(chunks)
    return (text_hash(text), text) if text else (None, None)


def _meta_json(raw: Any) -> Any:
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return raw


def _meta_json_text(meta: dict[str, Any], key: str) -> str | None:
    value = _meta_json(meta.get(key))
    return value.strip() if isinstance(value, str) and value.strip() else None


def _meta_text(meta: dict[str, Any], key: str, path: Path) -> str:
    value = _meta_json_text(meta, key)
    if value is None:
        raise StatuteFamilyExportError(f"{path} is missing non-empty meta.{key}")
    return value


def _required_db_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise StatuteFamilyExportError(f"transition artifact field {field} must be non-empty text")
    return value.strip()


def _required_json_text(row: dict[str, Any], key: str, line_no: int) -> str:
    value = row.get(key)
    if not isinstance(value, str) or not value.strip():
        raise StatuteFamilyExportError(
            f"edge JSONL line {line_no} field {key!r} must be non-empty text"
        )
    return value.strip()


def _validate_ordered_dates(dates: tuple[str, ...], path: Path, field: str) -> None:
    parsed: list[dt.date] = []
    for value in dates:
        try:
            parsed.append(dt.date.fromisoformat(value))
        except ValueError as exc:
            raise StatuteFamilyExportError(
                f"{path} {field} contains a non-ISO date {value!r}"
            ) from exc
    if parsed != sorted(set(parsed)):
        raise StatuteFamilyExportError(
            f"{path} {field} must contain unique dates in increasing order"
        )


def _match_to_dict(row: FamilyMatch) -> dict[str, Any]:
    status = row.status.value
    if status == "ambiguous_content":
        display_status = "equal_content_candidate_ambiguous"
    elif status == "ambiguous_text":
        display_status = "equal_text_candidate_ambiguous"
    elif status == "conflicting_evidence":
        display_status = "conflicting_hash_observation"
    elif status == "same_content_candidate":
        display_status = "unique_equal_content_cross_coordinate_candidate"
    elif status == "same_text_candidate":
        display_status = "unique_equal_text_cross_coordinate_candidate"
    elif status == "unmapped_predecessor":
        display_status = "no_successor_correspondence_established"
    elif status == "unmapped_successor":
        display_status = "no_predecessor_correspondence_established"
    else:
        display_status = status
    evidence: dict[str, Any] = {
        "rule_id": row.rule_id,
        # No cross-act identity/crosswalk is inferred from equal coordinates or
        # content. A future explicit crosswalk input may add mapping_rule_id;
        # without it the viewer correctly labels these rows as candidates.
        "identity_status": "unmapped_across_works",
        "basis": (
            "canonical_content_hash_equal"
            if status == "same_coordinate_equal_content"
            else "exact_text_hash_equal"
            if status == "same_coordinate_equal_text"
            else "exact_address_comparison"
            if status == "same_coordinate_different_content"
            else "conflicting_hash_evidence"
            if status == "conflicting_evidence"
            else "unique_content_or_text_hash_candidate"
            if status.endswith("candidate")
            else "residual"
        ),
    }
    if row.predecessor_content_hash:
        evidence["predecessor_hash"] = row.predecessor_content_hash
    if row.successor_content_hash:
        evidence["successor_hash"] = row.successor_content_hash
    if row.predecessor_text_hash:
        evidence["predecessor_text_hash"] = row.predecessor_text_hash
    if row.successor_text_hash:
        evidence["successor_text_hash"] = row.successor_text_hash
    result = {
        "predecessor_address": row.predecessor_address,
        "successor_address": row.successor_address,
        "status": display_status,
        "raw_status": status,
        "rule_id": row.rule_id,
        "evidence": evidence,
        "evidence_summary": row.evidence,
        "candidate_addresses": list(row.candidate_addresses),
    }
    # Full text is carried only for rows where it buys a diff/residual review;
    # exact unchanged rows remain hash-only so a family sidecar stays small.
    if display_status not in {"same_coordinate_equal_content", "same_coordinate_equal_text"}:
        result["predecessor_text"] = row.predecessor_text
        result["successor_text"] = row.successor_text
    return result


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Export an explicit witnessed statute-family projection")
    parser.add_argument("--family-id", required=True)
    parser.add_argument(
        "--segment",
        action="append",
        required=True,
        metavar="WORK_ID=PATH",
        help="transition-graph.v2 segment; repeat in chain order",
    )
    parser.add_argument("--successor-edges", required=True, metavar="JSONL")
    parser.add_argument("--out", required=True, metavar="PATH")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    specs = tuple(parse_segment_spec(value) for value in args.segment)
    export_statute_family(
        family_id=args.family_id,
        segment_specs=specs,
        edge_path=args.successor_edges,
        out_path=args.out,
    )
    return 0


__all__ = [
    "BaselineArtifact",
    "DEFAULT_EDGE_RULE_ID",
    "EDGE_ID_ALIAS_RULE_ID",
    "EdgeIdResolution",
    "FAMILY_BOUNDARY_RULE_ID",
    "FAMILY_GRAPH_SCHEMA_VERSION",
    "LEGACY_FAMILY_GRAPH_SCHEMA_VERSION",
    "FamilyGraphExportStats",
    "SCHEMA_VERSION",
    "StatuteFamilyExportError",
    "build_family_projection",
    "export_statute_family",
    "export_statute_family_db",
    "main",
    "parse_segment_spec",
    "read_successor_edges",
    "read_baseline",
]
