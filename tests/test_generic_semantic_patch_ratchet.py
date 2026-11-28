"""Hard-zero gate for generic same-type semantic field patching (PY-124).

Scanner: ``scripts/inventory_generic_semantic_patch.py``. No bank: any
generic patch definition under ``src/lawvm`` or dynamic ``replace(**)`` in
core/substrate fails. Explicit-keyword ``replace`` is the call-site curtain's
subject (``tests/test_replace_call_site_curtain.py``).
"""

from pathlib import Path

from scripts.inventory_generic_semantic_patch import (
    gated_hits,
    scan_source,
    scan_tree,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]


def _gated(text: str, *, rel_path: str = "src/lawvm/core/synthetic.py") -> list[str]:
    hits, residual = scan_source(rel_path=rel_path, text=text)
    assert residual is None
    return [h.kind for h in gated_hits(hits)]


def test_generic_semantic_patch_is_hard_zero() -> None:
    hits, residuals = scan_tree(repo_root=_REPO_ROOT)
    assert residuals == [], [f"{r.path}: {r.detail}" for r in residuals]
    gated = gated_hits(hits)
    assert gated == [], (
        "Generic same-type patch capability must stay absent (PY-124). Use an "
        "exact constructor or a named owner instead:\n  "
        + "\n  ".join(h.site_key for h in gated)
    )


def test_with_fields_variadic_def_fails_the_gate() -> None:
    kinds = _gated(
        "from dataclasses import dataclass, replace\n"
        "from typing import Self\n"
        "\n"
        "@dataclass(frozen=True)\n"
        "class Carrier:\n"
        "    x: int\n"
        "\n"
        "    def with_fields(self, **changes: object) -> Self:\n"
        "        return replace(self, **changes)  # type: ignore[arg-type]\n"
    )
    assert sorted(kinds) == [
        "replace_starstar_call",
        "type_ignore_on_replace",
        "with_fields_variadic_def",
    ]


def test_each_patch_definition_name_fails_outside_core() -> None:
    """Definitions are gated across ``src/lawvm``, not only core/substrate."""
    for name, kind in (
        ("with_status", "with_status_variadic_def"),
        ("copy_with", "copy_with_evolve_patch_variadic_def"),
        ("evolve", "copy_with_evolve_patch_variadic_def"),
        ("patch", "copy_with_evolve_patch_variadic_def"),
        ("with_axes", "with_variadic_def"),
    ):
        text = f"class Row:\n    def {name}(self, **axes: str) -> 'Row':\n        return self\n"
        assert _gated(text, rel_path="src/lawvm/finland/synthetic.py") == [kind], name


def test_function_local_class_patch_def_fails_the_gate() -> None:
    text = (
        "def factory():\n"
        "    class Local:\n"
        "        def with_fields(self, **changes: object) -> 'Local':\n"
        "            return self\n"
    )
    assert _gated(text) == ["with_fields_variadic_def"]


def test_named_field_successor_without_kwargs_passes() -> None:
    """Near miss: a fixed-field ``with_*`` is a named successor, not generic."""
    text = (
        "class Row:\n"
        "    def with_name(self, name: str) -> 'Row':\n"
        "        return self\n"
        "    def with_fields(self, name: str) -> 'Row':\n"
        "        return self\n"
    )
    assert _gated(text) == []


def test_explicit_keyword_replace_passes() -> None:
    text = (
        "from dataclasses import dataclass, replace\n"
        "\n"
        "@dataclass(frozen=True)\n"
        "class Leaf:\n"
        "    n: int\n"
        "\n"
        "def bump(leaf: Leaf) -> Leaf:\n"
        "    return replace(leaf, n=leaf.n + 1)\n"
    )
    assert _gated(text) == []


def test_dynamic_replace_is_gated_in_cone_only() -> None:
    text = (
        "from dataclasses import replace\n"
        "def go(op, changes):\n"
        "    return replace(op, **changes)\n"
    )
    assert _gated(text, rel_path="src/lawvm/substrate/synthetic.py") == [
        "replace_starstar_call"
    ]
    assert _gated(text, rel_path="src/lawvm/finland/synthetic.py") == []
