"""``is_partition`` is a method on every coverage type; reading it uncalled is always truthy.

A bare ``batch.coverage.is_partition`` in a boolean position silently disables
the totality check it was written to enforce.
"""

import ast
from pathlib import Path

import pytest

from lawvm.core.stage_result import CoverageCertificate

_ROOTS = (Path("src"), Path("tests"))


def _uncalled_is_partition(path: Path) -> list[int]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    called = {
        id(node.func)
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
    }
    return [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and node.attr == "is_partition"
        and id(node) not in called
        and not isinstance(node.ctx, ast.Store)
    ]


def test_leaking_coverage_is_not_a_partition() -> None:
    leaking = CoverageCertificate(unit="x", total=1, owned=1, benign=1)
    assert leaking.is_partition() is False
    assert bool(leaking.is_partition) is True  # the uncalled form cannot discriminate


@pytest.mark.parametrize("root", _ROOTS, ids=str)
def test_is_partition_is_never_read_uncalled(root: Path) -> None:
    offenders = {
        str(path): lines
        for path in sorted(root.rglob("*.py"))
        if path.name != "test_is_partition_always_called.py"
        if (lines := _uncalled_is_partition(path))
    }
    assert offenders == {}
