"""Monotone core frontend/tools import ratchet (ladder step 3).

``src/lawvm/core`` must not depend on jurisdiction frontends or ``lawvm.tools``.
The long-term target is hard zero; the current residual debt is frozen in
``tests/data/core_frontend_import_ratchet_baseline.json`` and may only fall.

Banned top-level packages under ``lawvm.*``:

  finland, estonia, uk_legislation, norway, sweden, eu, us_federal, japan,
  poland, switzerland, korea, new_zealand, tools
"""
import ast
import functools
import json
from pathlib import Path

import pytest

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_core_frontend_import_ratchet")

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BASELINE_PATH = "tests/data/core_frontend_import_ratchet_baseline.json"
_SCAN_ROOT = "src/lawvm/core"

_BANNED_LAWVM_PACKAGES = frozenset(
    {
        "finland",
        "estonia",
        "uk_legislation",
        "norway",
        "sweden",
        "eu",
        "us_federal",
        "japan",
        "poland",
        "switzerland",
        "korea",
        "new_zealand",
        "tools",
    }
)

def _is_banned_lawvm_import(module_name: str) -> bool:
    parts = module_name.split(".")
    return len(parts) >= 2 and parts[0] == "lawvm" and parts[1] in _BANNED_LAWVM_PACKAGES


def scan_core_frontend_imports(text: str) -> list[int]:
    try:
        tree = ast.parse(text)
    except SyntaxError:  # pragma: no cover - defensive
        return []
    hits: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if _is_banned_lawvm_import(alias.name):
                    hits.append(node.lineno)
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if _is_banned_lawvm_import(mod):
                hits.append(node.lineno)
    return hits


def scan_core_frontend_import_counts(repo_root: Path) -> dict[str, int]:
    per_file: dict[str, int] = {}
    core_root = repo_root / _SCAN_ROOT
    for path in sorted(core_root.rglob("*.py")):
        hits = scan_core_frontend_imports(path.read_text(encoding="utf-8"))
        if hits:
            per_file[str(path.relative_to(repo_root))] = len(hits)
    return per_file


@functools.cache
def _live_counts() -> dict[str, int]:
    """Live-tree counts, computed once per module and only read by tests."""
    return scan_core_frontend_import_counts(_REPO_ROOT)


def _load_baseline() -> dict[str, object]:
    path = _REPO_ROOT / _BASELINE_PATH
    assert path.exists(), (
        f"Missing core frontend-import baseline at {path}. Generate with "
        "`uv run python tests/test_core_frontend_import_ratchet.py --update-baseline`."
    )
    return json.loads(path.read_text(encoding="utf-8"))


def _baseline_counts(baseline: dict[str, object]) -> dict[str, int]:
    counts = baseline["import_counts"]
    assert isinstance(counts, dict)
    return {str(k): int(v) for k, v in counts.items() if isinstance(v, int)}


class TestCoreFrontendImportRatchet:
    def test_no_new_frontend_or_tools_import_in_core(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = _live_counts()
        increases = [
            f"  {rel}: {count} banned import(s) (baseline {allowed.get(rel, 0)})"
            for rel, count in sorted(current.items())
            if count > allowed.get(rel, 0)
        ]
        if increases:
            pytest.fail(
                "\n[CORE FRONTEND IMPORT] NEW lawvm frontend/tools import in "
                "src/lawvm/core:\n"
                + "\n".join(increases)
                + "\n\nCore must remain jurisdiction-neutral; lift shared logic "
                "into core or accept it through typed neutral seams — do not "
                "import frontends/tools from core."
            )

    def test_ratchet_only_tightens(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = _live_counts()
        decreases = [
            f"  {rel}: now {current.get(rel, 0)} (baseline {a})"
            for rel, a in sorted(allowed.items())
            if current.get(rel, 0) < a
        ]
        if decreases:
            pytest.fail(
                "\n[CORE FRONTEND IMPORT] Count DROPPED — lower the baseline:\n"
                + "\n".join(decreases)
                + "\n\n  uv run python tests/test_core_frontend_import_ratchet.py "
                "--update-baseline"
            )

    def test_total_is_consistent_upper_bound(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = _live_counts()
        total = baseline["total_imports"]
        assert isinstance(total, int)
        assert total == sum(allowed.values())
        assert sum(current.values()) <= total


class TestCoreFrontendImportGuardLiveness:
    def test_finland_import_is_flagged(self) -> None:
        text = "from lawvm.finland import corpus\n"
        assert scan_core_frontend_imports(text) == [1]

    def test_tools_import_is_flagged(self) -> None:
        text = "import lawvm.tools.build\n"
        assert scan_core_frontend_imports(text) == [1]

    def test_core_import_is_clean(self) -> None:
        text = "from lawvm.core.ir import IRNode\n"
        assert scan_core_frontend_imports(text) == []


def _update_baseline() -> None:
    per_file = scan_core_frontend_import_counts(_REPO_ROOT)
    payload = {
        "_doc": (
            "Monotone core frontend/tools import ratchet (ladder step 3). "
            "Counts banned lawvm frontend/tools imports in src/lawvm/core. "
            "Target hard zero; per-file counts may only FALL. Regenerate: "
            "uv run python tests/test_core_frontend_import_ratchet.py "
            "--update-baseline"
        ),
        "import_counts": per_file,
        "total_imports": sum(per_file.values()),
    }
    out = _REPO_ROOT / _BASELINE_PATH
    out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {out} (total {payload['total_imports']})")


if __name__ == "__main__":
    import sys

    if "--update-baseline" in sys.argv:
        _update_baseline()
    else:
        print(json.dumps(scan_core_frontend_import_counts(_REPO_ROOT), indent=2))
