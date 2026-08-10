"""Domain DTO serialization and query validation for the LawVM API."""
from __future__ import annotations

import json

import pytest

from lawvm.api.domain import (
    QueryValidationError,
    ReleaseIdentity,
    ResolveQuery,
    StateQuery,
    TimelineQuery,
    canonical_json,
    normalize_language,
    to_jsonable,
)


def test_to_jsonable_dataclass_and_tuples() -> None:
    release = ReleaseIdentity(
        release_id="dev",
        engine="lawvm",
        engine_version="0.1.0",
        data_snapshot="unset",
        immutable=False,
        note="",
    )
    value = to_jsonable(release)
    assert value == {
        "release_id": "dev",
        "engine": "lawvm",
        "engine_version": "0.1.0",
        "data_snapshot": "unset",
        "immutable": False,
        "note": "",
    }
    assert isinstance(value, dict)


def test_canonical_json_is_deterministic_and_sorted() -> None:
    a = canonical_json({"b": 2, "a": [1, {"y": 2, "x": 1}]})
    b = canonical_json({"a": [1, {"x": 1, "y": 2}], "b": 2})
    assert a == b
    json.loads(a)  # valid JSON


def test_state_query_from_dict_valid() -> None:
    query = StateQuery.from_dict(
        {"statute_id": "1093/1996", "provision": "section:2", "as_of": "2020-01-01"}
    )
    assert query.statute_id == "1093/1996"
    assert query.jurisdiction == "fi"
    assert query.query_type == "governing"
    assert query.territory is None


def test_state_query_rejects_bad_as_of() -> None:
    with pytest.raises(QueryValidationError):
        StateQuery.from_dict({"statute_id": "1093/1996", "provision": "section:2", "as_of": "2020-1-1"})
    with pytest.raises(QueryValidationError):
        StateQuery.from_dict({"statute_id": "1093/1996", "provision": "section:2", "as_of": "not-a-date"})


def test_state_query_rejects_missing_fields() -> None:
    with pytest.raises(QueryValidationError):
        StateQuery.from_dict({"provision": "section:2", "as_of": "2020-01-01"})
    with pytest.raises(QueryValidationError):
        StateQuery.from_dict({"statute_id": "1093/1996", "as_of": "2020-01-01"})


def test_state_query_rejects_unknown_query_type() -> None:
    with pytest.raises(QueryValidationError):
        StateQuery.from_dict(
            {"statute_id": "1093/1996", "provision": "section:2", "as_of": "2020-01-01", "query_type": "bogus"}
        )


def test_resolve_query_round_trip() -> None:
    query = ResolveQuery.from_dict({"reference": "HE 42/2027 vp", "work": None})
    assert query.reference == "HE 42/2027 vp"
    assert query.work is None


def test_timeline_query_requires_provision() -> None:
    with pytest.raises(QueryValidationError):
        TimelineQuery.from_dict({"statute_id": "9/2023"})
    query = TimelineQuery.from_dict({"statute_id": "9/2023", "provision": "section:1"})
    assert query.provision == "section:1"


def test_normalize_language_uses_two_letter_wire_codes() -> None:
    assert normalize_language(" FI ") == "fi"
    assert normalize_language("sv") == "sv"
    with pytest.raises(QueryValidationError):
        normalize_language("fin")
    with pytest.raises(QueryValidationError):
        normalize_language("swe")
