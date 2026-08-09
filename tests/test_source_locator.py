"""Typed identity validation for the shared source locator carrier."""

from __future__ import annotations

from typing import Any, cast

import pytest

from lawvm.core.source_locator import SourceLocator


def _locator(
    *,
    jurisdiction: str = "fi",
    artifact_kind: str = "finlex_akn",
    source_id: str = "finlex:2024/1",
    document_uri: str = "",
    structural_path: str = "",
    artifact_digest: str = "",
) -> SourceLocator:
    return SourceLocator(
        jurisdiction=jurisdiction,
        artifact_kind=artifact_kind,
        source_id=source_id,
        document_uri=document_uri,
        structural_path=structural_path,
        artifact_digest=artifact_digest,
    )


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


def test_source_locator_rejects_blank_required_identity_fields() -> None:
    with pytest.raises(ValueError, match="source_id is required"):
        _locator(source_id="  ")


def test_source_locator_keeps_valid_empty_optional_fields() -> None:
    locator = _locator()
    assert locator.document_uri == ""
    assert locator.structural_path == ""
    assert locator.artifact_digest == ""
