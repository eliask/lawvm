"""Observation-only FI receipt/coverage mutation campaign.

The campaign patches two exact downstream-accounting seams in disposable source
copies, then runs the real staged-apply witness and no-write controls in fresh
pytest subprocesses. Results are evidence only: no mutation can authorize
replay or modify the checked-out source tree.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

from scripts.fi_semantic_mutation_runner import (
    MutationSpecificationError,
    SourcePatch,
    _pytest,
    _tail,
)


REPO_ROOT = Path(__file__).resolve().parents[1]
KERNEL = Path("src/lawvm/finland/apply_resolved_op.py")
SCHEMA_ID = "lawvm.fi.receipt_coverage_semantic_mutation_run"
SCHEMA_VERSION = 1
AUTHORITY = "observation_only"
MutationStatus = Literal["killed", "survived", "infrastructure_error"]


@dataclass(frozen=True, slots=True)
class ReceiptCoverageMutant:
    mutant_id: str
    meaning: str
    patch: SourcePatch


@dataclass(frozen=True, slots=True)
class WitnessResult:
    selector: str
    status: MutationStatus
    exit_code: int | None
    stdout_tail: str
    stderr_tail: str


@dataclass(frozen=True, slots=True)
class MutantResult:
    mutant_id: str
    meaning: str
    designated_selector: str
    source_sha256: str | None
    witnesses: tuple[WitnessResult, ...]

    @property
    def killed_by(self) -> tuple[str, ...]:
        return tuple(
            item.selector for item in self.witnesses if item.status == "killed"
        )

    @property
    def designated_status(self) -> MutationStatus:
        for item in self.witnesses:
            if item.selector == self.designated_selector:
                return item.status
        return "infrastructure_error"

    @property
    def designated_kill(self) -> bool:
        return self.designated_status == "killed"

    @property
    def uniquely_killed(self) -> bool:
        return self.designated_kill and len(self.killed_by) == 1


_PATCH_RECEIPT_OMISSION = SourcePatch(
    rule_id="fi.semantic_mutant.receipt_coverage_receipt_omission",
    anchor="    sinks.write_receipts_out.append(receipt)",
    replacement="    sinks.write_receipts_out.extend(())",
)
_PATCH_COVERAGE_OMISSION = SourcePatch(
    rule_id="fi.semantic_mutant.receipt_coverage_partition_omission",
    anchor="    coverage = _staged_apply_coverage(receipt, undeclared_touch_present)",
    replacement="    coverage = _staged_apply_coverage(None, undeclared_touch_present)",
)
_MUTANTS = (
    ReceiptCoverageMutant(
        mutant_id="fi_he_missing_receipt",
        meaning="omit the conservation receipt for a landed FI apply write",
        patch=_PATCH_RECEIPT_OMISSION,
    ),
    ReceiptCoverageMutant(
        mutant_id="fi_he_missing_coverage",
        meaning="omit the staged declared-footprint coverage partition",
        patch=_PATCH_COVERAGE_OMISSION,
    ),
)
_DESIGNATED_SELECTOR = (
    "tests/test_fi_receipt_coverage_mutation_witness.py::"
    "test_staged_apply_receipt_and_coverage_are_both_total"
)
_WITNESS_SELECTORS = (
    _DESIGNATED_SELECTOR,
    "tests/test_fi_apply_write_receipt_seam.py::"
    "test_collect_op_write_receipt_noop_yields_no_receipt",
    "tests/test_fi_apply_write_receipt_seam.py::"
    "test_apply_resolved_op_sinks_receipt_accumulator_is_non_optional",
    "tests/test_fi_apply_authority_stage.py::"
    "test_empty_replay_is_no_write_observed_not_consistent",
)


def _mutate(source: str, mutant: ReceiptCoverageMutant) -> str:
    patched = mutant.patch.apply(source)
    compile(patched, str(KERNEL), "exec")
    return patched


def _witness_json(result: WitnessResult) -> dict[str, object]:
    return {
        "selector": result.selector,
        "status": result.status,
        "exit_code": result.exit_code,
        "stdout_tail": _tail(result.stdout_tail)
        if result.status != "survived"
        else "",
        "stderr_tail": _tail(result.stderr_tail)
        if result.status != "survived"
        else "",
    }


def _mutant_json(result: MutantResult) -> dict[str, object]:
    return {
        "mutant_id": result.mutant_id,
        "meaning": result.meaning,
        "designated_selector": result.designated_selector,
        "source_sha256": result.source_sha256,
        "designated_kill": result.designated_kill,
        "uniquely_killed": result.uniquely_killed,
        "killed_by": list(result.killed_by),
        "witnesses": [_witness_json(item) for item in result.witnesses],
    }


def _run_mutant(
    repo_root: Path,
    source: str,
    mutant: ReceiptCoverageMutant,
) -> MutantResult:
    try:
        patched = _mutate(source, mutant)
    except (MutationSpecificationError, SyntaxError) as exc:
        return MutantResult(
            mutant.mutant_id,
            mutant.meaning,
            _DESIGNATED_SELECTOR,
            None,
            (
                WitnessResult(
                    _DESIGNATED_SELECTOR,
                    "infrastructure_error",
                    None,
                    "",
                    str(exc),
                ),
            ),
        )
    with tempfile.TemporaryDirectory(
        prefix=f"lawvm-fi-receipt-coverage-{mutant.mutant_id}-"
    ) as raw:
        temp_src = Path(raw) / "src"
        try:
            shutil.copytree(repo_root / "src", temp_src)
            target = temp_src / KERNEL.relative_to("src")
            target.write_text(patched, encoding="utf-8")
        except OSError as exc:
            return MutantResult(
                mutant.mutant_id,
                mutant.meaning,
                _DESIGNATED_SELECTOR,
                None,
                (
                    WitnessResult(
                        _DESIGNATED_SELECTOR,
                        "infrastructure_error",
                        None,
                        "",
                        f"disposable source copy failed: {exc}",
                    ),
                ),
            )
        witnesses = tuple(
            WitnessResult(
                selector,
                process.status,
                process.exit_code,
                process.stdout_tail,
                process.stderr_tail,
            )
            for selector in _WITNESS_SELECTORS
            for process in (_pytest(repo_root, selector, temp_src),)
        )
        return MutantResult(
            mutant.mutant_id,
            mutant.meaning,
            _DESIGNATED_SELECTOR,
            hashlib.sha256(patched.encode("utf-8")).hexdigest(),
            witnesses,
        )


def run_campaign(repo_root: Path = REPO_ROOT) -> dict[str, object]:
    source = (repo_root / KERNEL).read_text(encoding="utf-8")
    source_sha256 = hashlib.sha256(source.encode("utf-8")).hexdigest()
    baseline = tuple(
        _pytest(repo_root, selector, None) for selector in _WITNESS_SELECTORS
    )
    if any(item.status != "survived" for item in baseline):
        details = "\n".join(
            f"{item.status}: {item.stdout_tail}\n{item.stderr_tail}"
            for item in baseline
        )
        raise RuntimeError(f"baseline witness failure\n{details}")
    results = tuple(_run_mutant(repo_root, source, mutant) for mutant in _MUTANTS)
    designated_kills = sum(item.designated_kill for item in results)
    infrastructure = sum(
        any(witness.status == "infrastructure_error" for witness in item.witnesses)
        for item in results
    )
    unique_kills = sum(item.uniquely_killed for item in results)
    return {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "authority": AUTHORITY,
        "kernel": str(KERNEL),
        "kernel_source_sha256": source_sha256,
        "baseline": {
            "status": "passed",
            "selectors": list(_WITNESS_SELECTORS),
        },
        "mutant_count": len(results),
        "designated_status_counts": {
            "killed": designated_kills,
            "survived": len(results) - designated_kills,
            "infrastructure_error": infrastructure,
        },
        "unique_kill_count": unique_kills,
        "unique_kill_status": (
            "measured" if unique_kills == len(results) else "partial"
        ),
        "manual_frontier_rows": [],
        "mutants": [_mutant_json(item) for item in results],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the observation-only FI receipt/coverage campaign."
    )
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)
    report = run_campaign()
    encoded = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(encoded + "\n", encoding="utf-8")
    counts = cast(dict[str, object], report["designated_status_counts"])
    print(
        f"schema={report['schema_id']}.v{report['schema_version']} "
        f"mutants={report['mutant_count']} "
        f"designated_killed={counts['killed']} "
        f"unique_kills={report['unique_kill_count']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
