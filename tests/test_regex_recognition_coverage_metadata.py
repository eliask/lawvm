from dataclasses import replace
from typing import Any, cast

import pytest

from lawvm.contracts import WireEncodingError
from lawvm.core.frozen_values import FrozenDict
from lawvm.core.regex_recognition_coverage import (
    REGEX_RECOGNITION_FULLY_CLASSIFIED,
    RegexRecognitionCoverage,
    regex_recognition_coverage_evidence_report,
)


def test_regex_recognition_coverage_is_keyword_only_and_non_positional() -> None:
    coverage = _coverage()

    assert not hasattr(coverage, "__dict__")
    assert not hasattr(RegexRecognitionCoverage, "__match_args__")
    with pytest.raises(TypeError):
        cast(Any, RegexRecognitionCoverage)(
            "fi:regex:metadata",
            "fi",
            "fi_insert_subsection_fallback",
            "surface_syntax_frontend",
            "2020/1",
            "hash",
            (0, 20),
            REGEX_RECOGNITION_FULLY_CLASSIFIED,
        )


def _coverage() -> RegexRecognitionCoverage:
    return RegexRecognitionCoverage(
        coverage_id="fi:regex:metadata",
        jurisdiction="fi",
        recognizer_id="fi_insert_subsection_fallback",
        owner_phase="surface_syntax_frontend",
        source_artifact_id="2020/1",
        source_text_hash="hash",
        matched_span=(0, 20),
        coverage_status=REGEX_RECOGNITION_FULLY_CLASSIFIED,
        required_proofs=("recognizer_span_witness",),
    )


def test_regex_coverage_rejects_untyped_direct_metadata() -> None:
    coverage = _coverage()

    with pytest.raises(TypeError, match="source_artifact_id.*string"):
        replace(coverage, source_artifact_id=cast(Any, 2020))
    with pytest.raises(TypeError, match="safe_default.*string"):
        replace(coverage, safe_default=cast(Any, 2020))
    with pytest.raises(TypeError, match="required_proofs.*strings"):
        replace(coverage, required_proofs=cast(Any, ("proof", 1)))
    with pytest.raises(TypeError, match="forbidden_shortcuts.*tuple"):
        replace(coverage, forbidden_shortcuts=cast(Any, ["shortcut"]))
    with pytest.raises(TypeError, match="ignored_spans.*tuple"):
        replace(coverage, ignored_spans=cast(Any, []))


def test_regex_coverage_mapping_boundary_keeps_wire_lists() -> None:
    payload = _coverage().to_dict()

    report = cast(
        dict[str, Any],
        regex_recognition_coverage_evidence_report(
            (payload,),
            jurisdiction="fi",
        ).to_dict(),
    )

    row = report["rows"][0]
    assert row["required_proofs"] == ["recognizer_span_witness"]
    assert report["replay_claims"] is False


def test_regex_coverage_wire_projection_rejects_unsupported_metadata() -> None:
    coverage = replace(
        _coverage(),
        detail={"unsupported": object()},
    )

    with pytest.raises(
        WireEncodingError,
        match=r"RegexRecognitionCoverage\.detail\.unsupported",
    ):
        coverage.to_dict()


@pytest.mark.parametrize(
    ("field_name", "field_value", "diagnostic"),
    (
        ("coverage_id", 1, "coverage_id.*string"),
        ("coverage_status", 1, "coverage_status.*string"),
        ("semantic_slots", [], "semantic_slots.*mapping"),
        ("ignored_spans", [object()], r"ignored_spans\[0\].*mapping"),
        ("required_proofs", [1], r"required_proofs\[0\].*string"),
        ("forbidden_shortcuts", [1], r"forbidden_shortcuts\[0\].*string"),
        ("detail", [], "detail.*mapping"),
    ),
)
def test_regex_coverage_mapping_boundary_rejects_untyped_metadata(
    field_name: str,
    field_value: Any,
    diagnostic: str,
) -> None:
    payload = cast(dict[str, Any], _coverage().to_dict())
    payload[field_name] = field_value

    with pytest.raises((TypeError, ValueError), match=diagnostic):
        regex_recognition_coverage_evidence_report(
            (payload,),
            jurisdiction="fi",
        )


@pytest.mark.parametrize(
    ("field_name", "field_value", "diagnostic"),
    (
        (
            "classification",
            1,
            r"ignored_spans\[\]\.classification.*string",
        ),
        (
            "could_alter_meaning",
            "yes",
            r"ignored_spans\[\]\.could_alter_meaning.*boolean",
        ),
    ),
)
def test_regex_coverage_mapping_boundary_rejects_untyped_gap_metadata(
    field_name: str,
    field_value: Any,
    diagnostic: str,
) -> None:
    payload = _coverage().to_dict()
    payload["ignored_spans"] = [
        {
            "span": [0, 1],
            field_name: field_value,
        }
    ]

    with pytest.raises(TypeError, match=diagnostic):
        regex_recognition_coverage_evidence_report(
            (payload,),
            jurisdiction="fi",
        )


def test_regex_coverage_rejects_malformed_row_collections() -> None:
    valid = _coverage()
    with pytest.raises(
        TypeError,
        match=r"RegexRecognitionCoverage\.coverage_rows\[1\].*coverage row or mapping",
    ):
        regex_recognition_coverage_evidence_report(
            cast(Any, (valid, object())),
            jurisdiction="fi",
        )

    with pytest.raises(
        TypeError,
        match="RegexRecognitionCoverage.coverage_rows.*list/tuple",
    ):
        regex_recognition_coverage_evidence_report(
            cast(Any, "not-a-coverage-row-collection"),
            jurisdiction="fi",
        )


def test_regex_coverage_keeps_empty_optional_source_artifact_typed() -> None:
    coverage = replace(_coverage(), source_artifact_id="")

    assert coverage.source_artifact_id == ""


def test_regex_coverage_map_defaults_are_frozen_dicts() -> None:
    coverage = _coverage()
    assert type(coverage.semantic_slots) is FrozenDict
    assert coverage.semantic_slots == FrozenDict()
    assert type(coverage.detail) is FrozenDict
    assert coverage.detail == FrozenDict()


def test_regex_coverage_maps_survive_caller_dict_mutation_after_construct() -> None:
    caller_slots: dict[str, object] = {"label": "a"}
    caller_detail: dict[str, object] = {"witness": "source"}
    coverage = replace(
        _coverage(),
        semantic_slots=caller_slots,
        detail=caller_detail,
    )
    expected_slots = dict(coverage.semantic_slots)
    expected_detail = dict(coverage.detail)
    caller_slots["label"] = "mutated"
    caller_slots["injected"] = True
    caller_detail["witness"] = "mutated"
    caller_detail["injected"] = True
    assert dict(coverage.semantic_slots) == expected_slots
    assert dict(coverage.detail) == expected_detail
    assert isinstance(coverage.semantic_slots, FrozenDict)
    assert isinstance(coverage.detail, FrozenDict)


def test_regex_coverage_map_nested_mutation_is_blocked() -> None:
    coverage = replace(
        _coverage(),
        semantic_slots={"label": "a"},
        detail={"witness": "source"},
    )
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, coverage.semantic_slots)["label"] = "mutated"
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, coverage.detail)["witness"] = "mutated"
