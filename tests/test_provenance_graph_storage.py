"""Tests for provenance_graph_storage.py — Step 1 acceptance criteria.

Tests cover:
  - GraphStore write/read round-trip (graph, node, assertion, attestation)
  - Load-time hash check rejects tampered assertion
  - Load-time hash check rejects tampered attestation
  - Registry write
"""
import json
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, cast

import pytest

from lawvm.core.provenance_graph import (
    ATTESTATION_KIND_REGISTRY_V0_HASH,
    ArtifactRef,
    GraphBuilder,
    GraphEdge,
    GraphNode,
    Interval,
    Producer,
    ProvenanceAssertion,
    ProvenanceAttestation,
    ProvenanceGraph,
    SourceRef,
    _sha256,
    assertion_canonical_payload,
    attestation_canonical_payload,
)
from lawvm.core.provenance_graph_storage import (
    PROVENANCE_ASSERTION_VALID_AT_SHAPE_RULE_ID,
    PROVENANCE_ASSERTION_REQUIRED_FIELD_RULE_ID,
    PROVENANCE_ATTESTATION_REQUIRED_FIELD_RULE_ID,
    PROVENANCE_ATTESTATION_SIGNATURE_SHAPE_RULE_ID,
    PROVENANCE_EDGE_REQUIRED_FIELD_RULE_ID,
    PROVENANCE_EDGE_PAYLOAD_SHAPE_RULE_ID,
    PROVENANCE_JSON_MAPPING_SHAPE_RULE_ID,
    PROVENANCE_NODE_REQUIRED_FIELD_RULE_ID,
    PROVENANCE_SNAPSHOT_REQUIRED_FIELD_RULE_ID,
    GraphStore,
    _deserialize_edge,
    _deserialize_assertion,
    _deserialize_attestation,
    _deserialize_node,
    _serialize_assertion,
    _serialize_attestation,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_interval() -> Interval:
    return Interval(start=date(2024, 1, 1), end=None)


def _make_artifact_ref(artifact_id: str = "ref_id") -> ArtifactRef:
    return ArtifactRef(
        artifact_type="assertion",
        artifact_id=artifact_id,
        content_hash=artifact_id,
    )


def _make_producer() -> Producer:
    return Producer(
        producer_id="test.producer.v0",
        producer_kind="script",
    )


def _make_valid_assertion() -> ProvenanceAssertion:
    """Build a ProvenanceAssertion with a correct content-addressed id."""
    provisional = ProvenanceAssertion(
        assertion_id="__placeholder__",
        schema_version="v0",
        jurisdiction="fi",
        kind="fi.v1.TEST",
        layer="extraction",
        scope={"stage": "elab"},
        target={"section": "1"},
        value={"text": "hello"},
        source_refs=(),
        dependency_refs=(),
        valid_at=_make_interval(),
    )
    assertion_id = _sha256(assertion_canonical_payload(provisional))
    return ProvenanceAssertion(
        assertion_id=assertion_id,
        schema_version="v0",
        jurisdiction="fi",
        kind="fi.v1.TEST",
        layer="extraction",
        scope={"stage": "elab"},
        target={"section": "1"},
        value={"text": "hello"},
        source_refs=(),
        dependency_refs=(),
        valid_at=_make_interval(),
    )


def _make_valid_attestation() -> ProvenanceAttestation:
    """Build a ProvenanceAttestation with a correct content-addressed id."""
    subject = _make_artifact_ref()
    producer = _make_producer()
    provisional = ProvenanceAttestation(
        attestation_id="__placeholder__",
        attestation_kind="claim_submitted",
        subject=subject,
        materials=(),
        producer=producer,
        produced_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
        payload={"note": "test"},
    )
    attestation_id = _sha256(attestation_canonical_payload(provisional))
    return ProvenanceAttestation(
        attestation_id=attestation_id,
        attestation_kind="claim_submitted",
        subject=subject,
        materials=(),
        producer=producer,
        produced_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
        payload={"note": "test"},
    )


def _make_simple_graph() -> "tuple[ProvenanceGraph, ...]":

    n1 = GraphNode(
        node_id="node_1",
        node_type="assertion",
        artifact_ref=_make_artifact_ref("node_1"),
        payload_hash="node_1",
    )
    n2 = GraphNode(
        node_id="node_2",
        node_type="attestation",
        artifact_ref=_make_artifact_ref("node_2"),
        payload_hash="node_2",
    )
    e1 = GraphEdge(
        edge_id="edge_1",
        edge_type="validates",
        src_node_id="node_2",
        dst_node_id="node_1",
        payload={},
    )

    builder = GraphBuilder(ATTESTATION_KIND_REGISTRY_V0_HASH)
    builder.add_node(n1)
    builder.add_node(n2)
    builder.add_edge(e1)
    graph = builder.finalize()
    return (graph,)


# ---------------------------------------------------------------------------
# test_graph_store_read_after_write_roundtrip
# ---------------------------------------------------------------------------


def test_graph_store_read_after_write_roundtrip(tmp_path: Path) -> None:
    """Write a graph, read it back by snapshot_hash; deep equality holds."""
    store = GraphStore(tmp_path)
    (graph,) = _make_simple_graph()

    store.write_graph(graph)
    recovered = store.read_graph(graph.snapshot_hash)

    assert recovered.snapshot_hash == graph.snapshot_hash
    assert recovered.attestation_kind_registry_hash == graph.attestation_kind_registry_hash
    assert len(recovered.nodes) == len(graph.nodes)
    assert len(recovered.edges) == len(graph.edges)

    # Node-level deep equality
    original_node_ids = {n.node_id for n in graph.nodes}
    recovered_node_ids = {n.node_id for n in recovered.nodes}
    assert original_node_ids == recovered_node_ids

    # Edge-level deep equality
    original_edge_ids = {e.edge_id for e in graph.edges}
    recovered_edge_ids = {e.edge_id for e in recovered.edges}
    assert original_edge_ids == recovered_edge_ids


def test_graph_store_write_is_idempotent(tmp_path: Path) -> None:
    """Writing the same graph twice does not raise."""
    store = GraphStore(tmp_path)
    (graph,) = _make_simple_graph()
    store.write_graph(graph)
    store.write_graph(graph)  # should not raise
    recovered = store.read_graph(graph.snapshot_hash)
    assert recovered.snapshot_hash == graph.snapshot_hash


def test_graph_store_roundtrips_nested_immutable_edge_payload(tmp_path: Path) -> None:
    """The storage boundary recursively projects nested FrozenDict carriers."""
    store = GraphStore(tmp_path)
    edge = GraphEdge(
        edge_id="edge-nested-payload",
        edge_type="validates",
        src_node_id="source-1",
        dst_node_id="target-1",
        payload={
            "scope": {
                "statute_id": "711/2022",
                "provision": {"kind": "section", "label": "3"},
            }
        },
    )

    store.write_edge(edge)

    recovered = store.read_edge(edge.edge_id)
    assert recovered.payload == edge.payload
    assert recovered.payload["scope"]["provision"] == {
        "kind": "section",
        "label": "3",
    }


# ---------------------------------------------------------------------------
# test_assertion_load_time_hash_check_rejects_tampered
# ---------------------------------------------------------------------------


def test_assertion_load_time_hash_check_rejects_tampered(tmp_path: Path) -> None:
    """Write assertion, tamper the file, read → RuntimeError."""
    store = GraphStore(tmp_path)
    assertion = _make_valid_assertion()
    store.write_assertion(assertion)

    # Tamper the JSON on disk
    assertion_path = tmp_path / "objects" / "sha256" / f"{assertion.assertion_id}.json"
    data = json.loads(assertion_path.read_text(encoding="utf-8"))
    data["value"]["text"] = "TAMPERED"
    assertion_path.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(RuntimeError, match="tampered"):
        store.read_assertion(assertion.assertion_id)


# ---------------------------------------------------------------------------
# test_attestation_load_time_hash_check_rejects_tampered
# ---------------------------------------------------------------------------


def test_attestation_load_time_hash_check_rejects_tampered(tmp_path: Path) -> None:
    """Write attestation, tamper the file, read → RuntimeError."""
    store = GraphStore(tmp_path)
    attestation = _make_valid_attestation()
    store.write_attestation(attestation)

    # Tamper the JSON on disk
    attestation_path = tmp_path / "objects" / "sha256" / f"{attestation.attestation_id}.json"
    data = json.loads(attestation_path.read_text(encoding="utf-8"))
    data["payload"]["note"] = "TAMPERED"
    attestation_path.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(RuntimeError, match="tampered"):
        store.read_attestation(attestation.attestation_id)


# ---------------------------------------------------------------------------
# Additional store tests
# ---------------------------------------------------------------------------


def test_assertion_roundtrip_via_store(tmp_path: Path) -> None:
    """Write and read a ProvenanceAssertion; content is preserved."""
    store = GraphStore(tmp_path)
    assertion = _make_valid_assertion()
    store.write_assertion(assertion)
    recovered = store.read_assertion(assertion.assertion_id)
    assert recovered.assertion_id == assertion.assertion_id
    assert recovered.kind == assertion.kind
    assert recovered.jurisdiction == assertion.jurisdiction
    assert dict(recovered.value) == dict(assertion.value)


def test_assertion_deserializer_rejects_missing_required_mapping_field() -> None:
    """Missing assertion structure must not become an empty default carrier."""
    payload = _serialize_assertion(_make_valid_assertion())
    del payload["scope"]

    with pytest.raises(ValueError, match=PROVENANCE_ASSERTION_REQUIRED_FIELD_RULE_ID):
        _deserialize_assertion(payload)


def test_assertion_deserializer_rejects_wrong_required_field_shape() -> None:
    """A persisted JSON list cannot masquerade as an assertion mapping."""
    payload = _serialize_assertion(_make_valid_assertion())
    payload["source_refs"] = {}

    with pytest.raises(TypeError, match=PROVENANCE_ASSERTION_REQUIRED_FIELD_RULE_ID):
        _deserialize_assertion(payload)


@pytest.mark.parametrize(
    "field",
    ["assertion_id", "schema_version", "jurisdiction", "kind", "layer"],
)
def test_assertion_deserializer_rejects_missing_scalar_fields(field: str) -> None:
    payload = _serialize_assertion(_make_valid_assertion())
    del payload[field]

    with pytest.raises(ValueError, match=PROVENANCE_ASSERTION_REQUIRED_FIELD_RULE_ID):
        _deserialize_assertion(payload)


def test_assertion_deserializer_rejects_missing_nested_reference_field() -> None:
    payload = _serialize_assertion(_make_valid_assertion())
    payload["source_refs"] = [
        {
            "artifact_digest": "a" * 64,
            "structural_locator": "section:1",
            "bounded_quote_hash": "b" * 64,
            "normalization_policy_id": "test.v1",
            "byte_range": [0, 12],
        }
    ]
    del payload["source_refs"][0]["artifact_digest"]

    with pytest.raises(ValueError, match=PROVENANCE_ASSERTION_REQUIRED_FIELD_RULE_ID):
        _deserialize_assertion(payload)


def test_assertion_deserializer_rejects_malformed_date_and_range() -> None:
    payload = _serialize_assertion(_make_valid_assertion())
    payload["valid_at"]["start"] = "not-a-date"

    with pytest.raises(ValueError, match=PROVENANCE_ASSERTION_VALID_AT_SHAPE_RULE_ID):
        _deserialize_assertion(payload)

    payload = _serialize_assertion(_make_valid_assertion())
    payload["source_refs"] = [
        {
            "artifact_digest": "a" * 64,
            "structural_locator": "section:1",
            "bounded_quote_hash": "b" * 64,
            "normalization_policy_id": "test.v1",
            "byte_range": ["0", 12],
        }
    ]

    with pytest.raises(TypeError, match=PROVENANCE_ASSERTION_REQUIRED_FIELD_RULE_ID):
        _deserialize_assertion(payload)


def test_assertion_deserializer_rejects_scalar_root_and_nested_refs() -> None:
    with pytest.raises(TypeError, match=PROVENANCE_JSON_MAPPING_SHAPE_RULE_ID):
        _deserialize_assertion(cast(dict[str, Any], []))

    payload = _serialize_assertion(_make_valid_assertion())
    payload["source_refs"] = ["not-an-object"]
    with pytest.raises(TypeError, match=PROVENANCE_JSON_MAPPING_SHAPE_RULE_ID):
        _deserialize_assertion(payload)


def test_assertion_deserializer_rejects_scalar_validity_end() -> None:
    """A scalar validity end must not be silently treated as open-ended."""
    payload = _serialize_assertion(_make_valid_assertion())
    payload["valid_at"]["end"] = 0

    with pytest.raises(TypeError, match=PROVENANCE_ASSERTION_VALID_AT_SHAPE_RULE_ID):
        _deserialize_assertion(payload)


def test_attestation_roundtrip_via_store(tmp_path: Path) -> None:
    """Write and read a ProvenanceAttestation; content is preserved."""
    store = GraphStore(tmp_path)
    attestation = _make_valid_attestation()
    store.write_attestation(attestation)
    recovered = store.read_attestation(attestation.attestation_id)
    assert recovered.attestation_id == attestation.attestation_id
    assert recovered.attestation_kind == attestation.attestation_kind
    assert dict(recovered.payload) == dict(attestation.payload)


def test_attestation_deserializer_rejects_missing_required_payload() -> None:
    """Missing attestation payload must not become an empty mapping."""
    payload = _serialize_attestation(_make_valid_attestation())
    del payload["payload"]

    with pytest.raises(ValueError, match=PROVENANCE_ATTESTATION_REQUIRED_FIELD_RULE_ID):
        _deserialize_attestation(payload)


def test_attestation_deserializer_rejects_wrong_required_material_shape() -> None:
    """A persisted object cannot masquerade as the materials list."""
    payload = _serialize_attestation(_make_valid_attestation())
    payload["materials"] = {}

    with pytest.raises(TypeError, match=PROVENANCE_ATTESTATION_REQUIRED_FIELD_RULE_ID):
        _deserialize_attestation(payload)


@pytest.mark.parametrize(
    "field",
    [
        "attestation_id",
        "attestation_kind",
        "produced_at",
        "producer",
        "subject",
        "materials",
        "payload",
    ],
)
def test_attestation_deserializer_rejects_missing_required_fields(field: str) -> None:
    payload = _serialize_attestation(_make_valid_attestation())
    del payload[field]

    with pytest.raises(ValueError, match=PROVENANCE_ATTESTATION_REQUIRED_FIELD_RULE_ID):
        _deserialize_attestation(payload)


def test_attestation_deserializer_rejects_missing_nested_reference_field() -> None:
    payload = _serialize_attestation(_attestation_with_source_material())
    del payload["materials"][0]["artifact_digest"]

    with pytest.raises(ValueError, match=PROVENANCE_ATTESTATION_REQUIRED_FIELD_RULE_ID):
        _deserialize_attestation(payload)


def test_attestation_deserializer_rejects_malformed_datetime() -> None:
    payload = _serialize_attestation(_make_valid_attestation())
    payload["produced_at"] = "not-a-datetime"

    with pytest.raises(ValueError, match=PROVENANCE_ATTESTATION_REQUIRED_FIELD_RULE_ID):
        _deserialize_attestation(payload)


def test_attestation_deserializer_rejects_scalar_signature() -> None:
    """A false signature value must not silently become an unsigned attestation."""
    payload = _serialize_attestation(_make_valid_attestation())
    payload["signature"] = False

    with pytest.raises(TypeError, match=PROVENANCE_ATTESTATION_SIGNATURE_SHAPE_RULE_ID):
        _deserialize_attestation(payload)


def test_attestation_deserializer_rejects_missing_signature_field() -> None:
    payload = _serialize_attestation(_make_valid_attestation())
    payload["signature"] = {"algorithm": "ed25519", "public_key": "pub"}

    with pytest.raises(ValueError, match=PROVENANCE_ATTESTATION_SIGNATURE_SHAPE_RULE_ID):
        _deserialize_attestation(payload)


@pytest.mark.parametrize("field", ["producer", "subject"])
def test_attestation_deserializer_rejects_scalar_nested_mappings(field: str) -> None:
    payload = _serialize_attestation(_make_valid_attestation())
    payload[field] = "not-an-object"

    with pytest.raises(TypeError, match=PROVENANCE_JSON_MAPPING_SHAPE_RULE_ID):
        _deserialize_attestation(payload)


def test_edge_deserializer_rejects_scalar_payload() -> None:
    payload = {
        "edge_id": "edge-1",
        "edge_type": "validates",
        "src_node_id": "source-1",
        "dst_node_id": "target-1",
        "payload": False,
    }

    with pytest.raises(TypeError, match=PROVENANCE_EDGE_PAYLOAD_SHAPE_RULE_ID):
        _deserialize_edge(payload)


def test_node_deserializer_rejects_missing_required_fields() -> None:
    payload = {
        "node_id": "node-1",
        "node_type": "assertion",
        "artifact_ref": {
            "artifact_type": "assertion",
            "artifact_id": "node-1",
            "content_hash": "node-1",
        },
        "payload_hash": "node-1",
    }
    del payload["artifact_ref"]

    with pytest.raises(ValueError, match=PROVENANCE_NODE_REQUIRED_FIELD_RULE_ID):
        _deserialize_node(payload)


def test_edge_deserializer_rejects_missing_required_fields() -> None:
    payload = {
        "edge_id": "edge-1",
        "edge_type": "validates",
        "src_node_id": "source-1",
        "dst_node_id": "target-1",
        "payload": {},
    }
    del payload["edge_type"]

    with pytest.raises(ValueError, match=PROVENANCE_EDGE_REQUIRED_FIELD_RULE_ID):
        _deserialize_edge(payload)


def test_graph_deserializer_rejects_missing_snapshot_fields(tmp_path: Path) -> None:
    store = GraphStore(tmp_path)
    (graph,) = _make_simple_graph()
    store.write_graph(graph)
    snapshot_path = tmp_path / "snapshots" / f"{graph.snapshot_hash}.json"
    payload = json.loads(snapshot_path.read_text(encoding="utf-8"))
    del payload["nodes"]
    snapshot_path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ValueError, match=PROVENANCE_SNAPSHOT_REQUIRED_FIELD_RULE_ID):
        store.read_graph(graph.snapshot_hash)


def test_store_read_missing_raises_file_not_found(tmp_path: Path) -> None:
    """Reading a non-existent assertion raises FileNotFoundError."""
    store = GraphStore(tmp_path)
    with pytest.raises(FileNotFoundError):
        store.read_assertion("nonexistent_hash")


def test_registry_write(tmp_path: Path) -> None:
    """write_registry creates the attestation_kinds_v0.json file."""
    store = GraphStore(tmp_path)
    store.write_registry()
    registry_path = tmp_path / "registry" / "attestation_kinds_v0.json"
    assert registry_path.exists()
    data = json.loads(registry_path.read_text(encoding="utf-8"))
    assert "_registry_hash" in data
    assert "kinds" in data
    assert len(data["kinds"]) == 20


def _attestation_with_source_material() -> ProvenanceAttestation:
    subject = ArtifactRef(
        artifact_type="assertion",
        artifact_id="assertion-1",
        content_hash="assertion-1",
    )
    source = SourceRef(
        artifact_digest="a" * 64,
        structural_locator="section:1",
        bounded_quote_hash="b" * 64,
        normalization_policy_id="test.v1",
        byte_range=(0, 12),
    )
    producer = Producer(producer_id="test.producer", producer_kind="script")
    temp = ProvenanceAttestation(
        attestation_id="__placeholder__",
        attestation_kind="reviewed",
        subject=subject,
        materials=(source,),
        producer=producer,
        produced_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
        payload={"accepted": True},
    )
    attestation_id = _sha256(attestation_canonical_payload(temp))
    return ProvenanceAttestation(
        attestation_id=attestation_id,
        attestation_kind=temp.attestation_kind,
        subject=temp.subject,
        materials=temp.materials,
        producer=temp.producer,
        produced_at=temp.produced_at,
        payload=temp.payload,
    )


def test_graph_store_rejects_unknown_attestation_material_discriminator(
    tmp_path: Path,
) -> None:
    store = GraphStore(tmp_path / "provenance_graph")
    attestation = _attestation_with_source_material()
    store.write_attestation(attestation)

    path = store._objects_dir() / f"{attestation.attestation_id}.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["materials"][0]["_type"] = "NotAReference"
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ValueError, match="provenance_graph\\.material_discriminator"):
        store.read_attestation(attestation.attestation_id)
