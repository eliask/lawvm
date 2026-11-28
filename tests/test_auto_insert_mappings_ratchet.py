"""Auto-insert mapping curtain (atlas O-05 / TASK-323 DETECTOR).

Scanner: ``scripts/inventory_auto_insert_mappings.py``.
Baseline: ``tests/data/auto_insert_mappings_baseline.json``.

Hard-zero ``ChainMap`` on the semantic cone (core+substrate). Shrink-only bank
for retained ``defaultdict`` / ``Counter`` field/return escapes. Phase-local
constructors stay observation-only (cnf/filter accounting sanctioned).

Runtime falsifier: raw defaultdict publish auto-inserts a population member;
``freeze_mapping`` copy-on-freeze blocks the escape.
"""

import subprocess
import sys
from collections import defaultdict
from functools import cache
from pathlib import Path
from typing import Any, cast

import pytest

from lawvm.core.frozen_values import FrozenDict, freeze_mapping
from scripts.inventory_auto_insert_mappings import (
    AutoInsertCurtainError,
    evaluate_against_baseline,
    evaluate_hard_zero,
    hard_zero_hits,
    hard_zero_residuals,
    load_baseline,
    phase_local_hits,
    retained_hits,
    retained_site_keys,
    scan_source,
    scan_tree,
)

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_auto_insert_mappings_ratchet")

_REPO_ROOT = Path(__file__).resolve().parents[1]


@cache
def _scan_repo():
    """Scan the tree once per test module."""
    return scan_tree(repo_root=_REPO_ROOT)
_BASELINE_PATH = _REPO_ROOT / "tests/data/auto_insert_mappings_baseline.json"


class TestAutoInsertCurtain:
    def test_no_hard_zero_residuals(self) -> None:
        _hits, residuals = _scan_repo()
        hard = hard_zero_residuals(residuals)
        assert hard == [], (
            "Hard-zero residuals must be empty. Found:\n"
            + "\n".join(f"  {r.kind} {r.path} {r.detail}" for r in hard)
        )

    def test_chainmap_semantic_cone_hard_zero(self) -> None:
        hits, residuals = _scan_repo()
        assert hard_zero_hits(hits) == [], (
            "ChainMap must stay hard-zero on core+substrate:\n"
            + "\n".join(f"  {h.site_key}" for h in hard_zero_hits(hits))
        )
        evaluate_hard_zero(hits, residuals)

    def test_gate_clear_against_baseline(self) -> None:
        assert _BASELINE_PATH.exists(), (
            f"Missing {_BASELINE_PATH}; generate with "
            "`uv run python scripts/inventory_auto_insert_mappings.py "
            "--update-baseline`."
        )
        hits, residuals = _scan_repo()
        baseline = load_baseline(_BASELINE_PATH)
        evaluate_against_baseline(hits, residuals, baseline)
        assert retained_hits(hits) == [], "no retained sites are banked"
        assert phase_local_hits(hits), "expected phase-local Counter/defaultdict"

    def test_baseline_only_shrinks(self) -> None:
        hits, _residuals = _scan_repo()
        baseline = load_baseline(_BASELINE_PATH)
        current = set(retained_site_keys(hits))
        banked_raw = baseline.get("banked_retained_sites", [])
        assert isinstance(banked_raw, list)
        banked = {str(item) for item in banked_raw}
        stale = sorted(banked - current)
        assert stale == [], (
            "Baseline lists paid-down retained sites — shrink it:\n  "
            + "\n  ".join(stale)
        )

    def test_check_cli_exits_zero(self) -> None:
        proc = subprocess.run(
            [
                sys.executable,
                str(_REPO_ROOT / "scripts/inventory_auto_insert_mappings.py"),
                "--check",
            ],
            cwd=_REPO_ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert "OK auto_insert_mappings" in proc.stdout


class TestAutoInsertSyntheticAst:
    def test_chainmap_import_is_hard_zero(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text="from collections import ChainMap\n",
        )
        assert residual is None
        assert hard_zero_hits(hits)
        with pytest.raises(AutoInsertCurtainError, match="Hard-zero"):
            evaluate_hard_zero(hits, [])

    def test_chainmap_constructor_is_hard_zero(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=(
                "from collections import ChainMap\n"
                "def merge(a, b):\n"
                "    return ChainMap(a, b)\n"
            ),
        )
        assert residual is None
        assert any(h.kind == "constructor" for h in hard_zero_hits(hits))

    def test_local_counter_is_phase_local(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=(
                "from collections import Counter\n"
                "def tally(xs: list[str]) -> list[tuple[str, int]]:\n"
                "    counts: Counter[str] = Counter()\n"
                "    for x in xs:\n"
                "        counts[x] += 1\n"
                "    return sorted(counts.items())\n"
            ),
        )
        assert residual is None
        assert retained_hits(hits) == []
        assert hard_zero_hits(hits) == []
        assert phase_local_hits(hits)

    def test_dataclass_counter_field_is_retained(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=(
                "from collections import Counter\n"
                "from dataclasses import dataclass, field\n"
                "@dataclass\n"
                "class Bag:\n"
                "    counts: Counter = field(default_factory=Counter)\n"
            ),
        )
        assert residual is None
        retained = retained_hits(hits)
        assert retained
        assert all(h.mechanism == "Counter" for h in retained)
        with pytest.raises(AutoInsertCurtainError, match="New unbanked"):
            evaluate_against_baseline(hits, [], {"banked_retained_sites": []})

    def test_self_assign_defaultdict_is_retained(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=(
                "from collections import defaultdict\n"
                "class Acc:\n"
                "    def __init__(self) -> None:\n"
                "        self.bucket = defaultdict(list)\n"
            ),
        )
        assert residual is None
        assert any(h.disposition == "retained" for h in hits)

    def test_return_raw_defaultdict_is_retained(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=(
                "from collections import defaultdict\n"
                "def open_bag():\n"
                "    return defaultdict(list)\n"
            ),
        )
        assert residual is None
        assert any(
            h.disposition == "retained" and h.detail == "return_raw_constructor"
            for h in hits
        )


class TestAutoInsertRuntimeFalsifier:
    def test_raw_defaultdict_publish_auto_inserts_member(self) -> None:
        """Missing-key lookup invents a population member on a published alias."""
        published: defaultdict[str, list[str]] = defaultdict(list)
        published["a"].append("witness")
        assert "missing" not in published
        _ = published["missing"]  # auto-insert without owned residual
        assert "missing" in published
        assert published["missing"] == []

    def test_freeze_mapping_copy_on_freeze_blocks_auto_insert_escape(self) -> None:
        raw: defaultdict[str, list[str]] = defaultdict(list)
        raw["a"].append("witness")
        frozen = freeze_mapping(cast(Any, raw))
        assert type(frozen) is FrozenDict
        assert "a" in frozen
        assert "missing" not in frozen
        with pytest.raises(KeyError):
            _ = frozen["missing"]
        with pytest.raises(TypeError, match="immutable"):
            cast(Any, frozen)["missing"] = []
        # Raw still auto-inserts, but the frozen waist copy does not grow.
        _ = raw["missing"]
        assert "missing" in raw
        assert "missing" not in frozen
