"""Ownership-shaped copy/deepcopy curtain (ownership-shaped-copy hard-zero detector).

Scanner: ``scripts/inventory_copy_deepcopy_ownership.py``.
Baseline: ``tests/data/copy_deepcopy_ownership_baseline.json``.

Semantic cone (core+substrate): shrink-only bank of ownership-shaped
``copy.copy`` / ``copy.deepcopy`` sites. Hook bodies and adversarial
deepcopy-as-identity probes are non-hits. The ownership bank is hard-zero:
all previously banked sites now use named typed detachers/reconstruction owners.
Does not reopen generic replace migration.
"""

import subprocess
import sys
from copy import copy, deepcopy
from dataclasses import dataclass
from dataclasses import replace
from pathlib import Path

import pytest

from lawvm.core.frozen_values import FrozenDict, freeze_mapping
from scripts.inventory_copy_deepcopy_ownership import (
    CopyOwnershipCurtainError,
    CopyOwnershipHit,
    bankable_site_keys,
    evaluate_against_baseline,
    hard_zero_residuals,
    load_baseline,
    ownership_hits,
    scan_source,
    scan_tree,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BASELINE_PATH = _REPO_ROOT / "tests/data/copy_deepcopy_ownership_baseline.json"


class TestCopyDeepcopyOwnershipCurtain:
    def test_no_hard_zero_residuals(self) -> None:
        _hits, residuals = scan_tree(repo_root=_REPO_ROOT)
        hard = hard_zero_residuals(residuals)
        assert hard == [], (
            "Hard-zero residuals must be empty. Found:\n"
            + "\n".join(f"  {r.kind} {r.path} {r.detail}" for r in hard)
        )

    def test_gate_clear_against_baseline(self) -> None:
        assert _BASELINE_PATH.exists(), (
            f"Missing {_BASELINE_PATH}; generate with "
            "`uv run python scripts/inventory_copy_deepcopy_ownership.py "
            "--update-baseline`."
        )
        hits, residuals = scan_tree(repo_root=_REPO_ROOT)
        baseline = load_baseline(_BASELINE_PATH)
        evaluate_against_baseline(hits, residuals, baseline)
        assert len(bankable_site_keys(hits)) == 0

    def test_baseline_only_shrinks(self) -> None:
        hits, _residuals = scan_tree(repo_root=_REPO_ROOT)
        baseline = load_baseline(_BASELINE_PATH)
        current = set(bankable_site_keys(hits))
        banked_raw = baseline.get("banked_sites", [])
        assert isinstance(banked_raw, list)
        banked = {str(item) for item in banked_raw}
        stale = sorted(banked - current)
        assert stale == [], (
            "Baseline lists paid-down ownership sites — shrink it:\n  "
            + "\n  ".join(stale)
        )

    def test_new_unbanked_ownership_return_fails(self) -> None:
        hits = [
            CopyOwnershipHit(
                path="src/lawvm/core/example.py",
                line=1,
                kind="ownership_return",
                api="deepcopy",
                detail="returned copy",
            )
        ]
        with pytest.raises(CopyOwnershipCurtainError, match="New unbanked"):
            evaluate_against_baseline(hits, [], {"banked_sites": [], "site_notes": {}})

    def test_check_cli_exits_zero(self) -> None:
        proc = subprocess.run(
            [
                sys.executable,
                str(_REPO_ROOT / "scripts/inventory_copy_deepcopy_ownership.py"),
                "--check",
            ],
            cwd=_REPO_ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert "OK copy_deepcopy_ownership" in proc.stdout

    def test_return_deepcopy_is_ownership_hit(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=(
                "from copy import deepcopy\n"
                "def take(x):\n"
                "    return deepcopy(x)\n"
            ),
        )
        assert residual is None
        assert [h.kind for h in ownership_hits(hits)] == ["ownership_return"]

    def test_compare_deepcopy_is_adversarial_nonhit(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=(
                "from copy import deepcopy\n"
                "def probe(x):\n"
                "    return deepcopy(x) == x\n"
            ),
        )
        assert residual is None
        assert ownership_hits(hits) == []
        assert hits and hits[0].kind == "adversarial_compare"

    def test_hook_body_deepcopy_is_nonhit_for_bank(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=(
                "from copy import deepcopy\n"
                "class Box:\n"
                "    def __deepcopy__(self, memo):\n"
                "        return Box(deepcopy(self.x, memo))\n"
            ),
        )
        assert residual is None
        assert ownership_hits(hits) == []
        assert all(h.kind == "hook_internal" for h in hits)

    def test_assigned_probe_without_retention_is_adversarial(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=(
                "from copy import deepcopy\n"
                "def probe(x):\n"
                "    owned = deepcopy(x)\n"
                "    return owned.leaf == x.leaf\n"
            ),
        )
        assert residual is None
        assert ownership_hits(hits) == []
        assert hits and hits[0].kind == "adversarial_bound"

    def test_assigned_and_appended_is_ownership(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=(
                "from copy import deepcopy\n"
                "def capture(xs):\n"
                "    out = []\n"
                "    for x in xs:\n"
                "        owned = deepcopy(x)\n"
                "        out.append(owned)\n"
                "    return out\n"
            ),
        )
        assert residual is None
        assert [h.kind for h in ownership_hits(hits)] == ["ownership_assign"]


class TestCopyDeepcopyOwnershipFalsifiers:
    """Thin PY-121-adjacent seals: deepcopy must not bypass freeze/seal."""

    def test_frozen_dict_shallow_copy_uses_reconstruction_owner(self) -> None:
        frozen = freeze_mapping({"nested": {"values": [1]}})

        copied = copy(frozen)

        assert type(copied) is FrozenDict
        assert copied == frozen
        assert copied is not frozen
        assert copied["nested"] is frozen["nested"]
        with pytest.raises(TypeError, match="immutable"):
            copied["injected"] = True

    def test_freeze_mapping_deepcopy_keeps_nested_immutable(self) -> None:
        decoy = [1, 2]
        frozen = freeze_mapping({"k": decoy})
        copied = deepcopy(frozen)
        decoy.append(99)
        assert frozen["k"] == (1, 2)
        assert copied["k"] == (1, 2)
        assert type(copied) is FrozenDict
        with pytest.raises(TypeError, match="immutable"):
            copied["k"] = "nope"

    def test_frozen_dict_deepcopy_recloses_direct_nested_containers(self) -> None:
        copied = deepcopy(FrozenDict({"nested": {"values": [1]}}))

        assert type(copied) is FrozenDict
        assert type(copied["nested"]) is FrozenDict
        assert copied["nested"]["values"] == (1,)

    def test_frozen_dict_replace_reconstructs_and_rejects_open_backing(self) -> None:
        frozen = FrozenDict({"nested": {"values": [1]}})

        rebuilt = replace(frozen)

        assert type(rebuilt) is FrozenDict
        assert rebuilt == frozen
        assert rebuilt is not frozen
        assert type(rebuilt["nested"]) is FrozenDict
        with pytest.raises(TypeError, match="exact mapping proxy"):
            replace(frozen, _data={"forged": "open"})

    def test_frozen_dataclass_deepcopy_does_not_admit_caller_alias(self) -> None:
        @dataclass(frozen=True, slots=True, kw_only=True)
        class Row:
            label: str
            tags: tuple[str, ...]

        decoy = ["a", "b"]
        row = Row(label="x", tags=tuple(decoy))
        copied = deepcopy(row)
        decoy.append("smuggled")
        assert row.tags == ("a", "b")
        assert copied.tags == ("a", "b")
        assert copied == row
