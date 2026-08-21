"""PY-121 buffer-alias admission falsifiers for retained byte carriers.

Immutable ``bytes`` are owned. ``bytearray`` / ``memoryview`` must not cross a
waist without copy. These tests drive known-violating inputs through production
constructors (not inventory-only fixtures).
"""

from datetime import UTC, datetime
from typing import Any, cast

import pytest

from lawvm.core.akn_projection import AknProjectionResult
from lawvm.core.legal_surface_graph import SourceSpanRef
from lawvm.core.legal_surface_lens import SourceSurfaceUnit
from lawvm.core.manual_claims.primitive import SourceLocator as ManualSourceLocator
from lawvm.core.manual_claims.proposal_backend import QuotedSource
from lawvm.core.manual_claims.source_provider import FetchedSource
from lawvm.core.performance_dossier import DossierPart, DossierPartName
from lawvm.core.provenance_graph import Signature
from lawvm.core.source_document.extraction import SourceManifestation
from lawvm.core.source_read_result import SourceReadProduced
from lawvm.core.stage_artifact_store import (
    StageArtifact,
    StageArtifactIdentity,
    StagePlaneRoots,
)


def _bad_bytes(value: object) -> bytes:
    """Intentionally lie to the typechecker so runtime admission gates are hit."""
    return cast(Any, value)


def _planes() -> StagePlaneRoots:
    return StagePlaneRoots(
        value_root="value-1",
        evidence_root="evidence-1",
        residual_root="residual-1",
        finding_root="finding-1",
        coverage_root="coverage-1",
        authority_root="authority-1",
    )


def _identity() -> StageArtifactIdentity:
    return StageArtifactIdentity(
        stage_id="stage-1",
        stage_schema="stage.v1",
        implementation_root="impl-1",
        semantic_input_root="input-1",
        evidence_binding_root="evidence-1",
        policy_root="policy-1",
        profile_root="profile-1",
    )


def test_stage_artifact_rejects_bytearray_payload() -> None:
    with pytest.raises(TypeError, match="exact bytes"):
        StageArtifact(
            identity=_identity(),
            payload_schema="stage.payload.v1",
            payload=_bad_bytes(bytearray(b"x")),
            plane_roots=_planes(),
        )


def test_stage_artifact_rejects_memoryview_payload() -> None:
    with pytest.raises(TypeError, match="exact bytes"):
        StageArtifact(
            identity=_identity(),
            payload_schema="stage.payload.v1",
            payload=_bad_bytes(memoryview(b"x")),
            plane_roots=_planes(),
        )


def test_source_read_produced_rejects_bytearray() -> None:
    buf = bytearray(b"abc")
    with pytest.raises(TypeError, match="exactly bytes"):
        SourceReadProduced(data=_bad_bytes(buf))
    owned = SourceReadProduced(data=b"abc")
    buf[0] = ord("z")
    assert owned.data == b"abc"


def test_signature_rejects_bytearray() -> None:
    with pytest.raises(TypeError, match="exact bytes"):
        Signature(
            algorithm="ed25519",
            public_key="k",
            signature_bytes=_bad_bytes(bytearray(b"sig")),
        )


def test_source_manifestation_rejects_bytearray() -> None:
    with pytest.raises(TypeError, match="exact bytes"):
        SourceManifestation(
            artifact_digest="digest-1",
            source_bytes=_bad_bytes(bytearray(b"<xml/>")),
            locator="loc-1",
            source_role="statute",
            fetched_at=datetime(2020, 1, 1, tzinfo=UTC),
        )


def test_dossier_part_rejects_bytearray() -> None:
    with pytest.raises(TypeError, match="bytes"):
        DossierPart(
            name=DossierPartName.VALUE,
            payload=_bad_bytes(bytearray(b"x")),
            order_semantics="ordered",
        )


def test_quoted_source_rejects_memoryview() -> None:
    with pytest.raises(TypeError, match="exact bytes"):
        QuotedSource(
            artifact_kind="section",
            statute_id="1",
            he_id=None,
            cited_span_bytes=_bad_bytes(memoryview(b"span")),
            cited_span_hash="0" * 64,
        )


def test_fetched_source_rejects_bytearray() -> None:
    locator = ManualSourceLocator(
        artifact_kind="finlex_akn",
        statute_id="1",
        he_id=None,
        version_id=None,
    )
    with pytest.raises(TypeError, match="exact bytes"):
        FetchedSource(
            bytes_=_bad_bytes(bytearray(b"body")),
            sha256_hex="0" * 64,
            locator=locator,
            span=(0, 4),
        )


def test_source_surface_unit_rejects_bytearray() -> None:
    with pytest.raises(TypeError, match="exact bytes"):
        SourceSurfaceUnit(
            source_unit_id="u1",
            work_id="w1",
            address=None,
            raw_text="x",
            source_hash="source-hash",
            source_ref=SourceSpanRef(
                source_unit_id="u1",
                source_hash="source-hash",
                work_id="w1",
                address=None,
                char_start=0,
                char_end=1,
                text_hash="text-hash",
            ),
            source_bytes=_bad_bytes(bytearray(b"<a/>")),
        )


def test_akn_projection_result_rejects_bytearray_xml() -> None:
    with pytest.raises(TypeError, match="exact bytes"):
        AknProjectionResult(
            xml=_bad_bytes(bytearray(b"<?xml?>")),
            profile="p",
            profile_uri="u",
            kind="source",
            statute_id="s",
            language="fi",
            as_of=None,
            status="complete",
            diagnostics=(),
            node_count=0,
            content_sha256="0" * 64,
        )
