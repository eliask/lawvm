"""Write the reciprocal ELI relation-consistency account for Poland."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from lawvm.poland.acquisition import POLAND_DEFAULT_ARCHIVE
from lawvm.poland.relations import PLRelationAuditReport, audit_poland_farchive


def write_relation_audit(report: PLRelationAuditReport, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "pl_relation_consistency.json").write_text(
        json.dumps(report.to_jsonable(), ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    with (out_dir / "pl_relation_consistency.jsonl").open("w", encoding="utf-8") as handle:
        summary = {
            "schema": "lawvm.poland.relation_consistency_account.v1",
            "archive_path": report.archive_path,
            "total_detail_locators": report.total_detail_locators,
            "parsed_detail_locators": report.parsed_detail_locators,
            "replay_authorized": False,
        }
        handle.write(json.dumps(summary, ensure_ascii=False, sort_keys=True) + "\n")
        for row in report.rows:
            handle.write(json.dumps(row.to_jsonable(), ensure_ascii=False, sort_keys=True) + "\n")
        for row in report.residuals:
            handle.write(json.dumps(row.to_jsonable(), ensure_ascii=False, sort_keys=True) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=POLAND_DEFAULT_ARCHIVE)
    parser.add_argument("--out-dir", type=Path, default=Path(".tmp/poland-relation-audit"))
    args = parser.parse_args(argv)
    report = audit_poland_farchive(args.archive)
    write_relation_audit(report, args.out_dir)
    print(
        json.dumps(
            {
                "total_detail_locators": report.total_detail_locators,
                "parsed_detail_locators": report.parsed_detail_locators,
                "rows": len(report.rows),
                "residuals": len(report.residuals),
                "out_dir": str(args.out_dir),
            },
            ensure_ascii=False,
        )
    )
    return 0


__all__ = ["write_relation_audit", "main"]


if __name__ == "__main__":
    raise SystemExit(main())
