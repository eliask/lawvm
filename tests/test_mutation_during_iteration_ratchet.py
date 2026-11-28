"""Mutation-during-iteration curtain (atlas O-06 / TASK-300 DETECTOR).

Scanner: ``scripts/inventory_mutation_during_iteration.py``.

Hard-zero exact-name ``for`` + same-container mutation on semantic cone
(core+substrate). Tip residual is empty — regression curtain only.
``while`` work-queues and ``for x in tuple(xs)`` snapshots are sanctioned
non-hits. Tools profile is observation-only (not hard-zero).
"""

import functools
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.inventory_mutation_during_iteration import (
    MutationDuringIterationCurtainError,
    evaluate_hard_zero,
    hard_zero_hits,
    hard_zero_residuals,
    scan_source,
    scan_tree as _scan_tree,
    tooling_hits,
)

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_mutation_during_iteration_ratchet")

_REPO_ROOT = Path(__file__).resolve().parents[1]


@functools.cache
def _scan_tree_once(include_tooling: bool):
    hits, residuals = _scan_tree(repo_root=_REPO_ROOT, include_tooling=include_tooling)
    return tuple(hits), tuple(residuals)


def scan_tree(*, repo_root: Path, include_tooling: bool = False):
    assert repo_root == _REPO_ROOT
    hits, residuals = _scan_tree_once(include_tooling)
    return list(hits), list(residuals)


class TestMutationDuringIterationCurtain:
    def test_no_hard_zero_residuals(self) -> None:
        _hits, residuals = scan_tree(repo_root=_REPO_ROOT)
        hard = hard_zero_residuals(residuals)
        assert hard == [], (
            "Hard-zero residuals must be empty. Found:\n"
            + "\n".join(f"  {r.kind} {r.path} {r.detail}" for r in hard)
        )

    def test_semantic_cone_hard_zero(self) -> None:
        hits, residuals = scan_tree(repo_root=_REPO_ROOT)
        assert hard_zero_hits(hits) == [], (
            "Semantic-cone mutation-during-iteration must be empty:\n"
            + "\n".join(f"  {h.site_key}" for h in hard_zero_hits(hits))
        )
        evaluate_hard_zero(hits, residuals)

    def test_check_cli_exits_zero(self) -> None:
        proc = subprocess.run(
            [
                sys.executable,
                str(_REPO_ROOT / "scripts/inventory_mutation_during_iteration.py"),
                "--check",
            ],
            cwd=_REPO_ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert "OK mutation_during_iteration" in proc.stdout

    def test_append_while_iterating_is_hit(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=(
                "def grow(xs: list[int]) -> None:\n"
                "    for x in xs:\n"
                "        xs.append(x + 1)\n"
            ),
            profile="semantic",
        )
        assert residual is None
        assert hard_zero_hits(hits)
        with pytest.raises(MutationDuringIterationCurtainError, match="Hard-zero"):
            evaluate_hard_zero(hits, [])

    def test_del_item_while_iterating_dict_is_hit(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=(
                "def drop(d: dict[str, int]) -> None:\n"
                "    for k in d:\n"
                "        del d[k]\n"
            ),
            profile="semantic",
        )
        assert residual is None
        assert [h.kind for h in hits] == ["del_item"]

    def test_setitem_while_iterating_keys_is_hit(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=(
                "def rewrite(d: dict[str, int]) -> None:\n"
                "    for k in d.keys():\n"
                "        d[k] = 0\n"
            ),
            profile="semantic",
        )
        assert residual is None
        assert [h.kind for h in hits] == ["setitem"]

    def test_tuple_snapshot_is_non_hit(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=(
                "def drain(xs: list[int]) -> None:\n"
                "    for x in tuple(xs):\n"
                "        xs.remove(x)\n"
            ),
            profile="semantic",
        )
        assert residual is None
        assert hits == []

    def test_while_queue_is_non_hit(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=(
                "def bfs(queue: list[int]) -> None:\n"
                "    while queue:\n"
                "        x = queue.pop(0)\n"
                "        queue.append(x + 1)\n"
            ),
            profile="semantic",
        )
        assert residual is None
        assert hits == []

    def test_mutating_different_name_is_non_hit(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=(
                "def copy_out(xs: list[int], out: list[int]) -> None:\n"
                "    for x in xs:\n"
                "        out.append(x)\n"
            ),
            profile="semantic",
        )
        assert residual is None
        assert hits == []

    def test_attribute_root_alias_is_non_hit(self) -> None:
        """Exact-name only — do not flood on ``self.*`` / ``ctx.*`` roots."""
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=(
                "class Box:\n"
                "    def scrub(self) -> None:\n"
                "        for child in self.children:\n"
                "            self.children.remove(child)\n"
            ),
            profile="semantic",
        )
        assert residual is None
        assert hits == []

    def test_tools_observation_finds_known_sites(self) -> None:
        hits, residuals = scan_tree(repo_root=_REPO_ROOT, include_tooling=True)
        assert hard_zero_residuals(residuals) == []
        assert hard_zero_hits(hits) == []
        tools = tooling_hits(hits)
        assert len(tools) == 3
        paths = {h.path for h in tools}
        assert paths == {
            "src/lawvm/tools/ee_chain_quality.py",
            "src/lawvm/tools/ee_corpus.py",
            "src/lawvm/tools/evidence.py",
        }
