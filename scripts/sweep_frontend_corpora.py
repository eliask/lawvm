#!/usr/bin/env python3
"""Report which frontend corpora are present and what their parsers emit.

    uv run python scripts/sweep_frontend_corpora.py --exercise-parsers \\
        --out .tmp/reports/frontend_corpus_sweep.json
"""

import argparse
import json
from pathlib import Path

from lawvm.tools.corpus_frontend_sweep import sweep_frontends


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe-limit", type=int, default=3)
    parser.add_argument("--exercise-parsers", action="store_true")
    parser.add_argument("--out", type=Path, default=Path(".tmp/reports/frontend_corpus_sweep.json"))
    args = parser.parse_args(argv)
    report = sweep_frontends(
        probe_limit=args.probe_limit,
        exercise_parsers=args.exercise_parsers,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {args.out}")
    for slot in report["slots"]:
        print(f"{slot['code']}: {slot['probe_status']} product={slot['product']} {slot['archive']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
