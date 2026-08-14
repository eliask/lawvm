from __future__ import annotations

from typing import Any, cast

import pytest

from lawvm.contracts import to_wire_jsonable
from lawvm.core.diagnostic_records import (
    BLOCKING_STRICT_DISPOSITIONS,
    DIAGNOSTIC_DETAIL_ENVELOPE_KEYS,
    DIAGNOSTIC_DETAIL_REQUIRED_STRING_RULE_ID,
    DiagnosticDetail,
    diagnostic_detail,
    validate_blocking_disposition,
    validate_diagnostic_detail,
)
from lawvm.core.frozen_values import FrozenDict
from lawvm.core.quirks_disposition import QuirksDisposition


def test_diagnostic_detail_defaults_strict_and_quirks_dispositions() -> None:
    detail = diagnostic_detail(rule_id="rule", phase="replay", blocking=True)
    assert isinstance(detail, DiagnosticDetail)
    assert detail == {
        "rule_id": "rule",
        "phase": "replay",
        "blocking": True,
        "strict_disposition": "block",
        "quirks_disposition": "record",
    }
    assert diagnostic_detail(rule_id="rule", phase="replay", blocking=False)["strict_disposition"] == "record"


def test_diagnostic_detail_uses_named_exact_wire_codec() -> None:
    detail = diagnostic_detail(
        rule_id="source_version_window_source_only",
        phase="source_version_window",
        blocking=False,
        detail={"witness": {"version_id": "v1"}},
    )

    encoded = to_wire_jsonable(detail, path="diagnostic_detail")

    assert isinstance(encoded, dict)
    assert encoded["rule_id"] == "source_version_window_source_only"
    assert encoded["witness"] == {"version_id": "v1"}


def test_diagnostic_detail_preserves_phase_local_extra_fields() -> None:
    detail = diagnostic_detail(
        rule_id="uk_replay_rule",
        phase="replay",
        family="target_resolution_recovery",
        reason="fallback_scope",
        blocking=False,
        strict_disposition="block",
        quirks_disposition=QuirksDisposition.APPLY,
        detail={"target": "section:1"},
        action="replace",
    )

    assert detail == {
        "rule_id": "uk_replay_rule",
        "phase": "replay",
        "blocking": False,
        "strict_disposition": "block",
        "quirks_disposition": "apply",
        "family": "target_resolution_recovery",
        "reason": "fallback_scope",
        "target": "section:1",
        "action": "replace",
    }


def test_diagnostic_detail_freezes_nested_values_and_rejects_unknown_objects() -> None:
    detail = diagnostic_detail(
        rule_id="rule",
        phase="replay",
        blocking=False,
        detail={"nested": {"items": ["a", "b"]}},
    )

    nested = detail["nested"]
    assert isinstance(nested, FrozenDict)
    assert nested["items"] == ("a", "b")

    class UnsupportedDetailValue:
        pass

    with pytest.raises(TypeError, match="frozen_values.diagnostic_value"):
        diagnostic_detail(
            rule_id="rule",
            phase="replay",
            blocking=False,
            detail={"unsupported": UnsupportedDetailValue()},
        )


def test_diagnostic_detail_requires_rule_id_and_phase() -> None:
    with pytest.raises(ValueError, match="rule_id"):
        diagnostic_detail(rule_id="", phase="replay", blocking=True)
    with pytest.raises(ValueError, match="phase"):
        diagnostic_detail(rule_id="rule", phase="", blocking=True)


def test_diagnostic_detail_rejects_whitespace_or_untyped_required_fields() -> None:
    with pytest.raises(ValueError, match=DIAGNOSTIC_DETAIL_REQUIRED_STRING_RULE_ID):
        diagnostic_detail(rule_id=" \t", phase="replay", blocking=False)
    with pytest.raises(ValueError, match=DIAGNOSTIC_DETAIL_REQUIRED_STRING_RULE_ID):
        diagnostic_detail(rule_id=cast(Any, 42), phase="replay", blocking=False)
    with pytest.raises(ValueError, match=DIAGNOSTIC_DETAIL_REQUIRED_STRING_RULE_ID):
        diagnostic_detail(rule_id="rule", phase="replay", blocking=False, strict_disposition=" \n")

    issues = validate_diagnostic_detail(
        {
            "rule_id": " \t",
            "phase": "replay",
            "blocking": False,
            "strict_disposition": "record",
            "quirks_disposition": "record",
        }
    )
    assert "rule_id is required" in issues
    assert any(DIAGNOSTIC_DETAIL_REQUIRED_STRING_RULE_ID in issue for issue in issues)


def test_diagnostic_detail_rejects_local_detail_envelope_overrides() -> None:
    with pytest.raises(ValueError, match="must not override envelope keys: phase, rule_id"):
        diagnostic_detail(
            rule_id="rule",
            phase="replay",
            blocking=False,
            detail={"rule_id": "other", "phase": "parse"},
        )


def test_validate_diagnostic_detail_accepts_shared_envelope() -> None:
    row = diagnostic_detail(
        rule_id="uk_replay_rule",
        phase="replay",
        family="target_resolution_recovery",
        reason="exact target selected",
        blocking=False,
        strict_disposition="block",
    )

    assert validate_diagnostic_detail(row) == ()


def test_validate_diagnostic_detail_rejects_bad_envelope_shapes() -> None:
    issues = validate_diagnostic_detail(
        {
            "rule_id": "",
            "phase": "lowering",
            "blocking": True,
            "strict_disposition": "record",
            "quirks_disposition": "",
            "family": 3,
            "reason": [],
            "message": {},
        }
    )

    assert "rule_id is required" in issues
    assert "quirks_disposition is required" in issues
    assert "family must be a string when present" in issues
    assert "reason must be a string when present" in issues
    assert "message must be a string when present" in issues
    assert "blocking diagnostic must have blocking strict_disposition" in issues


def test_validate_diagnostic_detail_requires_boolean_blocking() -> None:
    assert "blocking must be a boolean" in validate_diagnostic_detail(
        {
            "rule_id": "rule",
            "phase": "parse",
            "blocking": "yes",
            "strict_disposition": "block",
            "quirks_disposition": "record",
        }
    )


def test_blocking_strict_dispositions_are_shared_contract_surface() -> None:
    assert {"block", "reject", "fail", "hard_fail", "strict_block"} <= BLOCKING_STRICT_DISPOSITIONS


def test_diagnostic_detail_envelope_keys_are_shared_contract_surface() -> None:
    assert {"rule_id", "phase", "blocking", "strict_disposition", "quirks_disposition"} <= (
        DIAGNOSTIC_DETAIL_ENVELOPE_KEYS
    )


def test_validate_blocking_disposition_is_shared_contract_surface() -> None:
    assert validate_blocking_disposition(
        {
            "blocking": True,
            "strict_disposition": "record",
        },
        subject="row",
    ) == ("blocking row must have blocking strict_disposition",)
