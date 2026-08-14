#!/usr/bin/env python3
"""Emit a versioned, source-first UK causal baseline manifest.

This command is deliberately not a score runner.  For each requested statute
it drives the production ``structural-review`` replay seam in comparison-v2
mode, captures the complete typed ``UKDivergenceAccount``, and writes a run
manifest with source/resource witnesses.  Missing coordinates, incomplete
effect accounts, and collisions remain explicit blockers; ``--require-
assurance`` turns those blockers into a non-zero exit instead of guessing a
legal state.

Example (small canary):

    uv run python scripts/uk_source_first_causal_baseline.py \
        --ids ukpga/1978/30 --out .tmp/uk_source_first_causal_baseline.json
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
import hashlib
import json
from pathlib import Path
import shlex
import sys

from lawvm.tools.uk_causal_baseline import (
    UKBaselineResourceWitness,
    UKCausalBaselineEntry,
    UKCausalBaselineEntryStatus,
    UKCausalBaselineRun,
    build_uk_causal_baseline_run,
)
from lawvm.tools.uk_coordinate_manifest import (
    UKCoordinateManifest,
    UKCoordinateManifestError,
    load_uk_coordinate_manifest,
)
from lawvm.tools.uk_structural_review import dump_uk_statute


_REPO_ROOT = Path(__file__).resolve().parents[1]
_DEFAULT_DB = _REPO_ROOT / "data" / "uk_legislation.farchive"
_ERROR_LIMIT = 400


def _load_ids_file(path: Path) -> tuple[str, ...]:
    """Read one statute id per line, preserving no blank/comment entries."""

    ids: list[str] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        value = raw_line.strip()
        if not value or value.startswith("#"):
            continue
        ids.append(value)
    return tuple(ids)


def _dedupe_ids(ids: Sequence[str]) -> tuple[str, ...]:
    result = tuple(dict.fromkeys(value.strip() for value in ids if value.strip()))
    if not result:
        raise ValueError("at least one statute id is required")
    return result


def _error_digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def collect_source_first_baseline(
    statute_ids: Sequence[str],
    *,
    db_path: Path = _DEFAULT_DB,
    coordinate_manifest: UKCoordinateManifest | None = None,
    command_line: str = "",
    git_commit: str = "",
    generated_at: str = "",
) -> UKCausalBaselineRun:
    """Run the production source-first review and retain every outcome."""

    ids = _dedupe_ids(statute_ids)
    resource = UKBaselineResourceWitness.from_path(db_path)
    entries: list[UKCausalBaselineEntry] = []
    for statute_id in ids:
        accounts = []
        if coordinate_manifest is None:
            review_output = dump_uk_statute(
                statute_id,
                compact=True,
                db_path=db_path,
                comparison_version="v2",
                divergence_account_out=accounts,
            )
        else:
            coordinate_entry = coordinate_manifest.for_statute(statute_id)
            review_output = dump_uk_statute(
                statute_id,
                compact=True,
                db_path=db_path,
                comparison_version="v2",
                divergence_account_out=accounts,
                replay_coordinate=coordinate_entry.replay_coordinate,
                oracle_coordinate=coordinate_entry.oracle_coordinate,
            )
        if len(accounts) == 1:
            entries.append(
                UKCausalBaselineEntry(
                    statute_id=statute_id,
                    status=UKCausalBaselineEntryStatus.ACCOUNTED,
                    account=accounts[0],
                    review_output_sha256=_error_digest(review_output),
                )
            )
            continue
        if accounts:
            detail = (
                f"production review emitted {len(accounts)} causal accounts; "
                "expected exactly one"
            )
        else:
            detail = review_output[:_ERROR_LIMIT].strip() or "review emitted no account"
        entries.append(
            UKCausalBaselineEntry(
                statute_id=statute_id,
                status=UKCausalBaselineEntryStatus.ERROR,
                error=detail,
                review_output_sha256=_error_digest(review_output),
            )
        )
    return build_uk_causal_baseline_run(
        statute_ids=ids,
        entries=entries,
        resource=resource,
        command_line=command_line,
        git_commit=git_commit,
        generated_at=generated_at,
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--ids", nargs="+", help="statute ids to run")
    source.add_argument("--ids-file", type=Path, help="file containing one statute id per line")
    parser.add_argument("--db", type=Path, default=_DEFAULT_DB)
    parser.add_argument(
        "--coordinate-manifest",
        type=Path,
        help=(
            "strict JSON manifest containing one exact replay/keeper coordinate "
            "pair for every requested statute"
        ),
    )
    parser.add_argument("--out", type=Path, help="JSON output path; stdout when omitted")
    parser.add_argument(
        "--require-assurance",
        action="store_true",
        help="exit 2 unless every causal and coordinate gate is assurance-eligible",
    )
    parser.add_argument(
        "--git-commit",
        default="",
        help="optional frozen source commit to record in the run manifest",
    )
    parser.add_argument(
        "--generated-at",
        default="",
        help="optional retrieval timestamp; excluded from legal-state authority",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    statute_ids = (
        tuple(args.ids)
        if args.ids is not None
        else _load_ids_file(args.ids_file)
    )
    try:
        coordinate_manifest = (
            load_uk_coordinate_manifest(args.coordinate_manifest)
            if args.coordinate_manifest is not None
            else None
        )
    except UKCoordinateManifestError as exc:
        print(f"coordinate-manifest-error: {exc}", file=sys.stderr)
        return 2
    run = collect_source_first_baseline(
        statute_ids,
        db_path=args.db,
        coordinate_manifest=coordinate_manifest,
        command_line=shlex.join(sys.argv if argv is None else [__file__, *argv]),
        git_commit=args.git_commit,
        generated_at=args.generated_at,
    )
    rendered = json.dumps(run.to_dict(), indent=2, sort_keys=True) + "\n"
    if args.out is None:
        sys.stdout.write(rendered)
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")
    if args.require_assurance and not run.assurance_eligible:
        for blocker in run.assurance_blockers:
            print(f"assurance-blocked: {blocker}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
