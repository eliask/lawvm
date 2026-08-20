"""Typed identity validation for the shared evidence-report envelope."""

from dataclasses import replace
from typing import Any, cast

import pytest

from lawvm.core.evidence_surface_report import EvidenceSurfaceReport
from lawvm.core.frozen_values import FrozenDict

def _report(
    *,
    jurisdiction: str = "fi",
    report_kind: str = "test_report",
    schema: str = "lawvm.test_report.v1",
    truth_claim: str = "passive evidence only",
    written_paths: tuple[str, ...] = (),
) -> EvidenceSurfaceReport:
    return EvidenceSurfaceReport(
        jurisdiction=jurisdiction,
        report_kind=report_kind,
        schema=schema,
        truth_claim=truth_claim,
        replay_claims=False,
        canonical_effect_claims=False,
        candidate_effect_claims=False,
        dry_run_claims=False,
        agreement_claims=False,
        written_paths=written_paths,
    )


def test_report_rejects_untyped_identity_fields_instead_of_stringifying() -> None:
    with pytest.raises(TypeError, match="jurisdiction.*string"):
        _report(jurisdiction=cast(Any, 42))
    with pytest.raises(TypeError, match="report_kind.*string"):
        _report(report_kind=cast(Any, 42))
    with pytest.raises(TypeError, match="schema.*string"):
        _report(schema=cast(Any, 42))
    with pytest.raises(TypeError, match="truth_claim.*string"):
        _report(truth_claim=cast(Any, 42))


def test_report_rejects_blank_identity_fields() -> None:
    with pytest.raises(ValueError, match="schema is required"):
        _report(schema="  ")


def test_report_normalizes_identity_whitespace_without_mutating_claim_flags() -> None:
    report = _report(
        jurisdiction=" fi ",
        report_kind=" test_report ",
        schema=" lawvm.test_report.v1 ",
        truth_claim=" passive evidence only ",
    )
    assert report.jurisdiction == "fi"
    assert report.report_kind == "test_report"
    assert report.schema == "lawvm.test_report.v1"
    assert report.truth_claim == "passive evidence only"
    assert report.replay_claims is False


def test_report_rejects_untyped_written_paths_instead_of_stringifying() -> None:
    with pytest.raises(TypeError, match="written_paths must be a list/tuple of strings"):
        _report(written_paths=cast(Any, "report.json"))
    with pytest.raises(TypeError, match=r"written_paths\[0\] must be a string"):
        _report(written_paths=cast(Any, [42]))


def test_report_normalizes_written_path_whitespace() -> None:
    report = _report(written_paths=(" report.json ",))

    assert report.written_paths == ("report.json",)


def test_report_rejects_blank_written_paths() -> None:
    with pytest.raises(ValueError, match=r"written_paths\[0\] must be a non-empty string"):
        _report(written_paths=("",))
    with pytest.raises(ValueError, match=r"written_paths\[0\] must be a non-empty string"):
        _report(written_paths=("  ",))


def test_report_rejects_nonstring_keys_at_mapping_boundaries() -> None:
    report = _report()
    fields_and_rules = (
        ("summary", r"evidence_surface_report\.summary_mapping"),
        ("filters", r"evidence_surface_report\.filters_mapping"),
        (
            "filtered_summary",
            r"evidence_surface_report\.filtered_summary_mapping",
        ),
        ("evidence_jsonl", r"evidence_surface_report\.evidence_jsonl_mapping"),
        ("detail", r"evidence_surface_report\.detail_mapping"),
    )

    for field_name, rule_id in fields_and_rules:
        with pytest.raises(TypeError, match=rule_id):
            replace(report, **{field_name: cast(Any, {1: "malformed witness"})})

    with pytest.raises(TypeError, match=r"evidence_surface_report\.row_mapping"):
        replace(report, rows=cast(Any, ({1: "malformed witness"},)))


def test_report_rejects_explicit_null_mapping_fields() -> None:
    report = _report()

    with pytest.raises(TypeError, match=r"evidence_surface_report\.detail_mapping"):
        replace(report, detail=cast(Any, None))


def test_report_rejects_unsupported_wire_values() -> None:
    with pytest.raises(
        TypeError,
        match=r"EvidenceSurfaceReport\.detail\.unsupported.*frozen_values\.diagnostic_value",
    ):
        replace(
            _report(),
            detail={"unsupported": object()},
        )


def test_report_freezes_supported_detail_at_construction() -> None:
    detail = {"nested": ["witness", {"count": 2}]}
    report = replace(_report(), detail=detail)

    detail["nested"].append("late mutation")

    assert report.detail["nested"] == ("witness", {"count": 2})


def test_report_map_defaults_are_frozen_dicts() -> None:
    """Empty report maps must start as FrozenDict, not shared mutable dicts."""
    report = _report()
    for field_name in (
        "summary",
        "filters",
        "filtered_summary",
        "evidence_jsonl",
        "detail",
    ):
        value = getattr(report, field_name)
        assert type(value) is FrozenDict
        assert value == FrozenDict()


def test_report_maps_survive_caller_dict_mutation_after_construct() -> None:
    """Report map fields must not alias caller-owned mutable dicts (deep-ownership falsifier)."""
    caller_owned = {"count": 2, "nested": {"status": "open"}}
    report = replace(_report(), summary=caller_owned)
    expected = dict(report.summary)
    caller_owned["count"] = 99
    caller_owned["injected"] = 1
    caller_owned["nested"]["status"] = "mutated"
    assert dict(report.summary) == expected
    assert isinstance(report.summary, FrozenDict)
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, report.summary)["blocked"] = 1


def test_report_detail_direct_assignment_is_blocked() -> None:
    report = replace(_report(), detail={"witness": "source"})
    assert isinstance(report.detail, FrozenDict)
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, report.detail)["witness"] = "mutated"
