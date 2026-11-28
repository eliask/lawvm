"""Class-pattern profile curtain (PY-142 / Packet1 #3).

Scanner: ``scripts/inventory_class_pattern_profile.py``.
Baseline: ``tests/data/class_pattern_profile_baseline.json``.
"""

import functools
from pathlib import Path

import pytest

from scripts.inventory_class_pattern_profile import (
    ClassPatternProfileError,
    baseline_payload,
    evaluate_against_baseline,
    hard_zero_hits,
    hard_zero_residuals,
    load_baseline,
    scan_source,
    scan_tree,
)

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_class_pattern_profile_ratchet")

_REPO_ROOT = Path(__file__).resolve().parents[1]


@functools.cache
def _cached_scan_tree(repo_root: Path):
    """Run the full-tree scan once per test module."""
    return scan_tree(repo_root)

_BASELINE_PATH = _REPO_ROOT / "tests/data/class_pattern_profile_baseline.json"


class TestClassPatternProfileCurtain:
    def test_production_waist_has_no_hard_zero_hits(self) -> None:
        hits, residuals = _cached_scan_tree(_REPO_ROOT)
        assert hard_zero_residuals(residuals) == []
        assert hard_zero_hits(hits) == []

    def test_gate_clear_against_baseline(self) -> None:
        assert _BASELINE_PATH.exists()
        hits, residuals = _cached_scan_tree(_REPO_ROOT)
        evaluate_against_baseline(hits, residuals, load_baseline(_BASELINE_PATH))

    def test_property_class_pattern_bind_is_hard_zero(self) -> None:
        # Use a real frozen carrier property from the waist index.
        src = (
            "from lawvm.core.promotion_chain_carriers.evidence import AdjudicationDecision\n"
            "def f(x: object) -> object:\n"
            "    match x:\n"
            "        case AdjudicationDecision(status=n):\n"
            "            return n\n"
            "        case _:\n"
            "            return None\n"
        )
        # Property index for synthetic: inject via scan_source with real index
        from scripts.inventory_class_pattern_profile import build_property_index

        index = build_property_index(_REPO_ROOT)
        assert "status" in index.get("AdjudicationDecision", set())
        hits, residual = scan_source(
            rel_path="synthetic.py", text=src, property_index=index
        )
        assert residual is None
        kinds = {h.kind for h in hits}
        assert "property_class_pattern_bind" in kinds
        assert "class_pattern_bare_wildcard" in kinds
        with pytest.raises(ClassPatternProfileError, match="property_class_pattern"):
            evaluate_against_baseline(hits, [], {"banked_sites": []})

    def test_positional_class_pattern_is_hard_zero(self) -> None:
        src = (
            "def f(x):\n"
            "    match x:\n"
            "        case Point(0, 0):\n"
            "            return True\n"
            "        case _ as unreachable:\n"
            "            from typing import assert_never\n"
            "            assert_never(unreachable)\n"
        )
        hits, residual = scan_source(
            rel_path="synthetic.py", text=src, property_index={}
        )
        assert residual is None
        assert any(h.kind == "positional_class_pattern" for h in hits)

    def test_mapping_pattern_is_hard_zero(self) -> None:
        src = (
            "def f(x):\n"
            "    match x:\n"
            "        case {'k': v}:\n"
            "            return v\n"
            "        case _ as unreachable:\n"
            "            from typing import assert_never\n"
            "            assert_never(unreachable)\n"
        )
        hits, residual = scan_source(
            rel_path="synthetic.py", text=src, property_index={}
        )
        assert residual is None
        assert any(h.kind == "mapping_pattern" for h in hits)

    def test_class_pattern_with_assert_never_wildcard_ok_without_property_bind(
        self,
    ) -> None:
        src = (
            "def f(x):\n"
            "    match x:\n"
            "        case Foo(bar=b):\n"
            "            return b\n"
            "        case _ as unreachable:\n"
            "            from typing import assert_never\n"
            "            assert_never(unreachable)\n"
        )
        hits, residual = scan_source(
            rel_path="synthetic.py", text=src, property_index={}
        )
        assert residual is None
        assert hard_zero_hits(hits) == []


def test_baseline_payload_empty_when_clean() -> None:
    payload = baseline_payload([])
    assert payload["banked_sites"] == []
    assert payload["schema_id"] == "lawvm.class_pattern_profile"
