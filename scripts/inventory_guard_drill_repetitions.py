#!/usr/bin/env python3
"""Inventory repeated FI guard-drill envelopes before any harness refactor.

This is a read-only AST census, not a guard registry and not a semantic
validator.  It answers the narrow A1 prerequisite: whether at least three
production-path drills share one phase-local envelope.  The per-op apply
drills are counted only when their function body calls the existing
``_drive_per_op_apply_gate`` helper.  Their bespoke factories and assertions
remain visible in the source and are deliberately not replaced by this tool.
"""
from __future__ import annotations

import argparse
import ast
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal, Sequence


_REPO_ROOT = Path(__file__).resolve().parents[1]
_DEFAULT_PATH = Path("tests/test_fi_guard_liveness.py")
SCHEMA = "lawvm.guard_drill_repetition_inventory.v1"
SEAM_HELPER = "_drive_per_op_apply_gate"
PHASE = "apply"
FAMILY = "per_op_apply_gate"

RecordStatus = Literal["measured", "parse_failure"]


@dataclass(frozen=True, slots=True)
class DrillEnvelope:
    """One drill that reaches the counted phase-local helper."""

    path: str
    function_name: str
    start_line: int
    phase: Literal["apply"]
    family: Literal["per_op_apply_gate"]
    seam_helper: str


@dataclass(frozen=True, slots=True)
class ParseFailure:
    path: str
    error_type: str
    message: str


@dataclass(frozen=True, slots=True)
class CensusReport:
    schema: str
    authority: Literal["observation_only"]
    status: RecordStatus
    source_path: str
    primary_phase: Literal["apply"]
    primary_family: Literal["per_op_apply_gate"]
    production_entrypoint: str
    seam_helper: str
    repetition_count: int
    minimum_repetitions_for_a1: int
    threshold_met: bool
    envelopes: tuple[DrillEnvelope, ...]
    parse_failures: tuple[ParseFailure, ...]
    stop_trigger: str

    def to_json(self) -> dict[str, object]:
        """Return a local JSON projection; this report grants no authority."""

        return asdict(self)


def _display_path(root: Path, path: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return str(path)


def _call_name(node: ast.Call) -> str | None:
    function = node.func
    if isinstance(function, ast.Name):
        return function.id
    if isinstance(function, ast.Attribute):
        return function.attr
    return None


def _envelopes(path: Path, source: str, *, display_path: str) -> tuple[DrillEnvelope, ...]:
    tree = ast.parse(source, filename=str(path))
    records: list[DrillEnvelope] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if not node.name.startswith("drill_"):
            continue
        if not any(
            isinstance(call, ast.Call) and _call_name(call) == SEAM_HELPER
            for call in ast.walk(node)
        ):
            continue
        records.append(
            DrillEnvelope(
                path=display_path,
                function_name=node.name,
                start_line=node.lineno,
                phase=PHASE,
                family=FAMILY,
                seam_helper=SEAM_HELPER,
            )
        )
    return tuple(sorted(records, key=lambda record: (record.start_line, record.function_name)))


def build_report(
    root: Path = _REPO_ROOT,
    *,
    source_path: Path = _DEFAULT_PATH,
) -> CensusReport:
    path = source_path if source_path.is_absolute() else root / source_path
    display_path = _display_path(root, path)
    try:
        source = path.read_text(encoding="utf-8")
        envelopes = _envelopes(path, source, display_path=display_path)
    except (OSError, UnicodeDecodeError, SyntaxError) as exc:
        failure = ParseFailure(
            path=display_path,
            error_type=type(exc).__name__,
            message=str(exc),
        )
        return CensusReport(
            schema=SCHEMA,
            authority="observation_only",
            status="parse_failure",
            source_path=display_path,
            primary_phase=PHASE,
            primary_family=FAMILY,
            production_entrypoint=(
                "lawvm.finland.apply_resolved_op._enforce_per_op_apply_authority"
            ),
            seam_helper=SEAM_HELPER,
            repetition_count=0,
            minimum_repetitions_for_a1=3,
            threshold_met=False,
            envelopes=(),
            parse_failures=(failure,),
            stop_trigger=(
                "source cannot be parsed; do not infer a repeated harness from "
                "an incomplete drill inventory"
            ),
        )

    count = len(envelopes)
    return CensusReport(
        schema=SCHEMA,
        authority="observation_only",
        status="measured",
        source_path=display_path,
        primary_phase=PHASE,
        primary_family=FAMILY,
        production_entrypoint=(
            "lawvm.finland.apply_resolved_op._enforce_per_op_apply_authority"
        ),
        seam_helper=SEAM_HELPER,
        repetition_count=count,
        minimum_repetitions_for_a1=3,
        threshold_met=count >= 3,
        envelopes=envelopes,
        parse_failures=(),
        stop_trigger=(
            "do not replace bespoke drill factories or negative assertions; "
            "stop if a generic driver would need legal ontology or would prove "
            "semantic correctness from synthetic reachability"
        ),
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=_DEFAULT_PATH)
    parser.add_argument("--json", action="store_true", help="emit JSON instead of a table")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    report = build_report(source_path=args.source)
    if args.json:
        print(json.dumps(report.to_json(), ensure_ascii=False, sort_keys=True))
    else:
        print(
            f"{report.source_path}: {report.repetition_count} "
            f"{report.primary_family} repetitions; threshold_met={report.threshold_met}"
        )
        for envelope in report.envelopes:
            print(f"  {envelope.function_name}:{envelope.start_line}")
        for failure in report.parse_failures:
            print(f"  {failure.error_type}: {failure.message}")
    return 0 if report.status == "measured" else 1


if __name__ == "__main__":  # pragma: no cover - CLI smoke is separate
    raise SystemExit(main())
