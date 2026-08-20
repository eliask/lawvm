"""Typed manifest for layered detached source artifacts.

The performance programme deliberately keeps source artifacts layered: a
caller that needs an ID index must not decode text, anchors, or frontend
syntax merely because they were produced for the same source bytes.  This
module owns only the composition boundary.  Concrete frontends own each layer
codec and validator; the manifest never interprets a layer payload and never
authorizes replay.

``CompiledSourceArtifactV0`` is therefore a small immutable manifest, not an
eager mega-artifact.  It binds every layer to one exact source manifestation,
records the complete plane roots exposed by the existing ``StageArtifact``
envelope, and checks dependency order before a caller can load a layer.
"""

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

from lawvm.contracts import WireValue

from lawvm.core.stage_artifact_store import StageArtifact
from lawvm.substrate.canonical_json import JsonValue

COMPILED_SOURCE_ARTIFACT_SCHEMA = "lawvm.compiled_source_artifact.v0"
COMPILED_SOURCE_LAYER_SCHEMA = "lawvm.compiled_source_layer.v0"


def _canonical_json(value) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def _reject_duplicate_keys(pairs: list[tuple[str, JsonValue]]) -> Mapping[str, JsonValue]:
    result: dict[str, JsonValue] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key!r}")
        result[key] = value
    return result


def _reject_nonfinite_constant(value: str) -> None:
    raise ValueError(f"non-finite JSON constant is not allowed: {value!r}")


def _required_text(name: str, value) -> str:
    if type(value) is not str or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    if value != value.strip():
        raise ValueError(f"{name} must not have surrounding whitespace")
    return value


def _required_sha256(name: str, value) -> str:
    text = _required_text(name, value)
    if not text.startswith("sha256:"):
        raise ValueError(f"{name} must use sha256: prefix")
    digest = text.removeprefix("sha256:")
    if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
        raise ValueError(f"{name} must be lowercase sha256 hex")
    return text


def _required_non_negative_int(name: str, value) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


def _required_mapping(value, *, name: str) -> Mapping[str, JsonValue]:
    if type(value) is not dict:
        raise ValueError(f"{name} must be an object")
    return value


def _required_string_list(value, *, name: str) -> tuple[str, ...]:
    if type(value) is not list or not all(type(item) is str for item in value):
        raise ValueError(f"{name} must be a string array")
    return tuple(item for item in value)


@dataclass(frozen=True, slots=True, match_args=False)
class CompiledSourceLayerRef:
    """One independently loadable layer in a compiled source manifest."""

    layer_id: str
    layer_schema: str
    source_sha256: str
    semantic_root: str
    evidence_root: str
    residual_root: str
    finding_root: str
    coverage_root: str
    payload_digest: str
    payload_length: int
    depends_on: tuple[str, ...] = ()
    complete: bool = True
    schema: str = COMPILED_SOURCE_LAYER_SCHEMA

    def __post_init__(self) -> None:
        if self.schema != COMPILED_SOURCE_LAYER_SCHEMA:
            raise ValueError(f"unsupported source layer schema: {self.schema!r}")
        _required_text("CompiledSourceLayerRef.layer_id", self.layer_id)
        _required_text("CompiledSourceLayerRef.layer_schema", self.layer_schema)
        _required_sha256("CompiledSourceLayerRef.source_sha256", self.source_sha256)
        _required_sha256("CompiledSourceLayerRef.payload_digest", self.payload_digest)
        _required_text("CompiledSourceLayerRef.semantic_root", self.semantic_root)
        _required_text("CompiledSourceLayerRef.evidence_root", self.evidence_root)
        _required_text("CompiledSourceLayerRef.residual_root", self.residual_root)
        _required_text("CompiledSourceLayerRef.finding_root", self.finding_root)
        _required_text("CompiledSourceLayerRef.coverage_root", self.coverage_root)
        _required_non_negative_int(
            "CompiledSourceLayerRef.payload_length", self.payload_length
        )
        dependencies = tuple(self.depends_on)
        if any(type(item) is not str or not item.strip() for item in dependencies):
            raise ValueError("CompiledSourceLayerRef.depends_on must contain non-empty strings")
        if dependencies != tuple(sorted(set(dependencies))):
            raise ValueError("CompiledSourceLayerRef.depends_on must be sorted and unique")
        if self.layer_id in dependencies:
            raise ValueError("CompiledSourceLayerRef cannot depend on itself")
        if type(self.complete) is not bool:
            raise TypeError("CompiledSourceLayerRef.complete must be bool")
        object.__setattr__(self, "depends_on", dependencies)

    @classmethod
    def from_stage_artifact(
        cls,
        *,
        layer_id: str,
        source_sha256: str,
        artifact: StageArtifact,
        depends_on: Iterable[str] = (),
        complete: bool = True,
    ) -> CompiledSourceLayerRef:
        """Adapt one verified StageArtifact without decoding its payload.

        The stage runtime has already validated the payload and six-plane
        envelope.  This adapter copies only manifest facts; it does not retain
        the payload, a codec, a source root, or a replay state.
        """

        from lawvm.core.stage_artifact_store import StageArtifact

        if not isinstance(artifact, StageArtifact):
            raise TypeError("CompiledSourceLayerRef requires a StageArtifact")
        planes = artifact.plane_roots
        return cls(
            layer_id=layer_id,
            layer_schema=artifact.identity.stage_schema,
            source_sha256=source_sha256,
            semantic_root=planes.value_root,
            evidence_root=planes.evidence_root,
            residual_root=planes.residual_root,
            finding_root=planes.finding_root,
            coverage_root=planes.coverage_root,
            payload_digest=f"sha256:{artifact.payload_digest}",
            payload_length=len(artifact.payload),
            depends_on=tuple(depends_on),
            complete=complete,
        )

    def to_wire(self) -> Mapping[str, JsonValue]:
        return {
            "schema": self.schema,
            "layer_id": self.layer_id,
            "layer_schema": self.layer_schema,
            "source_sha256": self.source_sha256,
            "semantic_root": self.semantic_root,
            "evidence_root": self.evidence_root,
            "residual_root": self.residual_root,
            "finding_root": self.finding_root,
            "coverage_root": self.coverage_root,
            "payload_digest": self.payload_digest,
            "payload_length": self.payload_length,
            "depends_on": list(self.depends_on),
            "complete": self.complete,
        }

    @classmethod
    def from_wire(cls, value: WireValue) -> "CompiledSourceLayerRef":  # pep649-forward-ref: runtime-name / icontract
        row = _required_mapping(value, name="source layer")
        expected = {
            "schema",
            "layer_id",
            "layer_schema",
            "source_sha256",
            "semantic_root",
            "evidence_root",
            "residual_root",
            "finding_root",
            "coverage_root",
            "payload_digest",
            "payload_length",
            "depends_on",
            "complete",
        }
        if set(row) != expected:
            raise ValueError("source layer fields do not match schema")
        depends_on = _required_string_list(row["depends_on"], name="source layer depends_on")
        if type(row["complete"]) is not bool:
            raise ValueError("source layer complete must be bool")
        return cls(
            schema=_required_text("source layer schema", row["schema"]),
            layer_id=_required_text("source layer layer_id", row["layer_id"]),
            layer_schema=_required_text("source layer layer_schema", row["layer_schema"]),
            source_sha256=_required_sha256("source layer source_sha256", row["source_sha256"]),
            semantic_root=_required_text("source layer semantic_root", row["semantic_root"]),
            evidence_root=_required_text("source layer evidence_root", row["evidence_root"]),
            residual_root=_required_text("source layer residual_root", row["residual_root"]),
            finding_root=_required_text("source layer finding_root", row["finding_root"]),
            coverage_root=_required_text("source layer coverage_root", row["coverage_root"]),
            payload_digest=_required_sha256("source layer payload_digest", row["payload_digest"]),
            payload_length=_required_non_negative_int(
                "source layer payload_length", row["payload_length"]
            ),
            depends_on=depends_on,
            complete=row["complete"],
        )


@dataclass(frozen=True, slots=True, match_args=False)
class CompiledSourceArtifactV0:
    """Immutable composition manifest for independently loadable source layers."""

    source_ref: str
    source_sha256: str
    source_byte_length: int
    semantic_input_root: str
    evidence_binding_root: str
    layers: tuple[CompiledSourceLayerRef, ...]
    required_layer_ids: tuple[str, ...]
    schema: str = COMPILED_SOURCE_ARTIFACT_SCHEMA

    def __post_init__(self) -> None:
        if self.schema != COMPILED_SOURCE_ARTIFACT_SCHEMA:
            raise ValueError(f"unsupported compiled source artifact schema: {self.schema!r}")
        _required_text("CompiledSourceArtifactV0.source_ref", self.source_ref)
        _required_sha256("CompiledSourceArtifactV0.source_sha256", self.source_sha256)
        _required_non_negative_int(
            "CompiledSourceArtifactV0.source_byte_length", self.source_byte_length
        )
        _required_text(
            "CompiledSourceArtifactV0.semantic_input_root", self.semantic_input_root
        )
        _required_text(
            "CompiledSourceArtifactV0.evidence_binding_root", self.evidence_binding_root
        )
        layers = tuple(self.layers)
        if not layers or not all(isinstance(layer, CompiledSourceLayerRef) for layer in layers):
            raise ValueError("CompiledSourceArtifactV0 requires typed layers")
        layer_ids = tuple(layer.layer_id for layer in layers)
        if len(set(layer_ids)) != len(layer_ids):
            raise ValueError("CompiledSourceArtifactV0 layer ids must be unique")
        for index, layer in enumerate(layers):
            if layer.source_sha256 != self.source_sha256:
                raise ValueError("compiled source layers disagree on source digest")
            known_before = set(layer_ids[:index])
            if not set(layer.depends_on) <= known_before:
                raise ValueError(
                    "compiled source layer dependencies must reference earlier layers"
                )
        required = tuple(self.required_layer_ids)
        if not required or any(type(item) is not str or not item.strip() for item in required):
            raise ValueError("CompiledSourceArtifactV0 requires required layer ids")
        if required != tuple(sorted(set(required))):
            raise ValueError("CompiledSourceArtifactV0 required layer ids must be sorted and unique")
        if not set(required) <= set(layer_ids):
            raise ValueError("compiled source required layer is missing")
        incomplete_required = {
            layer.layer_id for layer in layers if layer.layer_id in required and not layer.complete
        }
        if incomplete_required:
            raise ValueError(
                "compiled source required layers are incomplete: "
                + ",".join(sorted(incomplete_required))
            )
        object.__setattr__(self, "layers", layers)
        object.__setattr__(self, "required_layer_ids", required)

    @property
    def complete(self) -> bool:
        """Whether every declared required layer is complete and present."""

        required = set(self.required_layer_ids)
        return required <= {layer.layer_id for layer in self.layers if layer.complete}

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    def layer(self, layer_id: str) -> CompiledSourceLayerRef:
        """Return one manifest reference; payload loading stays caller-owned."""

        for layer in self.layers:
            if layer.layer_id == layer_id:
                return layer
        raise KeyError(f"compiled source layer is not present: {layer_id!r}")

    def to_wire(self) -> Mapping[str, JsonValue]:
        return {
            "schema": self.schema,
            "source_ref": self.source_ref,
            "source_sha256": self.source_sha256,
            "source_byte_length": self.source_byte_length,
            "semantic_input_root": self.semantic_input_root,
            "evidence_binding_root": self.evidence_binding_root,
            "layers": [layer.to_wire() for layer in self.layers],
            "required_layer_ids": list(self.required_layer_ids),
        }

    def canonical_bytes(self) -> bytes:
        return _canonical_json(self.to_wire())

    @classmethod
    def from_bytes(cls, raw: bytes) -> "CompiledSourceArtifactV0":  # pep649-forward-ref: runtime-name / icontract
        if type(raw) is not bytes:
            raise TypeError("CompiledSourceArtifactV0.from_bytes expects bytes")
        try:
            decoded = json.loads(
                raw.decode("utf-8"),
                object_pairs_hook=_reject_duplicate_keys,
                parse_constant=_reject_nonfinite_constant,
            )
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("compiled source artifact is not valid canonical JSON") from exc
        except ValueError as exc:
            # Preserve the duplicate-key/non-finite diagnostic for cache
            # corruption triage; it is more actionable than generic JSON
            # failure and remains a strict rejection.
            raise ValueError(str(exc)) from exc
        row = _required_mapping(decoded, name="compiled source artifact")
        expected = {
            "schema",
            "source_ref",
            "source_sha256",
            "source_byte_length",
            "semantic_input_root",
            "evidence_binding_root",
            "layers",
            "required_layer_ids",
        }
        if set(row) != expected:
            raise ValueError("compiled source artifact fields do not match schema")
        if type(row["layers"]) is not list:
            raise ValueError("compiled source artifact layers must be an array")
        layers = tuple(
            CompiledSourceLayerRef.from_wire(item)
            for item in row["layers"]
        )
        required = _required_string_list(
            row["required_layer_ids"], name="compiled source required_layer_ids"
        )
        artifact = cls(
            schema=_required_text("compiled source schema", row["schema"]),
            source_ref=_required_text("compiled source source_ref", row["source_ref"]),
            source_sha256=_required_sha256(
                "compiled source source_sha256", row["source_sha256"]
            ),
            source_byte_length=_required_non_negative_int(
                "compiled source source_byte_length", row["source_byte_length"]
            ),
            semantic_input_root=_required_text(
                "compiled source semantic_input_root", row["semantic_input_root"]
            ),
            evidence_binding_root=_required_text(
                "compiled source evidence_binding_root", row["evidence_binding_root"]
            ),
            layers=layers,
            required_layer_ids=required,
        )
        if artifact.canonical_bytes() != raw:
            raise ValueError("compiled source artifact is not canonically encoded")
        return artifact


__all__ = [
    "COMPILED_SOURCE_ARTIFACT_SCHEMA",
    "COMPILED_SOURCE_LAYER_SCHEMA",
    "CompiledSourceArtifactV0",
    "CompiledSourceLayerRef",
]
