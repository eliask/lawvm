"""Bounded runtime perturbation packet for the semantic effect-audit harness.

Pro 20a §9 cheapest discriminating falsifiers — not a sandbox, not completeness:

1. cold/warm parity for banked pure ``@lru_cache`` ``tree_ops._norm``;
2. ``PYTHONHASHSEED=0`` vs ``1`` subprocess smoke that semantic commitment
   helpers (``canonical_json_hash`` / ``detail_commitment``) agree.

Evidence only — does not grant replay/publication authority.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]

_HASH_SEED_PROBE = r"""
import json
from lawvm.core.promotion_chain_carriers.hashing import (
    canonical_json_hash,
    detail_commitment,
)

payload = {
    "b": 2,
    "a": [True, None, "x"],
    "nested": {"z": 1, "y": 0},
}
detail = {"b": 2, "a": "x", "nested": "z"}
print(
    json.dumps(
        {
            "canonical": canonical_json_hash(payload),
            "detail": detail_commitment("effect_audit_perturbation", detail),
        },
        sort_keys=True,
    )
)
"""


def test_norm_cold_warm_parity() -> None:
    """Banked pure finite-domain cache: cold and warm paths agree (PY-320)."""
    from lawvm.core.tree_ops import _norm

    _norm.cache_clear()
    cold = _norm("§ 12 a")
    warm = _norm("§ 12 a")
    assert cold == warm == _norm.__wrapped__("§ 12 a")
    info = _norm.cache_info()
    assert info.hits >= 1
    assert info.misses >= 1


def test_hash_seed_commitment_helpers_agree_across_subprocesses() -> None:
    """Semantic commitment helpers must not depend on PYTHONHASHSEED."""
    results: dict[str, dict[str, str]] = {}
    for seed in ("0", "1"):
        env = {**os.environ, "PYTHONHASHSEED": seed}
        # Drop PYTHONPATH pollution from the parent pytest process if present;
        # run with cwd=repo so the package resolves via the worktree.
        proc = subprocess.run(
            [sys.executable, "-c", _HASH_SEED_PROBE],
            cwd=_REPO_ROOT,
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )
        results[seed] = json.loads(proc.stdout)
    assert results["0"] == results["1"]
    assert results["0"]["canonical"].startswith("sha256:")
    assert results["1"]["detail"].startswith("sha256:")


class TestPerturbationShardOwnership:
    def test_wired_to_core_discipline_gates(self) -> None:
        from scripts.test_shard import SHARD_PATTERNS, TOOLING_SHARD_PATHS

        assert "test_semantic_effect_audit_perturbations.py" in SHARD_PATTERNS[
            "core_discipline_gates"
        ]
        assert (
            "tests/test_semantic_effect_audit_perturbations.py" in TOOLING_SHARD_PATHS
        )
