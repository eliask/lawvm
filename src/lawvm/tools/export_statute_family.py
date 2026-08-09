"""Build an auditable, viewer-facing statute-family projection.

The input boundary is intentionally narrow: callers provide explicit segment
artifacts and an explicit witnessed successor-edge JSONL.  Amendment-parent
indexes, matching titles, and Finlex ``repealedBy`` candidates are not accepted
as family authority here.  Each segment remains an independently certified
transition graph; this module only joins their metadata and emits conservative
baseline comparison rows for navigation.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from lawvm.core.statute_family import (
    FamilyMatch,
    FamilyValidationError,
    NodeSnapshot,
    StatuteFamily,
    StatuteFamilyEdge,
    StatuteFamilySegment,
    compare_segment_nodes,
    text_hash,
)


SCHEMA_VERSION = "statute-family.v1"
TRANSITION_GRAPH_SCHEMA_VERSION = "transition-graph.v1"
INITIAL_STATE_KIND = "original_unamended_baseline"
DEFAULT_EDGE_RULE_ID = "fi.reference_successor.witnessed_edge"
EDGE_ID_ALIAS_RULE_ID = "core.statute_family.explicit_segment_id_alias_v1"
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


class StatuteFamilyExportError(ValueError):
    """An explicit family input cannot be exported safely."""


@dataclass(frozen=True, slots=True)
class BaselineArtifact:
    work_id: str
    title: str
    jurisdiction: str
    language: str
    artifact: str
    change_dates: tuple[str, ...]
    initial_state: tuple[NodeSnapshot, ...]
    dated_states: tuple[tuple[str, tuple[NodeSnapshot, ...]], ...] = ()

    def snapshot_before(self, effective_from: dt.date) -> tuple[str, tuple[NodeSnapshot, ...]]:
        """Return the latest certified state strictly before a boundary date."""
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
    while a certified transition artifact may expose the same work in its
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


def read_baseline(path: str | Path) -> BaselineArtifact:
    """Read only the certified baseline/hash lane from one transition DB."""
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
        missing_tables = sorted(_REQUIRED_TRANSITION_TABLES - tables)
        if missing_tables:
            raise StatuteFamilyExportError(
                f"{artifact} is not a complete transition-graph export; missing tables: "
                + ", ".join(missing_tables)
            )
        meta = {str(row["key"]): row["value"] for row in conn.execute("SELECT key, value FROM meta")}
        schema_version = _meta_text(meta, "schema_version", artifact)
        if schema_version != TRANSITION_GRAPH_SCHEMA_VERSION:
            raise StatuteFamilyExportError(
                f"{artifact} meta.schema_version must be {TRANSITION_GRAPH_SCHEMA_VERSION!r}, "
                f"got {schema_version!r}"
            )
        initial_state_kind = _meta_text(meta, "initial_state_kind", artifact)
        if initial_state_kind != INITIAL_STATE_KIND:
            raise StatuteFamilyExportError(
                f"{artifact} meta.initial_state_kind must be {INITIAL_STATE_KIND!r}, "
                f"got {initial_state_kind!r}"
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
            # load-bearing: a certified empty/repealed state has zero active_at
            # rows but must still replace the previous state.
            dated_states.append((date_value, _snapshot_rows(dated_rows, blobs)))
        return BaselineArtifact(
            work_id=work_id,
            title=title,
            jurisdiction=jurisdiction,
            language=language,
            artifact=str(artifact),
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
    as a major-version boundary, and every adjacent pair gets all comparison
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
                "initial_state_kind": "original_unamended_baseline",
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
        comparisons.append(
            {
                "predecessor_work_id": predecessor.work_id,
                "successor_work_id": successor.work_id,
                "effective_from": edge.effective_from.isoformat(),
                "matches": comparison_rows,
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
                "major_version": True,
                "relation_status": "accepted",
                "witness_id": edge.witness_id,
                "witness_text": edge.witness_text,
                "rule_id": edge.rule_id,
                "relation": "successor_of",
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
            "Each segment remains independently certified. Boundaries are explicit witnessed successor edges; "
            "same-address/hash matches are observations, while cross-address matches are candidates only."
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
                )
            )
        except FamilyValidationError as exc:
            raise StatuteFamilyExportError(f"edge JSONL line {line_no} lacks a valid witnessed edge") from exc
    return tuple(edges)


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
                "certified transition artifact snapshot references missing content blob "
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
    if status == "unmatched_predecessor":
        display_status = "removed"
    elif status == "unmatched_successor":
        display_status = "inserted"
    elif status.startswith("ambiguous_"):
        display_status = "ambiguous"
    elif status in {"same_content_candidate", "same_text_candidate"}:
        display_status = "candidate"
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
            if status == "unchanged"
            else "exact_text_hash_equal"
            if status == "unchanged_text"
            else "exact_address_comparison"
            if status == "changed"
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
    if display_status != "unchanged":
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
        help="transition-graph.v1 segment; repeat in chain order",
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
    "SCHEMA_VERSION",
    "StatuteFamilyExportError",
    "build_family_projection",
    "export_statute_family",
    "main",
    "parse_segment_spec",
    "read_baseline",
]
