"""Semantic-profile ``__new__`` curtain (custom-construction hard-zero detector).

Scanner: ``scripts/inventory_semantic_custom_new.py``.
Baseline: ``tests/data/semantic_custom_new_baseline.json``.

Hard-zero frozen-dataclass / plain-class / module-level ``__new__`` in
core+substrate (cannot qualify REPLACE_SAFE). Shrink-only bank metaclass
``__new__``. Companion tooth in ``tests/test_frozen_carrier_replace_successor.py``
asserts ``has_custom_new == 0`` on the frozen-carrier census.
"""

import argparse
import json
from pathlib import Path

import pytest

from scripts.inventory_semantic_custom_new import (
    CustomNewHit,
    SemanticCustomNewCurtainError,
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

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BASELINE_PATH = _REPO_ROOT / "tests/data/semantic_custom_new_baseline.json"


class TestSemanticCustomNewCurtain:
    def test_no_hard_zero_residuals(self) -> None:
        _hits, residuals = scan_tree(repo_root=_REPO_ROOT)
        hard = hard_zero_residuals(residuals)
        assert hard == [], (
            "Hard-zero residuals must be empty. Found:\n"
            + "\n".join(f"  {r.kind} {r.path} {r.detail}" for r in hard)
        )

    def test_no_hard_zero_hits(self) -> None:
        hits, _residuals = scan_tree(repo_root=_REPO_ROOT)
        hard = hard_zero_hits(hits)
        assert hard == [], (
            "Hard-zero semantic __new__ (frozen/plain/module) must be empty:\n"
            + "\n".join(f"  {h.site_key}" for h in hard)
        )

    def test_gate_clear_against_baseline(self) -> None:
        assert _BASELINE_PATH.exists(), (
            f"Missing {_BASELINE_PATH}; generate with "
            "`uv run python scripts/inventory_semantic_custom_new.py "
            "--update-baseline`."
        )
        hits, residuals = scan_tree(repo_root=_REPO_ROOT)
        baseline = load_baseline(_BASELINE_PATH)
        evaluate_against_baseline(hits, residuals, baseline)
        assert len(bankable_site_keys(hits)) >= 1

    def test_baseline_only_shrinks(self) -> None:
        hits, _residuals = scan_tree(repo_root=_REPO_ROOT)
        baseline = load_baseline(_BASELINE_PATH)
        current = set(bankable_site_keys(hits))
        banked_raw = baseline.get("banked_sites", [])
        assert isinstance(banked_raw, list)
        banked = {str(item) for item in banked_raw}
        stale = sorted(banked - current)
        assert stale == [], (
            "Baseline lists paid-down metaclass __new__ sites — shrink it:\n  "
            + "\n  ".join(stale)
        )

    def test_frozen_dataclass_new_is_hard_zero(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=(
                "from dataclasses import dataclass\n"
                "@dataclass(frozen=True)\n"
                "class Carrier:\n"
                "    x: int\n"
                "    def __new__(cls, x: int):\n"
                "        return object.__new__(cls)\n"
            ),
        )
        assert residual is None
        assert hard_zero_hits(hits)
        with pytest.raises(SemanticCustomNewCurtainError, match="Hard-zero"):
            evaluate_against_baseline(hits, [], {"banked_sites": []})

    def test_new_unbanked_metaclass_fails(self) -> None:
        hits = [
            CustomNewHit(
                path="src/lawvm/core/example.py",
                line=1,
                kind="metaclass",
                class_name="FreshMeta",
                label="FreshMeta.__new__",
            )
        ]
        with pytest.raises(SemanticCustomNewCurtainError, match="New unbanked"):
            evaluate_against_baseline(hits, [], {"banked_sites": []})

    def test_site_key_survives_blank_line_insertion(self) -> None:
        source = "class FreshMeta(type):\n    def __new__(m, n, b, d):\n        return super().__new__(m, n, b, d)\n"
        shifted = "\n\n" + source
        first, _ = scan_source(rel_path="synthetic.py", text=source)
        second, _ = scan_source(rel_path="synthetic.py", text=shifted)
        assert [hit.site_key for hit in first] == [hit.site_key for hit in second]
        assert first[0].line != second[0].line

    def test_qualified_nested_class_owner_distinguishes_same_names(self) -> None:
        source = (
            "class Left:\n"
            "    class Meta(type):\n"
            "        def __new__(m, n, b, d): return super().__new__(m, n, b, d)\n"
            "class Right:\n"
            "    class Meta(type):\n"
            "        def __new__(m, n, b, d): return super().__new__(m, n, b, d)\n"
        )
        hits, residual = scan_source(rel_path="synthetic.py", text=source)
        assert residual is None
        assert [hit.class_name for hit in hits] == ["Left.Meta", "Right.Meta"]
        assert len(set(hit.site_key for hit in hits)) == 2

    def test_structurally_distinct_constructors_are_reorder_stable(self) -> None:
        first_source = (
            "class FreshMeta(type):\n"
            "    def __new__(m, n, b, d): return super().__new__(m, n, b, d)\n"
            "    def __new__(m, n, b, d): return type.__new__(m, n, b, d)\n"
        )
        second_source = (
            "class FreshMeta(type):\n"
            "    def __new__(m, n, b, d): return type.__new__(m, n, b, d)\n"
            "    def __new__(m, n, b, d): return super().__new__(m, n, b, d)\n"
        )
        first, residual = scan_source(rel_path="synthetic.py", text=first_source)
        second, second_residual = scan_source(
            rel_path="synthetic.py", text=second_source
        )
        assert residual is None
        assert second_residual is None
        assert {hit.site_key for hit in first} == {hit.site_key for hit in second}
        assert all(":ast=" in hit.site_key for hit in first)

    def test_exact_duplicate_constructors_use_explicit_multiplicity(self) -> None:
        source = (
            "class FreshMeta(type):\n"
            "    def __new__(m, n, b, d): return super().__new__(m, n, b, d)\n"
            "    def __new__(m, n, b, d): return super().__new__(m, n, b, d)\n"
        )
        hits, residual = scan_source(rel_path="synthetic.py", text=source)
        assert residual is None
        assert len(hits) == 2
        assert hits[0].site_key == hits[1].site_key
        key = hits[0].site_key
        assert site_multiplicities(hits) == {key: 2}
        with pytest.raises(
            SemanticCustomNewCurtainError, match="identity multiplicity mismatch"
        ):
            evaluate_against_baseline(hits, [], {"banked_sites": [key]})
        counted = baseline_payload(hits)
        assert counted["banked_site_multiplicities"] == {key: 2}
        evaluate_against_baseline(hits, [], counted)

    def test_same_count_structural_replacement_is_not_laundered(self) -> None:
        before, residual = scan_source(
            rel_path="synthetic.py",
            text=(
                "class FreshMeta(type):\n"
                "    def __new__(m, n, b, d): return super().__new__(m, n, b, d)\n"
            ),
        )
        after, after_residual = scan_source(
            rel_path="synthetic.py",
            text=(
                "class FreshMeta(type):\n"
                "    def __new__(m, n, b, d): return type.__new__(m, n, b, d)\n"
            ),
        )
        assert residual is None
        assert after_residual is None
        assert len(before) == len(after) == 1
        assert before[0].site_key != after[0].site_key
        assert site_multiplicities(before) != site_multiplicities(after)
        with pytest.raises(SemanticCustomNewCurtainError, match="New unbanked"):
            evaluate_against_baseline(after, [], baseline_payload(before))


def _update_baseline() -> None:
    hits, residuals = scan_tree(repo_root=_REPO_ROOT)
    if hard_zero_hits(hits) or hard_zero_residuals(residuals):
        raise SystemExit(
            f"Refusing to bank hard-zero: hits={hard_zero_hits(hits)!r} "
            f"residuals={hard_zero_residuals(residuals)!r}"
        )
    notes = {
        hit.site_key: (
            "Metaclass finality helper (subclass forbid). Not a frozen "
            "carrier; does not mint REPLACE_SAFE. I-05 adjacent."
        )
        for hit in hits
        if hit.kind == "metaclass"
    }
    payload = baseline_payload(hits, site_notes=notes)
    _BASELINE_PATH.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    banked = payload["banked_sites"]
    assert isinstance(banked, list)
    print(f"Wrote {len(banked)} sites to {_BASELINE_PATH}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--update-baseline", action="store_true")
    args = parser.parse_args()
    if args.update_baseline:
        _update_baseline()
    else:
        raise SystemExit("pass --update-baseline")
