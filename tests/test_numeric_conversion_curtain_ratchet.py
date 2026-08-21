"""Numeric conversion curtain ratchet (WAVE5 P-11 / TASK-202).

``int()`` / ``float()`` / ``round()`` under core + substrate invoke conversion
protocols. Owned hex / regex-group / digit-name parses are ``BANKED_PARSE``;
everything else is ``UNTYPED_COERCE`` debt under a shrink-only per-file
baseline.

Packet1 #6 unguarded ``isinstance(..., int)`` residual is already 0 — this
gate does not rediscover it. Gold admission for counts/ordinals is
``type(x) is int`` (rejects ``bool`` even though ``int(True) == 1``).

Inventory: ``scripts/inventory_numeric_conversion.py``.
Baseline: ``tests/data/numeric_conversion_untyped_coerce_baseline.json``.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.inventory_numeric_conversion import (
    SEMANTIC_PROFILE_ROOTS,
    NumericConversionCurtainError,
    evaluate_against_baseline,
    load_baseline,
    scan_source,
    untyped_coerce_counts,
)

_BASELINE_PATH = _REPO_ROOT / "tests/data/numeric_conversion_untyped_coerce_baseline.json"


def _admit_count_ordinal(value: object) -> int:
    """Gold count/ordinal admission — exact ``int``, bool rejected."""
    if type(value) is not int:
        raise TypeError(
            f"count/ordinal requires type(x) is int; got {type(value).__name__}"
        )
    return value


def _baseline_counts(baseline: dict[str, object]) -> dict[str, int]:
    counts = baseline["untyped_coerce_counts"]
    assert isinstance(counts, dict)
    return {str(k): int(v) for k, v in counts.items() if isinstance(v, int)}


class TestNumericConversionCurtainRatchet:
    def test_no_new_untyped_coerce_in_semantic_profile(self) -> None:
        assert _BASELINE_PATH.exists(), (
            f"Missing {_BASELINE_PATH}; generate with "
            "`uv run python scripts/inventory_numeric_conversion.py "
            "--update-baseline`."
        )
        baseline = load_baseline(_BASELINE_PATH)
        evaluate_against_baseline(_REPO_ROOT, baseline)

    def test_ratchet_only_tightens(self) -> None:
        baseline = load_baseline(_BASELINE_PATH)
        allowed = _baseline_counts(baseline)
        current = untyped_coerce_counts(_REPO_ROOT)
        decreases = [
            f"  {rel}: now {current.get(rel, 0)} (baseline {a})"
            for rel, a in sorted(allowed.items())
            if current.get(rel, 0) < a
        ]
        if decreases:
            pytest.fail(
                "\n[NUMERIC_CONVERSION] Count DROPPED — lower the baseline:\n"
                + "\n".join(decreases)
                + "\n\n  uv run python "
                "scripts/inventory_numeric_conversion.py --update-baseline"
            )

    def test_total_is_consistent_upper_bound(self) -> None:
        baseline = load_baseline(_BASELINE_PATH)
        allowed = _baseline_counts(baseline)
        current = untyped_coerce_counts(_REPO_ROOT)
        total = baseline["total_untyped_coerce"]
        assert isinstance(total, int)
        assert total == sum(allowed.values())
        assert sum(current.values()) <= total
        assert total >= 0


class TestNumericConversionClassification:
    def test_hex_base16_is_banked_parse(self) -> None:
        sites, residual = scan_source(
            rel_path="synthetic.py",
            text="def f(value):\n    return int(value[7:], 16)\n",
        )
        assert residual is None
        assert len(sites) == 1
        assert sites[0].pattern == "int_call"
        assert sites[0].disposition == "BANKED_PARSE"

    def test_regex_group_is_banked_parse(self) -> None:
        sites, residual = scan_source(
            rel_path="synthetic.py",
            text="def f(m):\n    return int(m.group(1))\n",
        )
        assert residual is None
        assert sites[0].disposition == "BANKED_PARSE"

    def test_digit_name_is_banked_parse(self) -> None:
        sites, residual = scan_source(
            rel_path="synthetic.py",
            text="def f(digits):\n    return int(digits)\n",
        )
        assert residual is None
        assert sites[0].disposition == "BANKED_PARSE"

    def test_mapping_value_int_is_untyped_coerce(self) -> None:
        sites, residual = scan_source(
            rel_path="synthetic.py",
            text='def f(row):\n    return int(row.get("count") or 0)\n',
        )
        assert residual is None
        assert sites[0].disposition == "UNTYPED_COERCE"

    def test_float_and_round_are_untyped_coerce(self) -> None:
        sites, residual = scan_source(
            rel_path="synthetic.py",
            text="def f(x):\n    return round(float(x), 6)\n",
        )
        assert residual is None
        assert {s.pattern for s in sites} == {"float_call", "round_call"}
        assert all(s.disposition == "UNTYPED_COERCE" for s in sites)

    def test_new_untyped_coerce_fails_gate(self) -> None:
        baseline = {
            "untyped_coerce_counts": {},
            "total_untyped_coerce": 0,
        }
        # Point roots at a temp dir with a fresh coerce site.
        probe_dir = _REPO_ROOT / "tests" / "_numeric_conversion_probe"
        probe_dir.mkdir(exist_ok=True)
        probe = probe_dir / "probe.py"
        probe.write_text("def f(x):\n    return int(x)\n", encoding="utf-8")
        try:
            with pytest.raises(NumericConversionCurtainError, match="NEW UNTYPED_COERCE"):
                evaluate_against_baseline(
                    _REPO_ROOT,
                    baseline,
                    roots=(probe_dir,),
                )
        finally:
            probe.unlink(missing_ok=True)
            probe_dir.rmdir()


class TestExactIntAdmissionFalsifier:
    def test_int_true_equals_one_but_fails_exact_admission(self) -> None:
        """Conversion protocol admits bool; count/ordinal gold must not."""
        assert int(True) == 1
        with pytest.raises(TypeError, match="type\\(x\\) is int"):
            _admit_count_ordinal(True)
        assert _admit_count_ordinal(1) == 1
        assert _admit_count_ordinal(0) == 0

    def test_production_exact_int_helper_rejects_bool(self) -> None:
        from lawvm.core.source_instruction_scope import (
            SourceInstructionScopeError,
            _exact_int,
        )

        with pytest.raises(SourceInstructionScopeError, match="exact int"):
            _exact_int(True, "ordinal", min_value=0)
        assert _exact_int(3, "ordinal", min_value=0) == 3


class TestNumericConversionShardOwnership:
    def test_inventory_script_in_core_discipline_shard(self) -> None:
        from scripts.test_shard import SHARD_PATTERNS, TOOLING_SHARD_PATHS

        assert "scripts/inventory_numeric_conversion.py" in TOOLING_SHARD_PATHS
        assert (
            "core_discipline_gates"
            in TOOLING_SHARD_PATHS["scripts/inventory_numeric_conversion.py"]
        )
        assert "test_numeric_conversion_curtain_ratchet.py" in SHARD_PATTERNS[
            "core_discipline_gates"
        ]
        assert SEMANTIC_PROFILE_ROOTS[0].name == "core"


def _update_baseline() -> None:
    from scripts.inventory_numeric_conversion import baseline_payload

    payload = baseline_payload(_REPO_ROOT)
    _BASELINE_PATH.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"wrote {_BASELINE_PATH} (total {payload['total_untyped_coerce']})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--update-baseline", action="store_true")
    args = parser.parse_args()
    if args.update_baseline:
        _update_baseline()
    else:
        print(json.dumps(untyped_coerce_counts(_REPO_ROOT), indent=2))
