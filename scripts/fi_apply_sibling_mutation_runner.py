"""Observation-only apply-side sibling-preservation mutation runner.

This is the bounded follow-up campaign for the FI E2 ``sibling_drop`` frontier.
It patches one exact source anchor in a disposable copy of the structural apply
kernel, then runs the real apply witnesses in fresh pytest subprocesses. The
campaign emits evidence only; it cannot authorize replay or alter the checked
out source tree.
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
    _tail,
    _pytest,
)


REPO_ROOT = Path(__file__).resolve().parents[1]
KERNEL = Path("src/lawvm/finland/apply_structure_ops.py")
SCHEMA_ID = "lawvm.fi.apply_semantic_mutation_run"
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
    def designated_kill(self) -> bool:
        return any(
            item.selector == self.designated_selector and item.status == "killed"
            for item in self.witnesses
        )

    @property
    def designated_status(self) -> MutationStatus:
        for item in self.witnesses:
            if item.selector == self.designated_selector:
                return item.status
        return "infrastructure_error"

    @property
    def uniquely_killed(self) -> bool:
        return self.designated_kill and len(self.killed_by) == 1


_PATCH_SIBLING_DROP = SourcePatch(
    rule_id="fi.semantic_mutant.apply_sibling_drop",
    anchor="    candidate_children.extend(live_subsections[len(candidate_subsections):])",
    replacement="    candidate_children.extend(())",
)
_MUTANT_ID = "fi_apply_sibling_drop"
_DESIGNATED_SELECTOR = (
    "tests/test_fi_apply.py::"
    "test_apply_whole_section_replace_preserves_unstated_live_subsection_tail"
)
_WITNESS_SELECTORS = (
    _DESIGNATED_SELECTOR,
    "tests/test_fi_apply.py::test_apply_whole_section_op_clean_replace_stays_quiet",
    "tests/test_fi_apply.py::test_apply_whole_section_op_witnesses_suspicious_partial_replace_decline",
    "tests/test_fi_apply.py::test_apply_whole_section_replace_relabels_fragmentary_subsections_from_slot_targets",
)


def _mutate(source: str) -> str:
    patched = _PATCH_SIBLING_DROP.apply(source)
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
            "drop an unstated live subsection tail during sparse section replace",
            _DESIGNATED_SELECTOR,
            None,
            (WitnessResult(_DESIGNATED_SELECTOR, "infrastructure_error", None, "", str(exc)),),
        )
    else:
        with tempfile.TemporaryDirectory(prefix="lawvm-fi-apply-sibling-") as raw:
            temp_src = Path(raw) / "src"
            try:
                shutil.copytree(repo_root / "src", temp_src)
                target = temp_src / KERNEL.relative_to("src")
                target.write_text(patched, encoding="utf-8")
            except OSError as exc:
                result = MutantResult(
                    _MUTANT_ID,
                    "drop an unstated live subsection tail during sparse section replace",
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
                    "drop an unstated live subsection tail during sparse section replace",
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
        "manual_frontier_rows": [
            "fi_apply_precedence_reversal",
            "fi_apply_receipt_or_coverage_omission",
        ],
        "mutants": [_mutant_json(result)],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the observation-only FI apply sibling-drop campaign."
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
