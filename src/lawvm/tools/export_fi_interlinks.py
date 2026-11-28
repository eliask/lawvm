"""Export lawvm_interlinks — neutral citation/interlink projection.

This exporter is an adapter layer over existing Finland citation primitives:

* ReferenceMention       -> XML/metadata statute references
* PreparatoryReference   -> preparatory-history references
* InlineCitation         -> body-prose references

Recognition and resolution remain in LawVM frontend/core code.  Viewers should
consume this projection and must not parse legal prose themselves.
"""
import json
import sys
from pathlib import Path
from typing import Any

from lawvm.core.interlinks import (
    INTERLINK_ROW_COLUMNS,
)
from lawvm.core.stage_result import (
    CoverageCertificate,
)
from lawvm.finland.legal_surface.overlay_projection import (
    OVERLAY_ROW_COLUMNS,
)

from lawvm.finland.interlink_projection import (
    project_fi_interlinks_for_statute as _project_interlinks_for_statute,
    project_fi_surface_overlays_for_statute as _project_overlays_for_statute,
    _residual_to_diag_row,
)


def _load_corpus_store() -> Any:
    from lawvm.finland.corpus import get_corpus_store

    return get_corpus_store()


def _project_interlinks_rows_and_diags(
    statute_id: str,
    store: Any,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Parallel-harness adapter: ``(rows, residual_diag_rows)`` for interlinks."""
    projection = _project_interlinks_for_statute(statute_id, store)
    return (
        list(projection.rows),
        [_residual_to_diag_row(residual) for residual in projection.residuals],
    )


def _project_overlays_rows_and_diags(
    statute_id: str,
    store: Any,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Parallel-harness adapter: ``(rows, residual_diag_rows)`` for overlays."""
    projection = _project_overlays_for_statute(statute_id, store)
    return (
        list(projection.rows),
        [_residual_to_diag_row(residual) for residual in projection.residuals],
    )


def _corpus_projection_coverage(
    *,
    unit: str,
    rows: list[dict[str, Any]],
    residual_diag_rows: list[dict[str, Any]],
) -> CoverageCertificate:
    """Reassemble a corpus-level CoverageCertificate from the flattened lanes."""
    drops = sum(1 for d in residual_diag_rows if d.get("is_universe_drop"))
    residual_count = len(residual_diag_rows) - drops
    return CoverageCertificate(
        unit=unit,
        total=len(rows) + residual_count + drops,
        owned=len(rows),
        residual=residual_count,
        violation=drops,
        totality_claimed=True,
    )


def _emit_projection_residual_branch(
    *,
    label: str,
    residual_diag_rows: list[dict[str, Any]],
) -> int:
    """Read the residual lane and fail-loud on blocking residue (export console).

    Mirrors the ``interlink_targets.project_fi_interlinks_for_transition_graph``
    console convention. Returns the number of blocking residuals surfaced.
    """
    blocking = [d for d in residual_diag_rows if d.get("blocking")]
    if blocking:
        sample = "; ".join(str(d.get("reason", "")) for d in blocking[:5])
        print(
            f"[export] WARNING: fi {label} carry {len(blocking)} blocking "
            f"projection residual(s) that are NOT emitted as rows "
            f"(dropped universe members / blocking diagnostics): {sample}",
            file=sys.stderr,
            flush=True,
        )
    return len(blocking)


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
    return len(rows)


def _attach_compile_metadata(table: Any, compile_metadata: Any) -> Any:
    if compile_metadata is None:
        raise ValueError(
            "export_fi_interlinks: CompileMetadata is required for v3 substrate-locked "
            "persistence. Construct via build_default_compile_metadata() or explicitly."
        )
    existing = table.schema.metadata or {}
    meta = dict(existing)
    for k, v in compile_metadata.to_metadata_dict().items():
        meta[k.encode()] = v.encode()
    return table.replace_schema_metadata(meta)


def _coverage_leaf(coverage: CoverageCertificate) -> dict[str, Any]:
    """The honest per-table projection-coverage leaf (rank-21 shape)."""
    return {
        "universe_kind": "corpus_statute_set",
        "address_source": "export_fi_interlinks.corpus",
        "unit": coverage.unit,
        "total": coverage.total,
        "row_count": coverage.owned,
        "residual_count": coverage.residual,
        "omitted_row_count": coverage.violation,
        "is_partition": coverage.is_partition(),
        "is_clean": coverage.is_clean(),
    }


def _write_coverage_leaf(path: Path, coverage: CoverageCertificate) -> None:
    """Write the coverage leaf as a JSON sidecar so the artifact carries an
    honest per-table account even when pyarrow is unavailable. A
    ``violation > 0`` (silent drop) is then a recorded, checkable fact."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(_coverage_leaf(coverage), ensure_ascii=False, sort_keys=True),
        encoding="utf-8",
    )


def _try_write_parquet(
    path: Path,
    rows: list[dict[str, Any]],
    compile_metadata: Any = None,
    empty_schema_columns: tuple[str, ...] = INTERLINK_ROW_COLUMNS,
    *,
    coverage: CoverageCertificate | None = None,
) -> bool:
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError:
        return False

    if rows:
        table = pa.Table.from_pylist(rows)
    else:
        schema = pa.schema([pa.field(col, pa.string()) for col in empty_schema_columns])
        table = pa.table({col: [] for col in schema.names}, schema=schema)
    table = _attach_compile_metadata(table, compile_metadata)
    if coverage is not None:
        existing = table.schema.metadata or {}
        meta = dict(existing)
        meta[b"lawvm.projection_coverage"] = json.dumps(
            _coverage_leaf(coverage), ensure_ascii=False, sort_keys=True
        ).encode()
        table = table.replace_schema_metadata(meta)
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, str(path), compression="zstd")
    return True


def export_fi_interlinks(
    corpus: list[tuple[int, str]],
    *,
    data_dir: str = ".tmp/projections",
    use_parquet: bool = True,
    limit: int | None = None,
    compile_metadata: Any | None = None,
    workers: int = 0,
) -> int:
    """Export neutral ``lawvm_interlinks`` rows for Finnish citation surfaces."""
    store = _load_corpus_store()
    if limit:
        corpus = corpus[:limit]

    from lawvm.tools._parallel_corpus import project_corpus_parallel

    statute_ids = [sid for _, sid in corpus]
    # The carrier-returning projectors are driven through the parallel-harness
    # adapters, which flatten the typed ``residuals`` lane onto the diagnostics
    # list (preserving the byte-identical accepted rows).
    all_rows, all_diagnostics = project_corpus_parallel(
        statute_ids=statute_ids,
        projector_ref=(__name__, "_project_interlinks_rows_and_diags"),
        serial_projector=_project_interlinks_rows_and_diags,
        store=store,
        workers=workers,
    )
    print(
        f"  interlinks: {len(all_rows):,} rows over "
        f"{len(statute_ids):,} statutes"
    )

    # BRANCH on the projection account (WAIST #10): read the residual lane and
    # fail-loud on blocking residue (dropped universe members), and reassemble
    # the corpus CoverageCertificate so a silent drop becomes a recorded,
    # checkable fact (the coverage leaf) rather than a clean-looking artifact.
    _emit_projection_residual_branch(label="interlinks", residual_diag_rows=all_diagnostics)
    interlinks_coverage = _corpus_projection_coverage(
        unit="interlink_rows",
        rows=all_rows,
        residual_diag_rows=all_diagnostics,
    )

    out = Path(data_dir)
    out.mkdir(parents=True, exist_ok=True)
    jsonl_count = _write_jsonl(out / "lawvm_interlinks.jsonl", all_rows)
    _write_coverage_leaf(out / "lawvm_interlinks.coverage.json", interlinks_coverage)

    if use_parquet:
        ok = _try_write_parquet(
            out / "lawvm_interlinks.parquet",
            all_rows,
            compile_metadata,
            coverage=interlinks_coverage,
        )
        if ok:
            print(f"  lawvm_interlinks: {jsonl_count:,} rows (Parquet + JSONL)")
        else:
            print(
                f"  lawvm_interlinks: {jsonl_count:,} rows "
                f"(JSONL only; pyarrow not installed)"
            )
    else:
        print(f"  lawvm_interlinks: {jsonl_count:,} rows (JSONL)")

    if all_diagnostics:
        _write_jsonl(out / "lawvm_interlinks_diagnostics.jsonl", all_diagnostics)

    # ── lawvm_surface_overlays: the FULL Legal Surface Graph projection ───────
    # Emitted in the SAME export run as the interlinks. One row per renderable
    # surface node (defined terms, term-uses, temporal markers, delegation /
    # sanction / exception frames, actor/modal frames, references). Placeable by
    # the SAME rendered-span columns the interlink rows carry.
    overlay_rows, overlay_diagnostics = project_corpus_parallel(
        statute_ids=statute_ids,
        projector_ref=(__name__, "_project_overlays_rows_and_diags"),
        serial_projector=_project_overlays_rows_and_diags,
        store=store,
        workers=workers,
    )
    print(
        f"  surface_overlays: {len(overlay_rows):,} rows over "
        f"{len(statute_ids):,} statutes"
    )
    _emit_projection_residual_branch(
        label="surface_overlays", residual_diag_rows=overlay_diagnostics
    )
    overlays_coverage = _corpus_projection_coverage(
        unit="overlay_rows",
        rows=overlay_rows,
        residual_diag_rows=overlay_diagnostics,
    )
    overlay_jsonl_count = _write_jsonl(out / "lawvm_surface_overlays.jsonl", overlay_rows)
    _write_coverage_leaf(out / "lawvm_surface_overlays.coverage.json", overlays_coverage)
    if use_parquet:
        ok = _try_write_parquet(
            out / "lawvm_surface_overlays.parquet",
            overlay_rows,
            compile_metadata,
            empty_schema_columns=OVERLAY_ROW_COLUMNS,
            coverage=overlays_coverage,
        )
        if ok:
            print(f"  lawvm_surface_overlays: {overlay_jsonl_count:,} rows (Parquet + JSONL)")
        else:
            print(
                f"  lawvm_surface_overlays: {overlay_jsonl_count:,} rows "
                f"(JSONL only; pyarrow not installed)"
            )
    else:
        print(f"  lawvm_surface_overlays: {overlay_jsonl_count:,} rows (JSONL)")

    return jsonl_count


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Export neutral LawVM interlinks")
    parser.add_argument("--data-dir", default=".tmp/projections")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--workers", type=int, default=0)
    parser.add_argument("--no-parquet", action="store_true")
    args = parser.parse_args()

    from lawvm.tools.export_parquet import _load_corpus

    export_fi_interlinks(
        _load_corpus("all"),
        data_dir=args.data_dir,
        use_parquet=not args.no_parquet,
        limit=args.limit,
        workers=args.workers,
    )


if __name__ == "__main__":
    main()
