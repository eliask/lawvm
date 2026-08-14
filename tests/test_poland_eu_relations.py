from __future__ import annotations

import json
from pathlib import Path

import pytest

from lawvm.poland.eu_relations import (
    PLEuRelationCensusDisposition,
    census_poland_eu_relations,
)
from lawvm.poland.sources import parse_poland_act_metadata_bytes


_FIXTURE = Path("tests/fixtures/poland/eli_detail_2020_1280.json")


def _metadata(references: object):
    payload = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    payload["references"] = references
    return parse_poland_act_metadata_bytes(json.dumps(payload).encode("utf-8"))


def test_eu_relation_census_accounts_for_identifier_shape_dates_and_duplicates() -> None:
    metadata = _metadata(
        {
            "Dyrektywy UE": [
                {"id": "32018L1972", "date": "2020-01-01"},
                {"id": "CELEX:32018L1972", "date": "2020-01-01"},
            ],
            "Akty UE": [{"id": "EU-opaque", "art": "art. 2"}],
        }
    )

    report = census_poland_eu_relations((metadata,))

    assert report.relation_count == 3
    assert dict(report.identifier_kind_counts) == {
        "celex_like": 2,
        "opaque": 1,
    }
    assert dict(report.date_presence_counts) == {"missing": 1, "present": 2}
    assert dict(report.disposition_counts) == {
        "classified": 3,
    }
    assert all(row.to_jsonable()["replay_authorized"] is False for row in report.rows)


def test_eu_relation_census_retains_duplicate_edges_as_residuals() -> None:
    metadata = _metadata(
        {
            "Dyrektywy UE": [
                {"id": "32018L1972"},
                {"id": "32018L1972"},
            ]
        }
    )

    report = census_poland_eu_relations((metadata,))

    assert [row.disposition for row in report.rows] == [
        PLEuRelationCensusDisposition.CLASSIFIED,
        PLEuRelationCensusDisposition.DUPLICATE_EDGE,
    ]
    assert report.residuals[0].rule_id == "POLAND.EU_RELATION.DUPLICATE_EDGE"


def test_eu_relation_census_does_not_treat_non_eu_relations_as_eu_edges() -> None:
    metadata = _metadata({"Akty zmieniające": [{"id": "DU/2000/718"}]})

    report = census_poland_eu_relations((metadata,))

    assert report.relation_count == 0
    assert report.rows == ()
    assert report.residuals == ()


def test_eu_relation_census_requires_a_selected_category() -> None:
    metadata = _metadata({})

    with pytest.raises(ValueError, match="relation_categories"):
        census_poland_eu_relations((metadata,), relation_categories=())
