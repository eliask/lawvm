"""Decorator-cache curtain (PY-320).

Scanner: ``scripts/inventory_semantic_decorator_caches.py``.
Baseline: ``tests/data/semantic_decorator_caches_baseline.json``.

Hard-zero: parse failures, unknown kinds, ``cached_property``, and intish-keyed
``lru_cache``/``cache`` without ``typed=True``. Banked shrink-only: reviewed
pure finite-domain ``@lru_cache`` sites in core+substrate.
"""

import argparse
import json
from functools import cache
from pathlib import Path

import pytest

from scripts.inventory_semantic_decorator_caches import (
    DecoratorCacheCurtainError,
    DecoratorCacheHit,
    bankable_site_keys,
    baseline_payload,
    evaluate_against_baseline,
    hard_zero_hits,
    hard_zero_residuals,
    load_baseline,
    scan_source,
    scan_tree,
    site_multiplicities,
    untyped_intish_hits,
)

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_semantic_decorator_caches_ratchet")

_REPO_ROOT = Path(__file__).resolve().parents[1]


@cache
def _scan_repo():
    """Scan the tree once per test module."""
    return scan_tree(_REPO_ROOT)
_BASELINE_PATH = _REPO_ROOT / "tests/data/semantic_decorator_caches_baseline.json"


class TestDecoratorCacheCurtain:
    def test_no_hard_zero_residuals(self) -> None:
        _hits, residuals = _scan_repo()
        hard = hard_zero_residuals(residuals)
        assert hard == [], (
            "Hard-zero residuals must be empty. Found:\n"
            + "\n".join(f"  {r.kind} {r.path} {r.detail}" for r in hard)
        )

    def test_no_cached_property(self) -> None:
        hits, _residuals = _scan_repo()
        hard = hard_zero_hits(hits)
        assert hard == [], (
            "cached_property is hard-zero in semantic profile:\n"
            + "\n".join(f"  {h.site_key}" for h in hard)
        )

    def test_intish_keys_require_typed_true(self) -> None:
        hits, _residuals = _scan_repo()
        bad = untyped_intish_hits(hits)
        assert bad == [], (
            "Decorator caches with int/float/bool params require typed=True:\n"
            + "\n".join(f"  {h.site_key}" for h in bad)
        )

    def test_gate_clear_against_baseline(self) -> None:
        assert _BASELINE_PATH.exists(), (
            f"Missing {_BASELINE_PATH}; generate with "
            "`uv run python scripts/inventory_semantic_decorator_caches.py "
            "--update-baseline`."
        )
        hits, residuals = _scan_repo()
        baseline = load_baseline(_BASELINE_PATH)
        evaluate_against_baseline(hits, residuals, baseline)
        assert len(hits) >= 1

    def test_baseline_only_shrinks(self) -> None:
        hits, _residuals = _scan_repo()
        baseline = load_baseline(_BASELINE_PATH)
        current = set(bankable_site_keys(hits))
        banked_raw = baseline.get("banked_sites", [])
        assert isinstance(banked_raw, list)
        banked = {str(item) for item in banked_raw}
        stale = sorted(banked - current)
        assert stale == [], (
            "Baseline lists paid-down decorator-cache sites — shrink it:\n  "
            + "\n  ".join(stale)
        )

    def test_new_unbanked_site_fails(self) -> None:
        hits = [
            DecoratorCacheHit(
                path="src/lawvm/core/example.py",
                module="lawvm.core.example",
                line=1,
                kind="lru_cache",
                label="_fresh",
                maxsize=128,
                typed=None,
                params=("x",),
                intish_params=(),
            )
        ]
        with pytest.raises(DecoratorCacheCurtainError, match="New unbanked"):
            evaluate_against_baseline(hits, [], {"banked_sites": []})

    def test_synthetic_intish_without_typed_fails(self) -> None:
        src = (
            "from functools import lru_cache\n"
            "@lru_cache(maxsize=8)\n"
            "def _f(x: int) -> int:\n"
            "    return x\n"
        )
        hits, residual = scan_source(
            rel_path="synthetic.py", module="synthetic", text=src
        )
        assert residual is None
        assert untyped_intish_hits(hits)
        with pytest.raises(DecoratorCacheCurtainError, match="typed=True"):
            evaluate_against_baseline(hits, [], {"banked_sites": [hits[0].site_key]})

    def test_site_key_survives_blank_line_insertion(self) -> None:
        source = (
            "from functools import lru_cache\n"
            "@lru_cache(maxsize=8)\n"
            "def f(x):\n"
            "    return x\n"
        )
        first, _ = scan_source(rel_path="synthetic.py", module="synthetic", text=source)
        second, _ = scan_source(
            rel_path="synthetic.py", module="synthetic", text="\n\n" + source
        )
        assert [hit.site_key for hit in first] == [hit.site_key for hit in second]
        assert first[0].line != second[0].line

    def test_stacked_cache_decorators_have_distinct_slots(self) -> None:
        source = (
            "from functools import lru_cache\n"
            "@lru_cache(maxsize=8)\n"
            "@lru_cache(maxsize=16)\n"
            "def f(x):\n"
            "    return x\n"
        )
        hits, residual = scan_source(
            rel_path="synthetic.py", module="synthetic", text=source
        )
        assert residual is None
        assert len(hits) == 2
        assert len({hit.site_key for hit in hits}) == 2
        assert all("ast=" in hit.site_key for hit in hits)

    def test_stacked_cache_order_is_reorder_stable(self) -> None:
        first_source = (
            "from functools import lru_cache\n"
            "@lru_cache(maxsize=8)\n"
            "@lru_cache(maxsize=16)\n"
            "def f(x): return x\n"
        )
        second_source = (
            "from functools import lru_cache\n"
            "@lru_cache(maxsize=16)\n"
            "@lru_cache(maxsize=8)\n"
            "def f(x): return x\n"
        )
        first, _ = scan_source(
            rel_path="synthetic.py", module="synthetic", text=first_source
        )
        second, _ = scan_source(
            rel_path="synthetic.py", module="synthetic", text=second_source
        )
        assert {hit.site_key for hit in first} == {hit.site_key for hit in second}

    def test_structurally_distinct_same_owner_declarations_are_reorder_stable(
        self,
    ) -> None:
        first_source = (
            "from functools import cache\n"
            "@cache\n"
            "def f(): return 1\n"
            "@cache\n"
            "def f(): return 2\n"
        )
        second_source = first_source.replace(
            "@cache\ndef f(): return 1\n@cache\ndef f(): return 2",
            "@cache\ndef f(): return 2\n@cache\ndef f(): return 1",
        )
        first, _ = scan_source(
            rel_path="synthetic.py", module="synthetic", text=first_source
        )
        second, _ = scan_source(
            rel_path="synthetic.py", module="synthetic", text=second_source
        )
        assert len(first) == len(second) == 2
        assert len({hit.site_key for hit in first}) == 2
        assert all("ast=" in hit.site_key for hit in first)
        assert {hit.site_key for hit in first} == {hit.site_key for hit in second}

    def test_exact_duplicate_declarations_use_explicit_multiplicity(self) -> None:
        source = (
            "from functools import cache\n"
            "@cache\n"
            "def f(): return 1\n"
            "@cache\n"
            "def f(): return 1\n"
        )
        hits, residual = scan_source(
            rel_path="synthetic.py", module="synthetic", text=source
        )
        assert residual is None
        assert len(hits) == 2
        assert hits[0].site_key == hits[1].site_key
        key = hits[0].site_key
        assert site_multiplicities(hits) == {key: 2}
        with pytest.raises(
            DecoratorCacheCurtainError, match="identity multiplicity mismatch"
        ):
            evaluate_against_baseline(hits, [], {"banked_sites": [key]})
        counted = baseline_payload(hits)
        assert counted["banked_site_multiplicities"] == {key: 2}
        evaluate_against_baseline(hits, [], counted)

    def test_qualified_owner_distinguishes_same_named_methods(self) -> None:
        source = (
            "from functools import cache\n"
            "class Left:\n"
            "    @cache\n"
            "    def f(self): return 1\n"
            "class Right:\n"
            "    @cache\n"
            "    def f(self): return 2\n"
        )
        hits, residual = scan_source(
            rel_path="synthetic.py", module="synthetic", text=source
        )
        assert residual is None
        assert [hit.owner for hit in hits] == ["Left", "Right"]
        assert len({hit.site_key for hit in hits}) == 2

    def test_norm_cold_warm_parity(self) -> None:
        """Pure finite-domain cache: cold and warm paths agree (PY-320)."""
        from lawvm.core.tree_ops import _norm

        _norm.cache_clear()
        cold = _norm("§ 12 a")
        warm = _norm("§ 12 a")
        assert cold == warm == _norm.__wrapped__("§ 12 a")

    def test_get_ic_pattern_typed_separates_bool_from_int(self) -> None:
        """typed=True prevents True/1 key collision on flags."""
        from lawvm.core.regex_safety import _get_ic_pattern

        _get_ic_pattern.cache_clear()
        _get_ic_pattern("ab", True)  # type: ignore[arg-type]
        _get_ic_pattern("ab", 1)
        info = _get_ic_pattern.cache_info()
        assert info.misses >= 2
        assert info.currsize >= 2



def _update_baseline() -> None:
    hits, _residuals = _scan_repo()
    notes = {
        h.site_key: (
            f"pure finite-domain {h.kind}; maxsize={h.maxsize}; typed={h.typed}; "
            f"params={list(h.params)}"
        )
        for h in hits
    }
    payload = baseline_payload(hits, site_notes=notes)
    _BASELINE_PATH.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"Wrote {len(hits)} sites to {_BASELINE_PATH}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--update-baseline", action="store_true")
    args = parser.parse_args()
    if args.update_baseline:
        _update_baseline()
    else:
        raise SystemExit("pass --update-baseline")


@pytest.mark.parametrize("shape", ["tuple", "record"])
def test_typed_cache_only_discriminates_immediate_arguments(shape: str) -> None:
    """Language counterexample and fixed-domain key; not a production cache finding."""
    from dataclasses import dataclass
    from functools import lru_cache

    @dataclass(frozen=True)
    class Row:
        value: bool | int | float

    @lru_cache(maxsize=8, typed=True)
    def species(value):
        return type(value[0] if shape == "tuple" else value.value)

    values = [(v,) if shape == "tuple" else Row(v) for v in (True, 1, 1.0)]
    assert [species(v) for v in values] == [bool, bool, bool]
    assert species.cache_info().misses == 1

    @lru_cache(maxsize=8)
    def owned_key_species(key):
        return key[0]

    # The owned key's exact finite species field distinguishes the accepted
    # scalar alternatives; this is not a generic recursive key framework.
    assert [owned_key_species((type(v), v)) for v in (True, 1, 1.0)] == [bool, int, float]
    assert owned_key_species.cache_info().misses == 3


def test_nominal_key_domains_remain_distinct_where_required() -> None:
    from dataclasses import dataclass
    from enum import IntEnum
    from functools import lru_cache

    class First(IntEnum):
        ITEM = 1

    class Second(IntEnum):
        ITEM = 1

    @dataclass(frozen=True)
    class FirstId:
        value: int

    @dataclass(frozen=True)
    class SecondId:
        value: int

    @lru_cache(maxsize=8)
    def species(key):
        return key[0]

    assert First.ITEM == Second.ITEM
    assert species((type(First.ITEM), First.ITEM)) is First
    assert species((type(Second.ITEM), Second.ITEM)) is Second
    assert FirstId(1) != SecondId(1)
    # Already admitted homogeneous fields need no recursive type tags.
    assert FirstId(1) == FirstId(1)
