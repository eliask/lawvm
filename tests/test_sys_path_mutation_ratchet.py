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

import ast
import json
from pathlib import Path
from typing import TypedDict

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BASELINE_PATH = "tests/data/sys_path_mutation_ratchet_baseline.json"
_HARD_ZERO_ROOTS = ("src/lawvm/core", "src/lawvm/finland")
_TOOLS_SCRIPTS_ROOTS = ("src/lawvm/tools", "scripts")

# Paths that may reference sys.path / import hooks for standalone CLI bootstrap.
_TOOLS_SCRIPTS_ALLOWLIST: frozenset[str] = frozenset(
    {
        "src/lawvm/tools/corrigendum.py",
        "scripts/acquire_ee_corpus.py",
        "scripts/acquire_eu_amenders.py",
        "scripts/acquire_eu_consolidations.py",
        "scripts/acquire_poland_official_pdfs.py",
        "scripts/acquire_poland_source_stack.py",
        "scripts/attach_poland_checkpoint.py",
        "scripts/audit_adjudications.py",
        "scripts/audit_invariants.py",
        "scripts/audit_poland_amendment_completeness.py",
        "scripts/audit_poland_checkpoint_preamble.py",
        "scripts/audit_poland_relations.py",
        "scripts/audit_synthetic_label_leak.py",
        "scripts/audit_warnings.py",
        "scripts/bench_simple.py",
        "scripts/benchmark_poland_replay.py",
        "scripts/build_poland_checkpoint_index.py",
        "scripts/cache_finlex_html.py",
        "scripts/capture_gold.py",
        "scripts/census_poland_amendments.py",
        "scripts/census_poland_eu_relations.py",
        "scripts/census_poland_sources.py",
        "scripts/classify_poland_farchive.py",
        "scripts/ee_batch_quality.py",
        "scripts/ee_census.py",
        "scripts/ee_consolidation_error_candidates.py",
        "scripts/ee_replayability_frontier.py",
        "scripts/ee_witness_attribution.py",
        "scripts/execute_poland_checkpoint_acquisition.py",
        "scripts/execute_poland_history_closure.py",
        "scripts/html_oracle_bench.py",
        "scripts/html_section_extractor.py",
        "scripts/import_poland_eli.py",
        "scripts/inventory_complexity.py",
        "scripts/inventory_module_roles.py",
        "scripts/inventory_python_language_features.py",
        "scripts/inventory_python_profile_assignment.py",
        "scripts/inventory_semantic_ambient_effects.py",
        "scripts/inventory_icontract_usage.py",
        "scripts/inventory_semantic_exc_lazy_async.py",
        "scripts/inventory_python_capability_gates.py",
        "scripts/inventory_semantic_effect_audit.py",
        "scripts/llm_extract_bench.py",
        "scripts/measure_drift.py",
        "scripts/migrate_to_farchive.py",
        "scripts/plan_poland_history_closure.py",
        "scripts/rebuild_poland_source_account.py",
        "scripts/run_attribution.py",
        "scripts/uk_broad_baseline.py",
        "scripts/uk_prospective_commencement_scan.py",
        "scripts/uk_repeal_semantics_scan.py",
        "scripts/uk_si_commencement_audit.py",
        "scripts/uk_si_semantics_scan.py",
        "scripts/w6_target_column_accessor_parity.py",
    }
)

_ALLOWLIST_REASONS: dict[str, str] = {
    "src/lawvm/tools/corrigendum.py": "standalone corrigendum CLI bootstraps src/ on sys.path",
    "scripts/acquire_ee_corpus.py": "standalone acquisition script bootstraps src/",
    "scripts/acquire_eu_amenders.py": "standalone acquisition script bootstraps repository root",
    "scripts/acquire_eu_consolidations.py": "standalone acquisition script bootstraps repository root",
    "scripts/acquire_poland_official_pdfs.py": "standalone acquisition script bootstraps repository root",
    "scripts/acquire_poland_source_stack.py": "standalone acquisition script bootstraps repository root",
    "scripts/attach_poland_checkpoint.py": "standalone checkpoint script bootstraps repository root",
    "scripts/audit_adjudications.py": "standalone audit script bootstraps src/",
    "scripts/audit_invariants.py": "standalone audit script bootstraps src/",
    "scripts/audit_poland_amendment_completeness.py": "standalone audit script bootstraps repository root",
    "scripts/audit_poland_checkpoint_preamble.py": "standalone audit script bootstraps repository root",
    "scripts/audit_poland_relations.py": "standalone audit script bootstraps repository root",
    "scripts/audit_synthetic_label_leak.py": "standalone audit script bootstraps src/",
    "scripts/audit_warnings.py": "standalone audit script bootstraps src/",
    "scripts/bench_simple.py": "standalone bench script bootstraps src/",
    "scripts/benchmark_poland_replay.py": "standalone bench script bootstraps repository root",
    "scripts/build_poland_checkpoint_index.py": "standalone index script bootstraps repository root",
    "scripts/cache_finlex_html.py": "standalone cache script bootstraps src/",
    "scripts/capture_gold.py": "standalone capture script bootstraps src/",
    "scripts/census_poland_amendments.py": "standalone census script bootstraps repository root",
    "scripts/census_poland_eu_relations.py": "standalone census script bootstraps repository root",
    "scripts/census_poland_sources.py": "standalone census script bootstraps repository root",
    "scripts/classify_poland_farchive.py": "standalone classifier bootstraps repository root",
    "scripts/ee_batch_quality.py": "standalone EE quality script bootstraps src/",
    "scripts/ee_census.py": "standalone EE census script bootstraps src/",
    "scripts/ee_consolidation_error_candidates.py": "standalone EE script bootstraps src/",
    "scripts/ee_replayability_frontier.py": "standalone EE frontier script bootstraps src/",
    "scripts/ee_witness_attribution.py": "standalone EE attribution script bootstraps src/",
    "scripts/execute_poland_checkpoint_acquisition.py": "standalone acquisition script bootstraps repository root",
    "scripts/execute_poland_history_closure.py": "standalone closure script bootstraps repository root",
    "scripts/html_oracle_bench.py": "standalone bench script bootstraps src/",
    "scripts/html_section_extractor.py": "standalone extractor bootstraps src/",
    "scripts/import_poland_eli.py": "standalone import script bootstraps repository root",
    "scripts/inventory_complexity.py": "inventory runner temporarily prepends src/ for imports",
    "scripts/inventory_module_roles.py": "inventory runner temporarily prepends src/ for imports",
    "scripts/inventory_python_language_features.py": "inventory runner temporarily prepends src/ for imports",
    "scripts/inventory_python_profile_assignment.py": "inventory runner temporarily prepends repo root for imports",
    "scripts/inventory_semantic_ambient_effects.py": "inventory runner temporarily prepends repo root for imports",
    "scripts/inventory_icontract_usage.py": "inventory runner temporarily prepends repo root for imports",
    "scripts/inventory_semantic_exc_lazy_async.py": "inventory runner temporarily prepends repo root for imports",
    "scripts/inventory_python_capability_gates.py": "inventory runner temporarily prepends repo root for imports",
    "scripts/inventory_semantic_effect_audit.py": "inventory runner temporarily prepends repo root for imports",
    "scripts/llm_extract_bench.py": "standalone bench script bootstraps src/",
    "scripts/measure_drift.py": "standalone drift script bootstraps src/",
    "scripts/migrate_to_farchive.py": "standalone migration script bootstraps src/",
    "scripts/plan_poland_history_closure.py": "standalone planner bootstraps repository root",
    "scripts/rebuild_poland_source_account.py": "standalone rebuild script bootstraps repository root",
    "scripts/run_attribution.py": "standalone attribution script bootstraps src/",
    "scripts/uk_broad_baseline.py": "standalone UK baseline script bootstraps src/",
    "scripts/uk_prospective_commencement_scan.py": "standalone UK scan bootstraps src/",
    "scripts/uk_repeal_semantics_scan.py": "standalone UK scan bootstraps src/",
    "scripts/uk_si_commencement_audit.py": "standalone UK audit bootstraps src/",
    "scripts/uk_si_semantics_scan.py": "standalone UK scan bootstraps src/",
    "scripts/w6_target_column_accessor_parity.py": "standalone parity script bootstraps repository root",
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
        current = _per_file_counts(scan_tools_scripts(_REPO_ROOT))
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
        current = _per_file_counts(scan_tools_scripts(_REPO_ROOT))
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
        current = _per_file_counts(scan_tools_scripts(_REPO_ROOT))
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


def _update_baseline() -> None:
    current = _per_file_counts(scan_tools_scripts(_REPO_ROOT))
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
    import sys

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
