"""Production-path ownership for FI--FI precedence conflicts."""

from __future__ import annotations

from lawvm.finland.fi_fi_attribution import (
    FI_VERSION_SELECTION_RESIDUAL_RULE_ID,
    build_fi_fi_ledger,
)


def test_cross_source_selection_conflict_is_a_typed_statute_residual() -> None:
    """2018/53 must retain the live precedence refusal, not become ERROR."""

    ledger = build_fi_fi_ledger(("2018/53",), workers=1)
    row = ledger.statute_rows[0]

    assert row.error_code == ""
    assert row.status.value == "DIVERGENCE"
    assert len(row.residuals) == 1
    residual = row.residuals[0]
    assert residual.rule_id == FI_VERSION_SELECTION_RESIDUAL_RULE_ID
    assert residual.family == "temporal_selection"
    assert residual.phase == "compile_timelines"
    assert residual.blocking is True
    assert "cross_source_same_moment" in residual.reason
    assert "2022/679" in residual.source_snippet
    assert "2022/680" in residual.source_snippet
    assert residual.to_dict()["replay_authorized"] is False
