"""Write the official consolidated-checkpoint candidate census for Poland."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from lawvm.poland.acquisition import POLAND_DEFAULT_ARCHIVE
from lawvm.poland.checkpoints import PLCheckpointIndexReport, index_poland_checkpoints_farchive


def write_checkpoint_census(report: PLCheckpointIndexReport, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "pl_checkpoint_census.json").write_text(
        json.dumps(report.to_jsonable(), ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    with (out_dir / "pl_checkpoint_census.jsonl").open("w", encoding="utf-8") as handle:
        summary = {
            "schema": "lawvm.poland.checkpoint_census_account.v1",
            "archive_path": report.archive_path,
            "total_detail_locators": report.total_detail_locators,
            "parsed_detail_locators": report.parsed_detail_locators,
            "replay_authorized": False,
        }
        handle.write(json.dumps(summary, ensure_ascii=False, sort_keys=True) + "\n")
        for row in report.candidates:
            handle.write(json.dumps(row.to_jsonable(), ensure_ascii=False, sort_keys=True) + "\n")
        for row in report.residuals:
            handle.write(json.dumps(row.to_jsonable(), ensure_ascii=False, sort_keys=True) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=POLAND_DEFAULT_ARCHIVE)
    parser.add_argument("--out-dir", type=Path, default=Path(".tmp/poland-checkpoint-census"))
    args = parser.parse_args(argv)
    report = index_poland_checkpoints_farchive(args.archive)
    write_checkpoint_census(report, args.out_dir)
    print(
        json.dumps(
            {
                "total_detail_locators": report.total_detail_locators,
                "parsed_detail_locators": report.parsed_detail_locators,
                "candidates": len(report.candidates),
                "residuals": len(report.residuals),
                "out_dir": str(args.out_dir),
            },
            ensure_ascii=False,
        )
    )
    return 0


__all__ = ["write_checkpoint_census", "main"]


if __name__ == "__main__":
    raise SystemExit(main())
