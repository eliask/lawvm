"""Python capability gate ratchets (PY-223 / PY-803 / PY-703 day-one + PY-803 day-two).

Enforcement: ``notes/LAWVM_PYTHON_ENFORCEMENT_SPEC.md`` §4.5a / §4.6,
``notes/LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md`` §PY-223 / §PY-803 / §PY-703.
Scanner: ``scripts/inventory_python_capability_gates.py``.
Baseline: ``tests/data/python_capability_gates_baseline.json``.

Hard-zero: parse failures, unknown scanner kinds, all PY-803 doc anti-patterns,
PY-803 load-bearing doc section omissions on the closed allowlist, and PY-703
live-sqlite-cursor export stubs. Banked shrink-only: dunder debt and known
permissive XML/HTML recovery call sites.

Does not prove semantic correctness, full docstring section coverage beyond the
closed allowlist, or full parser/store boundary audit coverage.
"""

import functools
import argparse
import json
from pathlib import Path
from typing import cast

from scripts.inventory_python_capability_gates import (
    GATE_SPECS,
    KNOWN_KINDS,
    LOAD_BEARING_DOC_SECTION_REQUIREMENTS,
    build_capability_gates_report,
    assert_capability_gates,
    bankable_site_keys,
    baseline_payload,
    evaluate_against_baseline,
    hard_zero_hits,
    hard_zero_residuals,
    load_baseline,
    scan_source,
)
import pytest

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_python_capability_gates_ratchet")

_REPO_ROOT = Path(__file__).resolve().parents[1]


@functools.cache
def _cached_build_capability_gates_report(repo_root: Path):
    """Run the full-tree scan once per test module."""
    return build_capability_gates_report(repo_root)

_BASELINE_PATH = _REPO_ROOT / "tests/data/python_capability_gates_baseline.json"
_SAMPLE = "src/lawvm/core/tree_ops.py"


class TestPythonCapabilityGatesScanIntegrity:
    def test_known_kinds_cover_day_one_scope(self) -> None:
        assert {
            "status_bool_dunder",
            "custom_eq_hash_dunder",
            "dataclass_order_true",
            "inert_deep_ownership_dunder",
            "permissive_xml_recovery",
            "docstring_runtime_parse",
            "docstring_missing_section",
            "live_sqlite_cursor_export",
        } <= KNOWN_KINDS

    def test_load_bearing_doc_allowlist_is_non_empty_and_small(self) -> None:
        assert 1 <= len(LOAD_BEARING_DOC_SECTION_REQUIREMENTS) <= 8

    def test_gate_specs_partition_bankable_and_hard_zero(self) -> None:
        for gate, spec in GATE_SPECS.items():
            assert spec["bankable_kinds"].isdisjoint(spec["hard_zero_kinds"]), gate


class TestPythonCapabilityGatesRatchet:
    def test_no_hard_zero_residuals(self) -> None:
        report = _cached_build_capability_gates_report(_REPO_ROOT)
        hard = hard_zero_residuals(report)
        assert hard == [], (
            "Hard-zero residuals (parse_failure/unknown_kind) must be empty. Found:\n"
            + "\n".join(f"  {row}" for row in hard[:20])
        )

    def test_no_hard_zero_hits(self) -> None:
        report = _cached_build_capability_gates_report(_REPO_ROOT)
        hard = hard_zero_hits(report)
        assert hard == [], (
            "Hard-zero capability hits (doc anti-patterns, live cursor export) "
            "must be empty. Found:\n"
            + "\n".join(f"  {row}" for row in hard[:20])
        )

    def test_gate_clear_against_baseline(self) -> None:
        assert _BASELINE_PATH.exists(), (
            f"Missing {_BASELINE_PATH}; generate with "
            "`uv run python scripts/inventory_python_capability_gates.py "
            "--update-baseline`."
        )
        report = assert_capability_gates(_REPO_ROOT, baseline_path=_BASELINE_PATH)
        assert isinstance(report["gate_kind_counts"], dict)
        # Paid-down target is hard-zero bankable hits (empty bank); guard-liveness
        # for the scanner lives in TestPythonCapabilityGatesGuardLiveness.
        assert cast(int, report["hit_count"]) == len(bankable_site_keys(report))
        baseline = load_baseline(_BASELINE_PATH)
        banked_raw = baseline.get("banked_sites", [])
        assert isinstance(banked_raw, list)
        assert cast(int, report["hit_count"]) == len(banked_raw)

    def test_baseline_only_shrinks(self) -> None:
        report = _cached_build_capability_gates_report(_REPO_ROOT)
        baseline = load_baseline(_BASELINE_PATH)
        current = bankable_site_keys(report)
        banked_raw = baseline.get("banked_sites", [])
        assert isinstance(banked_raw, list)
        banked = {str(item) for item in banked_raw}
        stale = sorted(banked - current)
        assert stale == [], (
            "Baseline lists paid-down capability sites — shrink the baseline:\n  "
            + "\n  ".join(stale)
        )

    def test_new_unbanked_site_fails_evaluation(self) -> None:
        report = {
            "hits": [
                {
                    "gate": "dunder",
                    "path": "src/lawvm/core/example.py",
                    "line": 1,
                    "kind": "status_bool_dunder",
                    "label": "__bool__",
                    "class_name": "Example",
                }
            ],
            "residuals": [],
        }
        baseline = {"banked_sites": []}
        violations = evaluate_against_baseline(
            cast(dict[str, object], report),
            cast(dict[str, object], baseline),
        )
        assert any(item.startswith("NEW bankable site:") for item in violations)


class TestPythonCapabilityGatesGuardLiveness:
    def test_status_bool_on_frozen_dataclass_is_flagged(self) -> None:
        text = """
from dataclasses import dataclass

@dataclass(frozen=True, slots=True)
class Ledger:
    items: tuple[str, ...] = ()

    def __bool__(self) -> bool:
        return bool(self.items)
"""
        hits, residual = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text=text,
            gates=frozenset({"dunder"}),
        )
        assert residual is None
        assert any(hit.kind == "status_bool_dunder" for hit in hits)

    def test_guarded_bool_dunder_is_not_status_bool(self) -> None:
        text = """
from dataclasses import dataclass

@dataclass(frozen=True, slots=True)
class Status:
    value: str = "x"

    def __bool__(self) -> bool:
        raise TypeError("no truth value")
"""
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text=text,
            gates=frozenset({"dunder"}),
        )
        assert not any(hit.kind == "status_bool_dunder" for hit in hits)

    def test_frozen_mapping_protocol_mechanics_are_not_semantic_dunders(self) -> None:
        text = """
from collections.abc import Mapping as ImportedMapping
from dataclasses import dataclass

@dataclass(frozen=True, slots=True, eq=False)
class FrozenMap(ImportedMapping[str, int]):
    values: tuple[tuple[str, int], ...] = ()

    def __getitem__(self, key: str) -> int:
        raise KeyError(key)

    def __iter__(self):
        return iter(())

    def __len__(self) -> int:
        return len(self.values)
"""
        hits, residual = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text=text,
            gates=frozenset({"dunder"}),
        )
        assert residual is None
        assert not any(
            hit.kind in {"custom_eq_hash_dunder", "inert_deep_ownership_dunder"}
            for hit in hits
        )

    def test_frozen_mapping_custom_equality_remains_visible(self) -> None:
        text = """
from collections.abc import Mapping
from dataclasses import dataclass

@dataclass(frozen=True, slots=True, eq=False)
class FrozenMap(Mapping[str, int]):
    def __getitem__(self, key: str) -> int:
        raise KeyError(key)

    def __iter__(self):
        return iter(())

    def __len__(self) -> int:
        return 0

    def __eq__(self, other: object) -> bool:
        return True
"""
        hits, residual = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text=text,
            gates=frozenset({"dunder"}),
        )
        assert residual is None
        assert any(hit.kind == "custom_eq_hash_dunder" for hit in hits)

    def test_docstring_runtime_parse_is_hard_zero(self) -> None:
        text = "import inspect\nvalue = inspect.getdoc(fn)\n"
        hits, _ = scan_source(
            rel_path="src/lawvm/core/example.py",
            module="lawvm.core.example",
            text=text,
            gates=frozenset({"doc"}),
        )
        assert len(hits) == 1
        assert hits[0].kind == "docstring_runtime_parse"

    def test_permissive_xml_recovery_is_flagged(self) -> None:
        text = "root = parse_corpus_xml(data, recover=True)\n"
        hits, _ = scan_source(
            rel_path="src/lawvm/norway/grafter.py",
            module="lawvm.norway.grafter",
            text=text,
            gates=frozenset({"parser"}),
        )
        assert len(hits) == 1
        assert hits[0].kind == "permissive_xml_recovery"

    def test_load_bearing_doc_sections_present_on_allowlist(self) -> None:
        report = _cached_build_capability_gates_report(_REPO_ROOT)
        missing = [
            row
            for row in hard_zero_hits(report)
            if row.get("kind") == "docstring_missing_section"
        ]
        assert missing == [], (
            "Load-bearing allowlist symbols must declare required doc sections:\n"
            + "\n".join(f"  {row}" for row in missing[:20])
        )

    def test_docstring_section_inventory_flags_missing_section(self) -> None:
        from scripts.inventory_python_capability_gates import _scan_load_bearing_doc_sections

        text = '''
def verify_artifact_metadata(metadata):
    """Verify metadata without Returns section."""
    return metadata
'''
        # Scanner requires paths under repo_root; keep the fixture out of tracked tests/.
        tmp_root = _REPO_ROOT / ".tmp" / "doc_section_gate_test"
        tmp_root.mkdir(parents=True, exist_ok=True)
        path = tmp_root / "compile_metadata_verify.py"
        path.write_text(text, encoding="utf-8")
        try:
            hits, residuals = _scan_load_bearing_doc_sections(
                _REPO_ROOT,
                modules={
                    "lawvm.core.compile_metadata_verify": path,
                    "lawvm.core.xml_parse": _REPO_ROOT / "src/lawvm/core/xml_parse.py",
                    "lawvm.core.regex_safety": _REPO_ROOT / "src/lawvm/core/regex_safety.py",
                },
            )
        finally:
            path.unlink(missing_ok=True)
        assert residuals == []
        missing_returns = [
            hit for hit in hits if hit.label == "verify_artifact_metadata:Returns"
        ]
        assert len(missing_returns) == 1
        assert missing_returns[0].kind == "docstring_missing_section"

    def test_overload_stub_is_not_the_documented_symbol(self) -> None:
        from scripts.inventory_python_capability_gates import _scan_load_bearing_doc_sections

        text = '''
from typing import overload


@overload
def compile_classifier_regex(pattern: str) -> int: ...
@overload
def compile_classifier_regex(pattern: bytes) -> int: ...
def compile_classifier_regex(pattern):
    """Compile.

    Returns:
        A pattern.

    Raises:
        ValueError: when unsafe.
    """
    return 0
'''
        tmp_root = _REPO_ROOT / ".tmp" / "doc_section_gate_test"
        tmp_root.mkdir(parents=True, exist_ok=True)
        path = tmp_root / "regex_safety_overload.py"
        path.write_text(text, encoding="utf-8")
        try:
            hits, residuals = _scan_load_bearing_doc_sections(
                _REPO_ROOT,
                modules={
                    "lawvm.core.compile_metadata_verify": _REPO_ROOT
                    / "src/lawvm/core/compile_metadata_verify.py",
                    "lawvm.core.xml_parse": _REPO_ROOT / "src/lawvm/core/xml_parse.py",
                    "lawvm.core.regex_safety": path,
                },
            )
        finally:
            path.unlink(missing_ok=True)
        assert residuals == []
        assert [h for h in hits if "compile_classifier_regex" in h.label] == []

    def test_docstring_section_inventory_accepts_args_as_inputs(self) -> None:
        from scripts.inventory_python_capability_gates import _doc_section_satisfied

        present = {"Args", "Returns", "Raises"}
        assert _doc_section_satisfied("Inputs", present)

    def test_canonical_xml_parse_owner_is_not_flagged(self) -> None:
        text = """
from lxml import etree
parser = etree.XMLParser(recover=True)
"""
        hits, _ = scan_source(
            rel_path="src/lawvm/core/xml_parse.py",
            module="lawvm.core.xml_parse",
            text=text,
            gates=frozenset({"parser"}),
        )
        assert hits == []


class TestPythonCapabilityGatesShardOwnership:
    def test_inventory_script_in_core_discipline_shard(self) -> None:
        from scripts.test_shard import SHARD_PATTERNS, TOOLING_SHARD_PATHS

        assert "scripts/inventory_python_capability_gates.py" in TOOLING_SHARD_PATHS
        assert "core_discipline_gates" in TOOLING_SHARD_PATHS[
            "scripts/inventory_python_capability_gates.py"
        ]
        assert "test_python_capability_gates_ratchet.py" in SHARD_PATTERNS[
            "core_discipline_gates"
        ]


def _update_baseline() -> None:
    report = _cached_build_capability_gates_report(_REPO_ROOT)
    if hard_zero_residuals(report) or hard_zero_hits(report):
        raise SystemExit(
            f"Refusing to bank hard-zero residuals/hits: "
            f"{hard_zero_residuals(report)} {hard_zero_hits(report)}"
        )
    payload = baseline_payload(report)
    banked_sites = cast(list[str], payload["banked_sites"])
    _BASELINE_PATH.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(
        f"wrote {_BASELINE_PATH} (banked={len(banked_sites)}, "
        f"counts={payload['gate_kind_counts']})"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--update-baseline", action="store_true")
    args = parser.parse_args()
    if args.update_baseline:
        _update_baseline()
    else:
        raise SystemExit("pass --update-baseline or run via pytest")
