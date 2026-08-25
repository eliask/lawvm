"""Typed identity validation for source and digest witnesses."""

from typing import Any, cast

import pytest

from lawvm.core.frozen_values import FrozenDict

from lawvm.core.source_witness import (
    DigestWitness,
    SourceWitness,
    source_witness_digest_coverage,
    source_witness_from_mapping,
    source_witness_role_key,
)

def test_digest_witness_rejects_untyped_identity_fields() -> None:
    with pytest.raises(TypeError, match="digest_algorithm.*string"):
        DigestWitness(digest_algorithm=cast(Any, 1), digest="a" * 64)
    with pytest.raises(TypeError, match="digest.*string"):
        DigestWitness(digest_algorithm="sha256", digest=cast(Any, 123))


def test_digest_witness_is_a_non_positional_semantic_carrier() -> None:
    witness = DigestWitness(digest_algorithm="sha256", digest="a" * 64)
    assert not hasattr(witness, "__dict__")
    assert not hasattr(DigestWitness, "__match_args__")
    with pytest.raises(TypeError):
        cast(Any, DigestWitness)("sha256", "a" * 64)


def test_source_witness_rejects_untyped_identity_fields() -> None:
    with pytest.raises(TypeError, match="source_role.*string"):
        SourceWitness(source_role=cast(Any, 1))
    with pytest.raises(TypeError, match="artifact_id.*string"):
        SourceWitness(source_role="source", artifact_id=cast(Any, 1))
    with pytest.raises(TypeError, match="source_unit_id.*string"):
        SourceWitness(source_role="source", source_unit_id=cast(Any, 1))
    with pytest.raises(TypeError, match="locator.*string"):
        SourceWitness(source_role="source", locator=cast(Any, 1))


def test_source_witness_rejects_non_string_metadata_keys() -> None:
    witness = SourceWitness(source_role="source", metadata={"witness": "valid"})
    assert witness.to_dict()["witness"] == "valid"

    with pytest.raises(TypeError, match=r"source_witness\.typed_metadata_mapping"):
        SourceWitness(source_role="source", metadata=cast(Any, {1: "malformed witness"}))

    with pytest.raises(TypeError, match=r"source_witness\.typed_metadata_mapping"):
        source_witness_from_mapping(
            cast(Any, {1: "malformed witness"}),
            default_role="source",
        )


def test_source_witness_rejects_nested_non_string_metadata_keys() -> None:
    malformed = {"nested": {1: "malformed witness"}}

    with pytest.raises(TypeError, match=r"source_witness\.typed_metadata_mapping"):
        SourceWitness(source_role="source", metadata=cast(Any, malformed))

    with pytest.raises(TypeError, match=r"source_witness\.typed_metadata_mapping"):
        source_witness_from_mapping(
            cast(Any, {"metadata": malformed}),
            default_role="source",
        )


def test_source_witness_rejects_unsupported_metadata_wire_values() -> None:
    with pytest.raises(
        TypeError,
        match=r"SourceWitness\.metadata\.unsupported contains unsupported diagnostic value object.*frozen_values\.diagnostic_value",
    ):
        SourceWitness(
            source_role="source",
            metadata={"unsupported": object()},
        )


def test_source_witness_keeps_valid_empty_optional_fields() -> None:
    witness = SourceWitness(source_role="source")
    assert witness.artifact_id == ""
    assert witness.source_unit_id == ""
    assert witness.locator == ""


def test_source_witness_is_a_non_positional_semantic_carrier() -> None:
    witness = SourceWitness(source_role="source")
    assert not hasattr(witness, "__dict__")
    assert not hasattr(SourceWitness, "__match_args__")
    with pytest.raises(TypeError):
        cast(Any, SourceWitness)("source")


@pytest.mark.parametrize(
    ("field_name", "field_value", "diagnostic_field"),
    (
        ("source_role", 1, "source_role"),
        ("affecting_act_id", object(), "artifact_id"),
        ("source_sha256", 2, "digest"),
        ("digest_algorithm", [], "digest_algorithm"),
        ("text_preview", 3, "bounded_preview"),
        ("source_status", object(), "source_lane"),
    ),
)
def test_source_witness_mapping_rejects_untyped_fields(
    field_name: str,
    field_value: Any,
    diagnostic_field: str,
) -> None:
    with pytest.raises(
        TypeError,
        match=rf"SourceWitness\.{diagnostic_field} must be a string",
    ):
        source_witness_from_mapping(
            {"source_sha256": "abc123", field_name: field_value},
            default_role="source",
        )


def test_source_witness_mapping_keeps_valid_aliases_and_reporting_keys() -> None:
    witness = source_witness_from_mapping(
        {
            "affecting_act_id": "act/1",
            "source_sha256": "abc123",
            "source_status": "available",
            "text_preview": "fragment",
        },
        default_role="source",
    )

    assert witness.artifact_id == "act/1"
    assert witness.source_lane == "available"
    assert witness.digest is not None
    assert source_witness_role_key(witness.to_dict()) == "source"
    assert source_witness_digest_coverage(witness.to_dict()) == "artifact_and_preview_digest"


def test_source_witness_reporting_key_rejects_untyped_role() -> None:
    with pytest.raises(TypeError, match=r"SourceWitness\.source_role must be a string"):
        source_witness_role_key({"source_role": 1})

def test_source_witness_metadata_default_is_frozen_dict() -> None:
    witness = SourceWitness(source_role="source")
    assert type(witness.metadata) is FrozenDict
    assert witness.metadata == FrozenDict()


def test_source_witness_metadata_survives_caller_and_nested_mutation() -> None:
    caller_owned: dict[str, object] = {
        "witness": "source",
        "labels": ["preview"],
    }
    witness = SourceWitness(source_role="source", metadata=cast(Any, caller_owned))
    expected = witness.metadata
    caller_owned["extra"] = "injected"
    caller_owned["labels"] = ["mutated"]
    assert witness.metadata == expected
    assert witness.metadata["labels"] == ("preview",)
    assert isinstance(witness.metadata, FrozenDict)
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, witness.metadata)["witness"] = "mutated"
