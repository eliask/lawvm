"""Export fi_actors.parquet -- ActorMention projection for Finland.

Produces fi_actors.parquet (and fi_actors.jsonl fallback) by running
extract_actor_mentions over each statute in the corpus.

This module is called by export_parquet.main() when --include-actors is passed,
and also available as a standalone entry point.

Schema: per ACTOR_MENTION_EXTRACTION.md §Projection export.

Usage (standalone):
    python -m lawvm.tools.export_fi_actors --data-dir .tmp/projections

Called from export_parquet:
    export_fi_actors(corpus, data_dir=..., use_parquet=True)
"""
from __future__ import annotations

import sys
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from lawvm.core.actor_mention import actor_mention_to_row


@dataclass(frozen=True, slots=True)
class FIActorsExportFailure:
    """Bounded witness for one actor projection boundary failure."""

    statute_id: str
    stage: str
    detail: str
    rule_id: str = "lawvm_fi_actors_export_failure"

    def __post_init__(self) -> None:
        object.__setattr__(self, "statute_id", self.statute_id[:200])
        object.__setattr__(self, "stage", self.stage[:120])
        object.__setattr__(self, "detail", self.detail[:400])
        object.__setattr__(self, "rule_id", self.rule_id[:120])

    def to_dict(self) -> Dict[str, str]:
        return {
            "rule_id": self.rule_id,
            "statute_id": self.statute_id,
            "stage": self.stage,
            "detail": self.detail,
        }


def _load_corpus_store() -> Any:
    """Load the Finland consolidated corpus store for XML acquisition."""
    from lawvm.finland.corpus import get_corpus_store
    return get_corpus_store()


def _get_statute_xml(
    statute_id: str,
    store: Any,
    diagnostics: Optional[List[Dict[str, Any]]] = None,
) -> Optional[bytes]:
    """Get XML bytes for a statute from the corpus store.

    Returns None if the statute is not available.
    """
    try:
        return store.read_oracle(statute_id)
    except Exception as exc:
        failure = FIActorsExportFailure(
            statute_id=statute_id,
            stage="read_oracle",
            detail=f"{type(exc).__name__}: {exc}",
            rule_id="lawvm_fi_actors_oracle_read_failed",
        )
        if diagnostics is not None:
            diagnostics.append(failure.to_dict())
        return None


def _project_actors_for_statute(
    statute_id: str,
    store: Any,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Project ActorMention rows for one statute.

    Returns (mention_rows, diagnostic_rows).
    """
    from lawvm.finland.actor_mention_extractor import extract_actor_mentions

    diag_rows: List[Dict[str, Any]] = []
    xml_bytes = _get_statute_xml(statute_id, store, diag_rows)
    if xml_bytes is None:
        if not diag_rows:
            diag_rows.append(
                FIActorsExportFailure(
                    statute_id=statute_id,
                    stage="read_oracle",
                    detail="corpus store returned no consolidated XML",
                    rule_id="lawvm_fi_actors_oracle_unavailable",
                ).to_dict()
            )
        return [], diag_rows

    result = extract_actor_mentions(xml_bytes, statute_id)

    mention_rows: List[Dict[str, Any]] = []
    for mention in result.mentions:
        row = actor_mention_to_row(mention)
        row["source_statute_id"] = statute_id
        mention_rows.append(row)

    # Emit diagnostics (rejected + ambiguous + lifecycle) for audit trail
    for rej in result.rejected:
        diag_rows.append({
            "statute_id": statute_id,
            "kind": "rejected_actor_candidate",
            "rule_id": rej.rule_id,
            "phase": rej.phase,
            "reason": rej.reason,
            "matched_text": rej.matched_text,
            "blocking": rej.blocking,
        })

    for af in result.ambiguous_findings:
        diag_rows.append({
            "statute_id": statute_id,
            "kind": "ambiguous_actor_mention",
            "rule_id": af.rule_id,
            "phase": af.phase,
            "actor_phrase": af.actor_phrase,
            "candidate_ids": list(af.candidate_canonical_ids),
            "reason": af.reason,
            "blocking": af.blocking,
        })

    for obs in result.lifecycle_observations:
        diag_rows.append({
            "statute_id": statute_id,
            "kind": "lifecycle_actor_observation",
            "rule_id": obs.rule_id,
            "phase": obs.phase,
            "actor_phrase": obs.actor_phrase,
            "predecessor_id": obs.predecessor_id,
            "successor_id": obs.successor_id,
            "lifecycle_date": obs.lifecycle_date.isoformat(),
            "reason": obs.reason,
        })

    return mention_rows, diag_rows


def _write_jsonl(path: Path, rows: List[Dict[str, Any]]) -> int:
    from lawvm.tools.export_persistence import write_jsonl

    return write_jsonl(path, rows)


def _attach_compile_metadata(table: Any, compile_metadata: Any) -> Any:
    """Attach CompileMetadata fields to a pyarrow Table's schema metadata."""
    if compile_metadata is None:
        raise ValueError(
            "export_fi_actors: CompileMetadata is required for v3 substrate-locked "
            "persistence. Construct via build_default_compile_metadata() or "
            "explicitly. See UNIFIED_PROVENANCE_GRAPH_DESIGN_v3.md §13 Step 5."
        )
    existing = table.schema.metadata or {}
    meta = dict(existing)
    for k, v in compile_metadata.to_metadata_dict().items():
        meta[k.encode()] = v.encode()
    return table.replace_schema_metadata(meta)


def _try_write_parquet(
    path: Path,
    rows: List[Dict[str, Any]],
    compile_metadata: Any = None,
) -> bool:
    """Try to write rows as Parquet with optional compile metadata. Returns True if ok."""
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError:
        return False

    if not rows:
        # Write empty parquet with schema for schema-stability
        schema = pa.schema([
            pa.field("source_statute_id", pa.string()),
            pa.field("source_provision_ref_str", pa.string()),
            pa.field("actor_phrase", pa.string()),
            pa.field("actor_canonical_id", pa.string()),
            pa.field("actor_canonical_show_as", pa.string()),
            pa.field("modal_kind", pa.string()),
            pa.field("resolution_confidence", pa.string()),
            pa.field("source_span_file", pa.string()),
            pa.field("source_span_byte_offset", pa.int64()),
            pa.field("source_span_byte_len", pa.int64()),
            pa.field("valid_at_start", pa.string()),
            pa.field("valid_at_end", pa.string()),
        ])
        table = pa.table({col: [] for col in schema.names}, schema=schema)
        table = _attach_compile_metadata(table, compile_metadata)
        path.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(table, str(path), compression="zstd")
        return True

    path.parent.mkdir(parents=True, exist_ok=True)
    table = pa.Table.from_pylist(rows)
    table = _attach_compile_metadata(table, compile_metadata)
    pq.write_table(table, str(path), compression="zstd")
    return True


def export_fi_actors(
    corpus: List[Tuple[int, str]],
    *,
    data_dir: str = ".tmp/projections",
    use_parquet: bool = True,
    limit: Optional[int] = None,
    compile_metadata: Optional[Any] = None,
    workers: int = 0,
) -> int:
    """Export fi_actors.parquet projection for a corpus of Finnish statutes.

    Args:
        corpus:      List of (amendment_count, statute_id) tuples.
        data_dir:    Output directory. fi_actors.parquet written here.
        use_parquet: Write Parquet if pyarrow available (also writes JSONL).
        limit:       Process only first N statutes (for testing).
        workers:     Parallel worker processes (0 = auto = cpu_count - 2; 1 =
                     serial). Per-statute projection is sharded across the pool;
                     rows are reassembled in corpus order so the output is
                     byte-identical regardless of worker count.

    Returns:
        Number of ActorMention rows written.
    """
    store = None
    try:
        store = _load_corpus_store()
    except Exception as exc:
        failure = FIActorsExportFailure(
            statute_id="",
            stage="load_corpus_store",
            detail=f"{type(exc).__name__}: {exc}",
            rule_id="lawvm_fi_actors_corpus_store_failed",
        )
        print(json.dumps(failure.to_dict(), ensure_ascii=False), file=sys.stderr)
        return 0

    if limit:
        corpus = corpus[:limit]

    from lawvm.tools._parallel_corpus import project_corpus_parallel

    statute_ids = [sid for _, sid in corpus]
    all_mention_rows, all_diag_rows = project_corpus_parallel(
        statute_ids=statute_ids,
        projector_ref=(__name__, "_project_actors_for_statute"),
        serial_projector=_project_actors_for_statute,
        store=store,
        workers=workers,
    )
    print(f"  actors: {len(all_mention_rows):,} mention rows over {len(statute_ids):,} statutes")

    from lawvm.tools.export_persistence import export_projection_tail

    if use_parquet and compile_metadata is not None:
        return export_projection_tail(
            name="fi_actors",
            data_dir=data_dir,
            rows=all_mention_rows,
            diag_rows=all_diag_rows,
            use_parquet=True,
            compile_metadata=compile_metadata,
            statute_count=len(statute_ids),
        ).row_count

    out = Path(data_dir)
    out.mkdir(parents=True, exist_ok=True)

    jsonl_count = _write_jsonl(out / "fi_actors.jsonl", all_mention_rows)

    if use_parquet:
        ok = _try_write_parquet(out / "fi_actors.parquet", all_mention_rows, compile_metadata)
        if ok:
            print(f"  fi_actors: {jsonl_count:,} rows (Parquet + JSONL)")
        else:
            print(f"  fi_actors: {jsonl_count:,} rows (JSONL only; pyarrow not installed)")
    else:
        print(f"  fi_actors: {jsonl_count:,} rows (JSONL)")

    if all_diag_rows:
        _write_jsonl(out / "fi_actors_diagnostics.jsonl", all_diag_rows)

    return jsonl_count
