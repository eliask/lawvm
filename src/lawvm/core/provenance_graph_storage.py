"""Content-addressed object store for ProvenanceGraph artifacts.

Storage layout under data/{jurisdiction}/v{N}/provenance_graph/:

    objects/sha256/{assertion_id}.json      — ProvenanceAssertion objects
    objects/sha256/{attestation_id}.json    — ProvenanceAttestation objects
    builds/sha256/{record_hash}.json        — BuildRecord objects
    nodes/sha256/{node_id}.json             — GraphNode objects
    edges/sha256/{edge_id}.json             — GraphEdge objects
    snapshots/{snapshot_hash}.json          — graph snapshot index
    registry/attestation_kinds_v0.json      — the attestation kind registry

Every read recomputes the hash from the payload and hard-fails on mismatch.
Writes are idempotent: writing the same content twice is safe.

API tier
--------
Internal storage substrate for Step 1.  All operations are explicit; no
hidden global mutations.  Callers must construct a GraphStore with a concrete
root path.
"""
import json
import os
import tempfile
from collections.abc import Mapping
from datetime import date, datetime
from pathlib import Path
from typing import Literal

from lawvm.substrate.canonical_json import JsonValue
from lawvm.contracts import to_wire_jsonable

from lawvm.core.build_consumption import (
    BuildRecord,
    build_record_content_hash,
    build_record_from_dict,
    build_record_to_dict,
)
from lawvm.core.provenance_graph import (
    ArtifactRef,
    GraphEdge,
    GraphNode,
    Interval,
    Producer,
    ProvenanceAssertion,
    ProvenanceAttestation,
    ProvenanceGraph,
    Signature,
    SourceRef,
    _ATTESTATION_KIND_REGISTRY_V0,
    _compute_registry_hash,
    _canonical_json,
    _sha256,
    assertion_canonical_payload,
    attestation_canonical_payload,
    _graph_snapshot_canonical,
)

PROVENANCE_MATERIAL_DISCRIMINATOR_RULE_ID = "provenance_graph.material_discriminator"
PROVENANCE_ASSERTION_REQUIRED_FIELD_RULE_ID = (
    "provenance_graph.assertion_required_field"
)
PROVENANCE_ATTESTATION_REQUIRED_FIELD_RULE_ID = (
    "provenance_graph.attestation_required_field"
)
PROVENANCE_ASSERTION_VALID_AT_SHAPE_RULE_ID = "provenance_graph.assertion_valid_at_shape"
PROVENANCE_ATTESTATION_SIGNATURE_SHAPE_RULE_ID = (
    "provenance_graph.attestation_signature_shape"
)
PROVENANCE_EDGE_PAYLOAD_SHAPE_RULE_ID = "provenance_graph.edge_payload_shape"
PROVENANCE_JSON_MAPPING_SHAPE_RULE_ID = "provenance_graph.json_mapping_shape"
PROVENANCE_NODE_REQUIRED_FIELD_RULE_ID = "provenance_graph.node_required_field"
PROVENANCE_EDGE_REQUIRED_FIELD_RULE_ID = "provenance_graph.edge_required_field"
PROVENANCE_SNAPSHOT_REQUIRED_FIELD_RULE_ID = "provenance_graph.snapshot_required_field"
PROVENANCE_JSON_PUBLICATION_RULE_ID = "provenance_graph.json_publication"
_PRODUCER_KINDS = frozenset({"human", "llm", "service", "script", "institution"})
_ProducerKind = Literal["human", "llm", "service", "script", "institution"]


# ---------------------------------------------------------------------------
# JSON serialization helpers
# ---------------------------------------------------------------------------


def _required_json_mapping(value: JsonValue, *, owner: str) -> dict[str, JsonValue]:
    """Admit one persisted JSON object with string keys at a storage waist."""

    if not isinstance(value, Mapping):
        raise TypeError(
            f"{owner} must be a JSON object; got {type(value).__name__}; "
            f"rule_id={PROVENANCE_JSON_MAPPING_SHAPE_RULE_ID}"
        )
    if any(not isinstance(key, str) for key in value):
        raise TypeError(
            f"{owner} must use string keys; "
            f"rule_id={PROVENANCE_JSON_MAPPING_SHAPE_RULE_ID}"
        )
    return dict(value)


def _required_json_field(
    payload: Mapping[str, JsonValue],
    field_name: str,
    *,
    owner: str,
    rule_id: str,
) -> JsonValue:
    if field_name not in payload:
        raise ValueError(
            f"{owner} is missing required field {field_name!r}; "
            f"rule_id={rule_id}"
        )
    return payload[field_name]


def _required_json_string(
    payload: Mapping[str, JsonValue],
    field_name: str,
    *,
    owner: str,
    rule_id: str,
) -> str:
    value = _required_json_field(
        payload,
        field_name,
        owner=owner,
        rule_id=rule_id,
    )
    if not isinstance(value, str):
        raise TypeError(
            f"{owner}.{field_name} must be a string; "
            f"got {type(value).__name__}; rule_id={rule_id}"
        )
    if not value.strip():
        raise ValueError(
            f"{owner}.{field_name} must be non-empty; rule_id={rule_id}"
        )
    return value


def _required_json_string_list(
    payload: Mapping[str, JsonValue],
    field_name: str,
    *,
    owner: str,
    rule_id: str,
) -> list[str]:
    value = _required_json_field(
        payload,
        field_name,
        owner=owner,
        rule_id=rule_id,
    )
    if not isinstance(value, list):
        raise TypeError(
            f"{owner}.{field_name} must be a JSON list; "
            f"got {type(value).__name__}; rule_id={rule_id}"
        )
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            raise TypeError(
                f"{owner}.{field_name}[{index}] must be a non-empty string; "
                f"rule_id={rule_id}"
            )
    return value


def _required_producer_kind(
    payload: Mapping[str, JsonValue],
    field_name: str,
    *,
    owner: str,
    rule_id: str,
) -> _ProducerKind:
    value = _required_json_string(
        payload,
        field_name,
        owner=owner,
        rule_id=rule_id,
    )
    if value not in _PRODUCER_KINDS:
        raise ValueError(
            f"{owner}.{field_name} has unsupported producer kind {value!r}; "
            f"rule_id={rule_id}"
        )
    if value == "human":
        return "human"
    if value == "llm":
        return "llm"
    if value == "service":
        return "service"
    if value == "script":
        return "script"
    return "institution"


def _required_json_int_pair(
    payload: Mapping[str, JsonValue],
    field_name: str,
    *,
    owner: str,
    rule_id: str,
) -> tuple[int, int]:
    value = _required_json_field(
        payload,
        field_name,
        owner=owner,
        rule_id=rule_id,
    )
    if not isinstance(value, list) or len(value) != 2:
        raise TypeError(
            f"{owner}.{field_name} must be a JSON list of exactly two integers; "
            f"got {type(value).__name__}; rule_id={rule_id}"
        )
    if any(type(item) is not int for item in value):
        raise TypeError(
            f"{owner}.{field_name} must contain only integers; "
            f"rule_id={rule_id}"
        )
    start, end = value
    if start < 0 or end < start:
        raise ValueError(
            f"{owner}.{field_name} must satisfy 0 <= start <= end; "
            f"rule_id={rule_id}"
        )
    return (start, end)


def _parse_json_iso_date(
    value: JsonValue,
    *,
    owner: str,
    field_name: str,
    rule_id: str,
) -> date:
    if not isinstance(value, str) or not value.strip():
        raise TypeError(
            f"{owner}.{field_name} must be a non-empty ISO date string; "
            f"got {type(value).__name__}; rule_id={rule_id}"
        )
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(
            f"{owner}.{field_name} must be an ISO date string; "
            f"rule_id={rule_id}"
        ) from exc


def _required_json_iso_date(
    payload: Mapping[str, JsonValue],
    field_name: str,
    *,
    owner: str,
    rule_id: str,
) -> date:
    return _parse_json_iso_date(
        _required_json_field(
            payload,
            field_name,
            owner=owner,
            rule_id=rule_id,
        ),
        owner=owner,
        field_name=field_name,
        rule_id=rule_id,
    )


def _required_json_iso_datetime(
    payload: Mapping[str, JsonValue],
    field_name: str,
    *,
    owner: str,
    rule_id: str,
) -> datetime:
    value = _required_json_field(
        payload,
        field_name,
        owner=owner,
        rule_id=rule_id,
    )
    if not isinstance(value, str) or not value.strip():
        raise TypeError(
            f"{owner}.{field_name} must be a non-empty ISO datetime string; "
            f"got {type(value).__name__}; rule_id={rule_id}"
        )
    try:
        return datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(
            f"{owner}.{field_name} must be an ISO datetime string; "
            f"rule_id={rule_id}"
        ) from exc


def _deserialize_artifact_ref(
    value: JsonValue,
    *,
    owner: str,
    rule_id: str,
) -> ArtifactRef:
    ref = _required_json_mapping(value, owner=owner)
    return ArtifactRef(
        artifact_type=_required_json_string(
            ref,
            "artifact_type",
            owner=owner,
            rule_id=rule_id,
        ),
        artifact_id=_required_json_string(
            ref,
            "artifact_id",
            owner=owner,
            rule_id=rule_id,
        ),
        content_hash=_required_json_string(
            ref,
            "content_hash",
            owner=owner,
            rule_id=rule_id,
        ),
    )


def _deserialize_source_ref(
    value: JsonValue,
    *,
    owner: str,
    rule_id: str,
) -> SourceRef:
    ref = _required_json_mapping(value, owner=owner)
    return SourceRef(
        artifact_digest=_required_json_string(
            ref,
            "artifact_digest",
            owner=owner,
            rule_id=rule_id,
        ),
        structural_locator=_required_json_string(
            ref,
            "structural_locator",
            owner=owner,
            rule_id=rule_id,
        ),
        bounded_quote_hash=_required_json_string(
            ref,
            "bounded_quote_hash",
            owner=owner,
            rule_id=rule_id,
        ),
        normalization_policy_id=_required_json_string(
            ref,
            "normalization_policy_id",
            owner=owner,
            rule_id=rule_id,
        ),
        byte_range=_required_json_int_pair(
            ref,
            "byte_range",
            owner=owner,
            rule_id=rule_id,
        ),
    )


def _serialize_assertion(a: ProvenanceAssertion) -> dict[str, JsonValue]:
    return {
        "assertion_id": a.assertion_id,
        "schema_version": a.schema_version,
        "jurisdiction": a.jurisdiction,
        "kind": a.kind,
        "layer": a.layer,
        "scope": dict(a.scope),
        "target": dict(a.target),
        "value": dict(a.value),
        "source_refs": [
            {
                "artifact_digest": r.artifact_digest,
                "structural_locator": r.structural_locator,
                "bounded_quote_hash": r.bounded_quote_hash,
                "normalization_policy_id": r.normalization_policy_id,
                "byte_range": list(r.byte_range),
            }
            for r in a.source_refs
        ],
        "dependency_refs": [
            {
                "artifact_type": r.artifact_type,
                "artifact_id": r.artifact_id,
                "content_hash": r.content_hash,
            }
            for r in a.dependency_refs
        ],
        "valid_at": {
            "start": a.valid_at.start.isoformat(),
            "end": a.valid_at.end.isoformat() if a.valid_at.end else None,
        },
        "supersedes": list(a.supersedes),
        "disputes": list(a.disputes),
        "rationale": a.rationale,
    }


def _required_assertion_mapping(
    payload: dict[str, JsonValue],
    field_name: str,
) -> dict[str, JsonValue]:
    if field_name not in payload:
        raise ValueError(
            f"ProvenanceAssertion payload is missing required field {field_name!r}; "
            f"rule_id={PROVENANCE_ASSERTION_REQUIRED_FIELD_RULE_ID}"
        )
    value = payload[field_name]
    if not isinstance(value, dict):
        raise TypeError(
            f"ProvenanceAssertion field {field_name!r} must be a JSON object; "
            f"got {type(value).__name__}; "
            f"rule_id={PROVENANCE_ASSERTION_REQUIRED_FIELD_RULE_ID}"
        )
    return value


def _required_assertion_list(
    payload: dict[str, JsonValue],
    field_name: str,
) -> list[JsonValue]:
    if field_name not in payload:
        raise ValueError(
            f"ProvenanceAssertion payload is missing required field {field_name!r}; "
            f"rule_id={PROVENANCE_ASSERTION_REQUIRED_FIELD_RULE_ID}"
        )
    value = payload[field_name]
    if not isinstance(value, list):
        raise TypeError(
            f"ProvenanceAssertion field {field_name!r} must be a JSON list; "
            f"got {type(value).__name__}; "
            f"rule_id={PROVENANCE_ASSERTION_REQUIRED_FIELD_RULE_ID}"
        )
    return value


def _optional_assertion_string_tuple(
    payload: dict[str, JsonValue],
    field_name: str,
) -> tuple[str, ...]:
    """Load an optional assertion lineage field without coercing scalars.

    ``supersedes`` and ``disputes`` predate the required-field helpers and are
    optional for backwards-compatible payloads.  When present, however, they
    still carry a JSON list of string identifiers.  In particular, converting
    a malformed scalar string with ``tuple(value)`` would silently turn one
    identifier into a tuple of characters and corrupt the provenance graph.
    """
    if field_name not in payload:
        return ()
    values = _required_assertion_list(payload, field_name)
    for index, value in enumerate(values):
        if not isinstance(value, str):
            raise TypeError(
                f"ProvenanceAssertion field {field_name!r} entries must be strings; "
                f"index={index}; got {type(value).__name__}; "
                f"rule_id={PROVENANCE_ASSERTION_REQUIRED_FIELD_RULE_ID}"
            )
    return tuple(values)


def _required_attestation_mapping(
    payload: dict[str, JsonValue],
    field_name: str,
) -> dict[str, JsonValue]:
    if field_name not in payload:
        raise ValueError(
            f"ProvenanceAttestation payload is missing required field {field_name!r}; "
            f"rule_id={PROVENANCE_ATTESTATION_REQUIRED_FIELD_RULE_ID}"
        )
    return _required_json_mapping(
        payload[field_name],
        owner=f"ProvenanceAttestation.{field_name}",
    )


def _required_attestation_list(
    payload: dict[str, JsonValue],
    field_name: str,
) -> list[JsonValue]:
    if field_name not in payload:
        raise ValueError(
            f"ProvenanceAttestation payload is missing required field {field_name!r}; "
            f"rule_id={PROVENANCE_ATTESTATION_REQUIRED_FIELD_RULE_ID}"
        )
    value = payload[field_name]
    if not isinstance(value, list):
        raise TypeError(
            f"ProvenanceAttestation field {field_name!r} must be a JSON list; "
            f"got {type(value).__name__}; "
            f"rule_id={PROVENANCE_ATTESTATION_REQUIRED_FIELD_RULE_ID}"
        )
    return value


def _deserialize_assertion(d: Mapping[str, JsonValue]) -> ProvenanceAssertion:
    d = _required_json_mapping(d, owner="ProvenanceAssertion payload")
    valid_at_d = _required_assertion_mapping(d, "valid_at")
    raw_end = valid_at_d.get("end")
    valid_at = Interval(
        start=_required_json_iso_date(
            valid_at_d,
            "start",
            owner="ProvenanceAssertion.valid_at",
            rule_id=PROVENANCE_ASSERTION_VALID_AT_SHAPE_RULE_ID,
        ),
        end=(
            _parse_json_iso_date(
                raw_end,
                owner="ProvenanceAssertion.valid_at",
                field_name="end",
                rule_id=PROVENANCE_ASSERTION_VALID_AT_SHAPE_RULE_ID,
            )
            if raw_end is not None
            else None
        ),
    )
    source_refs = tuple(
        _deserialize_source_ref(
            raw_ref,
            owner=f"ProvenanceAssertion.source_refs[{index}]",
            rule_id=PROVENANCE_ASSERTION_REQUIRED_FIELD_RULE_ID,
        )
        for index, raw_ref in enumerate(_required_assertion_list(d, "source_refs"))
    )
    dependency_refs = tuple(
        _deserialize_artifact_ref(
            raw_ref,
            owner=f"ProvenanceAssertion.dependency_refs[{index}]",
            rule_id=PROVENANCE_ASSERTION_REQUIRED_FIELD_RULE_ID,
        )
        for index, raw_ref in enumerate(_required_assertion_list(d, "dependency_refs"))
    )
    rationale = d.get("rationale") or ""
    if not isinstance(rationale, str):
        raise TypeError(
            "ProvenanceAssertion.rationale must be a string; "
            f"got {type(rationale).__name__}; "
            f"rule_id={PROVENANCE_ASSERTION_REQUIRED_FIELD_RULE_ID}"
        )
    return ProvenanceAssertion(
        assertion_id=_required_json_string(
            d,
            "assertion_id",
            owner="ProvenanceAssertion payload",
            rule_id=PROVENANCE_ASSERTION_REQUIRED_FIELD_RULE_ID,
        ),
        schema_version=_required_json_string(
            d,
            "schema_version",
            owner="ProvenanceAssertion payload",
            rule_id=PROVENANCE_ASSERTION_REQUIRED_FIELD_RULE_ID,
        ),
        jurisdiction=_required_json_string(
            d,
            "jurisdiction",
            owner="ProvenanceAssertion payload",
            rule_id=PROVENANCE_ASSERTION_REQUIRED_FIELD_RULE_ID,
        ),
        kind=_required_json_string(
            d,
            "kind",
            owner="ProvenanceAssertion payload",
            rule_id=PROVENANCE_ASSERTION_REQUIRED_FIELD_RULE_ID,
        ),
        layer=_required_json_string(
            d,
            "layer",
            owner="ProvenanceAssertion payload",
            rule_id=PROVENANCE_ASSERTION_REQUIRED_FIELD_RULE_ID,
        ),
        scope=_required_assertion_mapping(d, "scope"),
        target=_required_assertion_mapping(d, "target"),
        value=_required_assertion_mapping(d, "value"),
        source_refs=source_refs,
        dependency_refs=dependency_refs,
        valid_at=valid_at,
        supersedes=_optional_assertion_string_tuple(d, "supersedes"),
        disputes=_optional_assertion_string_tuple(d, "disputes"),
        rationale=rationale,
    )


def _serialize_attestation(a: ProvenanceAttestation) -> dict[str, JsonValue]:
    def _ser_material(m: ArtifactRef | SourceRef) -> dict[str, JsonValue]:
        if isinstance(m, ArtifactRef):
            return {
                "_type": "ArtifactRef",
                "artifact_type": m.artifact_type,
                "artifact_id": m.artifact_id,
                "content_hash": m.content_hash,
            }
        return {
            "_type": "SourceRef",
            "artifact_digest": m.artifact_digest,
            "structural_locator": m.structural_locator,
            "bounded_quote_hash": m.bounded_quote_hash,
            "normalization_policy_id": m.normalization_policy_id,
            "byte_range": list(m.byte_range),
        }

    sig_d: dict[str, JsonValue] | None = None
    if a.signature is not None:
        sig_d = {
            "algorithm": a.signature.algorithm,
            "public_key": a.signature.public_key,
            "signature_bytes": a.signature.signature_bytes.hex(),
        }

    return {
        "attestation_id": a.attestation_id,
        "attestation_kind": a.attestation_kind,
        "subject": {
            "artifact_type": a.subject.artifact_type,
            "artifact_id": a.subject.artifact_id,
            "content_hash": a.subject.content_hash,
        },
        "materials": [_ser_material(m) for m in a.materials],
        "producer": {
            "producer_id": a.producer.producer_id,
            "producer_kind": a.producer.producer_kind,
            "public_key": a.producer.public_key,
            "metadata": dict(a.producer.metadata),
        },
        "produced_at": a.produced_at.isoformat(),
        "payload": dict(a.payload),
        "signature": sig_d,
    }


def _deserialize_attestation(d: Mapping[str, JsonValue]) -> ProvenanceAttestation:
    d = _required_json_mapping(d, owner="ProvenanceAttestation payload")
    def _deser_material(index: int, raw_material: JsonValue) -> ArtifactRef | SourceRef:
        owner = f"ProvenanceAttestation.materials[{index}]"
        m = _required_json_mapping(raw_material, owner=owner)
        material_type = m.get("_type")
        if material_type == "ArtifactRef":
            return _deserialize_artifact_ref(
                m,
                owner=owner,
                rule_id=PROVENANCE_ATTESTATION_REQUIRED_FIELD_RULE_ID,
            )
        if material_type == "SourceRef":
            return _deserialize_source_ref(
                m,
                owner=owner,
                rule_id=PROVENANCE_ATTESTATION_REQUIRED_FIELD_RULE_ID,
            )
        raise ValueError(
            "ProvenanceAttestation.materials entry has unsupported _type "
            f"{material_type!r}; expected 'ArtifactRef' or 'SourceRef'; "
            f"rule_id={PROVENANCE_MATERIAL_DISCRIMINATOR_RULE_ID}"
        )

    producer_d = _required_attestation_mapping(d, "producer")
    producer_public_key = producer_d.get("public_key")
    if producer_public_key is not None and not isinstance(producer_public_key, str):
        raise TypeError(
            "ProvenanceAttestation.producer.public_key must be a string or null; "
            f"got {type(producer_public_key).__name__}; "
            f"rule_id={PROVENANCE_ATTESTATION_REQUIRED_FIELD_RULE_ID}"
        )
    producer_metadata = producer_d["metadata"] if "metadata" in producer_d else {}
    producer_metadata = _required_json_mapping(
        producer_metadata,
        owner="ProvenanceAttestation.producer.metadata",
    )
    producer = Producer(
        producer_id=_required_json_string(
            producer_d,
            "producer_id",
            owner="ProvenanceAttestation.producer",
            rule_id=PROVENANCE_ATTESTATION_REQUIRED_FIELD_RULE_ID,
        ),
        producer_kind=_required_producer_kind(
            producer_d,
            "producer_kind",
            owner="ProvenanceAttestation.producer",
            rule_id=PROVENANCE_ATTESTATION_REQUIRED_FIELD_RULE_ID,
        ),
        public_key=producer_public_key,
        metadata=producer_metadata,
    )

    sig: Signature | None = None
    if "signature" in d and d["signature"] is not None:
        if not isinstance(d["signature"], Mapping):
            raise TypeError(
                "ProvenanceAttestation.signature must be a JSON object or null; "
                f"got {type(d['signature']).__name__}; "
                f"rule_id={PROVENANCE_ATTESTATION_SIGNATURE_SHAPE_RULE_ID}"
            )
        sig_d = _required_json_mapping(
            d["signature"],
            owner="ProvenanceAttestation.signature",
        )
        algorithm = _required_json_string(
            sig_d,
            "algorithm",
            owner="ProvenanceAttestation.signature",
            rule_id=PROVENANCE_ATTESTATION_SIGNATURE_SHAPE_RULE_ID,
        )
        public_key = _required_json_string(
            sig_d,
            "public_key",
            owner="ProvenanceAttestation.signature",
            rule_id=PROVENANCE_ATTESTATION_SIGNATURE_SHAPE_RULE_ID,
        )
        signature_hex = _required_json_string(
            sig_d,
            "signature_bytes",
            owner="ProvenanceAttestation.signature",
            rule_id=PROVENANCE_ATTESTATION_SIGNATURE_SHAPE_RULE_ID,
        )
        try:
            signature_bytes = bytes.fromhex(signature_hex)
        except ValueError as exc:
            raise ValueError(
                "ProvenanceAttestation.signature.signature_bytes must be valid hex; "
                f"rule_id={PROVENANCE_ATTESTATION_SIGNATURE_SHAPE_RULE_ID}"
            ) from exc
        sig = Signature(
            algorithm=algorithm,
            public_key=public_key,
            signature_bytes=signature_bytes,
        )

    subject = _deserialize_artifact_ref(
        _required_attestation_mapping(d, "subject"),
        owner="ProvenanceAttestation.subject",
        rule_id=PROVENANCE_ATTESTATION_REQUIRED_FIELD_RULE_ID,
    )

    return ProvenanceAttestation(
        attestation_id=_required_json_string(
            d,
            "attestation_id",
            owner="ProvenanceAttestation payload",
            rule_id=PROVENANCE_ATTESTATION_REQUIRED_FIELD_RULE_ID,
        ),
        attestation_kind=_required_json_string(
            d,
            "attestation_kind",
            owner="ProvenanceAttestation payload",
            rule_id=PROVENANCE_ATTESTATION_REQUIRED_FIELD_RULE_ID,
        ),
        subject=subject,
        materials=tuple(
            _deser_material(index, raw_material)
            for index, raw_material in enumerate(
                _required_attestation_list(d, "materials")
            )
        ),
        producer=producer,
        produced_at=_required_json_iso_datetime(
            d,
            "produced_at",
            owner="ProvenanceAttestation payload",
            rule_id=PROVENANCE_ATTESTATION_REQUIRED_FIELD_RULE_ID,
        ),
        payload=_required_attestation_mapping(d, "payload"),
        signature=sig,
    )


def _serialize_node(n: GraphNode) -> dict[str, JsonValue]:
    return {
        "node_id": n.node_id,
        "node_type": n.node_type,
        "artifact_ref": {
            "artifact_type": n.artifact_ref.artifact_type,
            "artifact_id": n.artifact_ref.artifact_id,
            "content_hash": n.artifact_ref.content_hash,
        },
        "payload_hash": n.payload_hash,
    }


def _deserialize_node(d: Mapping[str, JsonValue]) -> GraphNode:
    d = _required_json_mapping(d, owner="GraphNode payload")
    ref_d = _required_json_mapping(
        _required_json_field(
            d,
            "artifact_ref",
            owner="GraphNode payload",
            rule_id=PROVENANCE_NODE_REQUIRED_FIELD_RULE_ID,
        ),
        owner="GraphNode.artifact_ref",
    )
    return GraphNode(
        node_id=_required_json_string(
            d,
            "node_id",
            owner="GraphNode payload",
            rule_id=PROVENANCE_NODE_REQUIRED_FIELD_RULE_ID,
        ),
        node_type=_required_json_string(
            d,
            "node_type",
            owner="GraphNode payload",
            rule_id=PROVENANCE_NODE_REQUIRED_FIELD_RULE_ID,
        ),
        artifact_ref=ArtifactRef(
            artifact_type=_required_json_string(
                ref_d,
                "artifact_type",
                owner="GraphNode.artifact_ref",
                rule_id=PROVENANCE_NODE_REQUIRED_FIELD_RULE_ID,
            ),
            artifact_id=_required_json_string(
                ref_d,
                "artifact_id",
                owner="GraphNode.artifact_ref",
                rule_id=PROVENANCE_NODE_REQUIRED_FIELD_RULE_ID,
            ),
            content_hash=_required_json_string(
                ref_d,
                "content_hash",
                owner="GraphNode.artifact_ref",
                rule_id=PROVENANCE_NODE_REQUIRED_FIELD_RULE_ID,
            ),
        ),
        payload_hash=_required_json_string(
            d,
            "payload_hash",
            owner="GraphNode payload",
            rule_id=PROVENANCE_NODE_REQUIRED_FIELD_RULE_ID,
        ),
    )


def _serialize_edge(e: GraphEdge) -> dict[str, JsonValue]:
    return {
        "edge_id": e.edge_id,
        "edge_type": e.edge_type,
        "src_node_id": e.src_node_id,
        "dst_node_id": e.dst_node_id,
        "payload": dict(e.payload),
    }


def _deserialize_edge(d: Mapping[str, JsonValue]) -> GraphEdge:
    d = _required_json_mapping(d, owner="GraphEdge payload")
    payload = d["payload"] if "payload" in d else {}
    if not isinstance(payload, Mapping):
        raise TypeError(
            "GraphEdge.payload must be a JSON object; "
            f"got {type(payload).__name__}; "
            f"rule_id={PROVENANCE_EDGE_PAYLOAD_SHAPE_RULE_ID}"
        )
    payload = _required_json_mapping(payload, owner="GraphEdge.payload")
    return GraphEdge(
        edge_id=_required_json_string(
            d,
            "edge_id",
            owner="GraphEdge payload",
            rule_id=PROVENANCE_EDGE_REQUIRED_FIELD_RULE_ID,
        ),
        edge_type=_required_json_string(
            d,
            "edge_type",
            owner="GraphEdge payload",
            rule_id=PROVENANCE_EDGE_REQUIRED_FIELD_RULE_ID,
        ),
        src_node_id=_required_json_string(
            d,
            "src_node_id",
            owner="GraphEdge payload",
            rule_id=PROVENANCE_EDGE_REQUIRED_FIELD_RULE_ID,
        ),
        dst_node_id=_required_json_string(
            d,
            "dst_node_id",
            owner="GraphEdge payload",
            rule_id=PROVENANCE_EDGE_REQUIRED_FIELD_RULE_ID,
        ),
        payload=payload,
    )


# ---------------------------------------------------------------------------
# GraphStore
# ---------------------------------------------------------------------------


def _unique_json_object(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    row: dict[str, JsonValue] = {}
    for key, value in pairs:
        if key in row:
            raise ValueError(f"duplicate JSON key: {key!r}")
        row[key] = value
    return row


def _publication_content(data: JsonValue, unordered_fields: tuple[str, ...]) -> str:
    if unordered_fields:
        # Only the snapshot owner declares these two index collections unordered.
        # Sort without deduplicating; all other fields and arrays remain exact.
        row = _required_json_mapping(data, owner="graph publication")
        for field in unordered_fields:
            row[field] = sorted(_required_json_string_list(
                row, field, owner="graph snapshot publication",
                rule_id=PROVENANCE_SNAPSHOT_REQUIRED_FIELD_RULE_ID,
            ))
        data = row
    return _canonical_json(data)


class GraphStore:
    """Content-addressed object store for ProvenanceGraph artifacts.

    Every read recomputes the payload hash and raises RuntimeError on mismatch.
    Every write is idempotent: writing the same content twice is safe.
    """

    def __init__(self, root: Path) -> None:
        self._root = root

    def _objects_dir(self) -> Path:
        return self._root / "objects" / "sha256"

    def _nodes_dir(self) -> Path:
        return self._root / "nodes" / "sha256"

    def _edges_dir(self) -> Path:
        return self._root / "edges" / "sha256"

    def _snapshots_dir(self) -> Path:
        return self._root / "snapshots"

    def _registry_dir(self) -> Path:
        return self._root / "registry"

    def _write_json(
        self, path: Path, data: JsonValue, *, unordered_fields: tuple[str, ...] = (),
    ) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Storage is the true JSON boundary.  Serializers above this seam may
        # retain immutable nested carriers (for example GraphEdge.payload's
        # nested FrozenDict scope); project the complete shape here rather
        # than weakening in-memory immutability or using a string fallback.
        wire_data = to_wire_jsonable(data, path=f"GraphStore.{path.name}")
        encoded = json.dumps(wire_data, indent=2, ensure_ascii=True).encode("utf-8")
        try:
            existing = path.read_bytes()
        except FileNotFoundError:
            # Only complete bytes can acquire the final name. A hard link is
            # atomic and refuses overwrite if another publisher wins the race.
            with tempfile.TemporaryDirectory(
                dir=path.parent, prefix=f".{path.name}.", suffix=".tmp",
            ) as temporary:
                staged = Path(temporary) / "publication"
                # Ordinary creation preserves the previous writer's umask
                # permissions; mkstemp's owner-only mode would narrow them.
                staged.write_bytes(encoded)
                with staged.open("rb") as handle:
                    os.fsync(handle.fileno())
                try:
                    os.link(staged, path)
                except FileExistsError:
                    # The competing publication must pass the same comparison.
                    pass
            existing = path.read_bytes()
        try:
            received = json.loads(existing, object_pairs_hook=_unique_json_object)
            received_content = _publication_content(received, unordered_fields)
        except (UnicodeError, ValueError, TypeError) as exc:
            raise RuntimeError(
                f"GraphStore: existing JSON publication is invalid: {path}; "
                f"rule_id={PROVENANCE_JSON_PUBLICATION_RULE_ID}"
            ) from exc
        if received_content != _publication_content(wire_data, unordered_fields):
            raise RuntimeError(
                f"GraphStore: existing JSON publication conflicts: {path}; "
                f"rule_id={PROVENANCE_JSON_PUBLICATION_RULE_ID}"
            )

    def _read_json(self, path: Path) -> JsonValue:
        if not path.exists():
            raise FileNotFoundError(f"GraphStore: file not found: {path}")
        return json.loads(path.read_text(encoding="utf-8"))

    # --- assertion ---

    def write_assertion(self, a: ProvenanceAssertion) -> None:
        path = self._objects_dir() / f"{a.assertion_id}.json"
        data = _serialize_assertion(a)
        data["_content_hash"] = a.assertion_id
        self._write_json(path, data)

    def read_assertion(self, assertion_id: str) -> ProvenanceAssertion:
        path = self._objects_dir() / f"{assertion_id}.json"
        d = self._read_json(path)
        a = _deserialize_assertion(d)
        recomputed = _sha256(assertion_canonical_payload(a))
        if recomputed != assertion_id:
            raise RuntimeError(
                f"GraphStore: assertion hash mismatch for {assertion_id!r}; "
                f"file may be tampered. Recomputed: {recomputed!r}"
            )
        return a

    # --- attestation ---

    def write_attestation(self, a: ProvenanceAttestation) -> None:
        path = self._objects_dir() / f"{a.attestation_id}.json"
        data = _serialize_attestation(a)
        data["_content_hash"] = a.attestation_id
        self._write_json(path, data)

    def read_attestation(self, attestation_id: str) -> ProvenanceAttestation:
        path = self._objects_dir() / f"{attestation_id}.json"
        d = self._read_json(path)
        a = _deserialize_attestation(d)
        recomputed = _sha256(attestation_canonical_payload(a))
        if recomputed != attestation_id:
            raise RuntimeError(
                f"GraphStore: attestation hash mismatch for {attestation_id!r}; "
                f"file may be tampered. Recomputed: {recomputed!r}"
            )
        return a

    # --- build record ---

    def _builds_dir(self) -> Path:
        return self._root / "builds" / "sha256"

    def write_build_record(self, record: BuildRecord) -> None:
        """Persist a BuildRecord, content-addressed by its record hash."""
        record_hash = build_record_content_hash(record)
        path = self._builds_dir() / f"{record_hash}.json"
        data = build_record_to_dict(record)
        data["_content_hash"] = record_hash
        self._write_json(path, data)

    def load_build_record_index(self) -> dict[str, BuildRecord]:
        """Load all BuildRecords, keyed by build_id.  Hard-fails on hash mismatch."""
        builds_dir = self._builds_dir()
        index: dict[str, BuildRecord] = {}
        if not builds_dir.exists():
            return index
        for path in sorted(builds_dir.glob("*.json")):
            d = self._read_json(path)
            record = build_record_from_dict(d)
            recomputed = build_record_content_hash(record)
            if recomputed != path.stem:
                raise RuntimeError(
                    f"GraphStore: build record hash mismatch for {path.name!r}; "
                    f"file may be tampered. Recomputed: {recomputed!r}"
                )
            index[record.build_id] = record
        return index

    def load_all_edges(self) -> list[GraphEdge]:
        """Load every persisted GraphEdge (append-only edge object store)."""
        edges_dir = self._edges_dir()
        if not edges_dir.exists():
            return []
        return [
            _deserialize_edge(self._read_json(path))
            for path in sorted(edges_dir.glob("*.json"))
        ]

    # --- node ---

    def write_node(self, n: GraphNode) -> None:
        path = self._nodes_dir() / f"{n.node_id}.json"
        self._write_json(path, _serialize_node(n))

    def read_node(self, node_id: str) -> GraphNode:
        path = self._nodes_dir() / f"{node_id}.json"
        d = self._read_json(path)
        return _deserialize_node(d)

    # --- edge ---

    def write_edge(self, e: GraphEdge) -> None:
        path = self._edges_dir() / f"{e.edge_id}.json"
        self._write_json(path, _serialize_edge(e))

    def read_edge(self, edge_id: str) -> GraphEdge:
        path = self._edges_dir() / f"{edge_id}.json"
        d = self._read_json(path)
        return _deserialize_edge(d)

    # --- graph ---

    def write_graph(self, graph: ProvenanceGraph) -> None:
        """Write a ProvenanceGraph to the store.  Idempotent; verifies hash."""
        # Verify snapshot_hash before writing
        canonical = _graph_snapshot_canonical(graph.nodes, graph.edges)
        expected = _sha256(canonical)
        if expected != graph.snapshot_hash:
            raise RuntimeError(
                f"GraphStore.write_graph: snapshot_hash mismatch; "
                f"expected {expected!r}, graph carries {graph.snapshot_hash!r}"
            )
        # Write nodes and edges individually
        for node in graph.nodes:
            self.write_node(node)
        for edge in graph.edges:
            self.write_edge(edge)
        # Write snapshot index
        snapshot_path = self._snapshots_dir() / f"{graph.snapshot_hash}.json"
        snapshot_data = {
            "snapshot_hash": graph.snapshot_hash,
            "attestation_kind_registry_hash": graph.attestation_kind_registry_hash,
            "nodes": [n.node_id for n in graph.nodes],
            "edges": [e.edge_id for e in graph.edges],
        }
        self._write_json(snapshot_path, snapshot_data, unordered_fields=("nodes", "edges"))

    def snapshot_exists(self, snapshot_hash: str) -> bool:
        """Test path existence only; read_graph verifies the complete snapshot."""
        snapshot_path = self._snapshots_dir() / f"{snapshot_hash}.json"
        return snapshot_path.exists()

    def read_graph(self, snapshot_hash: str) -> ProvenanceGraph:
        """Read a ProvenanceGraph by snapshot_hash.  Hard-fails on hash mismatch."""
        snapshot_path = self._snapshots_dir() / f"{snapshot_hash}.json"
        d = _required_json_mapping(
            self._read_json(snapshot_path),
            owner="ProvenanceGraph snapshot",
        )
        node_ids = _required_json_string_list(
            d,
            "nodes",
            owner="ProvenanceGraph snapshot",
            rule_id=PROVENANCE_SNAPSHOT_REQUIRED_FIELD_RULE_ID,
        )
        edge_ids = _required_json_string_list(
            d,
            "edges",
            owner="ProvenanceGraph snapshot",
            rule_id=PROVENANCE_SNAPSHOT_REQUIRED_FIELD_RULE_ID,
        )
        nodes = tuple(self.read_node(node_id) for node_id in node_ids)
        edges = tuple(self.read_edge(edge_id) for edge_id in edge_ids)
        canonical = _graph_snapshot_canonical(nodes, edges)
        recomputed = _sha256(canonical)
        if recomputed != snapshot_hash:
            raise RuntimeError(
                f"GraphStore.read_graph: snapshot_hash mismatch for {snapshot_hash!r}; "
                f"recomputed {recomputed!r}"
            )
        return ProvenanceGraph(
            nodes=nodes,
            edges=edges,
            snapshot_hash=recomputed,
            attestation_kind_registry_hash=_required_json_string(
                d,
                "attestation_kind_registry_hash",
                owner="ProvenanceGraph snapshot",
                rule_id=PROVENANCE_SNAPSHOT_REQUIRED_FIELD_RULE_ID,
            ),
        )

    def write_registry(self) -> None:
        """Write the v0 attestation kind registry to the store.  Idempotent."""
        registry_data = {
            "_registry_hash": _compute_registry_hash(_ATTESTATION_KIND_REGISTRY_V0),
            "kinds": [
                {
                    "kind": spec.kind,
                    "description": spec.description,
                    "payload_schema_summary": spec.payload_schema_summary,
                    "is_negative_evidence": spec.is_negative_evidence,
                }
                for spec in sorted(
                    _ATTESTATION_KIND_REGISTRY_V0.values(), key=lambda s: s.kind
                )
            ],
        }
        path = self._registry_dir() / "attestation_kinds_v0.json"
        self._write_json(path, registry_data)
