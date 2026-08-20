"""Typed identity validation for the shared source locator carrier."""

import json
from dataclasses import replace
from typing import Any, cast

import pytest

from lawvm.core.frozen_values import FrozenDict

from lawvm.core.source_locator import (
    SourceLocator,
    source_locator_from_legacy_manual_locator,
    source_ref_from_locator,
)

def _locator(
    *,
    jurisdiction: str = "fi",
    artifact_kind: str = "finlex_akn",
    source_id: str = "finlex:2024/1",
    document_uri: str = "",
    structural_path: str = "",
    char_span: tuple[int, int] | None = None,
    byte_span: tuple[int, int] | None = None,
    artifact_digest: str = "",
) -> SourceLocator:
    return SourceLocator(
        jurisdiction=jurisdiction,
        artifact_kind=artifact_kind,
        source_id=source_id,
        document_uri=document_uri,
        structural_path=structural_path,
        char_span=char_span,
        byte_span=byte_span,
        artifact_digest=artifact_digest,
    )


def test_source_locator_is_keyword_only_and_non_positional() -> None:
    assert "__dict__" not in SourceLocator.__slots__
    assert not hasattr(SourceLocator, "__match_args__")
    with pytest.raises(TypeError, match="positional argument"):
        cast(Any, SourceLocator)("positional")


def test_source_locator_rejects_untyped_required_identity_fields() -> None:
    with pytest.raises(TypeError, match="jurisdiction.*string"):
        _locator(jurisdiction=cast(Any, 1))
    with pytest.raises(TypeError, match="artifact_kind.*string"):
        _locator(artifact_kind=cast(Any, 1))
    with pytest.raises(TypeError, match="source_id.*string"):
        _locator(source_id=cast(Any, 1))


def test_source_locator_rejects_untyped_optional_identity_fields() -> None:
    with pytest.raises(TypeError, match="document_uri.*string"):
        _locator(document_uri=cast(Any, 1))
    with pytest.raises(TypeError, match="structural_path.*string"):
        _locator(structural_path=cast(Any, 1))
    with pytest.raises(TypeError, match="artifact_digest.*string"):
        _locator(
            artifact_kind="finlex_akn",
            source_id="finlex:2024/1",
            artifact_digest=cast(Any, 1),
        )


def test_source_locator_rejects_nonstring_detail_keys() -> None:
    locator = _locator()

    with pytest.raises(
        TypeError,
        match=r"source_locator\.typed_detail_mapping",
    ):
        replace(locator, detail=cast(Any, {1: "malformed witness"}))

    with pytest.raises(
        TypeError,
        match=r"source_locator\.typed_detail_mapping",
    ):
        replace(locator, detail=cast(Any, None))

    with pytest.raises(
        TypeError,
        match=r"source_locator\.legacy_mapping",
    ):
        source_locator_from_legacy_manual_locator(
            cast(Any, {"artifact_kind": "finlex_akn", 1: "malformed witness"}),
            jurisdiction="fi",
        )


def test_source_locator_rejects_unsupported_detail_values_at_construction() -> None:
    locator = _locator()

    with pytest.raises(TypeError, match=r"frozen_values\.diagnostic_value"):
        replace(locator, detail=cast(Any, {"unsupported": object()}))


@pytest.mark.parametrize(
    ("field_name", "field_value", "diagnostic_field"),
    (
        ("statute_id", 1, "statute_id"),
        ("he_id", object(), "proposal_id"),
        ("artifact_kind", ["finlex_akn"], "artifact_kind"),
        ("version_id", True, "version_id"),
    ),
)
def test_legacy_source_locator_rejects_untyped_mapping_fields(
    field_name: str,
    field_value: Any,
    diagnostic_field: str,
) -> None:
    legacy: dict[str, Any] = {
        "artifact_kind": "finlex_akn",
        "statute_id": "2003/434",
        "he_id": None,
        "version_id": None,
    }
    legacy[field_name] = field_value

    with pytest.raises(TypeError, match=f"SourceLocator\\.{diagnostic_field}.*string"):
        source_locator_from_legacy_manual_locator(legacy, jurisdiction="fi")


def test_source_locator_rejects_blank_required_identity_fields() -> None:
    with pytest.raises(ValueError, match="source_id is required"):
        _locator(source_id="  ")


def test_source_locator_keeps_valid_empty_optional_fields() -> None:
    locator = _locator()
    assert locator.document_uri == ""
    assert locator.structural_path == ""
    assert locator.artifact_digest == ""


def test_source_locator_wire_projection_uses_exact_builtin_values() -> None:
    locator = replace(
        _locator(char_span=(1, 3), byte_span=(2, 5)),
        detail={"evidence": ("source", "quote")},
    )

    row = locator.to_dict()

    assert row["char_span"] == [1, 3]
    assert row["byte_span"] == [2, 5]
    assert row["detail"] == {"evidence": ["source", "quote"]}
    json.dumps(row, sort_keys=True)


def test_source_locator_rejects_untyped_or_inverted_spans() -> None:
    with pytest.raises(TypeError, match="char_span must be a 2-tuple"):
        _locator(char_span=cast(Any, [0, 1]))
    with pytest.raises(TypeError, match="char_span values must be ints"):
        _locator(char_span=cast(Any, (0, True)))
    with pytest.raises(ValueError, match="byte_span must satisfy"):
        _locator(byte_span=cast(Any, (4, 2)))


def test_source_ref_from_locator_rejects_untyped_explicit_span() -> None:
    locator = _locator()
    with pytest.raises(TypeError, match="byte_range must be a 2-tuple"):
        source_ref_from_locator(locator, artifact_digest="a" * 64, byte_range=cast(Any, [0, 1]))
    with pytest.raises(TypeError, match="byte_range values must be ints"):
        source_ref_from_locator(locator, artifact_digest="a" * 64, byte_range=cast(Any, (0, True)))

def test_source_locator_detail_default_is_frozen_dict() -> None:
    locator = _locator()
    assert type(locator.detail) is FrozenDict
    assert locator.detail == FrozenDict()


def test_source_locator_detail_survives_caller_and_nested_mutation() -> None:
    caller_owned: dict[str, object] = {
        "witness": "source",
        "labels": ["quote"],
    }
    locator = replace(_locator(), detail=cast(Any, caller_owned))
    expected = locator.detail
    caller_owned["extra"] = "injected"
    caller_owned["labels"] = ["mutated"]
    assert locator.detail == expected
    assert locator.detail["labels"] == ("quote",)
    assert isinstance(locator.detail, FrozenDict)
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, locator.detail)["witness"] = "mutated"
