"""Typed parse-totality policy, cache identity, and production liveness."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from lawvm.finland.johtolause import totality
from lawvm.finland.johtolause.api import parse_clause
from lawvm.finland.johtolause.totality import (
    PARSE_TOTALITY_FULL,
    PARSE_TOTALITY_OFF,
    FlaggedDrop,
    OperativeLabel,
    ParseTotalityCoverageStatus,
    ParseTotalityMode,
    ParseTotalityPolicy,
    ParseTotalityResidualKind,
)


_TEXT = "muutetaan 5 §"


def _drop() -> FlaggedDrop:
    return FlaggedDrop(
        label=OperativeLabel(
            num_idx=1,
            struct_idx=2,
            end=3,
            label="5",
            struct_cat="PYKALA",
        ),
        reason="uncovered_operative",
        source_text="5 §",
    )


def test_policy_cache_identity_separates_off_sampled_and_full() -> None:
    policies = (
        PARSE_TOTALITY_OFF,
        ParseTotalityPolicy(mode=ParseTotalityMode.SAMPLED, sample_rate=64),
        ParseTotalityPolicy(mode=ParseTotalityMode.SAMPLED, sample_rate=8),
        PARSE_TOTALITY_FULL,
    )
    keys = tuple(policy.cache_key_fragment() for policy in policies)
    assert len(set(keys)) == len(keys)
    assert keys == (
        "parse_totality=off",
        "parse_totality=sampled:64",
        "parse_totality=sampled:8",
        "parse_totality=full",
    )


def test_cited_parse_cache_key_includes_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    from lawvm.finland import frontend_compile

    calls: list[str] = []

    def fake_parse(
        text: str,
        *,
        statute_id: str,
        totality_policy: ParseTotalityPolicy,
    ) -> SimpleNamespace:
        calls.append(totality_policy.cache_key_fragment())
        return SimpleNamespace(text=text, statute_id=statute_id, policy=totality_policy)

    monkeypatch.setattr(frontend_compile, "parse_johtolause_clause", fake_parse)
    frontend_compile._cached_cited_parse_result.cache_clear()
    first = frontend_compile._cached_cited_parse_result(
        "2020/1", "1999/1", _TEXT, PARSE_TOTALITY_OFF
    )
    again = frontend_compile._cached_cited_parse_result(
        "2020/1", "1999/1", _TEXT, PARSE_TOTALITY_OFF
    )
    full = frontend_compile._cached_cited_parse_result(
        "2020/1", "1999/1", _TEXT, PARSE_TOTALITY_FULL
    )
    assert first is again
    assert full is not first
    assert calls == ["parse_totality=off", "parse_totality=full"]


def test_frontend_parse_ingress_propagates_exact_policy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.finland import frontend_compile

    seen: list[ParseTotalityPolicy] = []

    def fake_parse(
        text: str,
        *,
        statute_id: str,
        totality_policy: ParseTotalityPolicy,
    ) -> SimpleNamespace:
        seen.append(totality_policy)
        return SimpleNamespace(text=text, statute_id=statute_id)

    policy = ParseTotalityPolicy(mode=ParseTotalityMode.SAMPLED, sample_rate=7)
    monkeypatch.setattr(frontend_compile, "parse_johtolause_clause", fake_parse)
    frontend_compile._parse_clause_for_frontend_compile(
        _TEXT,
        statute_id="T",
        parse_totality_policy=policy,
    )
    assert seen == [policy]


def test_sampled_production_ingress_emits_typed_coverage_and_residual_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.finland import frontend_compile

    monkeypatch.setattr(
        totality,
        "_predicate_with_parsed_ops",
        lambda text, parsed_ops: ([_drop()], len(parsed_ops)),
    )
    policy = ParseTotalityPolicy(mode=ParseTotalityMode.SAMPLED, sample_rate=1)
    result = frontend_compile._parse_clause_for_frontend_compile(
        _TEXT,
        statute_id="T",
        parse_totality_policy=policy,
    )

    coverage = result.parse_totality_coverage
    assert coverage is not None
    assert coverage.checked
    assert coverage.selected
    assert coverage.coverage_status is ParseTotalityCoverageStatus.CHECKED_RESIDUALS
    assert coverage.policy_key == "parse_totality=sampled:1"
    assert len(result.parse_totality_residuals) == 1
    assert (
        result.parse_totality_residuals[0].residual_kind
        is ParseTotalityResidualKind.SILENT_DROP
    )
    assert any(
        diagnostic.phase == "parse_totality"
        and diagnostic.diagnostic_id == "fi-johtolause-parse-totality-coverage"
        for diagnostic in result.typed_diagnostics
    )


def test_full_mode_runs_the_current_predicate_on_every_clause(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    def fake_predicate(
        text: str,
        parsed_ops: object,
    ) -> tuple[list[FlaggedDrop], int]:
        calls.append(text)
        assert parsed_ops
        return [_drop()], 3

    monkeypatch.setattr(totality, "_predicate_with_parsed_ops", fake_predicate)
    result = parse_clause(_TEXT, totality_policy=PARSE_TOTALITY_FULL)
    assert calls == [_TEXT]
    assert result.parse_totality_coverage is not None
    assert result.parse_totality_coverage.predicate_op_count == 3
    assert any(row.get("kind") == "silent_drop" for row in result.residuals)


def test_off_is_zero_behavior_and_never_calls_predicate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbidden(_text: str) -> tuple[list[FlaggedDrop], int]:
        raise AssertionError("OFF must not run the totality predicate")

    monkeypatch.setattr(totality, "predicate", forbidden)
    default_result = parse_clause(_TEXT)
    explicit_result = parse_clause(_TEXT, totality_policy=PARSE_TOTALITY_OFF)

    assert default_result.parsed_ops == explicit_result.parsed_ops
    assert default_result.residuals == explicit_result.residuals
    assert default_result.diagnostics == explicit_result.diagnostics
    assert default_result.findings == explicit_result.findings
    assert default_result.parse_totality_residuals == ()
    assert explicit_result.parse_totality_residuals == ()
    assert default_result.parse_totality_coverage is not None
    assert (
        default_result.parse_totality_coverage.coverage_status
        is ParseTotalityCoverageStatus.OFF
    )


def test_cli_environment_mapping_is_confined_to_cli_adapter() -> None:
    from lawvm.tools.parse_johto import _parse_totality_policy_from_cli_environment

    assert _parse_totality_policy_from_cli_environment({}).mode is ParseTotalityMode.SAMPLED
    assert (
        _parse_totality_policy_from_cli_environment(
            {"LAWVM_PARSE_TOTALITY": "sampled", "LAWVM_PARSE_TOTALITY_SAMPLE_RATE": "9"}
        ).cache_key_fragment()
        == "parse_totality=sampled:9"
    )
    assert (
        _parse_totality_policy_from_cli_environment(
            {"LAWVM_PARSE_TOTALITY": "always"}
        ).mode
        is ParseTotalityMode.FULL
    )
    assert (
        _parse_totality_policy_from_cli_environment(
            {"LAWVM_PARSE_TOTALITY": "off"}
        ).mode
        is ParseTotalityMode.OFF
    )
    with pytest.raises(ValueError, match="must be off, sampled, or full"):
        _parse_totality_policy_from_cli_environment(
            {"LAWVM_PARSE_TOTALITY": "sometimes"}
        )


def test_core_parser_modules_do_not_read_totality_environment() -> None:
    from pathlib import Path

    for relative in (
        "src/lawvm/finland/johtolause/totality.py",
        "src/lawvm/finland/johtolause/api.py",
        "src/lawvm/finland/frontend_compile.py",
    ):
        source = Path(relative).read_text(encoding="utf-8")
        assert "os.environ" not in source
        assert "resolve_totality_policy" not in source
