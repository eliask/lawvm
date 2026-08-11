"""Predecessor audit for the existing CTSF owner.

CTSF v0 predates the proposed CNF integration.  This guard keeps that fact
machine-visible: one module owns the constructive projection and its node /
residual carriers; consumers may call that owner, but a second projection
implementation may not quietly appear in a frontend or comparison helper.
"""

from __future__ import annotations

import ast
from pathlib import Path


_REPO_ROOT = Path(__file__).resolve().parents[1]
_SRC_ROOT = _REPO_ROOT / "src" / "lawvm"
_CTSF_OWNER = _SRC_ROOT / "core" / "ctsf.py"

# These are the semantic owner names, not a broad ban on ordinary
# comparison-normalization helpers.  A future CNF owner change must update this
# registry and its migration evidence deliberately rather than adding a second
# canonicalizer under a new name.
_CTSF_OWNER_SYMBOLS = frozenset(
    {
        "CTSFNode",
        "CTSFResidual",
        "CTSFElisionWitness",
        "to_ctsf",
    }
)


def _python_files() -> tuple[Path, ...]:
    return tuple(sorted(_SRC_ROOT.rglob("*.py")))


def test_ctsf_constructive_symbols_have_one_owner() -> None:
    duplicate_definitions: list[str] = []
    for path in _python_files():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if node.name in _CTSF_OWNER_SYMBOLS and path != _CTSF_OWNER:
                duplicate_definitions.append(f"{path.relative_to(_REPO_ROOT)}:{node.name}")

    assert duplicate_definitions == [], (
        "CTSF constructive symbols must remain owned by lawvm.core.ctsf; "
        "additive CNF work must consume that predecessor or go through an "
        "explicitly ratified migration:\n" + "\n".join(duplicate_definitions)
    )


def test_ctsf_owner_defines_every_constructive_symbol() -> None:
    tree = ast.parse(_CTSF_OWNER.read_text(encoding="utf-8"), filename=str(_CTSF_OWNER))
    defined = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
    }
    assert _CTSF_OWNER_SYMBOLS <= defined


def test_cnf_surface_does_not_define_a_second_projection_entrypoint() -> None:
    """The candidate CNF seam must not become a parallel executable tree.

    This checks the source tree for the small set of names that would advertise
    a second constructive canonicalizer.  Ordinary ``canonical_*`` serializers
    and comparison normalizers are intentionally outside this audit.
    """

    forbidden_alternate_names = frozenset(
        {
            "to_cnf",
            "project_cnf",
            "canonical_normative_form",
            "canonical_normative_projection",
        }
    )
    found: list[str] = []
    for path in _python_files():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if node.name in forbidden_alternate_names:
                found.append(f"{path.relative_to(_REPO_ROOT)}:{node.name}")
    assert found == [], (
        "a second CNF projection entrypoint was introduced; route through "
        "lawvm.core.ctsf.to_ctsf or ratify a named owner migration:\n"
        + "\n".join(found)
    )
