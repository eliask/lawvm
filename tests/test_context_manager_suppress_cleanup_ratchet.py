"""Context-manager suppress/cleanup curtain (PY-401 / PY-404 / Packet1 #8).

Scanner: ``scripts/inventory_context_manager_suppress_cleanup.py``.
Baseline: ``tests/data/context_manager_suppress_cleanup_baseline.json``.

Hard-zero: ``contextlib.suppress``, ``ExitStack``, truthy ``__exit__`` returns,
unowned suppress-via-``@contextmanager``, finally control flow, finally
raise-without-cause. Shrink-only bank: mechanical resource CMs + owned
``named_swallow``.
"""

import argparse
import functools
import json
from pathlib import Path

import pytest

from scripts.inventory_context_manager_suppress_cleanup import (
    CmSuppressCleanupCurtainError,
    CmSuppressHit,
    bankable_site_keys,
    baseline_payload,
    evaluate_against_baseline,
    hard_zero_hits,
    hard_zero_residuals,
    load_baseline,
    scan_source,
    scan_tree,
)

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_context_manager_suppress_cleanup_ratchet")

_REPO_ROOT = Path(__file__).resolve().parents[1]


@functools.cache
def _cached_scan_tree():
    return scan_tree(_REPO_ROOT)
_BASELINE_PATH = _REPO_ROOT / "tests/data/context_manager_suppress_cleanup_baseline.json"


class TestCmSuppressCleanupCurtain:
    def test_no_hard_zero_residuals(self) -> None:
        _hits, residuals = _cached_scan_tree()
        hard = hard_zero_residuals(residuals)
        assert hard == [], (
            "Hard-zero residuals must be empty. Found:\n"
            + "\n".join(f"  {r.kind} {r.path} {r.detail}" for r in hard)
        )

    def test_no_hard_zero_hits(self) -> None:
        hits, _residuals = _cached_scan_tree()
        hard = hard_zero_hits(hits)
        assert hard == [], (
            "Hard-zero CM suppress/cleanup sites:\n"
            + "\n".join(f"  {h.path}:{h.line} {h.kind} {h.label}" for h in hard)
        )

    def test_gate_clear_against_baseline(self) -> None:
        assert _BASELINE_PATH.exists(), (
            f"Missing {_BASELINE_PATH}; generate with "
            "`uv run python scripts/inventory_context_manager_suppress_cleanup.py "
            "--update-baseline`."
        )
        hits, residuals = _cached_scan_tree()
        baseline = load_baseline(_BASELINE_PATH)
        evaluate_against_baseline(hits, residuals, baseline)
        assert len(bankable_site_keys(hits)) >= 1

    def test_baseline_only_shrinks(self) -> None:
        hits, _residuals = _cached_scan_tree()
        baseline = load_baseline(_BASELINE_PATH)
        current = set(bankable_site_keys(hits))
        banked_raw = baseline.get("banked_sites", [])
        assert isinstance(banked_raw, list)
        banked = {str(item) for item in banked_raw}
        stale = sorted(banked - current)
        assert stale == [], (
            "Baseline lists paid-down CM sites — shrink it:\n  "
            + "\n  ".join(stale)
        )

    def test_named_swallow_is_owned_suppress(self) -> None:
        hits, _ = _cached_scan_tree()
        owned = [
            h
            for h in hits
            if h.kind == "cm_contextmanager_suppress_owned" and h.label == "named_swallow"
        ]
        assert len(owned) == 1

    def test_new_unbanked_mechanical_cm_fails(self) -> None:
        hits = [
            CmSuppressHit(
                path="src/lawvm/core/example.py",
                module="lawvm.core.example",
                line=1,
                kind="cm_contextmanager_mechanical",
                label="_fresh",
            )
        ]
        with pytest.raises(CmSuppressCleanupCurtainError, match="New unbanked"):
            evaluate_against_baseline(hits, [], {"banked_sites": []})

    def test_second_same_named_site_in_one_file_is_new(self) -> None:
        """Line-free keys compare as multisets: one banked key covers one site."""
        hits = [
            CmSuppressHit(
                path="src/lawvm/core/example.py",
                module="lawvm.core.example",
                line=line,
                kind="cm_contextmanager_mechanical",
                label="scope",
            )
            for line in (10, 40)
        ]
        key = "src/lawvm/core/example.py:cm_contextmanager_mechanical:scope"
        banked_once: dict[str, object] = {"banked_sites": [key]}
        banked_twice: dict[str, object] = {"banked_sites": [key, key]}
        with pytest.raises(CmSuppressCleanupCurtainError, match="New unbanked"):
            evaluate_against_baseline(hits, [], banked_once)
        evaluate_against_baseline(hits, [], banked_twice)

    def test_contextlib_suppress_is_hard_zero(self) -> None:
        src = (
            "import contextlib\n"
            "with contextlib.suppress(ValueError):\n"
            "    x = 1\n"
        )
        hits, residual = scan_source(
            rel_path="synthetic.py", module="synthetic", text=src
        )
        assert residual is None
        assert any(h.kind == "cm_contextlib_suppress" for h in hits)
        with pytest.raises(CmSuppressCleanupCurtainError, match="Hard-zero"):
            evaluate_against_baseline(hits, [], {"banked_sites": []})

    def test_exit_stack_is_hard_zero(self) -> None:
        src = (
            "from contextlib import ExitStack\n"
            "with ExitStack() as stack:\n"
            "    pass\n"
        )
        hits, residual = scan_source(
            rel_path="synthetic.py", module="synthetic", text=src
        )
        assert residual is None
        assert any(h.kind == "cm_exit_stack" for h in hits)

    def test_truthy_exit_return_is_hard_zero(self) -> None:
        src = (
            "class Sess:\n"
            "    def __enter__(self):\n"
            "        return self\n"
            "    def __exit__(self, *exc):\n"
            "        return True\n"
        )
        hits, residual = scan_source(
            rel_path="synthetic.py", module="synthetic", text=src
        )
        assert residual is None
        assert any(h.kind == "cm_exit_suppress_return" for h in hits)

    def test_false_exit_return_is_not_suppress(self) -> None:
        src = (
            "class Sess:\n"
            "    def __exit__(self, *exc):\n"
            "        return False\n"
        )
        hits, residual = scan_source(
            rel_path="synthetic.py", module="synthetic", text=src
        )
        assert residual is None
        assert not any(h.kind == "cm_exit_suppress_return" for h in hits)

    def test_unowned_suppress_cm_is_hard_zero(self) -> None:
        src = (
            "from contextlib import contextmanager\n"
            "@contextmanager\n"
            "def quiet():\n"
            "    try:\n"
            "        yield\n"
            "    except Exception:\n"
            "        pass\n"
        )
        hits, residual = scan_source(
            rel_path="synthetic.py", module="synthetic", text=src
        )
        assert residual is None
        assert any(h.kind == "cm_contextmanager_suppress_unowned" for h in hits)

    def test_finally_return_is_hard_zero(self) -> None:
        src = "def f():\n    try:\n        return 1\n    finally:\n        return 2\n"
        hits, residual = scan_source(
            rel_path="synthetic.py", module="synthetic", text=src
        )
        assert residual is None
        assert any(h.kind == "cm_finally_control_flow" for h in hits)

    def test_finally_raise_without_cause_is_hard_zero(self) -> None:
        src = (
            "def f():\n"
            "    try:\n"
            "        raise ValueError('primary')\n"
            "    finally:\n"
            "        raise RuntimeError('cleanup')\n"
        )
        hits, residual = scan_source(
            rel_path="synthetic.py", module="synthetic", text=src
        )
        assert residual is None
        assert any(h.kind == "cm_finally_raise_replaces" for h in hits)

    def test_finally_raise_from_cause_is_not_replace_flag(self) -> None:
        src = (
            "def f():\n"
            "    try:\n"
            "        raise ValueError('primary')\n"
            "    finally:\n"
            "        try:\n"
            "            cleanup()\n"
            "        except Exception as cleanup_exc:\n"
            "            raise RuntimeError('cleanup') from cleanup_exc\n"
        )
        hits, residual = scan_source(
            rel_path="synthetic.py", module="synthetic", text=src
        )
        assert residual is None
        # Nested except raise-from is outside finally's direct raise-without-cause
        # on the primary path; the finally body's raise has a cause → not flagged.
        assert not any(h.kind == "cm_finally_raise_replaces" for h in hits)

    def test_wired_to_core_discipline_gates(self) -> None:
        from scripts.test_shard import SHARD_PATTERNS, TOOLING_SHARD_PATHS

        assert "test_context_manager_suppress_cleanup_ratchet.py" in SHARD_PATTERNS[
            "core_discipline_gates"
        ]
        assert "core_discipline_gates" in TOOLING_SHARD_PATHS[
            "scripts/inventory_context_manager_suppress_cleanup.py"
        ]
        assert "core_discipline_gates" in TOOLING_SHARD_PATHS[
            "tests/data/context_manager_suppress_cleanup_baseline.json"
        ]
        assert "core_discipline_gates" in TOOLING_SHARD_PATHS[
            "tests/test_context_manager_suppress_cleanup_ratchet.py"
        ]


def _update_baseline() -> None:
    hits, _residuals = _cached_scan_tree()
    from scripts.inventory_context_manager_suppress_cleanup import _default_site_notes

    payload = baseline_payload(hits, site_notes=_default_site_notes(hits))
    _BASELINE_PATH.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"Wrote {len(bankable_site_keys(hits))} sites to {_BASELINE_PATH}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--update-baseline", action="store_true")
    args = parser.parse_args()
    if args.update_baseline:
        _update_baseline()
    else:
        raise SystemExit("pass --update-baseline")
