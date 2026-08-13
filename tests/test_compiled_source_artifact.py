from __future__ import annotations

import hashlib

import pytest

from lawvm.core.compiled_source_artifact import (
    CompiledSourceArtifactV0,
    CompiledSourceLayerRef,
)
from lawvm.core.stage_artifact_store import (
    StageArtifact,
    StageArtifactIdentity,
    StagePlaneRoots,
)


def _digest(seed: str) -> str:
    return "sha256:" + hashlib.sha256(seed.encode("ascii")).hexdigest()


def _layer(
    layer_id: str,
    source_sha256: str,
    *,
    depends_on: tuple[str, ...] = (),
    complete: bool = True,
) -> CompiledSourceLayerRef:
    return CompiledSourceLayerRef(
        layer_id=layer_id,
        layer_schema=f"fi.{layer_id}.v0",
        source_sha256=source_sha256,
        semantic_root=f"semantic-{layer_id}",
        evidence_root=f"evidence-{layer_id}",
        residual_root=f"residual-{layer_id}",
        finding_root=f"finding-{layer_id}",
        coverage_root=f"coverage-{layer_id}",
        payload_digest=_digest(layer_id),
        payload_length=len(layer_id),
        depends_on=depends_on,
        complete=complete,
    )


def _artifact(*, source_sha256: str | None = None) -> CompiledSourceArtifactV0:
    source = source_sha256 or _digest("source")
    return CompiledSourceArtifactV0(
        source_ref="fi:2018/575",
        source_sha256=source,
        source_byte_length=128,
        semantic_input_root="semantic-source",
        evidence_binding_root="evidence-source",
        layers=(
            _layer("raw", source),
            _layer("structure", source, depends_on=("raw",)),
            _layer("index", source, depends_on=("raw", "structure")),
        ),
        required_layer_ids=("index", "raw", "structure"),
    )


def test_compiled_source_manifest_round_trips_and_keeps_loading_layered() -> None:
    artifact = _artifact()

    assert artifact.complete
    assert artifact.layer("index").depends_on == ("raw", "structure")
    restored = CompiledSourceArtifactV0.from_bytes(artifact.canonical_bytes())

    assert restored == artifact
    assert restored.digest == artifact.digest


def test_stage_artifact_adapter_copies_only_complete_plane_facts() -> None:
    stage = StageArtifact(
        identity=StageArtifactIdentity(
            stage_id="fi.source.raw",
            stage_schema="fi.source.raw.v0",
            implementation_root="impl",
            semantic_input_root="semantic",
            evidence_binding_root="evidence",
            policy_root="policy",
            profile_root="profile",
        ),
        payload_schema="fi.source.raw.payload.v0",
        payload=b"detached payload",
        plane_roots=StagePlaneRoots(
            value_root="value-root",
            evidence_root="evidence-root",
            residual_root="residual-root",
            finding_root="finding-root",
            coverage_root="coverage-root",
            authority_root="authority-root",
        ),
    )

    layer = CompiledSourceLayerRef.from_stage_artifact(
        layer_id="raw",
        source_sha256=_digest("source"),
        artifact=stage,
    )

    assert layer.layer_schema == "fi.source.raw.v0"
    assert layer.payload_digest == "sha256:" + stage.payload_digest
    assert layer.payload_length == len(stage.payload)
    assert layer.semantic_root == "value-root"


def test_manifest_rejects_cross_source_layer_and_forward_dependency() -> None:
    source = _digest("source")
    with pytest.raises(ValueError, match="disagree on source digest"):
        CompiledSourceArtifactV0(
            source_ref="fi:2018/575",
            source_sha256=source,
            source_byte_length=1,
            semantic_input_root="semantic",
            evidence_binding_root="evidence",
            layers=(_layer("raw", _digest("other")),),
            required_layer_ids=("raw",),
        )

    with pytest.raises(ValueError, match="dependencies must reference earlier"):
        CompiledSourceArtifactV0(
            source_ref="fi:2018/575",
            source_sha256=source,
            source_byte_length=1,
            semantic_input_root="semantic",
            evidence_binding_root="evidence",
            layers=(
                _layer("raw", source, depends_on=("structure",)),
                _layer("structure", source),
            ),
            required_layer_ids=("raw", "structure"),
        )


def test_manifest_rejects_incomplete_required_layer() -> None:
    source = _digest("source")
    with pytest.raises(ValueError, match="required layers are incomplete"):
        CompiledSourceArtifactV0(
            source_ref="fi:2018/575",
            source_sha256=source,
            source_byte_length=1,
            semantic_input_root="semantic",
            evidence_binding_root="evidence",
            layers=(_layer("raw", source, complete=False),),
            required_layer_ids=("raw",),
        )


def test_manifest_decode_rejects_duplicate_and_noncanonical_json() -> None:
    artifact = _artifact()
    raw = artifact.canonical_bytes()

    with pytest.raises(ValueError, match="duplicate JSON key"):
        CompiledSourceArtifactV0.from_bytes(
            b'{"schema":"one","schema":"two"}'
        )
    with pytest.raises(ValueError, match="canonically encoded"):
        CompiledSourceArtifactV0.from_bytes(raw + b"\n")
