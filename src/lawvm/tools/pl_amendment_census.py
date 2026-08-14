"""Importable amendment-formula census entry point for Poland."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from lawvm.poland.acquisition import POLAND_DEFAULT_ARCHIVE
from lawvm.poland.amendment_census import PLAmendmentCensusReport, census_poland_amendments_farchive


def write_amendment_census(report: PLAmendmentCensusReport, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "pl_amendment_formula_census.json").write_text(
        json.dumps(report.to_jsonable(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    for name, schema, rows in (
        (
            "pl_target_shape_census.json",
            "lawvm.poland.target_shape_census.v1",
            [{"shape": key, "count": count} for key, count in report.target_shape_counts],
        ),
        (
            "pl_temporal_formula_census.json",
            "lawvm.poland.temporal_formula_census.v1",
            [{"shape": key, "count": count} for key, count in report.temporal_shape_counts],
        ),
    ):
        (out_dir / name).write_text(
            json.dumps({"schema": schema, "rows": rows, "replay_authorized": False}, ensure_ascii=False, indent=2)
            + "\n",
            encoding="utf-8",
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=POLAND_DEFAULT_ARCHIVE)
    parser.add_argument("--out-dir", type=Path, default=Path(".tmp/poland-amendment-census"))
    parser.add_argument("--max-publications", type=int, default=1000)
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args(argv)
    report = census_poland_amendments_farchive(
        args.archive,
        max_publications=None if args.all else args.max_publications,
    )
    write_amendment_census(report, args.out_dir)
    print(
        json.dumps(
            {
                "publications_scanned": report.publications_scanned,
                "html_units_scanned": report.html_units_scanned,
                "observations": len(report.observations),
                "residuals": len(report.residuals),
                "out_dir": str(args.out_dir),
            },
            ensure_ascii=False,
        )
    )
    return 0


__all__ = ["write_amendment_census", "main"]


if __name__ == "__main__":
    raise SystemExit(main())
