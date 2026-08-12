"""Observation-only mutation campaign for the FI per-op apply guards.

Each named mutant suppresses one typed closure finding in a disposable source
copy. The real guard drills run against that copy; the saved result is evidence
only and can never authorize replay or alter the checked-out source tree.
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
KERNEL = Path("src/lawvm/finland/apply_op_closure_sweeps.py")
SCHEMA_ID = "lawvm.fi.apply_guard_semantic_mutation_run"
SCHEMA_VERSION = 1
AUTHORITY = "observation_only"
MutationStatus = Literal["killed", "survived", "infrastructure_error"]


@dataclass(frozen=True, slots=True)
class GuardMutant:
    mutant_id: str
    meaning: str
    designated_selector: str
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
        return tuple(item.selector for item in self.witnesses if item.status == "killed")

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


_GRANULARITY_SELECTOR = (
    "tests/test_fi_apply_guard_mutation_witness.py::"
    "test_granularity_guard_witness"
)
_PAYLOAD_SELECTOR = (
    "tests/test_fi_apply_guard_mutation_witness.py::"
    "test_payload_smuggling_guard_witness"
)
_MIGRATION_SELECTOR = (
    "tests/test_fi_apply_guard_mutation_witness.py::"
    "test_unstated_migration_guard_witness"
)
_WITNESS_SELECTORS = (_GRANULARITY_SELECTOR, _PAYLOAD_SELECTOR, _MIGRATION_SELECTOR)

_MUTANTS = (
    GuardMutant(
        mutant_id="fi_apply_granularity_guard_suppression",
        meaning="suppress the strict granularity-escalation finding",
        designated_selector=_GRANULARITY_SELECTOR,
        patch=SourcePatch(
            rule_id="fi.semantic_mutant.apply_granularity_guard_suppression",
            anchor="    if not _op_declares_descendant_granularity(rop):",
            replacement="    if True:",
        ),
    ),
    GuardMutant(
        mutant_id="fi_apply_payload_smuggling_guard_suppression",
        meaning="suppress the parent-container payload-smuggling finding",
        designated_selector=_PAYLOAD_SELECTOR,
        patch=SourcePatch(
            rule_id="fi.semantic_mutant.apply_payload_smuggling_guard_suppression",
            anchor="    if not declared_descendant:",
            replacement="    if True:",
        ),
    ),
    GuardMutant(
        mutant_id="fi_apply_unstated_migration_guard_suppression",
        meaning="suppress the unbacked nominal-to-resolved address migration finding",
        designated_selector=_MIGRATION_SELECTOR,
        patch=SourcePatch(
            rule_id="fi.semantic_mutant.apply_unstated_migration_guard_suppression",
            anchor="    if _migration_backs_delta(rop, migration_ledger):",
            replacement="    if True:",
        ),
    ),
)


def _mutate(source: str, mutant: GuardMutant) -> str:
    patched = mutant.patch.apply(source)
    compile(patched, str(KERNEL), "exec")
    return patched


def _witness_json(result: WitnessResult) -> dict[str, object]:
    return {
        "selector": result.selector,
        "status": result.status,
        "exit_code": result.exit_code,
        "stdout_tail": _tail(result.stdout_tail) if result.status != "survived" else "",
        "stderr_tail": _tail(result.stderr_tail) if result.status != "survived" else "",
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


def _run_mutant(repo_root: Path, source: str, mutant: GuardMutant) -> MutantResult:
    try:
        patched = _mutate(source, mutant)
    except (MutationSpecificationError, SyntaxError) as exc:
        return MutantResult(
            mutant.mutant_id,
            mutant.meaning,
            mutant.designated_selector,
            None,
            (WitnessResult(mutant.designated_selector, "infrastructure_error", None, "", str(exc)),),
        )
    with tempfile.TemporaryDirectory(prefix=f"lawvm-fi-apply-guards-{mutant.mutant_id}-") as raw:
        temp_src = Path(raw) / "src"
        try:
            shutil.copytree(repo_root / "src", temp_src)
            target = temp_src / KERNEL.relative_to("src")
            target.write_text(patched, encoding="utf-8")
        except OSError as exc:
            return MutantResult(
                mutant.mutant_id,
                mutant.meaning,
                mutant.designated_selector,
                None,
                (WitnessResult(mutant.designated_selector, "infrastructure_error", None, "", str(exc)),),
            )
        witnesses = tuple(
            WitnessResult(selector, process.status, process.exit_code, process.stdout_tail, process.stderr_tail)
            for selector in _WITNESS_SELECTORS
            for process in (_pytest(repo_root, selector, temp_src),)
        )
        return MutantResult(
            mutant.mutant_id,
            mutant.meaning,
            mutant.designated_selector,
            hashlib.sha256(patched.encode("utf-8")).hexdigest(),
            witnesses,
        )


def run_campaign(repo_root: Path = REPO_ROOT) -> dict[str, object]:
    source = (repo_root / KERNEL).read_text(encoding="utf-8")
    source_sha256 = hashlib.sha256(source.encode("utf-8")).hexdigest()
    baseline = tuple(_pytest(repo_root, selector, None) for selector in _WITNESS_SELECTORS)
    if any(item.status != "survived" for item in baseline):
        details = "\n".join(f"{item.status}: {item.stdout_tail}\n{item.stderr_tail}" for item in baseline)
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
        "baseline": {"status": "passed", "selectors": list(_WITNESS_SELECTORS)},
        "mutant_count": len(results),
        "designated_status_counts": {
            "killed": designated_kills,
            "survived": len(results) - designated_kills,
            "infrastructure_error": infrastructure,
        },
        "unique_kill_count": unique_kills,
        "unique_kill_status": "measured" if unique_kills == len(results) else "partial",
        "manual_frontier_rows": [],
        "mutants": [_mutant_json(item) for item in results],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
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
