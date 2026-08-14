from __future__ import annotations

from pathlib import Path

import pytest

from lawvm.uk_legislation.effects import (
    load_effects_for_statute_from_archive,
    parse_effects_from_bytes,
)


_FEED_PREFIX = (
    b'<feed xmlns="http://www.w3.org/2005/Atom" '
    b'xmlns:ukm="http://www.legislation.gov.uk/namespaces/metadata">'
)


def _effect(*, applied: str, modified: str, affected: str = "s. 1") -> bytes:
    return (
        _FEED_PREFIX
        + f'<entry><ukm:Effect EffectId="refresh" Type="inserted" '
        f'Applied="{applied}" RequiresApplied="true" Modified="{modified}" '
        f'AffectedURI="http://www.legislation.gov.uk/id/ukpga/2020/1" '
        f'AffectedProvisions="{affected}" '
        'AffectingURI="http://www.legislation.gov.uk/id/ukpga/2026/20" '
        'AffectingProvisions="s. 1"/></entry></feed>'.encode()
    )


def _effect_with_in_force(*, applied: str, in_force_applied: str) -> bytes:
    return (
        _FEED_PREFIX
        + f'<entry><ukm:Effect EffectId="refresh" Type="inserted" '
        f'Applied="{applied}" RequiresApplied="true" Modified="2026-07-03" '
        'AffectedURI="http://www.legislation.gov.uk/id/ukpga/2020/1" '
        'AffectedProvisions="s. 1" '
        'AffectingURI="http://www.legislation.gov.uk/id/ukpga/2026/20" '
        'AffectingProvisions="s. 1">'
        '<ukm:InForceDates><ukm:InForce Date="2026-06-29" '
        f'Applied="{in_force_applied}" Prospective="false"/>'
        '</ukm:InForceDates></ukm:Effect></entry></feed>'.encode()
    )


def test_parse_effects_retains_proved_applied_status_refresh() -> None:
    parse_rejections: list[dict[str, object]] = []

    records = parse_effects_from_bytes(
        [
            _effect(applied="false", modified=""),
            _effect(applied="true", modified="2026-07-03"),
        ],
        parse_rejections_out=parse_rejections,
        statute_id="ukpga/2020/1",
    )

    assert len(records) == 1
    assert records[0].applied is True
    assert records[0].modified == "2026-07-03"
    assert parse_rejections == [
        {
            "rule_id": "uk_effect_feed_duplicate_effect_id_applied_refresh_recorded",
            "family": "source_pathology",
            "phase": "normalize",
            "statute_id": "ukpga/2020/1",
            "effect_id": "refresh",
            "row_indexes": (0, 1),
            "variant_count": 2,
            "superseded_row_index": 0,
            "surviving_row_index": 1,
            "surviving_applied": True,
            "reason": (
                "Duplicate UK effect rows carried the same source/action/target "
                "identity; the later applied status refresh was retained and the "
                "prior unapplied row was withheld."
            ),
            "blocking": False,
            "strict_disposition": "record",
            "quirks_disposition": "record",
        }
    ]


def test_parse_effects_keeps_real_semantic_conflict_blocking() -> None:
    parse_rejections: list[dict[str, object]] = []

    records = parse_effects_from_bytes(
        [
            _effect(applied="false", modified=""),
            _effect(applied="true", modified="2026-07-03", affected="s. 2"),
        ],
        parse_rejections_out=parse_rejections,
        statute_id="ukpga/2020/2",
    )

    assert records == []
    assert parse_rejections[0]["rule_id"] == (
        "uk_effect_feed_duplicate_effect_id_conflict_rejected"
    )
    assert parse_rejections[0]["blocking"] is True


def test_parse_effects_rejects_in_force_status_regression_as_conflict() -> None:
    parse_rejections: list[dict[str, object]] = []

    records = parse_effects_from_bytes(
        [
            _effect_with_in_force(applied="false", in_force_applied="true"),
            _effect_with_in_force(applied="true", in_force_applied="false"),
        ],
        parse_rejections_out=parse_rejections,
        statute_id="ukpga/2020/3",
    )

    assert records == []
    assert parse_rejections[0]["rule_id"] == (
        "uk_effect_feed_duplicate_effect_id_conflict_rejected"
    )
    assert parse_rejections[0]["blocking"] is True


@pytest.mark.skipif(
    not (Path(__file__).resolve().parents[1] / "data" / "uk_legislation.farchive").exists(),
    reason="UK farchive is not available",
)
def test_real_2022_32_feed_keeps_applied_refresh_variants() -> None:
    from farchive import Farchive

    db_path = Path(__file__).resolve().parents[1] / "data" / "uk_legislation.farchive"
    refresh_ids = {
        "key-b77fb0273a2b683925e4862c8fd86b88",
        "key-2adff4c89dee9fd5fec7c2abd81bea72",
        "key-28e6a9a6b36a791183ad7c2d5950a839",
    }
    parse_rejections: list[dict[str, object]] = []
    with Farchive(str(db_path), readonly=True) as archive:
        records = load_effects_for_statute_from_archive(
            "ukpga/2022/32",
            archive,
            parse_rejections_out=parse_rejections,
        )

    by_id = {record.effect_id: record for record in records}
    assert refresh_ids <= by_id.keys()
    assert all(by_id[effect_id].applied for effect_id in refresh_ids)
    assert not any(
        row.get("rule_id") == "uk_effect_feed_duplicate_effect_id_conflict_rejected"
        and row.get("effect_id") in refresh_ids
        for row in parse_rejections
    )
    refresh_rows = [
        row
        for row in parse_rejections
        if row.get("rule_id") == "uk_effect_feed_duplicate_effect_id_applied_refresh_recorded"
    ]
    assert {row.get("effect_id") for row in refresh_rows} == refresh_ids
