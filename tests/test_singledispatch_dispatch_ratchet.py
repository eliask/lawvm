"""Singledispatch dispatch curtain (atlas F-05 / TASK-330 DETECTOR).

Scanner: ``scripts/inventory_singledispatch_dispatch.py``.

Hard-zero ``singledispatch`` / ``singledispatchmethod`` import, decorator, and
tight ``.register`` on the semantic cone (core+substrate). Tip residual is
empty — regression curtain only. Tools profile is observation-only.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from scripts.inventory_singledispatch_dispatch import (
    SingledispatchCurtainError,
    evaluate_hard_zero,
    hard_zero_hits,
    hard_zero_residuals,
    scan_source,
    scan_tree,
    tooling_hits,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]


class TestSingledispatchDispatchCurtain:
    def test_no_hard_zero_residuals(self) -> None:
        _hits, residuals = scan_tree(repo_root=_REPO_ROOT)
        hard = hard_zero_residuals(residuals)
        assert hard == [], "Hard-zero residuals must be empty. Found:\n" + "\n".join(
            f"  {r.kind} {r.path} {r.detail}" for r in hard
        )

    def test_semantic_cone_hard_zero(self) -> None:
        hits, residuals = scan_tree(repo_root=_REPO_ROOT)
        assert hard_zero_hits(hits) == [], "Semantic-cone singledispatch_dispatch must be empty:\n" + "\n".join(
            f"  {h.site_key}" for h in hard_zero_hits(hits)
        )
        evaluate_hard_zero(hits, residuals)

    def test_check_cli_exits_zero(self) -> None:
        proc = subprocess.run(
            [
                sys.executable,
                str(_REPO_ROOT / "scripts/inventory_singledispatch_dispatch.py"),
                "--check",
            ],
            cwd=_REPO_ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert "OK singledispatch_dispatch" in proc.stdout

    def test_import_singledispatch_is_hit(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text="from functools import singledispatch\n",
            profile="semantic",
        )
        assert residual is None
        assert [h.kind for h in hits] == ["import_singledispatch"]
        with pytest.raises(SingledispatchCurtainError, match="Hard-zero"):
            evaluate_hard_zero(hits, [])

    def test_decorator_and_register_are_hits(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=(
                "from functools import singledispatch\n"
                "\n"
                "@singledispatch\n"
                "def encode(x: object) -> str:\n"
                "    return str(x)\n"
                "\n"
                "@encode.register\n"
                "def _(x: int) -> str:\n"
                "    return f'i:{x}'\n"
            ),
            profile="semantic",
        )
        assert residual is None
        kinds = [h.kind for h in hits]
        assert "import_singledispatch" in kinds
        assert "decorator_singledispatch" in kinds
        assert "register_decorator" in kinds

    def test_functools_attr_decorator_is_hit(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=(
                "import functools\n"
                "\n"
                "@functools.singledispatchmethod\n"
                "def route(self, x: object) -> str:\n"
                "    return str(x)\n"
            ),
            profile="semantic",
        )
        assert residual is None
        assert [h.kind for h in hits] == ["decorator_singledispatchmethod"]

    def test_register_call_form_is_hit(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=(
                "from functools import singledispatch\n"
                "\n"
                "@singledispatch\n"
                "def encode(x: object) -> str:\n"
                "    return str(x)\n"
                "\n"
                "def _int(x: int) -> str:\n"
                "    return f'i:{x}'\n"
                "\n"
                "encode.register(int)(_int)\n"
            ),
            profile="semantic",
        )
        assert residual is None
        assert "register_call" in {h.kind for h in hits}

    def test_unrelated_register_is_non_hit(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=("from abc import ABC\n\nclass Base(ABC):\n    pass\n\nBase.register(int)\n"),
            profile="semantic",
        )
        assert residual is None
        assert hits == []

    def test_wraps_import_is_non_hit(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=(
                "from functools import wraps\n"
                "\n"
                "def deco(fn):\n"
                "    @wraps(fn)\n"
                "    def inner(*args, **kwargs):\n"
                "        return fn(*args, **kwargs)\n"
                "    return inner\n"
            ),
            profile="semantic",
        )
        assert residual is None
        assert hits == []

    def test_tools_observation_stays_outside_hard_zero(self) -> None:
        hits, residuals = scan_tree(repo_root=_REPO_ROOT, include_tooling=True)
        assert hard_zero_residuals(residuals) == []
        assert hard_zero_hits(hits) == []
        # Tip tools cone is also empty; observation path must still be scannable.
        assert tooling_hits(hits) == []
