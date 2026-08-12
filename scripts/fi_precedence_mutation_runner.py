"""Observation-only FI same-moment precedence mutation campaign.

The campaign patches one exact source anchor in the typed timeline-selection
kernel, runs a real FI production-path witness and nearby ambiguity controls in
fresh pytest subprocesses, and records evidence only. It cannot authorize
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
KERNEL = Path("src/lawvm/core/timeline_selection.py")
SCHEMA_ID = "lawvm.fi.precedence_semantic_mutation_run"
SCHEMA_VERSION = 1
AUTHORITY = "observation_only"
MutationStatus = Literal["killed", "survived", "infrastructure_error"]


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


_PATCH_PRECEDENCE_REVERSAL = SourcePatch(
    rule_id="fi.semantic_mutant.precedence_reversal",
    anchor="""        max_sequence_by_source[source_statute] = max(
            max_sequence_by_source.get(source_statute, -1),
            version.operation_sequence,
        )""",
    replacement="""        max_sequence_by_source[source_statute] = min(
            max_sequence_by_source.get(source_statute, 1_000_000),
            version.operation_sequence,
        )""",
)
_MUTANT_ID = "fi_he_precedence_reversal"
_DESIGNATED_SELECTOR = (
    "tests/test_fi_precedence_mutation_witness.py::"
    "test_same_moment_source_sequence_selects_latest_version"
)
_WITNESS_SELECTORS = (
    _DESIGNATED_SELECTOR,
    "tests/test_timeline_selection_contracts.py::"
    "test_active_selection_withholds_equal_rank_expiry_disagreement",
    "tests/test_timeline_selection_contracts.py::"
    "test_active_selection_withholds_cross_source_same_moment_in_any_input_order",
    "tests/test_fi_temporal_pit_filter.py::"
    "test_select_active_version_ex_single_permanent_version_selected",
)


def _mutate(source: str) -> str:
    patched = _PATCH_PRECEDENCE_REVERSAL.apply(source)
    compile(patched, str(KERNEL), "exec")
    return patched


def _witness_json(result: WitnessResult) -> dict[str, object]:
    return {
        "selector": result.selector,
        "status": result.status,
        "exit_code": result.exit_code,
        "stdout_tail": (
            _tail(result.stdout_tail) if result.status != "survived" else ""
        ),
        "stderr_tail": (
            _tail(result.stderr_tail) if result.status != "survived" else ""
        ),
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


def run_campaign(repo_root: Path = REPO_ROOT) -> dict[str, object]:
    source = (repo_root / KERNEL).read_text(encoding="utf-8")
    source_sha256 = hashlib.sha256(source.encode("utf-8")).hexdigest()
    baseline = tuple(_pytest(repo_root, selector, None) for selector in _WITNESS_SELECTORS)
    if any(item.status != "survived" for item in baseline):
        details = "\n".join(
            f"{item.status}: {item.stdout_tail}\n{item.stderr_tail}"
            for item in baseline
        )
        raise RuntimeError(f"baseline witness failure\n{details}")

    try:
        patched = _mutate(source)
    except (MutationSpecificationError, SyntaxError) as exc:
        result = MutantResult(
            _MUTANT_ID,
            "select the earliest same-source operation sequence instead of the latest",
            _DESIGNATED_SELECTOR,
            None,
            (WitnessResult(_DESIGNATED_SELECTOR, "infrastructure_error", None, "", str(exc)),),
        )
    else:
        with tempfile.TemporaryDirectory(prefix="lawvm-fi-precedence-") as raw:
            temp_src = Path(raw) / "src"
            try:
                shutil.copytree(repo_root / "src", temp_src)
                target = temp_src / KERNEL.relative_to("src")
                target.write_text(patched, encoding="utf-8")
            except OSError as exc:
                result = MutantResult(
                    _MUTANT_ID,
                    "select the earliest same-source operation sequence instead of the latest",
                    _DESIGNATED_SELECTOR,
                    None,
                    (WitnessResult(_DESIGNATED_SELECTOR, "infrastructure_error", None, "", str(exc)),),
                )
            else:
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
                result = MutantResult(
                    _MUTANT_ID,
                    "select the earliest same-source operation sequence instead of the latest",
                    _DESIGNATED_SELECTOR,
                    hashlib.sha256(patched.encode("utf-8")).hexdigest(),
                    witnesses,
                )

    return {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "authority": AUTHORITY,
        "kernel": str(KERNEL),
        "kernel_source_sha256": source_sha256,
        "baseline": {"status": "passed", "selectors": list(_WITNESS_SELECTORS)},
        "mutant_count": 1,
        "designated_status_counts": {
            "killed": int(result.designated_status == "killed"),
            "survived": int(result.designated_status == "survived"),
            "infrastructure_error": int(result.designated_status == "infrastructure_error"),
        },
        "unique_kill_count": int(result.uniquely_killed),
        "unique_kill_status": "measured" if result.uniquely_killed else "partial",
        "manual_frontier_rows": ["fi_he_missing_receipt_or_coverage"],
        "mutants": [_mutant_json(result)],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the observation-only FI same-moment precedence campaign."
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
