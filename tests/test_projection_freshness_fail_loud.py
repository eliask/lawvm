"""Fail-loud witnesses for advisory projection freshness boundaries."""
from __future__ import annotations

from lawvm.tools import projection_freshness as freshness


def test_source_age_warning_failure_is_retained(monkeypatch, capsys) -> None:
    monkeypatch.delenv("LAWVM_SUPPRESS_FRESHNESS", raising=False)
    monkeypatch.setattr(freshness, "_source_age_threshold_days", lambda: 1)
    monkeypatch.setattr(
        freshness,
        "warn_if_source_old",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("age check failed")),
    )
    monkeypatch.setattr(
        freshness,
        "check_projection_freshness",
        lambda *args, **kwargs: freshness.FreshnessVerdict("ops", "fresh", "", "hash"),
    )

    verdict = freshness.warn_if_stale("ops", "data/fi/v1")

    assert verdict.freshness_status == "fresh"
    assert verdict.diagnostics[0].rule_id == "lawvm_projection_source_age_check_failed"
    assert "age check failed" in capsys.readouterr().err


def test_projection_check_failure_is_retained(monkeypatch, capsys) -> None:
    monkeypatch.delenv("LAWVM_SUPPRESS_FRESHNESS", raising=False)
    monkeypatch.setattr(freshness, "warn_if_source_old", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        freshness,
        "check_projection_freshness",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("check failed")),
    )

    verdict = freshness.warn_if_stale("ops", "data/fi/v1")

    assert verdict.freshness_status == "unknown"
    assert verdict.diagnostics[0].rule_id == "lawvm_projection_freshness_check_failed"
    assert "check failed" in capsys.readouterr().err


def test_failure_witness_fields_are_bounded() -> None:
    failure = freshness.FreshnessFailure("s" * 200, "d" * 600, "r" * 200)

    assert len(failure.stage) == 120
    assert len(failure.detail) == 400
    assert len(failure.rule_id) == 120
