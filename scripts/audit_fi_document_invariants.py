#!/usr/bin/env python3
"""Stream a multilingual Finlex source/document invariant audit.

Examples:
    uv run python scripts/audit_fi_document_invariants.py --limit 500
    uv run python scripts/audit_fi_document_invariants.py --output .tmp/fi-doc-invariants.jsonl
    uv run python scripts/audit_fi_document_invariants.py --fail-on-errors

The default is a full source-ID sweep.  It is read-only; findings describe
source or parser inconsistencies and do not rewrite either language edition.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from lawvm.api.document_invariants import DocumentInvariantReport
from lawvm.tools.fi_document_invariant_audit import audit_fi_corpus


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Audit language-neutral identity and projection invariants in Finlex source XML."
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        metavar="N",
        help="scan the first N source IDs (0 = full corpus)",
    )
    parser.add_argument(
        "--statute-id",
        action="append",
        default=[],
        metavar="ID",
        help="audit only this source ID; repeat for a focused cross-language set",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="optional JSONL path for one complete report per statute",
    )
    parser.add_argument(
        "--no-flat",
        action="store_true",
        help="skip flat/tree parity checks (identity checks still run)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit the aggregate summary as JSON",
    )
    parser.add_argument(
        "--fail-on-errors",
        action="store_true",
        help="return status 1 when the corpus contains error findings",
    )
    args = parser.parse_args(argv)

    output_handle = None
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        output_handle = args.output.open("w", encoding="utf-8")

    checked = 0

    def on_report(report: DocumentInvariantReport) -> None:
        nonlocal checked
        checked += 1
        if output_handle is not None:
            output_handle.write(json.dumps(report.to_jsonable(), ensure_ascii=False) + "\n")
        if checked % 1000 == 0:
            print(f"checked {checked} statutes", file=sys.stderr)

    try:
        summary = audit_fi_corpus(
            statute_ids=args.statute_id or None,
            limit=args.limit,
            include_flat=not args.no_flat,
            on_report=on_report,
        )
    finally:
        if output_handle is not None:
            output_handle.close()

    if args.json:
        print(json.dumps(summary.to_jsonable(), ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print("Finlex document invariant audit")
        print(f"  statutes checked: {summary.statutes_checked}")
        print(f"  bilingual works:   {summary.bilingual_works}")
        print(f"  source missing:    {summary.source_missing}")
        print(f"  parse errors:      {summary.parse_errors}")
        print(f"  error findings:    {summary.error_count}")
        print(f"  languages:         {dict(summary.source_language_counts)}")
        print("  top findings:")
        for code, count in summary.finding_counts[:20]:
            print(f"    {code}: {count}")
        if summary.example_findings:
            print("  examples:")
            for finding in summary.example_findings[:10]:
                print(
                    f"    {finding.code} {finding.work_id} {finding.language} "
                    f"{finding.e_id or finding.address or ''}: {finding.detail}"
                )
        if args.output is not None:
            print(f"  reports:           {args.output}")

    return 1 if args.fail_on_errors and summary.error_count else 0


if __name__ == "__main__":
    raise SystemExit(main())
