"""Module ``__getattr__`` / lazy-export ownership inventory.

Scanner: ``scripts/inventory_module_getattr_lazy_exports.py``.
Baseline: ``tests/data/module_getattr_lazy_export_baseline.json``.

Semantic cone (core+substrate): bank package module ``__getattr__`` re-export
shims shrink-only; class ``__getattr__`` / ``__getattribute__`` /
``__delattr__`` hard-zero. Core reflection ratchet already owns core hard-zero.
Tooling class shims are banked under ``tooling_shim_sites``.
"""

import argparse
import functools
import json
from dataclasses import replace
from pathlib import Path

import pytest

from scripts.inventory_module_getattr_lazy_exports import (
    GetAttrHit,
    ModuleGetAttrCurtainError,
    bankable_semantic_site_keys,
    baseline_payload,
    evaluate_against_baseline,
    hard_zero_residuals,
    hard_zero_semantic_hits,
    load_baseline,
    main,
    scan_source,
    scan_tree,
    tooling_shim_site_keys,
)
from tests.test_core_reflection_ratchet import scan_core_reflection

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_module_getattr_lazy_export_ratchet")

_REPO_ROOT = Path(__file__).resolve().parents[1]


@functools.cache
def _cached_scan_tree():
    return scan_tree(repo_root=_REPO_ROOT)
_BASELINE_PATH = _REPO_ROOT / "tests/data/module_getattr_lazy_export_baseline.json"


def _empty_baseline() -> dict[str, object]:
    return {
        "banked_sites": [],
        "banked_site_multiplicities": {},
        "tooling_shim_sites": [],
        "tooling_shim_site_multiplicities": {},
    }


class TestModuleGetAttrCurtain:
    def test_no_hard_zero_residuals(self) -> None:
        _hits, residuals = _cached_scan_tree()
        hard = hard_zero_residuals(residuals)
        assert hard == [], (
            "Hard-zero residuals must be empty. Found:\n"
            + "\n".join(f"  {r.kind} {r.path} {r.detail}" for r in hard)
        )

    def test_no_semantic_class_getattr_hard_zero(self) -> None:
        hits, _residuals = _cached_scan_tree()
        hard = hard_zero_semantic_hits(hits)
        assert hard == [], (
            "Semantic class __getattr__/__getattribute__/__delattr__ must be empty:\n"
            + "\n".join(f"  {h.site_key}" for h in hard)
        )

    def test_core_reflection_confirms_zero_getattr_defs(self) -> None:
        """Core reflection confirms zero module/class hooks."""
        hits = scan_core_reflection(_REPO_ROOT)
        getattr_defs = [
            h
            for h in hits
            if h["kind"]
            in {
                "__getattr___def",
                "__getattribute___def",
                "__delattr___def",
            }
        ]
        assert getattr_defs == [], (
            "Core reflection must stay at zero __getattr__ defs:\n"
            + "\n".join(f"  {h['file']}:{h['line']} {h['kind']}" for h in getattr_defs)
        )

    def test_gate_clear_against_baseline(self) -> None:
        assert _BASELINE_PATH.exists(), (
            f"Missing {_BASELINE_PATH}; generate with "
            "`uv run python scripts/inventory_module_getattr_lazy_exports.py "
            "--update-baseline`."
        )
        hits, residuals = _cached_scan_tree()
        baseline = load_baseline(_BASELINE_PATH)
        evaluate_against_baseline(hits, residuals, baseline)
        assert len(bankable_semantic_site_keys(hits)) == 1
        assert len(tooling_shim_site_keys(hits)) >= 1

    def test_baseline_only_shrinks(self) -> None:
        hits, _residuals = _cached_scan_tree()
        baseline = load_baseline(_BASELINE_PATH)
        current = set(bankable_semantic_site_keys(hits))
        banked_raw = baseline.get("banked_sites", [])
        assert isinstance(banked_raw, list)
        banked = {str(item) for item in banked_raw}
        stale = sorted(banked - current)
        assert stale == [], (
            "Baseline lists paid-down module __getattr__ sites — shrink it:\n  "
            + "\n  ".join(stale)
        )
        tooling_current = set(tooling_shim_site_keys(hits))
        tooling_raw = baseline.get("tooling_shim_sites", [])
        assert isinstance(tooling_raw, list)
        tooling_banked = {str(item) for item in tooling_raw}
        stale_tooling = sorted(tooling_banked - tooling_current)
        assert stale_tooling == [], (
            "Baseline lists paid-down tooling shims — shrink it:\n  "
            + "\n  ".join(stale_tooling)
        )

    def test_new_unbanked_module_getattr_fails(self) -> None:
        hits = [
            GetAttrHit(
                path="src/lawvm/core/example.py",
                line=1,
                kind="module___getattr___def",
                owner="<module>",
                profile="semantic",
            )
        ]
        with pytest.raises(ModuleGetAttrCurtainError, match="New unbanked"):
            evaluate_against_baseline(
                hits, [], _empty_baseline()
            )

    def test_site_identity_ignores_line_but_not_owner(self) -> None:
        """Line movement is evidence drift; a new owner remains a new site."""
        original = GetAttrHit(
            path="src/lawvm/tools/export_transition_graph.py",
            line=1938,
            kind="class___getattr___def",
            owner="_OracleReadMemoizingCorpus",
            profile="tooling",
        )
        moved = replace(original, line=1947)
        assert moved.site_key == original.site_key

        baseline: dict[str, object] = {
            "banked_sites": [],
            "banked_site_multiplicities": {},
            "tooling_shim_sites": [original.site_key],
            "tooling_shim_site_multiplicities": {original.site_key: 1},
        }
        evaluate_against_baseline([moved], [], baseline)

        new_owner = replace(moved, owner="_AnotherCorpusShim")
        with pytest.raises(ModuleGetAttrCurtainError, match="New unbanked"):
            evaluate_against_baseline([new_owner], [], baseline)

    def test_duplicate_current_site_does_not_collapse(self) -> None:
        hit = GetAttrHit(
            path="src/lawvm/tools/example.py",
            line=10,
            kind="class___getattr___def",
            owner="_Shim",
            profile="tooling",
        )
        baseline = _empty_baseline()
        baseline["tooling_shim_sites"] = [hit.site_key]
        baseline["tooling_shim_site_multiplicities"] = {hit.site_key: 1}
        with pytest.raises(ModuleGetAttrCurtainError, match="multiplicities"):
            evaluate_against_baseline([hit, replace(hit, line=20)], [], baseline)

    def test_site_multiplicity_shrink_requires_baseline_refresh(self) -> None:
        hit = GetAttrHit(
            path="src/lawvm/tools/example.py",
            line=10,
            kind="class___getattr___def",
            owner="_Shim",
            profile="tooling",
        )
        baseline = _empty_baseline()
        baseline["tooling_shim_sites"] = [hit.site_key]
        baseline["tooling_shim_site_multiplicities"] = {hit.site_key: 2}
        with pytest.raises(ModuleGetAttrCurtainError, match="Stale tooling"):
            evaluate_against_baseline([hit], [], baseline)

    def test_semantic_multiplicity_shrink_requires_baseline_refresh(self) -> None:
        hit = GetAttrHit(
            path="src/lawvm/substrate/example.py",
            line=10,
            kind="module___getattr___def",
            owner="<module>",
            profile="semantic",
        )
        baseline = _empty_baseline()
        baseline["banked_sites"] = [hit.site_key]
        baseline["banked_site_multiplicities"] = {hit.site_key: 2}
        with pytest.raises(ModuleGetAttrCurtainError, match="Stale semantic"):
            evaluate_against_baseline([hit], [], baseline)

    def test_cli_check_rejects_stale_multiplicity(self, tmp_path: Path) -> None:
        payload = json.loads(_BASELINE_PATH.read_text(encoding="utf-8"))
        tooling = payload["tooling_shim_site_multiplicities"]
        assert isinstance(tooling, dict)
        key = "src/lawvm/tools/read_provision.py:class___getattr___def:_Shim"
        tooling[key] = 2
        candidate = tmp_path / "stale-baseline.json"
        candidate.write_text(json.dumps(payload), encoding="utf-8")
        with pytest.raises(ModuleGetAttrCurtainError, match="Stale tooling"):
            main(["--check", "--baseline", str(candidate)])

    def test_baseline_identity_arrays_and_multiplicities_must_match(self) -> None:
        key = "src/lawvm/substrate/__init__.py:module___getattr___def:<module>"
        duplicate = _empty_baseline()
        duplicate["banked_sites"] = [key, key]
        duplicate["banked_site_multiplicities"] = {key: 2}
        with pytest.raises(ModuleGetAttrCurtainError, match="duplicate"):
            evaluate_against_baseline([], [], duplicate)

        uncovered = _empty_baseline()
        uncovered["banked_sites"] = [key]
        uncovered["banked_site_multiplicities"] = {}
        with pytest.raises(ModuleGetAttrCurtainError, match="exactly cover"):
            evaluate_against_baseline([], [], uncovered)

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("schema_id", "lawvm.other_baseline"),
            ("schema_version", 1),
            ("site_key_format", "path:line:kind:owner"),
        ],
    )
    def test_baseline_loader_rejects_nonexact_schema(
        self, tmp_path: Path, field: str, value: object
    ) -> None:
        payload = json.loads(_BASELINE_PATH.read_text(encoding="utf-8"))
        payload[field] = value
        candidate = tmp_path / "baseline.json"
        candidate.write_text(json.dumps(payload), encoding="utf-8")
        with pytest.raises(ModuleGetAttrCurtainError, match=f"baseline {field}"):
            load_baseline(candidate)

    def test_semantic_class_getattr_is_hard_zero(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=(
                "class Carrier:\n"
                "    def __getattr__(self, name):\n"
                "        raise AttributeError(name)\n"
            ),
            profile="semantic",
        )
        assert residual is None
        assert hard_zero_semantic_hits(hits)
        with pytest.raises(ModuleGetAttrCurtainError, match="Hard-zero"):
            evaluate_against_baseline(
                hits, [], _empty_baseline()
            )


def _update_baseline() -> None:
    hits, residuals = _cached_scan_tree()
    if hard_zero_semantic_hits(hits) or hard_zero_residuals(residuals):
        raise SystemExit("Refusing to bank with hard-zero semantic hits present")
    payload = baseline_payload(hits)
    _BASELINE_PATH.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    banked = payload["banked_sites"]
    tooling = payload["tooling_shim_sites"]
    assert isinstance(banked, list) and isinstance(tooling, list)
    print(
        f"Wrote banked={len(banked)} tooling_shims={len(tooling)} to {_BASELINE_PATH}"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--update-baseline", action="store_true")
    args = parser.parse_args()
    if args.update_baseline:
        _update_baseline()
    else:
        raise SystemExit("pass --update-baseline")
