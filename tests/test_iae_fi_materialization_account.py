"""IAE MC-01/02/06 qualification for the FI materialization account.

This packet is deliberately scoped to the existing ``StageResult`` stage-account
projection consumed by the experimental certificate bundle.  It does not compare
the runtime value/evidence/authority planes, add a wire field, or grant reuse or
replay authority.
"""

from __future__ import annotations

import copy
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from lawvm.core.phase_result import Finding
from lawvm.core.stage_result import CoverageCertificate, Residual, StageResult
from lawvm.tools.certificate_bundle import (
    BundleSelfCheckError,
    _verify_materialization_stage_clean,
    _verify_stage_accounts,
    build_stage_account_row,
    stage_account_root,
    stage_residual_subroot,
)
from tests.corpus_pin_helpers import pinned_replay


_REPO_ROOT = Path(__file__).resolve().parents[1]
_SENTINEL = "IAE_MATERIALIZATION_ACCOUNT_JSON:"
_WORKER = (
    "import json, sys\n"
    "from lawvm.tools.certificate_bundle import build_stage_account_row\n"
    "from tests.corpus_pin_helpers import pinned_replay\n"
    "result = pinned_replay(sys.argv[1], quiet=True)\n"
    "stage = result.products.materialization_stage\n"
    "if stage is None: raise RuntimeError('materialization stage unavailable')\n"
    "row = build_stage_account_row('fi.timeline.materialization', stage)\n"
    f"print({_SENTINEL!r} + json.dumps(row, sort_keys=True, separators=(',', ':')))\n"
)


def _blocking_stage() -> StageResult[None]:
    return StageResult(
        value=None,
        residuals=(
            Residual(
                kind="typed_residual",
                reason="materialization_scope_unresolved",
                scope="chapter:1/section:1",
                source_unit_id="fi:source",
                text="unresolved materialization scope",
                blocking=True,
            ),
        ),
        coverage=CoverageCertificate(unit="addresses", total=1, residual=1),
    )


def _account_row() -> dict[str, Any]:
    stage = StageResult(
        value=None,
        residuals=(
            Residual(
                kind="typed_residual",
                reason="accounted_residual",
                scope="chapter:1/section:1",
                source_unit_id="fi:source",
                text="accounted residual",
                blocking=False,
            ),
        ),
        findings=(
            Finding(
                kind="PARSE.DUPLICATE_TARGET_OP",
                role="observation",
                stage="materialization",
                detail={"source": "synthetic"},
                blocking=False,
            ),
        ),
        coverage=CoverageCertificate(unit="addresses", total=2, owned=1, residual=1),
    )
    return build_stage_account_row("fi.timeline.materialization", stage)


def _worker_account(statute_id: str, seed: str) -> str:
    env = dict(os.environ)
    env["PYTHONHASHSEED"] = seed
    env.setdefault("LAWVM_CANONICAL_DATA_ROOT", str(_REPO_ROOT))
    process = subprocess.run(
        [sys.executable, "-c", _WORKER, statute_id],
        cwd=_REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert process.returncode == 0, (
        f"materialization account worker failed (seed={seed}):\n"
        f"stdout={process.stdout}\nstderr={process.stderr}"
    )
    lines = [line[len(_SENTINEL) :] for line in process.stdout.splitlines() if line.startswith(_SENTINEL)]
    assert len(lines) == 1, f"expected one account sentinel, got {lines!r}"
    return lines[0]


@pytest.mark.slow
def test_mc01_materialization_account_replay_and_hash_seed_parity() -> None:
    """The production materialization account is stable across runs and seeds."""

    first = pinned_replay("2020/87", quiet=True).products.materialization_stage
    second = pinned_replay("2020/87", quiet=True).products.materialization_stage
    assert first is not None and second is not None
    first_row = build_stage_account_row("fi.timeline.materialization", first)
    second_row = build_stage_account_row("fi.timeline.materialization", second)
    assert first_row == second_row

    # Two explicit seeds make the cross-process qualification stronger than the
    # ordinary randomized-child determinism gate while retaining ordered rows.
    assert _worker_account("2020/87", "1") == _worker_account("2020/87", "2")


@pytest.mark.parametrize("component", ("residual_rows", "finding_rows", "coverage_row"))
def test_mc02_each_governed_account_component_mutation_is_detected(component: str) -> None:
    """A changed governed component cannot pass with its old committed subroot."""

    original = _account_row()
    mutated = copy.deepcopy(original)
    if component == "residual_rows":
        mutated[component].append({"kind": "typed_residual", "blocking": False})
    elif component == "finding_rows":
        mutated[component].append({"diagnostic_code": "MUTATED", "blocking": False})
    else:
        mutated[component]["owned"] += 1

    assert stage_account_root(mutated) == stage_account_root(original)
    with pytest.raises(BundleSelfCheckError, match="does not recompute"):
        _verify_stage_accounts([mutated])


def test_mc02_stage_identity_mutation_is_detected() -> None:
    original = _account_row()
    mutated = copy.deepcopy(original)
    mutated["stage"] = "fi.other.stage"
    with pytest.raises(BundleSelfCheckError, match="stage_account_root"):
        _verify_stage_accounts([mutated])


def test_mc06_irrelevant_and_duplicate_context_cannot_neutralize_blocking_residual() -> None:
    """Extra account context cannot make a degraded materialization clean."""

    row = build_stage_account_row("fi.timeline.materialization", _blocking_stage())
    blocking_row = copy.deepcopy(row["residual_rows"][0])
    row["residual_rows"].append(blocking_row)
    row["residual_subroot"] = stage_residual_subroot(row["residual_rows"])
    row["irrelevant_context"] = {
        "evidence": {"source": "unrelated"},
        "authority": "effect_execution_authorization",
    }
    row["stage_account_root"] = stage_account_root(row)

    # Duplicate residual rows are set-canonicalized by the existing projection;
    # the blocking residual remains visible to the clean-claim consumer.
    _verify_stage_accounts([row])
    with pytest.raises(BundleSelfCheckError, match="blocking materialization residual"):
        _verify_materialization_stage_clean([row])


def test_mc06_unrelated_context_does_not_change_clean_account_root() -> None:
    original = _account_row()
    with_context = copy.deepcopy(original)
    with_context["irrelevant_context"] = {"authority": "effect_execution_authorization"}
    assert stage_account_root(with_context) == stage_account_root(original)


__all__ = []
