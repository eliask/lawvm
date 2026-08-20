"""PY-402 maintained ``python -O`` semantic smoke gate.

Enforcement: ``notes/LAWVM_PYTHON_ENFORCEMENT_SPEC.md`` §4.4,
``notes/LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md`` §PY-402.
Runner: ``scripts/python_optimize_semantic_smoke.py``.

Spawns a subprocess under ``python -O`` so production ``assert`` statements are
stripped; load-bearing production asserts surface as smoke failures instead of
silent divergence. Does not prove full semantic correctness or complete PY-402
static inventory coverage.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from scripts.python_optimize_semantic_smoke import (
    SEMANTIC_PACKET_TESTS,
    PythonOptimizeSmokeError,
    run_python_optimize_semantic_smoke,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SMOKE_SCRIPT = _REPO_ROOT / "scripts/python_optimize_semantic_smoke.py"


class TestPythonOptimizeSemanticSmokeGate:
    def test_semantic_packet_tests_are_bounded(self) -> None:
        assert len(SEMANTIC_PACKET_TESTS) == 4
        assert all(path.startswith("tests/test_") for path in SEMANTIC_PACKET_TESTS)

    def test_python_o_subprocess_smoke_passes(self) -> None:
        result = subprocess.run(
            [sys.executable, "-O", str(_SMOKE_SCRIPT)],
            cwd=str(_REPO_ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            combined = result.stdout + "\n" + result.stderr
            pytest.fail(
                "PY-402 python -O semantic smoke subprocess failed "
                f"(exit={result.returncode}):\n{combined}"
            )

    def test_unoptimized_invocation_fails_closed(self) -> None:
        with pytest.raises(PythonOptimizeSmokeError, match="python -O"):
            run_python_optimize_semantic_smoke(_REPO_ROOT, skip_pytest=True)


class TestPythonOptimizeSemanticSmokeShardOwnership:
    def test_wired_to_core_discipline_gates(self) -> None:
        from scripts.test_shard import SHARD_PATTERNS, TOOLING_SHARD_PATHS

        assert "scripts/python_optimize_semantic_smoke.py" in TOOLING_SHARD_PATHS
        assert "core_discipline_gates" in TOOLING_SHARD_PATHS[
            "scripts/python_optimize_semantic_smoke.py"
        ]
        assert "tests/test_python_optimize_semantic_smoke.py" in TOOLING_SHARD_PATHS
        assert "core_discipline_gates" in TOOLING_SHARD_PATHS[
            "tests/test_python_optimize_semantic_smoke.py"
        ]
        assert "test_python_optimize_semantic_smoke.py" in SHARD_PATTERNS[
            "core_discipline_gates"
        ]
