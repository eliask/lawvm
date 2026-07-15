"""Firewall hygiene: the SPECIAL historical-statute ACQUISITION tool is OUT of the replay graph (#55).

``lawvm.tools.fi_statute_historical_acquire`` does NETWORK I/O (it fetches scanned page images + OCR from
the National Library "digi" service). It must never be pulled into the deterministic replay/reading
import graph — otherwise a pure replay could acquire a live network dependency. These tests assert:

  1. NO module under ``src/lawvm`` imports the acquisition tool at MODULE (top) level. The only
     reference is the lazy import inside the ``lawvm`` CLI dispatch function body (not a module-level
     import), so importing any replay/reading module never loads the acquisition tool.
  2. Importing the acquisition module does NOT drag in a heavy replay/reading engine — it depends only
     on the pure path-guard + the shared HTTP identity + farchive.
"""
from __future__ import annotations

import ast
from pathlib import Path

_SRC_ROOT = Path(__file__).resolve().parents[1] / "src" / "lawvm"
_TOOL_MODULE_TOKEN = "fi_statute_historical_acquire"


def _top_level_import_targets(tree: ast.Module) -> set[str]:
    """Module-level (non-nested) import target dotted names for one parsed module."""
    names: set[str] = set()
    for node in tree.body:  # ONLY top-level statements — a lazy import inside a def is excluded.
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            names.add(mod)
            for alias in node.names:
                names.add(f"{mod}.{alias.name}")
    return names


def test_no_module_top_level_imports_the_acquisition_tool() -> None:
    offenders: list[str] = []
    for py in _SRC_ROOT.rglob("*.py"):
        if py.name == f"{_TOOL_MODULE_TOKEN}.py":
            continue
        tree = ast.parse(py.read_text(encoding="utf-8"))
        if any(_TOOL_MODULE_TOKEN in name for name in _top_level_import_targets(tree)):
            offenders.append(str(py.relative_to(_SRC_ROOT)))
    assert not offenders, (
        "REPLAY-FIREWALL BREACH: these modules import the network acquisition tool at module scope "
        f"{offenders} — it must only be reached via the CLI's lazy (function-body) dispatch import."
    )


def test_acquisition_tool_does_not_import_a_replay_engine() -> None:
    import lawvm.tools.fi_statute_historical_acquire as mod

    tree = ast.parse(Path(mod.__file__).read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            m = node.module or ""
            imported.add(m)
            for alias in node.names:
                imported.add(f"{m}.{alias.name}")
    # It may touch the pure farchive-create path guard, the shared HTTP identity, and farchive — but
    # never a replay/reading ENGINE (pipeline compile/replay, xml reference lowerer, pdfium reader).
    forbidden = ("replay", "pipeline", "xml_ir", "fi_xml_to_ir_node", "pdfium", "compile")
    offenders = {n for n in imported if any(sub in n for sub in forbidden)}
    assert not offenders, (
        "ACQUISITION tool leaked a replay/reading-engine import "
        f"{offenders} — keep it network-only + pure path guard."
    )
