"""Layer import-graph ratchet — tools must not reach the replay apply waist.

Complements ``tests/test_core_frontend_import_ratchet.py`` (core must not import
frontends/tools) with the opposite direction:

* ``src/lawvm/tools`` must not import replay-authority apply modules
  (``lawvm.finland.apply_resolved_op``, ``lawvm.finland.apply_loop_state``) —
  hard zero.
* ``src/lawvm/tools`` must not import internal Finland replay waist modules
  except the sanctioned CLI entry seams
  (``replay_entrypoint``, ``replay_request``). Residual imports are frozen in
  ``tests/data/layer_import_graph_ratchet_baseline.json`` and may only fall.
* Other frontends must not reintroduce reflective dataclass helpers already
  banned for core/finland (``dataclasses.asdict`` / ``astuple`` / ``fields``).

Regenerate baseline::

    uv run python tests/test_layer_import_graph_ratchet.py --update-baseline
"""

import ast
import functools
import json
from pathlib import Path
from typing import TypedDict

import pytest

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_layer_import_graph_ratchet")

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BASELINE_PATH = "tests/data/layer_import_graph_ratchet_baseline.json"
_TOOLS_ROOT = "src/lawvm/tools"

_HARD_ZERO_TOOL_IMPORTS = frozenset(
    {
        "lawvm.finland.apply_resolved_op",
        "lawvm.finland.apply_loop_state",
    }
)

_REPLAY_ENTRY_SEAMS = frozenset(
    {
        "lawvm.finland.replay_entrypoint",
        "lawvm.finland.replay_request",
    }
)

_FRONTEND_ROOTS = (
    "src/lawvm/estonia",
    "src/lawvm/uk_legislation",
    "src/lawvm/norway",
    "src/lawvm/sweden",
    "src/lawvm/eu",
    "src/lawvm/us_federal",
    "src/lawvm/japan",
    "src/lawvm/poland",
    "src/lawvm/switzerland",
    "src/lawvm/korea",
    "src/lawvm/new_zealand",
)

_DATACLASS_APIS = frozenset({"asdict", "astuple", "fields"})


class ImportHit(TypedDict):
    file: str
    line: int
    module: str
    kind: str


def _module_matches(module: str, banned: str) -> bool:
    return module == banned or module.startswith(f"{banned}.")


def _is_internal_replay_waist(module: str) -> bool:
    if module in _REPLAY_ENTRY_SEAMS:
        return False
    if module == "lawvm.finland.replay":
        return True
    return module.startswith("lawvm.finland.replay_")


def _is_hard_zero_tool_import(module: str) -> bool:
    return any(_module_matches(module, banned) for banned in _HARD_ZERO_TOOL_IMPORTS)


def scan_tools_layer_imports_source(
    text: str, *, rel_path: str = "<synthetic>"
) -> list[ImportHit]:
    try:
        tree = ast.parse(text)
    except SyntaxError:  # pragma: no cover - defensive
        return []
    hits: list[ImportHit] = []
    for node in ast.walk(tree):
        modules: list[str] = []
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                modules.append(node.module)
        for module in modules:
            if _is_hard_zero_tool_import(module):
                hits.append(
                    {
                        "file": rel_path,
                        "line": int(getattr(node, "lineno", 0) or 0),
                        "module": module,
                        "kind": "hard_zero_apply_waist",
                    }
                )
            elif _is_internal_replay_waist(module):
                hits.append(
                    {
                        "file": rel_path,
                        "line": int(getattr(node, "lineno", 0) or 0),
                        "module": module,
                        "kind": "internal_replay_waist",
                    }
                )
    return hits


def scan_frontend_dataclass_reflection_source(
    text: str, *, rel_path: str = "<synthetic>"
) -> list[ImportHit]:
    try:
        tree = ast.parse(text)
    except SyntaxError:  # pragma: no cover - defensive
        return []
    hits: list[ImportHit] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "dataclasses":
            for alias in node.names:
                if alias.name in _DATACLASS_APIS:
                    hits.append(
                        {
                            "file": rel_path,
                            "line": int(getattr(node, "lineno", 0) or 0),
                            "module": f"dataclasses.{alias.name}",
                            "kind": "dataclass_reflection",
                        }
                    )
        elif isinstance(node, ast.Attribute) and node.attr in _DATACLASS_APIS:
            if isinstance(node.value, ast.Name) and node.value.id == "dataclasses":
                hits.append(
                    {
                        "file": rel_path,
                        "line": int(getattr(node, "lineno", 0) or 0),
                        "module": f"dataclasses.{node.attr}",
                        "kind": "dataclass_reflection",
                    }
                )
    return hits


def scan_tools_layer_imports(repo_root: Path) -> list[ImportHit]:
    hits: list[ImportHit] = []
    root = repo_root / _TOOLS_ROOT
    for path in sorted(root.rglob("*.py")):
        rel = str(path.relative_to(repo_root))
        hits.extend(
            scan_tools_layer_imports_source(path.read_text(encoding="utf-8"), rel_path=rel)
        )
    return hits


def scan_frontend_dataclass_reflection(repo_root: Path) -> list[ImportHit]:
    hits: list[ImportHit] = []
    for scan_root in _FRONTEND_ROOTS:
        root = repo_root / scan_root
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.py")):
            rel = str(path.relative_to(repo_root))
            hits.extend(
                scan_frontend_dataclass_reflection_source(
                    path.read_text(encoding="utf-8"), rel_path=rel
                )
            )
    return hits


@functools.cache
def _live_tools_hits() -> list[ImportHit]:
    """Live-tree tools scan, computed once per module and only read by tests."""
    return scan_tools_layer_imports(_REPO_ROOT)


@functools.cache
def _live_frontend_hits() -> list[ImportHit]:
    """Live-tree frontend scan, computed once per module and only read by tests."""
    return scan_frontend_dataclass_reflection(_REPO_ROOT)


def _count_by_kind(hits: list[ImportHit], kind: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for hit in hits:
        if hit["kind"] != kind:
            continue
        counts[hit["file"]] = counts.get(hit["file"], 0) + 1
    return counts


def _load_baseline() -> dict[str, object]:
    path = _REPO_ROOT / _BASELINE_PATH
    assert path.exists(), (
        f"Missing layer import-graph baseline at {path}. Generate with "
        "`uv run python tests/test_layer_import_graph_ratchet.py --update-baseline`."
    )
    return json.loads(path.read_text(encoding="utf-8"))


def _section_counts(baseline: dict[str, object], key: str) -> dict[str, int]:
    section = baseline[key]
    assert isinstance(section, dict)
    return {str(k): int(v) for k, v in section.items() if isinstance(v, int)}


class TestToolsApplyWaistHardZero:
    def test_tools_do_not_import_apply_resolved_op_or_apply_loop_state(self) -> None:
        hits = [
            hit
            for hit in _live_tools_hits()
            if hit["kind"] == "hard_zero_apply_waist"
        ]
        if hits:
            lines = [
                f"  {hit['file']}:{hit['line']}  {hit['module']}"
                for hit in sorted(hits, key=lambda h: (h["file"], h["line"], h["module"]))
            ]
            pytest.fail(
                "\n[LAYER IMPORT GRAPH] tools imported replay apply waist module(s):\n"
                + "\n".join(lines)
                + "\n\nTools must call replay through sanctioned entry seams "
                "(replay_entrypoint / replay_request), not the apply waist."
            )


class TestToolsInternalReplayWaistRatchet:
    def test_no_new_internal_replay_import_in_tools(self) -> None:
        baseline = _load_baseline()
        allowed = _section_counts(baseline, "tools_internal_replay_counts")
        current = _count_by_kind(_live_tools_hits(), "internal_replay_waist")
        increases = [
            f"  {rel}: {count} import(s) (baseline {allowed.get(rel, 0)})"
            for rel, count in sorted(current.items())
            if count > allowed.get(rel, 0)
        ]
        if increases:
            pytest.fail(
                "\n[LAYER IMPORT GRAPH] NEW internal replay-waist import in tools:\n"
                + "\n".join(increases)
                + "\n\nRoute through replay_entrypoint / replay_request instead of "
                "internal replay modules."
            )

    def test_ratchet_only_tightens(self) -> None:
        baseline = _load_baseline()
        allowed = _section_counts(baseline, "tools_internal_replay_counts")
        current = _count_by_kind(_live_tools_hits(), "internal_replay_waist")
        decreases = [
            f"  {rel}: now {current.get(rel, 0)} (baseline {allowed_count})"
            for rel, allowed_count in sorted(allowed.items())
            if current.get(rel, 0) < allowed_count
        ]
        if decreases:
            pytest.fail(
                "\n[LAYER IMPORT GRAPH] Internal replay import count DROPPED — lower "
                "the baseline:\n"
                + "\n".join(decreases)
                + "\n\n  uv run python tests/test_layer_import_graph_ratchet.py "
                "--update-baseline"
            )


class TestFrontendDataclassReflectionRatchet:
    def test_no_new_frontend_dataclass_reflection(self) -> None:
        baseline = _load_baseline()
        allowed = _section_counts(baseline, "frontend_dataclass_reflection_counts")
        current = _count_by_kind(
            _live_frontend_hits(), "dataclass_reflection"
        )
        increases = [
            f"  {rel}: {count} hit(s) (baseline {allowed.get(rel, 0)})"
            for rel, count in sorted(current.items())
            if count > allowed.get(rel, 0)
        ]
        if increases:
            pytest.fail(
                "\n[LAYER IMPORT GRAPH] NEW reflective dataclass API in a frontend:\n"
                + "\n".join(increases)
                + "\n\nUse explicit wire builders or typed field frozensets."
            )

    def test_ratchet_only_tightens(self) -> None:
        baseline = _load_baseline()
        allowed = _section_counts(baseline, "frontend_dataclass_reflection_counts")
        current = _count_by_kind(
            _live_frontend_hits(), "dataclass_reflection"
        )
        decreases = [
            f"  {rel}: now {current.get(rel, 0)} (baseline {allowed_count})"
            for rel, allowed_count in sorted(allowed.items())
            if current.get(rel, 0) < allowed_count
        ]
        if decreases:
            pytest.fail(
                "\n[LAYER IMPORT GRAPH] Frontend dataclass-reflection count DROPPED "
                "— lower the baseline:\n"
                + "\n".join(decreases)
                + "\n\n  uv run python tests/test_layer_import_graph_ratchet.py "
                "--update-baseline"
            )

    def test_totals_are_consistent_upper_bounds(self) -> None:
        baseline = _load_baseline()
        tools_allowed = _section_counts(baseline, "tools_internal_replay_counts")
        frontend_allowed = _section_counts(baseline, "frontend_dataclass_reflection_counts")
        tools_current = _count_by_kind(
            _live_tools_hits(), "internal_replay_waist"
        )
        frontend_current = _count_by_kind(
            _live_frontend_hits(), "dataclass_reflection"
        )
        tools_total = baseline["total_tools_internal_replay_imports"]
        frontend_total = baseline["total_frontend_dataclass_reflection_hits"]
        assert isinstance(tools_total, int)
        assert isinstance(frontend_total, int)
        assert tools_total == sum(tools_allowed.values())
        assert frontend_total == sum(frontend_allowed.values())
        assert sum(tools_current.values()) <= tools_total
        assert sum(frontend_current.values()) <= frontend_total


class TestLayerImportGraphGuardLiveness:
    _TOOLS = "src/lawvm/tools/example.py"
    _FE = "src/lawvm/sweden/example.py"

    def test_apply_resolved_op_import_is_hard_zero(self) -> None:
        hits = scan_tools_layer_imports_source(
            "from lawvm.finland.apply_resolved_op import ApplyResolvedOpResult\n",
            rel_path=self._TOOLS,
        )
        assert any(hit["kind"] == "hard_zero_apply_waist" for hit in hits)

    def test_replay_entrypoint_import_is_allowed(self) -> None:
        hits = scan_tools_layer_imports_source(
            "from lawvm.finland.replay_entrypoint import replay_xml\n",
            rel_path=self._TOOLS,
        )
        assert hits == []

    def test_replay_products_import_is_internal_waist(self) -> None:
        hits = scan_tools_layer_imports_source(
            "from lawvm.finland.replay_products import build_replay_products\n",
            rel_path=self._TOOLS,
        )
        assert any(hit["kind"] == "internal_replay_waist" for hit in hits)

    def test_frontend_dataclass_asdict_is_flagged(self) -> None:
        hits = scan_frontend_dataclass_reflection_source(
            "from dataclasses import asdict\n",
            rel_path=self._FE,
        )
        assert any(hit["kind"] == "dataclass_reflection" for hit in hits)


def _update_baseline() -> None:
    tools_counts = _count_by_kind(
        scan_tools_layer_imports(_REPO_ROOT), "internal_replay_waist"
    )
    frontend_counts = _count_by_kind(
        scan_frontend_dataclass_reflection(_REPO_ROOT), "dataclass_reflection"
    )
    payload = {
        "_doc": (
            "Layer import-graph ratchet baseline. tools_internal_replay_counts "
            "tracks non-entry replay imports in src/lawvm/tools; "
            "frontend_dataclass_reflection_counts tracks asdict/astuple/fields in "
            "non-core/finland frontends. Counts may only fall. Regenerate: "
            "uv run python tests/test_layer_import_graph_ratchet.py --update-baseline"
        ),
        "tools_internal_replay_counts": tools_counts,
        "total_tools_internal_replay_imports": sum(tools_counts.values()),
        "frontend_dataclass_reflection_counts": frontend_counts,
        "total_frontend_dataclass_reflection_hits": sum(frontend_counts.values()),
    }
    out = _REPO_ROOT / _BASELINE_PATH
    out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(
        f"wrote {out} (tools replay {payload['total_tools_internal_replay_imports']}, "
        f"frontend reflection {payload['total_frontend_dataclass_reflection_hits']})"
    )


if __name__ == "__main__":
    import sys

    if "--update-baseline" in sys.argv:
        _update_baseline()
    else:
        print(
            json.dumps(
                {
                    "hard_zero": [
                        hit
                        for hit in scan_tools_layer_imports(_REPO_ROOT)
                        if hit["kind"] == "hard_zero_apply_waist"
                    ],
                    "tools_internal_replay": _count_by_kind(
                        scan_tools_layer_imports(_REPO_ROOT), "internal_replay_waist"
                    ),
                    "frontend_reflection": _count_by_kind(
                        scan_frontend_dataclass_reflection(_REPO_ROOT),
                        "dataclass_reflection",
                    ),
                },
                indent=2,
            )
        )
