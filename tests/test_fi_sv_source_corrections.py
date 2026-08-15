from typing import Any, cast

import pytest

from lawvm.finland.sv_source_corrections import (
    SvSourceCorrectionKind,
    SvSourceUnitDisposition,
    SvUntouchedSourceComparison,
    census_untouched_sv_units,
)


def _comparison(**overrides):
    fields = {
        "work_id": "2015/147",
        "address": "chapter:7/section:3",
        "source_record_id": "sha256:record",
        "raw_manifestation_id": "sha256:raw-manifestation",
        "raw_source_unit_id": "sha256:raw-unit",
        "consolidated_manifestation_id": "sha256:consolidated-manifestation",
        "consolidated_source_unit_id": "sha256:consolidated-unit",
        "raw_text": "fnsansieras",
        "consolidated_text": "finansieras",
        "amendment_touched": False,
        "correction_kind": SvSourceCorrectionKind.KEEPER_CORRECTION,
        "correction_reason": "ocr_fix",
    }
    fields.update(overrides)
    return SvUntouchedSourceComparison(**cast(Any, fields))


def test_untouched_keeper_difference_emits_append_only_event_and_hashes() -> None:
    rows, events = census_untouched_sv_units((_comparison(),))

    assert rows[0].disposition is SvSourceUnitDisposition.UNTOUCHED_DIFFERENCE
    assert rows[0].correction_kind is SvSourceCorrectionKind.KEEPER_CORRECTION
    assert rows[0].raw_witness_hash.startswith("sha256:")
    assert rows[0].corrected_text_hash.startswith("sha256:")
    assert rows[0].correction_event_id == events[0].correction_event_id
    assert events[0].to_canonical_dict()["legal_effect"] == "evidence_only"


def test_touched_difference_is_not_relabelled_as_source_correction() -> None:
    rows, events = census_untouched_sv_units(
        (_comparison(amendment_touched=True),)
    )

    assert rows[0].disposition is SvSourceUnitDisposition.TOUCHED_BY_AMENDMENT
    assert rows[0].correction_kind is SvSourceCorrectionKind.UNRESOLVED
    assert rows[0].correction_event_id == ""
    assert events == ()


def test_supplied_raw_witness_hash_must_be_canonical_sha256() -> None:
    with pytest.raises(ValueError, match="raw_witness_hash"):
        _comparison(raw_witness_hash="sha256:not-a-digest")

    comparison = _comparison(raw_witness_hash="ab" * 32)
    assert comparison.raw_hash == f"sha256:{'ab' * 32}"


def test_census_row_rejects_source_shaped_structural_address() -> None:
    comparison = _comparison(address="chapter:7kap/section:3")
    with pytest.raises(ValueError, match="canonical structural labels"):
        census_untouched_sv_units((comparison,))


def test_unresolved_untouched_difference_remains_visible_without_event() -> None:
    rows, events = census_untouched_sv_units(
        (
            _comparison(
                correction_kind=SvSourceCorrectionKind.UNRESOLVED,
                correction_reason="",
            ),
        )
    )

    assert rows[0].disposition is SvSourceUnitDisposition.UNTOUCHED_DIFFERENCE
    assert rows[0].correction_kind is SvSourceCorrectionKind.UNRESOLVED
    assert rows[0].correction_event_id == ""
    assert events == ()
