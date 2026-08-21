"""Dual-axis replace register split (reconstruction vs successor).

Scanner: ``scripts/inventory_replace_register_axes.py``.
Policy: ``tests/data/frozen_carrier_successor_policy_register.json``.

Evidence only. Does not authorize replay or promote successors.
"""

from pathlib import Path
from typing import cast

import pytest

from scripts.inventory_frozen_carrier_successors import ClassRecord
from scripts.inventory_replace_register_axes import (
    SUCCESSOR_VALUES,
    CarrierAxes,
    SuccessorPolicyRegister,
    classify_axes,
    load_successor_policy_register,
    reconstruction_from_legacy,
    scan_axes,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]
_POLICY_PATH = _REPO_ROOT / "tests/data/frozen_carrier_successor_policy_register.json"


def _record(key: str, disposition: str) -> ClassRecord:
    return ClassRecord(
        key=key,
        path="src/lawvm/core/sample.py",
        line=1,
        frozen=True,
        kw_only=True,
        disposition=disposition,
        heuristic_disposition=disposition,
        init_false_fields=(),
        initvar_fields=(),
        has_post_init=False,
        post_init_setattr_count=0,
        has_custom_init=False,
        has_custom_new=False,
        compare_false_fields=(),
        identity_like_fields=(),
        named_successor_methods=(),
        factory_methods=(),
        replace_call_count=0,
        reasons=("test",),
    )


def test_legacy_replace_safe_maps_to_reconstruction_safe_only() -> None:
    assert reconstruction_from_legacy("REPLACE_SAFE") == "SAFE"
    assert reconstruction_from_legacy("FACTORY_ONLY") == "FACTORY_REQUIRED"
    assert reconstruction_from_legacy("NAMED_SUCCESSOR_ONLY") == "FACTORY_REQUIRED"
    assert reconstruction_from_legacy("FORBIDDEN_SHAPE") == "SEALED_SHAPE"


def test_successor_defaults_to_none_even_when_reconstruction_safe() -> None:
    axes = classify_axes(
        [_record("lawvm.core.sample:Leaf", "REPLACE_SAFE")],
        policy=SuccessorPolicyRegister(
            schema_id="lawvm.frozen_carrier_successor_policy_register",
            schema_version=1,
            successor_by_key={},
            reasons={},
        ),
    )
    assert len(axes) == 1
    assert axes[0].reconstruction == "SAFE"
    assert axes[0].successor == "NONE"
    assert axes[0].successor_source == "default"


def test_policy_register_can_set_exact_successor() -> None:
    key = "lawvm.core.sample:Leaf"
    axes = classify_axes(
        [_record(key, "REPLACE_SAFE")],
        policy=SuccessorPolicyRegister(
            schema_id="lawvm.frozen_carrier_successor_policy_register",
            schema_version=1,
            successor_by_key={key: "PUBLIC_EXACT_VALUE_RECONSTRUCTION"},
            reasons={key: "plain closed value; public exact reconstruction"},
        ),
    )
    assert axes[0].successor == "PUBLIC_EXACT_VALUE_RECONSTRUCTION"
    assert axes[0].successor_source == "policy_register"


def test_committed_policy_register_is_empty_default_deny() -> None:
    policy = load_successor_policy_register(_POLICY_PATH)
    assert policy.successor_by_key == {}
    assert set(SUCCESSOR_VALUES) >= {"NONE", "PUBLIC_EXACT_VALUE_RECONSTRUCTION"}


def test_scan_axes_reports_safe_with_successor_none() -> None:
    _axes, _policy, payload = scan_axes(repo_root=_REPO_ROOT)
    assert payload["schema_id"] == "lawvm.replace_register_axes_inventory"
    successor_counts_raw = payload["successor_counts"]
    assert isinstance(successor_counts_raw, dict)
    successor_counts = cast(dict[str, object], successor_counts_raw)
    assert successor_counts["NONE"] == payload["carrier_count"]
    assert payload["successor_non_none_count"] == 0
    safe_none = payload["reconstruction_safe_with_successor_none_count"]
    assert isinstance(safe_none, int)
    assert safe_none >= 1
    # Honest migration surface present.
    assert "migration_note" in payload
    assert "REPLACE_SAFE" in str(payload["migration_note"])


def test_carrier_axes_round_trip_fields() -> None:
    axis = CarrierAxes(
        key="lawvm.core.sample:X",
        path="src/lawvm/core/sample.py",
        line=3,
        legacy_disposition="FORBIDDEN_SHAPE",
        reconstruction="SEALED_SHAPE",
        successor="NONE",
        successor_source="default",
        named_successor_methods=(),
        reasons=("compare_false_private_seal",),
    )
    assert axis.reconstruction == "SEALED_SHAPE"
    assert axis.successor == "NONE"


def test_unknown_legacy_disposition_fails_loud() -> None:
    with pytest.raises(ValueError, match="unknown legacy disposition"):
        reconstruction_from_legacy("REPLACE_SAFE_AND_SUCCESSOR_OK")
