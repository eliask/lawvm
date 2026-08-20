"""Witness-attribution ledger CLI — core lives in :mod:`lawvm.spec_ledger`."""
import argparse
import json
import sys
from pathlib import Path

from lawvm.spec_ledger import *  # noqa: F403
from lawvm.spec_ledger import (
    SpecLedger,
    get_ledger_adapter,
    render_markdown,
    run_ledger,
)

_ADAPTER_MODULES = {
    "fi": "lawvm.finland.spec_ledger_adapter",
    "uk": "lawvm.uk_legislation.spec_ledger_adapter",
    "ee": "lawvm.estonia.acquisition.spec_ledger_bridge",
    "no": "lawvm.norway.spec_ledger_adapter",
    "se": "lawvm.sweden.spec_ledger_adapter",
    "eu": "lawvm.eu.spec_ledger_adapter",
    "us": "lawvm.us_federal.spec_ledger_adapter",
    "nz": "lawvm.new_zealand.spec_ledger_adapter",
}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Witness-attribution spec-discovery ledger")
    ap.add_argument("sids", nargs="*", help="statute ids, e.g. 1958/370")
    ap.add_argument(
        "-j",
        "--jurisdiction",
        default="fi",
        help="frontend adapter (fi/uk/ee/no/se/eu/us/nz)",
    )
    ap.add_argument(
        "--corpus-bench",
        action="store_true",
        help="[-j fi] data/finland/bench_core.csv  "
        "[-j uk] data/uk/bench_corpus_smoke.csv  "
        "[-j ee] data/estonia/bench_corpus.csv  "
        "[-j no] most-amended replayable base acts (inventory scan)  "
        "[-j se] amending SFS ids with compiled ops (archive)  "
        "[-j us] included US bench windows  "
        "[-j nz] NZ smoke-corpus work ids",
    )
    ap.add_argument(
        "--corpus-full",
        action="store_true",
        help="[-j ee] data/estonia/current_replayable_corpus.csv",
    )
    ap.add_argument(
        "--mode",
        default="official_consolidation",
        choices=["official_consolidation", "legal_pit"],
    )
    ap.add_argument("--json", default="", help="write full ledger JSON to this path")
    ap.add_argument(
        "--out-dir",
        default="",
        help=(
            "write deterministic spec_ledger.json + spec_ledger.md report artifacts "
            "to this directory"
        ),
    )
    args = ap.parse_args(argv)

    sids = list(args.sids)
    if args.corpus_bench or args.corpus_full:
        adapter = get_ledger_adapter(args.jurisdiction)
        if args.corpus_bench:
            loader = adapter.corpus_loaders.get("bench")
            if loader is None:
                ap.error(
                    "--corpus-bench is only wired for -j "
                    f"{sorted(_ADAPTER_MODULES)}"
                )
            else:
                sids = loader()
        if args.corpus_full:
            loader = adapter.corpus_loaders.get("full")
            if loader is None:
                ap.error("--corpus-full is only wired for -j ee")
            else:
                sids = loader()
    if not sids:
        ap.error("provide statute ids or --corpus-bench")

    ledger = run_ledger(args.jurisdiction, sids, args.mode)  # type: ignore[arg-type]
    if args.out_dir:
        from lawvm.tools.spec_ledger_report import persist_ledger

        json_path = persist_ledger(ledger, Path(args.out_dir))
        print(f"wrote {json_path}", file=sys.stderr)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(ledger.to_dict(), fh, ensure_ascii=False, indent=2)
        print(f"wrote {args.json}", file=sys.stderr)
    print(render_markdown(ledger))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
