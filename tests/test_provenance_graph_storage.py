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
    PROVENANCE_JSON_PUBLICATION_RULE_ID,
    GraphStore,
    _deserialize_edge,
    _deserialize_assertion,
    _deserialize_attestation,
    _deserialize_node,
    _serialize_assertion,
    _serialize_attestation,
)


@pytest.mark.parametrize("failure", ("write", "fsync", "link"))
def test_interrupted_assertion_publication_leaves_no_partial_final(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str,
) -> None:
    import lawvm.core.provenance_graph_storage as owner

    store = GraphStore(tmp_path)
    assertion = _make_valid_assertion()
    path = store._objects_dir() / f"{assertion.assertion_id}.json"
    with monkeypatch.context() as patch:
        if failure == "write":
            original = Path.write_bytes

            def interrupted(path, data):
                original(path, data[:6])
                raise OSError("injected partial write")

            patch.setattr(Path, "write_bytes", interrupted)
        else:
            def interrupted(*args):
                raise OSError(f"injected {failure} failure")

            patch.setattr(owner.os, failure, interrupted)
        with pytest.raises(OSError, match="injected"):
            store.write_assertion(assertion)
    assert not path.exists()
    assert list(path.parent.iterdir()) == []
    store.write_assertion(assertion)
    before = path.read_bytes()
    store.write_assertion(assertion)
    assert path.read_bytes() == before
    assert store.read_assertion(assertion.assertion_id) == assertion


def test_atomic_publication_preserves_json_bytes_and_creation_permissions(tmp_path: Path) -> None:
    import stat

    store = GraphStore(tmp_path)
    edge = GraphEdge(
        edge_id="publication-bytes", edge_type="validates",
        src_node_id="source", dst_node_id="target", payload={"text": "Ä §", "n": 1},
    )
    expected = json.dumps({
        "edge_id": edge.edge_id, "edge_type": edge.edge_type,
        "src_node_id": edge.src_node_id, "dst_node_id": edge.dst_node_id,
        "payload": {"text": "Ä §", "n": 1},
    }, indent=2, ensure_ascii=True).encode("utf-8")
    control = tmp_path / "ordinary-write"
    control.write_bytes(expected)
    store.write_edge(edge)
    path = store._edges_dir() / f"{edge.edge_id}.json"
    assert path.read_bytes() == expected
    assert stat.S_IMODE(path.stat().st_mode) == stat.S_IMODE(control.stat().st_mode)
    store.write_edge(edge)
    assert store.read_edge(edge.edge_id) == edge


@pytest.mark.parametrize("partial", (False, True))
def test_graph_publication_refuses_existing_object_conflict_or_partial(
    tmp_path: Path, partial: bool,
) -> None:
    from dataclasses import replace

    store = GraphStore(tmp_path)
    graph, = _make_simple_graph()
    node = graph.nodes[0]
    store.write_node(replace(node, payload_hash="another payload"))
    path = store._nodes_dir() / f"{node.node_id}.json"
    if partial:
        path.write_bytes(b'{"node')
    original = path.read_bytes()
    with pytest.raises(RuntimeError, match=PROVENANCE_JSON_PUBLICATION_RULE_ID):
        store.write_graph(graph)
    assert path.read_bytes() == original
    assert not store.snapshot_exists(graph.snapshot_hash)


def test_snapshot_publication_failure_can_retry_after_object_closure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.provenance_graph_storage as owner

    store = GraphStore(tmp_path)
    graph, = _make_simple_graph()
    link = owner.os.link

    def fail_snapshot(source, target):
        if Path(target).parent == store._snapshots_dir():
            raise OSError("snapshot publication interrupted")
        link(source, target)

    with monkeypatch.context() as patch:
        patch.setattr(owner.os, "link", fail_snapshot)
        with pytest.raises(OSError, match="snapshot publication interrupted"):
            store.write_graph(graph)
    assert not store.snapshot_exists(graph.snapshot_hash)
    for node in graph.nodes:
        assert store.read_node(node.node_id) == node
    for edge in graph.edges:
        assert store.read_edge(edge.edge_id) == edge
    store.write_graph(graph)
    assert store.read_graph(graph.snapshot_hash) == graph


def test_partial_snapshot_existence_does_not_mean_verified_closure(tmp_path: Path) -> None:
    store = GraphStore(tmp_path)
    graph, = _make_simple_graph()
    store.write_graph(graph)
    path = store._snapshots_dir() / f"{graph.snapshot_hash}.json"
    path.write_bytes(b'{"snapshot')
    with pytest.raises(RuntimeError, match="publication is invalid"):
        store.write_graph(graph)
    assert store.snapshot_exists(graph.snapshot_hash)
    with pytest.raises(json.JSONDecodeError):
        store.read_graph(graph.snapshot_hash)


def _publish_graph_node_process(root: str, node: GraphNode, barrier, results) -> None:
    store = GraphStore(Path(root))
    barrier.wait(timeout=5)
    try:
        store.write_node(node)
    except RuntimeError as exc:
        results.put(("conflict", str(exc)))
    else:
        results.put(("ok", node.payload_hash))


@pytest.mark.parametrize("conflicting", (False, True))
def test_concurrent_graph_publishers_never_overwrite_complete_object(
    tmp_path: Path, conflicting: bool,
) -> None:
    from dataclasses import replace
    from multiprocessing import get_context

    graph, = _make_simple_graph()
    first = graph.nodes[0]
    second = replace(first, payload_hash="competing payload") if conflicting else first
    context = get_context("spawn")
    barrier, results = context.Barrier(2), context.Queue()
    processes = [
        context.Process(target=_publish_graph_node_process, args=(str(tmp_path), node, barrier, results))
        for node in (first, second)
    ]
    try:
        for process in processes:
            process.start()
        for process in processes:
            process.join(timeout=10)
            assert not process.is_alive() and process.exitcode == 0
        outcomes = [results.get(timeout=2) for _ in processes]
        assert sorted(kind for kind, _ in outcomes) == (["conflict", "ok"] if conflicting else ["ok", "ok"])
        recovered = GraphStore(tmp_path).read_node(first.node_id)
        assert recovered in (first, second)
        assert ("ok", recovered.payload_hash) in outcomes
        assert list(tmp_path.rglob("*.tmp")) == []
    finally:
        for process in processes:
            if process.is_alive():
                process.kill()
                process.join(timeout=2)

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


@pytest.mark.parametrize("attestation", (False, True))
def test_canonical_mapping_reorder_is_a_retry_preserving_first_bytes(tmp_path: Path, attestation: bool) -> None:
    from dataclasses import replace
    if attestation:
        first = replace(_make_valid_attestation(), payload={"nested": {"x": 1, "y": True}, "z": "last"})
        first = replace(first, attestation_id=_sha256(attestation_canonical_payload(first)))
        second = replace(first, payload={"z": "last", "nested": {"y": True, "x": 1}})
        key = first.attestation_id
    else:
        first = replace(_make_valid_assertion(), value={"nested": {"x": 1, "y": True}, "z": "last"})
        first = replace(first, assertion_id=_sha256(assertion_canonical_payload(first)))
        second = replace(first, value={"z": "last", "nested": {"y": True, "x": 1}})
        key = first.assertion_id
    store = GraphStore(tmp_path)
    if isinstance(first, ProvenanceAttestation):
        store.write_attestation(first)
    else:
        store.write_assertion(first)
    path = store._objects_dir() / f"{key}.json"
    original = path.read_bytes()
    if isinstance(second, ProvenanceAttestation):
        store.write_attestation(second)
        assert store.read_attestation(key) == first == second
    else:
        store.write_assertion(second)
        assert store.read_assertion(key) == first == second
    assert path.read_bytes() == original


def test_snapshot_declared_unordered_collections_preserve_first_bytes(tmp_path: Path) -> None:
    from dataclasses import replace
    graph, = _make_simple_graph()
    builder = GraphBuilder(ATTESTATION_KIND_REGISTRY_V0_HASH)
    for node in graph.nodes:
        builder.add_node(node)
    builder.add_edge(graph.edges[0])
    builder.add_edge(replace(graph.edges[0], edge_id="other_edge"))
    first = builder.finalize()
    second = replace(first, nodes=tuple(reversed(first.nodes)), edges=tuple(reversed(first.edges)))
    store = GraphStore(tmp_path)
    store.write_graph(first)
    path = store._snapshots_dir() / f"{first.snapshot_hash}.json"
    original = path.read_bytes()
    store.write_graph(second)
    assert path.read_bytes() == original
    assert store.read_graph(second.snapshot_hash) == first
    # Sorting preserves multiplicity; a duplicated index member is not a retry.
    wire = json.loads(original)
    wire["nodes"].append(wire["nodes"][0])
    path.write_text(json.dumps(wire))
    with pytest.raises(RuntimeError, match="publication conflicts"):
        store.write_graph(first)


@pytest.mark.parametrize("change", ("bool", "array", "extra", "missing", "duplicate"))
def test_canonical_retry_never_erases_scalar_array_or_field_difference(tmp_path: Path, change: str) -> None:
    from dataclasses import replace
    store = GraphStore(tmp_path)
    edge = GraphEdge(edge_id="same_id", edge_type="validates", src_node_id="s", dst_node_id="t",
                     payload={"count": 1, "nodes": ["a", "b"]})
    store.write_edge(edge)
    path = store._edges_dir() / f"{edge.edge_id}.json"
    if change in {"bool", "array"}:
        payload = {"count": True, "nodes": ["a", "b"]} if change == "bool" else {"count": 1, "nodes": ["b", "a"]}
        candidate = replace(edge, payload=payload)
    else:
        wire = json.loads(path.read_bytes())
        if change == "extra": wire["unclaimed_field"] = 1
        elif change == "missing": del wire["payload"]
        if change == "duplicate":
            path.write_text(path.read_text().replace('"count": 1', '"count": 0, "count": 1'))
        else:
            path.write_text(json.dumps(wire))
        candidate = edge
    original = path.read_bytes()
    with pytest.raises(RuntimeError, match=PROVENANCE_JSON_PUBLICATION_RULE_ID):
        store.write_edge(candidate)
    assert path.read_bytes() == original


def _publish_reordered_edge_process(root, edge, barrier, published, wait_for_other, results):
    import lawvm.core.provenance_graph_storage as owner
    link = owner.os.link
    def ordered_link(source, target):
        barrier.wait(timeout=5)
        if wait_for_other:
            assert published.wait(timeout=5)
        link(source, target)
        if not wait_for_other:
            published.set()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(owner.os, "link", ordered_link)
        GraphStore(Path(root)).write_edge(edge)
        results.put("ok")


@pytest.mark.parametrize("reversed_first", (False, True))
def test_equal_mapping_race_both_winner_orders_preserve_first_publication(tmp_path: Path, reversed_first: bool) -> None:
    from dataclasses import replace
    from multiprocessing import get_context
    edge = GraphEdge(edge_id="order_race", edge_type="validates", src_node_id="s", dst_node_id="t", payload={"a": 1, "b": 2})
    other = replace(edge, payload={"b": 2, "a": 1})
    first, second = (other, edge) if reversed_first else (edge, other)
    context = get_context("spawn")
    barrier, published, results = context.Barrier(2), context.Event(), context.Queue()
    processes = [context.Process(target=_publish_reordered_edge_process, args=(str(tmp_path), value, barrier, published, wait, results))
                 for value, wait in ((first, False), (second, True))]
    try:
        for process in processes: process.start()
        for process in processes:
            process.join(timeout=10)
            assert not process.is_alive() and process.exitcode == 0
        assert [results.get(timeout=2) for _ in processes] == ["ok", "ok"]
        store = GraphStore(tmp_path)
        assert store.read_edge(edge.edge_id) == first == second
        payload_text = (store._edges_dir() / f"{edge.edge_id}.json").read_text()
        assert (payload_text.index('"a"') < payload_text.index('"b"')) is (not reversed_first)
    finally:
        for process in processes:
            if process.is_alive():
                process.kill()
                process.join(timeout=2)
