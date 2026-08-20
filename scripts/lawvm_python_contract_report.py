#!/usr/bin/env python3
"""Emit LAWVM-PY-CONTRACT-1 obligation report (static extraction only)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=_REPO_ROOT,
        help="Repository root (default: inferred from script location)",
    )
    args = parser.parse_args(argv)
    # Prefer installed package; fall back to src layout for raw script runs.
    sys.path.insert(0, str(args.repo_root / "src"))
    from lawvm.tools.python_contract.extract import ContractExtractionError
    from lawvm.tools.python_contract.report import build_obligation_report, report_as_json

    try:
        report = build_obligation_report(args.repo_root)
    except ContractExtractionError as exc:
        print(f"CONTRACT_EXTRACTION_FAILED: {exc}", file=sys.stderr)
        return 2
    sys.stdout.write(report_as_json(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
