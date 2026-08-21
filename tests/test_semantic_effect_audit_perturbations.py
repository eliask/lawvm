"""Bounded runtime perturbation packet for the semantic effect-audit harness.

Pro 20a §9 cheapest discriminating falsifiers — not a sandbox, not completeness:

1. cold/warm parity for banked pure ``@lru_cache`` ``tree_ops._norm``;
2. subprocess isolation packet
   (``scripts/semantic_effect_subprocess_runner.py``):
   ``PYTHONHASHSEED=0`` vs ``1`` vs ``python -O`` parity for commitment helpers
   + ``_norm``, with detect-only ``sys.audit`` observation during invocation
   and a *minimal* forbid set (socket / os.system / subprocess.Popen).

Full Pro 20a forbid list (closed open/import sets, chdir, observer-failure
injection, env/time/random patches) remains BLOCKED follow-up.

Evidence only — does not grant replay/publication authority.
"""

from __future__ import annotations

from pathlib import Path

from scripts.semantic_effect_subprocess_runner import (
    MINIMAL_FORBIDDEN_DURING_INVOCATION,
    assert_subprocess_parity_packet,
    run_probe_subprocess,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]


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


def test_subprocess_parity_hashseed_and_optimize() -> None:
    """Pure semantic probe agrees across hash seeds and ``python -O``."""
    report = assert_subprocess_parity_packet(
        _REPO_ROOT,
        observe_audit=True,
        include_optimize=True,
    )
    assert report.payloads_agree
    assert report.forbidden_hits_total == 0
    assert len(report.probes) == 3
    payloads = [probe.payload for probe in report.probes]
    assert all(
        str(payload.get("canonical", "")).startswith("sha256:") for payload in payloads
    )
    assert all(
        str(payload.get("detail", "")).startswith("sha256:") for payload in payloads
    )
    assert all(payload.get("norm") == payloads[0].get("norm") for payload in payloads)
    # -O flips __debug__; hash-seed lanes keep it True under ordinary pytest.
    optimize_probe = next(probe for probe in report.probes if probe.optimize)
    assert optimize_probe.payload.get("debug") is False
    hash_probe = next(probe for probe in report.probes if probe.hash_seed == "0")
    assert hash_probe.payload.get("debug") is True
    assert "full_forbid_list_blocked_followup" in report.nonclaims


def test_subprocess_audit_observer_detect_only_records_invocation_phase() -> None:
    """Audit hook is detect-only: records observed kinds; minimal forbid stays empty."""
    probe = run_probe_subprocess(
        _REPO_ROOT,
        label="audit-observe",
        hash_seed="0",
        optimize=False,
        observe_audit=True,
    )
    assert probe.returncode == 0, probe.stderr
    assert probe.forbidden_hits == ()
    # Invocation may legitimately emit zero observed events for a pure call;
    # the ledger must still be a tuple (never None) and must not claim sandboxing.
    assert isinstance(probe.audit_events, tuple)
    for event in probe.audit_events:
        assert event.event not in MINIMAL_FORBIDDEN_DURING_INVOCATION


class TestPerturbationShardOwnership:
    def test_wired_to_core_discipline_gates(self) -> None:
        from scripts.test_shard import SHARD_PATTERNS, TOOLING_SHARD_PATHS

        assert "test_semantic_effect_audit_perturbations.py" in SHARD_PATTERNS[
            "core_discipline_gates"
        ]
        assert (
            "tests/test_semantic_effect_audit_perturbations.py" in TOOLING_SHARD_PATHS
        )
        assert (
            "scripts/semantic_effect_subprocess_runner.py" in TOOLING_SHARD_PATHS
        )
        assert "core_discipline_gates" in TOOLING_SHARD_PATHS[
            "scripts/semantic_effect_subprocess_runner.py"
        ]
