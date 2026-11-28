"""Third-party object-protocol curtain (PY-703 / PY-711).

Scanner: ``scripts/inventory_third_party_object_protocols.py``.
Baseline: ``tests/data/third_party_object_protocols_baseline.json``.

Hard-zero: lxml outside named boundary modules; pyarrow / ortools anywhere in
core+substrate; parse_failure / unknown_kind. Shrink-only bank: lxml import +
``etree._Element`` annotations on ``xml_parse.py`` and ``akn_projection.py``.
"""

import functools
import argparse
import json
from pathlib import Path

import pytest

from scripts.inventory_third_party_object_protocols import (
    LXML_BOUNDARY_MODULES,
    ThirdPartyHit,
    ThirdPartyProtocolCurtainError,
    bankable_site_keys,
    baseline_payload,
    evaluate_against_baseline,
    hard_zero_hits,
    hard_zero_residuals,
    load_baseline,
    scan_source,
    scan_tree,
    site_multiplicities,
)

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_third_party_object_protocols_ratchet")

_REPO_ROOT = Path(__file__).resolve().parents[1]


@functools.cache
def _cached_scan_tree(repo_root: Path):
    """Run the full-tree scan once per test module."""
    return scan_tree(repo_root)

_BASELINE_PATH = _REPO_ROOT / "tests/data/third_party_object_protocols_baseline.json"


class TestThirdPartyObjectProtocolsCurtain:
    def test_allowlist_is_exact_and_small(self) -> None:
        assert LXML_BOUNDARY_MODULES == frozenset(
            {
                "src/lawvm/core/xml_parse.py",
                "src/lawvm/core/akn_projection.py",
            }
        )

    def test_no_hard_zero_residuals(self) -> None:
        _hits, residuals = _cached_scan_tree(_REPO_ROOT)
        hard = hard_zero_residuals(residuals)
        assert hard == [], (
            "Hard-zero residuals must be empty. Found:\n"
            + "\n".join(f"  {r.kind} {r.path} {r.detail}" for r in hard)
        )

    def test_no_hard_zero_hits(self) -> None:
        hits, _residuals = _cached_scan_tree(_REPO_ROOT)
        hard = hard_zero_hits(hits)
        assert hard == [], (
            "Hard-zero third-party protocol sites:\n"
            + "\n".join(f"  {h.site_key}" for h in hard)
        )

    def test_gate_clear_against_baseline(self) -> None:
        assert _BASELINE_PATH.exists(), (
            f"Missing {_BASELINE_PATH}; generate with "
            "`uv run python scripts/inventory_third_party_object_protocols.py "
            "--update-baseline`."
        )
        hits, residuals = _cached_scan_tree(_REPO_ROOT)
        baseline = load_baseline(_BASELINE_PATH)
        evaluate_against_baseline(hits, residuals, baseline)
        assert len(bankable_site_keys(hits)) >= 2

    def test_baseline_only_shrinks(self) -> None:
        hits, _residuals = _cached_scan_tree(_REPO_ROOT)
        baseline = load_baseline(_BASELINE_PATH)
        current = set(bankable_site_keys(hits))
        banked_raw = baseline.get("banked_sites", [])
        assert isinstance(banked_raw, list)
        banked = {str(item) for item in banked_raw}
        stale = sorted(banked - current)
        assert stale == [], (
            "Baseline lists paid-down third-party sites — shrink it:\n  "
            + "\n  ".join(stale)
        )

    def test_production_lxml_confined_to_allowlist(self) -> None:
        hits, _ = _cached_scan_tree(_REPO_ROOT)
        paths = {h.path for h in hits}
        assert paths <= LXML_BOUNDARY_MODULES

    def test_new_unbanked_boundary_lxml_fails(self) -> None:
        hits = [
            ThirdPartyHit(
                path="src/lawvm/core/xml_parse.py",
                module="lawvm.core.xml_parse",
                line=999,
                kind="tp_lxml_import",
                label="lxml.etree",
            )
        ]
        with pytest.raises(ThirdPartyProtocolCurtainError, match="New unbanked"):
            evaluate_against_baseline(hits, [], {"banked_sites": []})

    def test_lxml_outside_boundary_is_hard_zero(self) -> None:
        src = "from lxml import etree\n"
        hits, residual = scan_source(
            rel_path="src/lawvm/core/tree_ops.py",
            module="lawvm.core.tree_ops",
            text=src,
        )
        assert residual is None
        assert any(h.kind == "tp_lxml_import_outside_boundary" for h in hits)
        with pytest.raises(ThirdPartyProtocolCurtainError, match="Hard-zero"):
            evaluate_against_baseline(hits, [], {"banked_sites": []})

    def test_element_annotation_outside_boundary_is_hard_zero(self) -> None:
        src = (
            "from lxml import etree\n"
            "def take(root: etree._Element) -> None:\n"
            "    return None\n"
        )
        hits, residual = scan_source(
            rel_path="src/lawvm/core/ir.py",
            module="lawvm.core.ir",
            text=src,
        )
        assert residual is None
        assert any(
            h.kind == "tp_lxml_element_annotation_outside_boundary" for h in hits
        )

    def test_boundary_lxml_import_is_bankable(self) -> None:
        src = "from lxml import etree\n"
        hits, residual = scan_source(
            rel_path="src/lawvm/core/xml_parse.py",
            module="lawvm.core.xml_parse",
            text=src,
        )
        assert residual is None
        assert any(h.kind == "tp_lxml_import" for h in hits)
        assert not hard_zero_hits(hits)

    def test_pyarrow_import_is_hard_zero_in_cone(self) -> None:
        src = "import pyarrow as pa\n"
        hits, residual = scan_source(
            rel_path="src/lawvm/core/timeline.py",
            module="lawvm.core.timeline",
            text=src,
        )
        assert residual is None
        assert any(h.kind == "tp_pyarrow_import" for h in hits)

    def test_ortools_import_is_hard_zero_in_cone(self) -> None:
        src = "from ortools.sat.python import cp_model\n"
        hits, residual = scan_source(
            rel_path="src/lawvm/substrate/example.py",
            module="lawvm.substrate.example",
            text=src,
        )
        assert residual is None
        assert any(h.kind == "tp_ortools_import" for h in hits)

    def test_pyarrow_annotation_is_hard_zero(self) -> None:
        src = (
            "import pyarrow as pa\n"
            "def emit(table: pa.Table) -> None:\n"
            "    return None\n"
        )
        hits, residual = scan_source(
            rel_path="src/lawvm/core/example.py",
            module="lawvm.core.example",
            text=src,
        )
        assert residual is None
        assert any(h.kind == "tp_pyarrow_annotation" for h in hits)

    def test_ordinary_ir_annotation_not_flagged(self) -> None:
        src = (
            "from lawvm.core.ir import IRNode\n"
            "def walk(node: IRNode) -> IRNode:\n"
            "    return node\n"
        )
        hits, residual = scan_source(
            rel_path="src/lawvm/core/tree_ops.py",
            module="lawvm.core.tree_ops",
            text=src,
        )
        assert residual is None
        assert hits == []

    def test_site_key_survives_blank_line_insertion(self) -> None:
        source = "from lxml import etree\n"
        first, _ = scan_source(
            rel_path="src/lawvm/core/xml_parse.py",
            module="lawvm.core.xml_parse",
            text=source,
        )
        second, _ = scan_source(
            rel_path="src/lawvm/core/xml_parse.py",
            module="lawvm.core.xml_parse",
            text="\n\n" + source,
        )
        assert [hit.site_key for hit in first] == [hit.site_key for hit in second]
        assert first[0].line != second[0].line

    def test_import_aliases_are_distinct_structural_slots(self) -> None:
        source = "import lxml as first\nimport lxml as second\n"
        hits, residual = scan_source(
            rel_path="src/lawvm/core/xml_parse.py",
            module="lawvm.core.xml_parse",
            text=source,
        )
        assert residual is None
        assert len(hits) == 2
        assert {hit.label for hit in hits} == {
            "import:lxml:as=first",
            "import:lxml:as=second",
        }
        assert len({hit.site_key for hit in hits}) == 2

    def test_structurally_distinct_same_owner_annotations_are_reorder_stable(
        self,
    ) -> None:
        first_source = (
            "class Holder:\n"
            "    root: etree._Element\n"
            "    root: lxml.etree._Element\n"
        )
        second_source = (
            "class Holder:\n"
            "    root: lxml.etree._Element\n"
            "    root: etree._Element\n"
        )
        first, residual = scan_source(
            rel_path="src/lawvm/core/xml_parse.py",
            module="lawvm.core.xml_parse",
            text=first_source,
        )
        second, second_residual = scan_source(
            rel_path="src/lawvm/core/xml_parse.py",
            module="lawvm.core.xml_parse",
            text=second_source,
        )
        assert residual is None
        assert second_residual is None
        assert len({hit.site_key for hit in first}) == 2
        assert all("ast=" in hit.site_key for hit in first)
        assert {hit.site_key for hit in first} == {hit.site_key for hit in second}

    def test_exact_duplicate_annotations_use_explicit_multiplicity(self) -> None:
        source = (
            "class Holder:\n"
            "    root: etree._Element\n"
            "    root: etree._Element\n"
        )
        hits, residual = scan_source(
            rel_path="src/lawvm/core/xml_parse.py",
            module="lawvm.core.xml_parse",
            text=source,
        )
        assert residual is None
        assert len(hits) == 2
        assert hits[0].site_key == hits[1].site_key
        key = hits[0].site_key
        assert site_multiplicities(hits) == {key: 2}
        with pytest.raises(
            ThirdPartyProtocolCurtainError, match="identity multiplicity mismatch"
        ):
            evaluate_against_baseline(hits, [], {"banked_sites": [key]})
        counted = baseline_payload(hits)
        assert counted["banked_site_multiplicities"] == {key: 2}
        evaluate_against_baseline(hits, [], counted)

    def test_annotation_roles_and_qualified_owners_are_distinct(self) -> None:
        source = (
            "class Left:\n"
            "    root: etree._Element\n"
            "class Right:\n"
            "    root: etree._Element\n"
        )
        hits, residual = scan_source(
            rel_path="src/lawvm/core/xml_parse.py",
            module="lawvm.core.xml_parse",
            text=source,
        )
        assert residual is None
        assert [hit.owner for hit in hits] == ["Left", "Right"]
        assert [hit.label for hit in hits] == ["field:root", "field:root"]
        assert len({hit.site_key for hit in hits}) == 2


def _update_baseline() -> None:
    hits, residuals = _cached_scan_tree(_REPO_ROOT)
    assert residuals == [], residuals
    payload = baseline_payload(hits)
    _BASELINE_PATH.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"Wrote {len(bankable_site_keys(hits))} banked sites to {_BASELINE_PATH}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--update-baseline", action="store_true")
    args = parser.parse_args()
    if args.update_baseline:
        _update_baseline()
    else:
        raise SystemExit("pass --update-baseline or run via pytest")
