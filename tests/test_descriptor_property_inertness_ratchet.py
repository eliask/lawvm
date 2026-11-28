"""Descriptor / @property inertness curtain (Packet1 #2 DETECTOR_REFINED).

Scanner: ``scripts/inventory_descriptor_property_inertness.py``.
Baseline: ``tests/data/descriptor_property_inertness_baseline.json``.

Hard-zero: parse failures, ``cached_property``, custom ``__get__`` /
``__set__`` / ``__delete__``. Shrink-only banked: ``@property`` on frozen
``@dataclass`` carriers in core+substrate (Protocol stubs excluded). Does not
mass-delete legacy properties — new sites must be banked after review or
replaced with named projections / init=False fields.
"""

import argparse
import json
import sys
from functools import cache
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.inventory_descriptor_property_inertness import (  # noqa: E402
    DescriptorHit,
    DescriptorPropertyCurtainError,
    PropertyRecord,
    bankable_property_keys,
    baseline_payload,
    evaluate_against_baseline,
    hard_zero_cached_property,
    hard_zero_custom_descriptors,
    hard_zero_residuals,
    load_baseline,
    protocol_property_keys,
    scan_source_text,
    scan_tree,
)

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_descriptor_property_inertness_ratchet")

_BASELINE_PATH = _REPO_ROOT / "tests/data/descriptor_property_inertness_baseline.json"


@cache
def _scan_tree_once():
    """Scan the tree once per test session."""
    return scan_tree(repo_root=_REPO_ROOT)


def _synthetic_property(
    *,
    path: str = "src/lawvm/core/example.py",
    class_name: str = "Example",
    prop_name: str = "fresh",
    frozen: bool = True,
    is_protocol: bool = False,
    line: int = 10,
) -> PropertyRecord:
    return PropertyRecord(
        key=f"{path}:{line}:{class_name}.{prop_name}",
        path=path,
        line=line,
        class_name=class_name,
        prop_name=prop_name,
        frozen_dataclass=frozen,
        is_protocol=is_protocol,
        disposition="PURE_DERIVED_PROJECTION",
        reliance_adjacent_name=False,
        body_lines=2,
        side_effect_hints=(),
        reasons=("derived_projection",),
    )


class TestDescriptorPropertyCurtain:
    def test_no_hard_zero_residuals(self) -> None:
        _records, _cached, _desc, _joins, residuals = _scan_tree_once()
        hard = hard_zero_residuals(residuals)
        assert hard == [], (
            "Hard-zero residuals must be empty. Found:\n"
            + "\n".join(f"  {r.kind} {r.path} {r.detail}" for r in hard)
        )

    def test_no_cached_property(self) -> None:
        _records, cached, _desc, _joins, _residuals = _scan_tree_once()
        hard = hard_zero_cached_property(cached)
        assert hard == [], (
            "cached_property is hard-zero in semantic profile:\n"
            + "\n".join(f"  {h.site_key}" for h in hard)
        )

    def test_no_custom_descriptor_methods(self) -> None:
        _records, _cached, desc, _joins, _residuals = _scan_tree_once()
        hard = hard_zero_custom_descriptors(desc)
        assert hard == [], (
            "custom __get__/__set__/__delete__ is hard-zero in semantic profile:\n"
            + "\n".join(f"  {h.site_key}" for h in hard)
        )

    def test_gate_clear_against_baseline(self) -> None:
        assert _BASELINE_PATH.exists(), (
            f"Missing {_BASELINE_PATH}; generate with "
            "`uv run python scripts/inventory_descriptor_property_inertness.py "
            "--update-baseline`."
        )
        records, cached, desc, _joins, residuals = _scan_tree_once()
        baseline = load_baseline(_BASELINE_PATH)
        evaluate_against_baseline(records, cached, desc, residuals, baseline)
        assert len(bankable_property_keys(records)) >= 1

    def test_baseline_only_shrinks(self) -> None:
        records, _cached, _desc, _joins, _residuals = _scan_tree_once()
        baseline = load_baseline(_BASELINE_PATH)
        current = set(bankable_property_keys(records))
        banked_raw = baseline.get("banked_sites", [])
        assert isinstance(banked_raw, list)
        banked = {str(item) for item in banked_raw}
        stale = sorted(banked - current)
        assert stale == [], (
            "Baseline lists paid-down @property sites — shrink it:\n  "
            + "\n  ".join(stale)
        )

    def test_protocol_properties_excluded_from_bank(self) -> None:
        records, _cached, _desc, _joins, _residuals = _scan_tree_once()
        protocol_keys = set(protocol_property_keys(records))
        banked = set(bankable_property_keys(records))
        overlap = sorted(protocol_keys & banked)
        assert overlap == [], (
            "Protocol @property stubs must not enter the frozen-carrier bank:\n  "
            + "\n  ".join(overlap)
        )
        assert len(protocol_keys) >= 1

    def test_new_unbanked_frozen_property_fails(self) -> None:
        hits = [_synthetic_property(prop_name="brand_new_projection")]
        with pytest.raises(DescriptorPropertyCurtainError, match="New unbanked"):
            evaluate_against_baseline(hits, [], [], [], {"banked_sites": []})

    def test_protocol_property_not_bankable(self) -> None:
        hits = [
            _synthetic_property(
                class_name="LikeProtocol",
                prop_name="surface",
                frozen=False,
                is_protocol=True,
            )
        ]
        assert bankable_property_keys(hits) == []
        evaluate_against_baseline(hits, [], [], [], {"banked_sites": []})

    def test_synthetic_cached_property_fails(self) -> None:
        hit = DescriptorHit(
            path="src/lawvm/core/example.py",
            line=1,
            class_name="Example",
            kind="cached_property",
            label="payload",
        )
        with pytest.raises(DescriptorPropertyCurtainError, match="cached_property"):
            evaluate_against_baseline([], [hit], [], [], {"banked_sites": []})

    def test_synthetic_custom_descriptor_fails(self) -> None:
        hit = DescriptorHit(
            path="src/lawvm/core/example.py",
            line=1,
            class_name="Example",
            kind="custom_descriptor",
            label="__get__",
        )
        with pytest.raises(DescriptorPropertyCurtainError, match="__get__"):
            evaluate_against_baseline([], [], [hit], [], {"banked_sites": []})

    def test_scan_flags_cached_property_ast(self) -> None:
        src = (
            "from functools import cached_property\n"
            "from dataclasses import dataclass\n\n"
            "@dataclass(frozen=True)\n"
            "class Carrier:\n"
            "    @cached_property\n"
            "    def value(self) -> int:\n"
            "        return 1\n"
        )
        _records, cached, _desc, _joins, residual = scan_source_text(src)
        assert residual is None
        assert cached
        assert cached[0].label == "value"

    def test_scan_flags_custom_get(self) -> None:
        src = (
            "class Weird:\n"
            "    def __get__(self, obj, owner=None):\n"
            "        return 1\n"
        )
        _records, _cached, desc, _joins, residual = scan_source_text(src)
        assert residual is None
        assert any(h.label == "__get__" for h in desc)


class TestDescriptorPropertyShardOwnership:
    def test_inventory_script_in_core_discipline_shard(self) -> None:
        from scripts.test_shard import SHARD_PATTERNS, TOOLING_SHARD_PATHS

        assert (
            "scripts/inventory_descriptor_property_inertness.py" in TOOLING_SHARD_PATHS
        )
        assert "core_discipline_gates" in TOOLING_SHARD_PATHS[
            "scripts/inventory_descriptor_property_inertness.py"
        ]
        assert "test_descriptor_property_inertness_ratchet.py" in SHARD_PATTERNS[
            "core_discipline_gates"
        ]


def _update_baseline() -> None:
    records, cached, desc, _joins, residuals = scan_tree(repo_root=_REPO_ROOT)
    if hard_zero_residuals(residuals) or cached or desc:
        raise SystemExit(
            f"Refusing to bank hard-zero hits: residuals={residuals} "
            f"cached={cached} descriptors={desc}"
        )
    payload = baseline_payload(records)
    _BASELINE_PATH.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"Wrote {payload['banked_count']} sites to {_BASELINE_PATH}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--update-baseline", action="store_true")
    args = parser.parse_args()
    if args.update_baseline:
        _update_baseline()
    else:
        raise SystemExit("pass --update-baseline or run via pytest")
