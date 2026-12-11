"""TypeGuard / TypeIs qualification curtain (Packet1 #4 / PY-143).

Scanner: ``scripts/inventory_typeguard_predicates.py``.
Baseline: ``tests/data/typeguard_predicate_baseline.json``.

Shrink-only bank of annotated TypeGuard/TypeIs predicates in core+substrate.
``OVERCLAIMED_MAPPING_VALUE`` (Mapping[str, T] without value walk) is debt —
banked, not mass-rewritten; new unbanked sites fail.
"""

import functools
import argparse
import json
from pathlib import Path

import pytest

from scripts.inventory_typeguard_predicates import (
    PredicateRecord,
    TypeGuardCurtainError,
    bankable_site_keys,
    baseline_payload,
    evaluate_against_baseline,
    hard_zero_residuals,
    load_baseline,
    overclaimed_mapping_hits,
    scan_source,
    scan_tree,
)

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_typeguard_predicate_ratchet")

_REPO_ROOT = Path(__file__).resolve().parents[1]


@functools.cache
def _cached_scan_tree(repo_root: Path):
    """Run the full-tree scan once per test module."""
    return scan_tree(repo_root=repo_root)

_BASELINE_PATH = _REPO_ROOT / "tests/data/typeguard_predicate_baseline.json"


class TestTypeGuardCurtain:
    def test_no_hard_zero_residuals(self) -> None:
        _records, residuals = _cached_scan_tree(_REPO_ROOT)
        hard = hard_zero_residuals(residuals)
        assert hard == [], (
            "Hard-zero residuals must be empty. Found:\n"
            + "\n".join(f"  {r.kind} {r.path} {r.detail}" for r in hard)
        )

    def test_gate_clear_against_baseline(self) -> None:
        assert _BASELINE_PATH.exists(), (
            f"Missing {_BASELINE_PATH}; generate with "
            "`uv run python scripts/inventory_typeguard_predicates.py "
            "--update-baseline`."
        )
        records, residuals = _cached_scan_tree(_REPO_ROOT)
        baseline = load_baseline(_BASELINE_PATH)
        evaluate_against_baseline(records, residuals, baseline)
        assert len(bankable_site_keys(records)) >= 1

    def test_baseline_only_shrinks(self) -> None:
        records, _residuals = _cached_scan_tree(_REPO_ROOT)
        baseline = load_baseline(_BASELINE_PATH)
        current = set(bankable_site_keys(records))
        banked_raw = baseline.get("banked_sites", [])
        assert isinstance(banked_raw, list)
        banked = {str(item) for item in banked_raw}
        stale = sorted(banked - current)
        assert stale == [], (
            "Baseline lists paid-down TypeGuard/TypeIs sites — shrink it:\n  "
            + "\n  ".join(stale)
        )

    def test_overclaimed_mapping_is_banked_debt(self) -> None:
        """Every live OVERCLAIMED_MAPPING_VALUE site in the tree is banked debt.

        The debt class is witnessed synthetically, not by a live site:
        ``test_new_overclaimed_mapping_fails_with_debt_label`` requires an
        unbanked overclaim to fail and ``test_banked_overclaim_is_accepted``
        requires the same record to pass once its key is banked. A live
        overclaim need not exist, so this node only checks the ones that do.
        """
        records, _residuals = _cached_scan_tree(_REPO_ROOT)
        overclaimed = overclaimed_mapping_hits(records)
        baseline = load_baseline(_BASELINE_PATH)
        banked_raw = baseline.get("banked_sites", [])
        assert isinstance(banked_raw, list)
        banked = {str(item) for item in banked_raw}
        for rec in overclaimed:
            assert rec.bank_key in banked, (
                f"overclaimed mapping {rec.bank_key} must be banked debt"
            )

    def test_banked_overclaim_is_accepted(self) -> None:
        """Positive bank control: the overclaim class passes only as banked debt."""
        src = (
            "from collections.abc import Mapping\n"
            "from typing import TypeGuard\n"
            "def _is_int_map(value: object) -> TypeGuard[Mapping[str, int]]:\n"
            "    return isinstance(value, Mapping)\n"
        )
        records, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py", text=src
        )
        assert residual is None
        hits = overclaimed_mapping_hits(records)
        assert [hit.bank_key for hit in hits] == [
            "src/lawvm/core/synthetic.py:_is_int_map"
        ]
        evaluate_against_baseline(
            records, [], {"banked_sites": [hits[0].bank_key]}
        )

    def test_new_unbanked_site_fails(self) -> None:
        records = [
            PredicateRecord(
                key="src/lawvm/core/example.py:1:_fresh",
                path="src/lawvm/core/example.py",
                line=1,
                name="_fresh",
                kind="TypeGuard",
                target="int",
                qualification="EXACT_TYPE_DISPATCH",
                impl_summary="type(x) is int",
                uses_type_is=True,
                uses_isinstance=False,
                uses_protocol=False,
                reasons=("exact runtime type dispatch",),
            )
        ]
        with pytest.raises(TypeGuardCurtainError, match="New unbanked"):
            evaluate_against_baseline(records, [], {"banked_sites": []})

    def test_new_overclaimed_mapping_fails_with_debt_label(self) -> None:
        src = (
            "from collections.abc import Mapping\n"
            "from typing import TypeGuard\n"
            "def _is_int_map(value: object) -> TypeGuard[Mapping[str, int]]:\n"
            "    return isinstance(value, Mapping)\n"
        )
        records, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py", text=src
        )
        assert residual is None
        assert overclaimed_mapping_hits(records)
        with pytest.raises(TypeGuardCurtainError, match="Unqualified Mapping"):
            evaluate_against_baseline(records, [], {"banked_sites": []})


class TestTypeGuardGuardLiveness:
    def test_exact_type_dispatch_classified(self) -> None:
        src = (
            "from typing import TypeGuard\n"
            "def _is_dict(value: object) -> TypeGuard[dict[str, object]]:\n"
            "    return type(value) is dict\n"
        )
        records, residual = scan_source(rel_path="synthetic.py", text=src)
        assert residual is None
        assert len(records) == 1
        assert records[0].qualification == "EXACT_TYPE_DISPATCH"

    def test_closed_vocab_classified(self) -> None:
        src = (
            "from typing import TypeGuard\n"
            "CLOSED = frozenset({'a', 'b'})\n"
            "def _is_tok(value: object) -> TypeGuard[str]:\n"
            "    return type(value) is str and value in CLOSED\n"
        )
        records, residual = scan_source(rel_path="synthetic.py", text=src)
        assert residual is None
        assert records[0].qualification == "CLOSED_VOCAB"

    def test_mapping_jsonvalue_not_overclaimed(self) -> None:
        src = (
            "from collections.abc import Mapping\n"
            "from typing import TypeGuard\n"
            "JsonValue = object\n"
            "def _is_row(value: object) -> TypeGuard[Mapping[str, JsonValue]]:\n"
            "    return isinstance(value, Mapping)\n"
        )
        records, residual = scan_source(rel_path="synthetic.py", text=src)
        assert residual is None
        assert records[0].qualification == "MAPPING_ISINSTANCE"
        assert overclaimed_mapping_hits(records) == []


class TestTypeGuardShardOwnership:
    def test_inventory_script_in_core_discipline_shard(self) -> None:
        from scripts.test_shard import SHARD_PATTERNS, TOOLING_SHARD_PATHS

        assert "scripts/inventory_typeguard_predicates.py" in TOOLING_SHARD_PATHS
        assert "core_discipline_gates" in TOOLING_SHARD_PATHS[
            "scripts/inventory_typeguard_predicates.py"
        ]
        assert "test_typeguard_predicate_ratchet.py" in SHARD_PATTERNS[
            "core_discipline_gates"
        ]


def _update_baseline() -> None:
    records, residuals = _cached_scan_tree(_REPO_ROOT)
    if hard_zero_residuals(residuals):
        raise SystemExit(
            f"Refusing to bank hard-zero residuals: {hard_zero_residuals(residuals)}"
        )
    notes = {
        r.bank_key: (
            f"{r.kind}[{r.target}] -> {r.qualification}; impl={r.impl_summary!r}"
        )
        for r in records
    }
    payload = baseline_payload(records, site_notes=notes)
    _BASELINE_PATH.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    banked = payload["banked_sites"]
    assert isinstance(banked, list)
    print(f"Wrote {len(banked)} sites to {_BASELINE_PATH}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--update-baseline", action="store_true")
    args = parser.parse_args()
    if args.update_baseline:
        _update_baseline()
    else:
        raise SystemExit("pass --update-baseline or run via pytest")
