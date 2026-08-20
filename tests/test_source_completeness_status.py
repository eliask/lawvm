"""Typed metadata invariants for source-chain completeness accounting."""

import json
from typing import Any, cast

import pytest

from lawvm.core.frozen_values import FrozenDict

from lawvm.core.source_completeness import SourceCompletenessStatus
from lawvm.core.source_completeness import source_completeness_status_from_mapping

def _status(
    *,
    jurisdiction: str = "fi",
    statute_id: str = "2001/1234",
    owner_phase: str = "source_chain_elaboration",
    safe_default: str = "diagnostic_only",
    forbidden_shortcuts: tuple[str, ...] = ("as_replay_authorization",),
) -> SourceCompletenessStatus:
    return SourceCompletenessStatus(
        jurisdiction=jurisdiction,
        statute_id=statute_id,
        chain_length=2,
        source_available=1,
        dates_available=2,
        owner_phase=owner_phase,
        safe_default=safe_default,
        forbidden_shortcuts=forbidden_shortcuts,
    )


def test_source_completeness_rejects_untyped_strings() -> None:
    with pytest.raises(TypeError, match="jurisdiction.*string"):
        _status(jurisdiction=cast(Any, 1))
    with pytest.raises(TypeError, match="statute_id.*string"):
        _status(statute_id=cast(Any, 1))
    with pytest.raises(TypeError, match="safe_default.*string"):
        _status(safe_default=cast(Any, 1))


def test_source_completeness_rejects_untyped_shortcut_items() -> None:
    with pytest.raises(TypeError, match="forbidden_shortcuts.*strings"):
        _status(forbidden_shortcuts=cast(Any, (1,)))
    with pytest.raises(TypeError, match="forbidden_shortcuts.*tuple"):
        _status(forbidden_shortcuts=cast(Any, ["as_replay_authorization"]))


def test_source_completeness_rejects_untyped_mapping_keys() -> None:
    with pytest.raises(TypeError, match=r"source_completeness\.typed_detail_mapping"):
        SourceCompletenessStatus(
            jurisdiction="fi",
            statute_id="2001/1234",
            chain_length=2,
            source_available=1,
            dates_available=2,
            detail=cast(Any, {1: "malformed witness"}),
        )


def test_source_completeness_rejects_unsupported_detail_values_at_construction() -> None:
    with pytest.raises(TypeError, match=r"frozen_values\.diagnostic_value"):
        SourceCompletenessStatus(
            jurisdiction="fi",
            statute_id="2001/1234",
            chain_length=2,
            source_available=1,
            dates_available=2,
            detail=cast(Any, {"unsupported": object()}),
        )
    with pytest.raises(TypeError, match=r"source_completeness\.typed_detail_mapping"):
        SourceCompletenessStatus(
            jurisdiction="fi",
            statute_id="2001/1234",
            chain_length=2,
            source_available=1,
            dates_available=2,
            detail=cast(Any, None),
        )

    with pytest.raises(TypeError, match=r"source_completeness\.typed_count_mapping"):
        source_completeness_status_from_mapping(
            cast(
                Any,
                {
                    "source_completeness": {
                        "chain_length": 1,
                        "source_available": 1,
                        "dates_available": 1,
                        1: "malformed witness",
                    }
                },
            ),
            jurisdiction="fi",
        )


def test_source_completeness_keeps_optional_statute_id_typed() -> None:
    status = _status(statute_id="")
    assert status.statute_id == ""
    assert status.row_id == "fi:unknown:source-completeness"
    assert status.forbidden_shortcuts == ("as_replay_authorization",)


def test_source_completeness_mapping_rejects_untyped_statute_id() -> None:
    for value in (1, None, True):
        with pytest.raises(
            ValueError,
            match=r"source_completeness\.typed_statute_id_mapping",
        ):
            source_completeness_status_from_mapping(
                {
                    "statute_id": value,
                    "source_completeness": {
                        "chain_length": 1,
                        "source_available": 1,
                        "dates_available": 1,
                    },
                },
                jurisdiction="fi",
            )


def test_source_completeness_mapping_keeps_missing_statute_id_empty() -> None:
    status = source_completeness_status_from_mapping(
        {
            "source_completeness": {
                "chain_length": 1,
                "source_available": 1,
                "dates_available": 1,
            },
        },
        jurisdiction="fi",
    )

    assert status is not None
    assert status.statute_id == ""


def test_source_completeness_wire_projection_is_exact_builtin_tree() -> None:
    status = SourceCompletenessStatus(
        jurisdiction="fi",
        statute_id="2001/1234",
        chain_length=1,
        source_available=1,
        dates_available=1,
        detail={"evidence": ("source", "date")},
    )

    row = status.to_dict()

    assert row["detail"] == {"evidence": ["source", "date"]}
    assert row["counts"] == {
        "chain_length": 1,
        "source_available": 1,
        "dates_available": 1,
        "missing_sources": 0,
        "missing_dates": 0,
    }
    json.dumps(row, sort_keys=True)

def test_source_completeness_detail_default_is_frozen_dict() -> None:
    status = _status()
    assert type(status.detail) is FrozenDict
    assert status.detail == FrozenDict()


def test_source_completeness_detail_survives_caller_and_nested_mutation() -> None:
    caller_owned: dict[str, object] = {
        "witness": "source",
        "labels": ["a", "b"],
    }
    status = SourceCompletenessStatus(
        jurisdiction="fi",
        statute_id="2001/1234",
        chain_length=2,
        source_available=1,
        dates_available=2,
        detail=cast(Any, caller_owned),
    )
    expected = status.detail
    caller_owned["extra"] = "injected"
    caller_owned["labels"] = ["mutated"]
    assert status.detail == expected
    assert status.detail["labels"] == ("a", "b")
    assert isinstance(status.detail, FrozenDict)
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, status.detail)["witness"] = "mutated"
