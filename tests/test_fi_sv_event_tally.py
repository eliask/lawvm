from __future__ import annotations

import json

import pytest

from lawvm.tools.fi_sv_event_tally import (
    FiSvEventTallyInputError,
    FiSvEventTallyRow,
    read_fi_sv_event_tally_rows,
    select_fi_sv_event_tally_rows,
    tally_fi_sv_events,
)


def _row(
    *,
    work_id: str = "2000/1",
    kind: str = "wording_text_changed",
    match_basis: str = "exact_label",
    multiplicity: int = 1,
    causes: tuple[str, ...] = (),
    pathologies: tuple[str, ...] = (),
    candidates: tuple[str, ...] = (),
    collision: bool = False,
) -> FiSvEventTallyRow:
    return FiSvEventTallyRow(
        work_id=work_id,
        language="sv",
        kind=kind,
        match_basis=match_basis,
        comparison_disposition="penalized",
        attribution_causes=causes,
        source_pathology_codes=pathologies,
        candidate_rule_ids=candidates,
        raw_edit_mass=10,
        cnf_edit_mass=8,
        event_multiplicity=multiplicity,
        identity_collision=collision,
    )


def test_tally_preserves_multiplicity_and_overlapping_categories() -> None:
    tally = tally_fi_sv_events(
        (
            _row(
                kind="unit_missing_left",
                match_basis="sequence_alignment",
                multiplicity=2,
                causes=("SV_SEGMENTATION_ONLY",),
                pathologies=("SCAN.XML_INGEST_POSITIONAL_LABEL",),
                collision=True,
            ),
            _row(
                work_id="2000/2",
                kind="wording_text_changed",
                match_basis="ordinal_fallback",
                causes=("UNCLASSIFIED",),
                candidates=("fi.sv.source_typo_candidate.v1",),
            ),
            _row(
                kind="editorial_repeal_notice",
                match_basis="exact_label",
            ),
        )
    )

    assert tally.row_count == 3
    assert tally.weighted_event_count == 4
    assert tally.work_count == 2
    assert tally.duplicate_observation_mass == 1
    assert tally.identity_collision_row_count == 2
    assert {item.key: item.count for item in tally.event_kinds} == {
        "editorial_repeal_notice": 1,
        "unit_missing_left": 2,
        "wording_text_changed": 1,
    }
    assert {item.key: item.count for item in tally.consult_categories} == {
        "one_sided_unit_or_address": 2,
        "ordinal_or_sequence_alignment": 3,
        "ordinary_wording_comparison": 1,
        "repeal_or_empty_shell": 1,
    }
    assert tally.attribution_causes[0].key == "SV_SEGMENTATION_ONLY"
    assert tally.attribution_causes[0].count == 2
    assert tally.source_pathologies[0].count == 2
    assert tally.candidate_rules[0].count == 1
    assert tally.replay_authorized is False
    assert "language_neutral_address_normalization_collapse" in (
        tally.unrepresented_consult_categories
    )


def test_sidecar_reader_rejects_malformed_projection(tmp_path) -> None:
    path = tmp_path / "events.jsonl"
    path.write_text(json.dumps({"work_id": "2000/1"}) + "\n", encoding="utf-8")

    with pytest.raises(FiSvEventTallyInputError, match="language"):
        read_fi_sv_event_tally_rows(path)


def test_sidecar_reader_accepts_default_optional_fields(tmp_path) -> None:
    path = tmp_path / "events.jsonl"
    path.write_text(
        json.dumps(
            {
                "work_id": "2000/1",
                "language": "sv",
                "kind": "wording_text_changed",
                "match_basis": "exact_label",
                "comparison_disposition": "penalized",
            }
        )
        + "\n",
        encoding="utf-8",
    )

    rows = read_fi_sv_event_tally_rows(path)
    assert len(rows) == 1
    assert tally_fi_sv_events(rows).weighted_event_count == 1


def test_select_tally_rows_requires_explicit_manifest_join() -> None:
    rows = (
        _row(work_id="2000/1"),
        _row(work_id="2000/2", kind="unit_missing_left"),
    )

    selected = select_fi_sv_event_tally_rows(
        rows,
        work_ids=("2000/1",),
        comparison_disposition="penalized",
    )
    assert [row.work_id for row in selected] == ["2000/1"]

    with pytest.raises(ValueError, match="unique non-empty"):
        select_fi_sv_event_tally_rows(rows, work_ids=("2000/1", "2000/1"))

    with pytest.raises(ValueError, match="empty semantic-event universe"):
        tally_fi_sv_events(
            select_fi_sv_event_tally_rows(rows, work_ids=()),
        )
