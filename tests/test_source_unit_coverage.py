"""Typed metadata invariants for source-unit coverage accounting."""

import json
from dataclasses import replace
from typing import Any, cast

import pytest

from lawvm.core.frozen_values import FrozenDict

from lawvm.core.source_unit_coverage import (
    SOURCE_UNIT_LINEAGE_WITNESSED,
    SourceUnitCoverage,
    source_unit_coverage_evidence_report,
)

def test_source_unit_coverage_is_keyword_only_and_non_positional() -> None:
    coverage = _coverage()

    assert not hasattr(coverage, "__dict__")
    assert not hasattr(SourceUnitCoverage, "__match_args__")
    with pytest.raises(TypeError):
        cast(Any, SourceUnitCoverage)(
            "fi:coverage:1",
            "fi",
            "2020/1",
            "2020/1",
            "source_chain_elaboration",
            SOURCE_UNIT_LINEAGE_WITNESSED,
            "source_lineage",
        )


def _coverage(
    *,
    source_role: str = "lineage",
    source_lane: str = "source_chain",
    refs: tuple[str, ...] = ("2020/1",),
    required_proofs: tuple[str, ...] = ("source_artifact_unit_inventory",),
    safe_default: str = "accounting_only",
) -> SourceUnitCoverage:
    return SourceUnitCoverage(
        coverage_id="fi:coverage:1",
        jurisdiction="fi",
        source_artifact_id="2020/1",
        source_unit_id="2020/1",
        owner_phase="source_chain_elaboration",
        coverage_status=SOURCE_UNIT_LINEAGE_WITNESSED,
        unit_family="source_lineage",
        source_role=source_role,
        source_lane=source_lane,
        refs=refs,
        required_proofs=required_proofs,
        safe_default=safe_default,
    )


def test_source_unit_coverage_rejects_untyped_strings() -> None:
    with pytest.raises(TypeError, match="source_role.*string"):
        _coverage(source_role=cast(Any, 1))
    with pytest.raises(TypeError, match="source_lane.*string"):
        _coverage(source_lane=cast(Any, 1))
    with pytest.raises(TypeError, match="safe_default.*string"):
        _coverage(safe_default=cast(Any, 1))


def test_source_unit_coverage_rejects_untyped_sequences() -> None:
    with pytest.raises(TypeError, match="refs.*tuple"):
        _coverage(refs=cast(Any, "2020/1"))
    with pytest.raises(TypeError, match="required_proofs.*strings"):
        _coverage(required_proofs=cast(Any, (1,)))


def test_source_unit_coverage_rejects_blank_native_sequence_entries() -> None:
    with pytest.raises(ValueError, match=r"source_unit_coverage\.string_tuple"):
        _coverage(refs=("  ",))


def test_source_unit_coverage_rejects_non_string_detail_keys() -> None:
    coverage = _coverage()

    valid = replace(coverage, detail={"witness": "valid"})
    assert valid.detail["witness"] == "valid"

    with pytest.raises(TypeError, match=r"source_unit_coverage\.typed_detail_mapping"):
        replace(coverage, detail=cast(Any, {1: "malformed witness"}))

    with pytest.raises(TypeError, match=r"source_unit_coverage\.typed_detail_mapping"):
        source_unit_coverage_evidence_report(
            cast(Any, {**coverage.to_dict(), "detail": {1: "malformed witness"}}),
            jurisdiction="fi",
        )


def test_source_unit_coverage_mapping_adapter_keeps_projection_normalization() -> None:
    report = source_unit_coverage_evidence_report(
        {
            "coverage_id": "fi:coverage:1",
            "jurisdiction": "fi",
            "source_artifact_id": "2020/1",
            "source_unit_id": "2020/1",
            "owner_phase": "source_chain_elaboration",
            "coverage_status": SOURCE_UNIT_LINEAGE_WITNESSED,
            "unit_family": "source_lineage",
            "refs": ["2020/1"],
            "required_proofs": ["source_artifact_unit_inventory"],
            "safe_default": "accounting_only",
        },
        jurisdiction="fi",
    )
    report_data = cast(dict[str, Any], report.to_dict())

    rows = cast(list[dict[str, Any]], report_data["rows"])
    assert rows[0]["refs"] == ["2020/1"]
    assert rows[0]["required_proofs"] == [
        "source_artifact_unit_inventory"
    ]


def test_source_unit_coverage_mapping_rejects_untyped_required_fields() -> None:
    base = {
        "coverage_id": "fi:coverage:1",
        "jurisdiction": "fi",
        "source_artifact_id": "2020/1",
        "source_unit_id": "2020/1",
        "owner_phase": "source_chain_elaboration",
        "coverage_status": SOURCE_UNIT_LINEAGE_WITNESSED,
        "unit_family": "source_lineage",
        "safe_default": "accounting_only",
    }

    with pytest.raises(
        TypeError,
        match=r"SourceUnitCoverage\.coverage_id must be a string",
    ):
        source_unit_coverage_evidence_report(
            {**base, "coverage_id": 1},
            jurisdiction="fi",
        )
    with pytest.raises(
        TypeError,
        match=r"SourceUnitCoverage\.coverage_status must be a string",
    ):
        source_unit_coverage_evidence_report(
            {**base, "coverage_status": 1},
            jurisdiction="fi",
        )


def test_source_unit_coverage_mapping_rejects_untyped_sequence_members() -> None:
    base = {
        "coverage_id": "fi:coverage:1",
        "jurisdiction": "fi",
        "source_artifact_id": "2020/1",
        "source_unit_id": "2020/1",
        "owner_phase": "source_chain_elaboration",
        "coverage_status": SOURCE_UNIT_LINEAGE_WITNESSED,
        "unit_family": "source_lineage",
        "safe_default": "accounting_only",
    }

    with pytest.raises(
        TypeError,
        match=r"SourceUnitCoverage\.refs\[0\] must be a string",
    ):
        source_unit_coverage_evidence_report(
            {**base, "refs": [1]},
            jurisdiction="fi",
        )
    with pytest.raises(
        TypeError,
        match=r"SourceUnitCoverage\.required_proofs\[0\] must be a string",
    ):
        source_unit_coverage_evidence_report(
            {**base, "required_proofs": [object()]},
            jurisdiction="fi",
        )


def test_source_unit_coverage_rejects_malformed_row_collections() -> None:
    valid = _coverage()
    with pytest.raises(
        TypeError,
        match=r"SourceUnitCoverage\.coverage_rows\[1\].*coverage row or mapping",
    ):
        source_unit_coverage_evidence_report(
            cast(Any, (valid, object())),
            jurisdiction="fi",
        )

    with pytest.raises(TypeError, match="SourceUnitCoverage.coverage_rows.*list/tuple"):
        source_unit_coverage_evidence_report(
            cast(Any, "not-a-row-collection"),
            jurisdiction="fi",
        )


def test_source_unit_coverage_keeps_valid_metadata_typed() -> None:
    coverage = _coverage()
    assert coverage.source_role == "lineage"
    assert coverage.refs == ("2020/1",)
    assert coverage.required_proofs == ("source_artifact_unit_inventory",)
    assert coverage.safe_default == "accounting_only"


def test_source_unit_coverage_to_dict_is_an_exact_wire_projection() -> None:
    coverage = replace(
        _coverage(),
        detail={"witnesses": ("2020/1",), "ratio": 1.5},
    )

    payload = coverage.to_dict()

    assert payload["detail"] == {"witnesses": ["2020/1"], "ratio": 1.5}
    assert json.dumps(payload, sort_keys=True)


def test_source_unit_coverage_rejects_unsupported_detail_at_construction() -> None:
    with pytest.raises(TypeError, match="frozen_values.diagnostic_value"):
        replace(_coverage(), detail=cast(Any, {"unsupported": object()}))

def test_source_unit_coverage_detail_default_is_frozen_dict() -> None:
    coverage = _coverage()
    assert type(coverage.detail) is FrozenDict
    assert coverage.detail == FrozenDict()


def test_source_unit_coverage_detail_survives_caller_and_nested_mutation() -> None:
    caller_owned: dict[str, object] = {
        "witness": "unit",
        "labels": ["lineage"],
    }
    coverage = replace(_coverage(), detail=cast(Any, caller_owned))
    expected = coverage.detail
    caller_owned["extra"] = "injected"
    caller_owned["labels"] = ["mutated"]
    assert coverage.detail == expected
    assert coverage.detail["labels"] == ("lineage",)
    assert isinstance(coverage.detail, FrozenDict)
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, coverage.detail)["witness"] = "mutated"
