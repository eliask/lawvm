"""Typed identity validation for source and digest witnesses."""

from __future__ import annotations

from typing import Any, cast

import pytest

from lawvm.core.source_witness import DigestWitness, SourceWitness


def test_digest_witness_rejects_untyped_identity_fields() -> None:
    with pytest.raises(TypeError, match="digest_algorithm.*string"):
        DigestWitness(digest_algorithm=cast(Any, 1), digest="a" * 64)
    with pytest.raises(TypeError, match="digest.*string"):
        DigestWitness(digest_algorithm="sha256", digest=cast(Any, 123))


def test_source_witness_rejects_untyped_identity_fields() -> None:
    with pytest.raises(TypeError, match="source_role.*string"):
        SourceWitness(source_role=cast(Any, 1))
    with pytest.raises(TypeError, match="artifact_id.*string"):
        SourceWitness(source_role="source", artifact_id=cast(Any, 1))
    with pytest.raises(TypeError, match="source_unit_id.*string"):
        SourceWitness(source_role="source", source_unit_id=cast(Any, 1))
    with pytest.raises(TypeError, match="locator.*string"):
        SourceWitness(source_role="source", locator=cast(Any, 1))


def test_source_witness_keeps_valid_empty_optional_fields() -> None:
    witness = SourceWitness(source_role="source")
    assert witness.artifact_id == ""
    assert witness.source_unit_id == ""
    assert witness.locator == ""
