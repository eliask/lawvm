#!/usr/bin/env python3
"""Maintained PY-402 ``python -O`` semantic smoke (LawVM Python enforcement §4.4).

Imports core semantic carriers and runs a bounded pytest packet under the
current interpreter. Invoke only as ``python -O`` (or with ``PYTHONOPTIMIZE>=1``)
so production ``assert`` statements are stripped; load-bearing production asserts
then surface as behavioral failures instead of silent success.

Non-authority: observation-only runtime qualification; does not grant replay or
publication authority.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path
from typing import cast

_REPO_ROOT = Path(__file__).resolve().parents[1]

# Bounded semantic packet established by the Python audit L7 probe (2026-08-13).
SEMANTIC_PACKET_TESTS: tuple[str, ...] = (
    "tests/test_ir_jsonable.py",
    "tests/test_diagnostic_records.py",
    "tests/test_temporal_resolution.py",
    "tests/test_source_lane.py",
)


class PythonOptimizeSmokeError(RuntimeError):
    """Raised when import or pytest smoke fails under optimized mode."""


def _ensure_repo_import_path(repo_root: Path) -> None:
    root_text = str(repo_root.resolve())
    if root_text not in sys.path:
        sys.path.insert(0, root_text)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise PythonOptimizeSmokeError(message)


def _require_optimized_mode() -> None:
    if __debug__:
        raise PythonOptimizeSmokeError(
            "PY-402 semantic smoke must run under python -O "
            "(__debug__ is still True)."
        )


def run_import_smoke() -> None:
    """Exercise core semantic carriers without pytest (assert-free checks)."""
    from lawvm.contracts import to_wire_jsonable
    from lawvm.core.diagnostic_records import (
        diagnostic_detail,
        validate_diagnostic_detail,
    )
    from lawvm.core.frozen_values import _jsonable_value
    from lawvm.core.ir import IRNode
    from lawvm.core.semantic_types import IRNodeKind
    from lawvm.core.source_lane import SourceLaneAttempt, SourceLaneSelectionEvidence
    from lawvm.core.temporal_resolution import (
        TEMPORAL_SOURCE_BACKED_OVERRIDE,
        TemporalResolutionEvidence,
    )

    detail = diagnostic_detail(rule_id="py402_smoke", phase="replay", blocking=False)
    _require(
        validate_diagnostic_detail(detail) == (),
        "diagnostic_detail smoke validation failed",
    )

    temporal_detail = TemporalResolutionEvidence(
        rule_id="py402_smoke_temporal",
        phase="lowering",
        reason="source metadata supplied the missing date",
        temporal_evidence_status=TEMPORAL_SOURCE_BACKED_OVERRIDE,
        effective_date="2025-01-02",
        source_locator="source://instrument",
        authority_layer="SOURCE_METADATA",
        detail={"effect_id": "e1"},
    ).to_diagnostic_detail()
    _require(
        validate_diagnostic_detail(temporal_detail) == (),
        "temporal_resolution diagnostic projection failed",
    )

    lane_detail = SourceLaneSelectionEvidence(
        rule_id="py402_smoke_lane",
        phase="acquisition",
        reason="selected lane",
        selected_lane="legacy",
        selected_locator="https://example.test/source.pdf",
        attempts=(
            SourceLaneAttempt(
                lane="legacy",
                locator="https://example.test/source.pdf",
                lane_attempt_status="valid",
                detail={"payload_digest": "abc"},
            ),
        ),
        detail={"source_id": "source-1"},
    ).to_diagnostic_detail()
    _require(
        lane_detail["selected_source_lane"] == "legacy",
        "source_lane diagnostic projection failed",
    )

    node = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        attrs={"meta": {"count": 2}},
        children=(IRNode(kind=IRNodeKind.CONTENT, text="hello"),),
    )
    encoded = to_wire_jsonable(node.to_jsonable_dict(), path="py402_smoke_ir")
    encoded_dict = cast(dict[str, object], encoded)
    attrs = cast(dict[str, object], encoded_dict["attrs"])
    meta = cast(dict[str, object], attrs["meta"])
    _require(meta["count"] == 2, "IR jsonable wire codec smoke failed")

    jsonable = _jsonable_value({"tags": frozenset({"b", "a"})}, path="py402_smoke")
    _require(jsonable == {"tags": ["a", "b"]}, "frozen/jsonable smoke failed")


def run_semantic_packet_pytest(repo_root: Path) -> None:
    cmd = [sys.executable]
    if not __debug__:
        cmd.append("-O")
    cmd.extend(
        [
            "-m",
            "pytest",
            "-p",
            "no:xdist",
            "-o",
            "addopts=",
            "--tb=short",
            "-q",
            *SEMANTIC_PACKET_TESTS,
        ]
    )
    result = subprocess.run(
        cmd,
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        combined = result.stdout + "\n" + result.stderr
        raise PythonOptimizeSmokeError(
            "PY-402 semantic packet pytest failed under optimized interpreter:\n"
            + combined
        )


def run_python_optimize_semantic_smoke(
    repo_root: Path,
    *,
    skip_pytest: bool = False,
) -> None:
    _require_optimized_mode()
    _ensure_repo_import_path(repo_root)
    run_import_smoke()
    if not skip_pytest:
        run_semantic_packet_pytest(repo_root)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=_REPO_ROOT,
        help="Repository root (default: parent of scripts/).",
    )
    parser.add_argument(
        "--import-only",
        action="store_true",
        help="Run import smoke only (skip bounded pytest packet).",
    )
    args = parser.parse_args(argv)
    try:
        run_python_optimize_semantic_smoke(
            args.root.resolve(),
            skip_pytest=args.import_only,
        )
    except PythonOptimizeSmokeError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
