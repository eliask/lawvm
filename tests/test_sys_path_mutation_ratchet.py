"""Monotone sys.path / import-hook mutation ratchet.

Hard-zero under ``src/lawvm/core`` and ``src/lawvm/finland``: no AST reference to
``sys.path``, ``sys.path_hooks``, ``sys.meta_path``, ``site.addsitedir``, or
``importlib.invalidate_caches`` (bootstrap rebinding belongs in tooling only).

``src/lawvm/tools`` and ``scripts/`` may retain documented bootstrap sites listed
in ``_TOOLS_SCRIPTS_ALLOWLIST``; their per-file hit counts are frozen in
``tests/data/sys_path_mutation_ratchet_baseline.json`` and may only fall.

Regenerate baseline::

    uv run python tests/test_sys_path_mutation_ratchet.py --update-baseline
"""

import functools
import ast
import json
import subprocess
import sys
from pathlib import Path
from typing import TypedDict

import pytest

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_sys_path_mutation_ratchet")

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BASELINE_PATH = "tests/data/sys_path_mutation_ratchet_baseline.json"
_HARD_ZERO_ROOTS = ("src/lawvm/core", "src/lawvm/finland")
_TOOLS_SCRIPTS_ROOTS = ("src/lawvm/tools", "scripts")

# Paths that may reference sys.path / import hooks for standalone CLI bootstrap.
_TOOLS_SCRIPTS_ALLOWLIST: frozenset[str] = frozenset(
    {
        "scripts/acquire_poland_official_pdfs.py",
        "scripts/inventory_complexity.py",
        "scripts/inventory_module_roles.py",
        "scripts/inventory_python_language_features.py",
        "scripts/inventory_python_profile_assignment.py",
        "scripts/inventory_semantic_ambient_effects.py",
        "scripts/inventory_icontract_usage.py",
        "scripts/inventory_semantic_exc_lazy_async.py",
        "scripts/inventory_python_capability_gates.py",
        "scripts/inventory_semantic_effect_audit.py",
        "scripts/inventory_exception_doctrine.py",
        "scripts/lawvm_python_contract_report.py",
        "scripts/python_optimize_semantic_smoke.py",
    }
)


_ALLOWLIST_REASONS: dict[str, str] = {
    "scripts/acquire_poland_official_pdfs.py": "standalone acquisition script bootstraps repository root",
    "scripts/inventory_complexity.py": "inventory runner temporarily prepends src/ for imports",
    "scripts/inventory_module_roles.py": "inventory runner temporarily prepends src/ for imports",
    "scripts/inventory_python_language_features.py": "inventory runner temporarily prepends src/ for imports",
    "scripts/inventory_python_profile_assignment.py": "inventory runner temporarily prepends repo root for imports",
    "scripts/inventory_semantic_ambient_effects.py": "inventory runner temporarily prepends repo root for imports",
    "scripts/inventory_icontract_usage.py": "inventory runner temporarily prepends repo root for imports",
    "scripts/inventory_semantic_exc_lazy_async.py": "inventory runner temporarily prepends repo root for imports",
    "scripts/inventory_python_capability_gates.py": "inventory runner temporarily prepends repo root for imports",
    "scripts/inventory_semantic_effect_audit.py": "inventory runner temporarily prepends repo root for imports",
    "scripts/inventory_exception_doctrine.py": "inventory runner temporarily prepends repo root for imports",
    "scripts/lawvm_python_contract_report.py": "contract report CLI bootstraps src/ for raw script runs",
    "scripts/python_optimize_semantic_smoke.py": "optimize-smoke runner temporarily prepends repo root for imports",
}


class SysPathHit(TypedDict):
    file: str
    line: int
    kind: str


def _is_sys_name(node: ast.expr) -> bool:
    return isinstance(node, ast.Name) and node.id == "sys"


def _is_importlib_name(node: ast.expr) -> bool:
    return isinstance(node, ast.Name) and node.id == "importlib"


def scan_sys_path_mutation_source(
    text: str, *, rel_path: str = "<synthetic>"
) -> list[SysPathHit]:
    try:
        tree = ast.parse(text)
    except SyntaxError:  # pragma: no cover - defensive
        return []
    hits: list[SysPathHit] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and _is_sys_name(node.value):
            if node.attr in {"path", "path_hooks", "meta_path"}:
                hits.append(
                    {
                        "file": rel_path,
                        "line": node.lineno,
                        "kind": f"sys.{node.attr}",
                    }
                )
        elif isinstance(node, ast.Call):
            func = node.func
            if (
                isinstance(func, ast.Attribute)
                and func.attr == "addsitedir"
                and isinstance(func.value, ast.Name)
                and func.value.id == "site"
            ):
                hits.append(
                    {
                        "file": rel_path,
                        "line": node.lineno,
                        "kind": "site.addsitedir",
                    }
                )
            elif isinstance(func, ast.Attribute) and func.attr == "invalidate_caches":
                base = func.value
                if _is_importlib_name(base) or (
                    isinstance(base, ast.Attribute)
                    and base.attr == "importlib"
                    and isinstance(base.value, ast.Name)
                    and base.value.id == "importlib"
                ):
                    hits.append(
                        {
                            "file": rel_path,
                            "line": node.lineno,
                            "kind": "importlib.invalidate_caches",
                        }
                    )
    return hits


def _scan_roots(repo_root: Path, roots: tuple[str, ...]) -> list[SysPathHit]:
    hits: list[SysPathHit] = []
    for scan_root in roots:
        root = repo_root / scan_root
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.py")):
            rel = str(path.relative_to(repo_root))
            hits.extend(
                scan_sys_path_mutation_source(
                    path.read_text(encoding="utf-8"), rel_path=rel
                )
            )
    return hits


def scan_hard_zero_roots(repo_root: Path) -> list[SysPathHit]:
    return _scan_roots(repo_root, _HARD_ZERO_ROOTS)


def scan_tools_scripts(repo_root: Path) -> list[SysPathHit]:
    return _scan_roots(repo_root, _TOOLS_SCRIPTS_ROOTS)


def _per_file_counts(hits: list[SysPathHit]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for hit in hits:
        counts[hit["file"]] = counts.get(hit["file"], 0) + 1
    return counts


def _load_baseline() -> dict[str, object]:
    path = _REPO_ROOT / _BASELINE_PATH
    assert path.exists(), (
        f"Missing sys.path mutation baseline at {path}. Generate with "
        "`uv run python tests/test_sys_path_mutation_ratchet.py --update-baseline`."
    )
    return json.loads(path.read_text(encoding="utf-8"))


def _baseline_counts(baseline: dict[str, object]) -> dict[str, int]:
    counts = baseline["mutation_counts"]
    assert isinstance(counts, dict)
    return {str(k): int(v) for k, v in counts.items() if isinstance(v, int)}


@functools.cache
def _tools_scripts_counts() -> dict[str, int]:
    return _per_file_counts(scan_tools_scripts(_REPO_ROOT))


class TestSysPathMutationHardZero:
    def test_core_and_finland_have_zero_sys_path_mutation(self) -> None:
        hits = scan_hard_zero_roots(_REPO_ROOT)
        if hits:
            lines = [
                f"  {hit['file']}:{hit['line']}  {hit['kind']}"
                for hit in sorted(hits, key=lambda h: (h["file"], h["line"], h["kind"]))
            ]
            pytest.fail(
                "\n[SYS.PATH MUTATION] Forbidden import-path mutation in core/finland "
                f"({len(hits)} hit(s)):\n"
                + "\n".join(lines)
                + "\n\nProduction modules must not mutate sys.path or import hooks; "
                "use package installs or documented tooling bootstrap allowlists."
            )


class TestSysPathMutationToolsScriptsRatchet:
    def test_allowlist_covers_all_baseline_files(self) -> None:
        baseline = _load_baseline()
        counts = _baseline_counts(baseline)
        missing = sorted(set(counts) - _TOOLS_SCRIPTS_ALLOWLIST)
        assert not missing, (
            "Baseline files must appear in _TOOLS_SCRIPTS_ALLOWLIST:\n"
            + "\n".join(f"  {path}" for path in missing)
        )
        extra = sorted(_TOOLS_SCRIPTS_ALLOWLIST - set(counts))
        assert not extra, (
            "Allowlisted paths missing from baseline (run --update-baseline):\n"
            + "\n".join(f"  {path}" for path in extra)
        )

    def test_no_new_tools_scripts_mutation_site(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = _tools_scripts_counts()
        unallowlisted = sorted(set(current) - _TOOLS_SCRIPTS_ALLOWLIST)
        if unallowlisted:
            pytest.fail(
                "\n[SYS.PATH MUTATION] NEW sys.path/import-hook site outside allowlist:\n"
                + "\n".join(
                    f"  {rel}: {current[rel]} hit(s)" for rel in unallowlisted
                )
                + "\n\nAdd to _TOOLS_SCRIPTS_ALLOWLIST with a stated reason, or remove "
                "the bootstrap hack."
            )
        increases = [
            f"  {rel}: {count} hit(s) (baseline {allowed.get(rel, 0)})"
            for rel, count in sorted(current.items())
            if count > allowed.get(rel, 0)
        ]
        if increases:
            pytest.fail(
                "\n[SYS.PATH MUTATION] NEW hit(s) in allowlisted tooling:\n"
                + "\n".join(increases)
            )

    def test_ratchet_only_tightens(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = _tools_scripts_counts()
        decreases = [
            f"  {rel}: now {current.get(rel, 0)} (baseline {allowed_count})"
            for rel, allowed_count in sorted(allowed.items())
            if current.get(rel, 0) < allowed_count
        ]
        if decreases:
            pytest.fail(
                "\n[SYS.PATH MUTATION] Count DROPPED — lower the baseline:\n"
                + "\n".join(decreases)
                + "\n\n  uv run python tests/test_sys_path_mutation_ratchet.py "
                "--update-baseline"
            )

    def test_total_is_consistent_upper_bound(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = _tools_scripts_counts()
        total = baseline["total_mutation_hits"]
        assert isinstance(total, int)
        assert total == sum(allowed.values())
        assert sum(current.values()) <= total


class TestSysPathMutationGuardLiveness:
    _F = "src/lawvm/core/x.py"

    def test_sys_path_insert_is_flagged(self) -> None:
        hits = scan_sys_path_mutation_source(
            "import sys\nsys.path.insert(0, 'src')\n",
            rel_path=self._F,
        )
        assert any(hit["kind"] == "sys.path" for hit in hits)

    def test_sys_path_membership_read_is_flagged(self) -> None:
        hits = scan_sys_path_mutation_source(
            "import sys\nif 'src' not in sys.path:\n    pass\n",
            rel_path=self._F,
        )
        assert any(hit["kind"] == "sys.path" for hit in hits)

    def test_site_addsitedir_is_flagged(self) -> None:
        hits = scan_sys_path_mutation_source(
            "import site\nsite.addsitedir('/tmp/extra')\n",
            rel_path=self._F,
        )
        assert any(hit["kind"] == "site.addsitedir" for hit in hits)

    def test_importlib_invalidate_caches_is_flagged(self) -> None:
        hits = scan_sys_path_mutation_source(
            "import importlib\nimportlib.invalidate_caches()\n",
            rel_path=self._F,
        )
        assert any(hit["kind"] == "importlib.invalidate_caches" for hit in hits)

    def test_local_meta_path_variable_is_allowed(self) -> None:
        hits = scan_sys_path_mutation_source(
            "meta_path = task_dir / 'meta.json'\nmeta_path.write_text('{}')\n",
            rel_path="scripts/example.py",
        )
        assert hits == []


# Walks ``argv[1]`` and imports every module. A ModuleNotFoundError naming one
# of the repository-root first-party names (``argv[3:]``) means the installed
# package needs files that only exist in a checkout. ``argv[2]`` is an optional
# extra sys.path entry for synthetic packages ("" for the installed package).
_ISOLATED_IMPORT_PROBE = """
import importlib, json, pkgutil, sys
package, extra, first_party = sys.argv[1], sys.argv[2], set(sys.argv[3:])
if extra:
    sys.path.insert(0, extra)
failures = []
def note(name, error):
    missing = getattr(error, "name", None)
    if isinstance(error, ModuleNotFoundError) and missing and missing.split(".")[0] in first_party:
        failures.append([name, missing])
root = importlib.import_module(package)
for info in pkgutil.walk_packages(root.__path__, package + ".", onerror=lambda n: None):
    try:
        importlib.import_module(info.name)
    except ImportError as error:
        note(info.name, error)
print(json.dumps(failures))
"""


def _repo_root_first_party_names(repo_root: Path) -> list[str]:
    return sorted(
        entry.stem
        for entry in repo_root.iterdir()
        if entry.stem.isidentifier()
        and entry.stem != "src"
        and (entry.is_dir() or entry.suffix == ".py")
    )


def _isolated_import_failures(
    package: str, *, extra_path: str, first_party: list[str], cwd: Path
) -> list[list[str]]:
    """Import every module of ``package`` under ``python -I`` from ``cwd``.

    ``-I`` keeps the cwd, PYTHONPATH and user site off sys.path, so only the
    installed distributions are visible.
    """
    result = subprocess.run(
        [sys.executable, "-I", "-c", _ISOLATED_IMPORT_PROBE, package, extra_path, *first_party],
        cwd=cwd,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    failures: list[list[str]] = json.loads(result.stdout.strip().splitlines()[-1])
    return failures


class TestInstalledPackageNeedsNoRepoRoot:
    def test_every_lawvm_module_imports_without_repo_root(self, tmp_path: Path) -> None:
        failures = _isolated_import_failures(
            "lawvm",
            extra_path="",
            first_party=_repo_root_first_party_names(_REPO_ROOT),
            cwd=tmp_path,
        )
        assert failures == [], (
            "installed lawvm modules import repository-root packages that pyproject "
            f"does not install (module, missing package): {failures}"
        )

    def test_probe_flags_a_package_that_needs_a_repo_root_module(self, tmp_path: Path) -> None:
        package_dir = tmp_path / "site"
        (package_dir / "demo_pkg").mkdir(parents=True)
        (package_dir / "demo_pkg" / "__init__.py").write_text("", encoding="utf-8")
        (package_dir / "demo_pkg" / "uses_root.py").write_text(
            "from repo_only_pkg import helper\n", encoding="utf-8"
        )
        (package_dir / "demo_pkg" / "fine.py").write_text("import json\n", encoding="utf-8")
        failures = _isolated_import_failures(
            "demo_pkg",
            extra_path=str(package_dir),
            first_party=["repo_only_pkg"],
            cwd=tmp_path,
        )
        assert failures == [["demo_pkg.uses_root", "repo_only_pkg"]]


def _update_baseline() -> None:
    current = _tools_scripts_counts()
    assert set(current) <= _TOOLS_SCRIPTS_ALLOWLIST
    payload = {
        "_doc": (
            "Monotone sys.path/import-hook mutation ratchet for allowlisted tooling. "
            "Per-file hit counts in src/lawvm/tools and scripts/; may only fall. "
            "Regenerate: uv run python tests/test_sys_path_mutation_ratchet.py "
            "--update-baseline"
        ),
        "_allowlist_reasons": {
            path: _ALLOWLIST_REASONS[path] for path in sorted(_TOOLS_SCRIPTS_ALLOWLIST)
        },
        "mutation_counts": current,
        "total_mutation_hits": sum(current.values()),
    }
    out = _REPO_ROOT / _BASELINE_PATH
    out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {out} (total {payload['total_mutation_hits']})")


if __name__ == "__main__":

    if "--update-baseline" in sys.argv:
        _update_baseline()
    else:
        print(
            json.dumps(
                {
                    "hard_zero": scan_hard_zero_roots(_REPO_ROOT),
                    "tools_scripts": _per_file_counts(scan_tools_scripts(_REPO_ROOT)),
                },
                indent=2,
                default=str,
            )
        )
