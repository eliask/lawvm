from __future__ import annotations

from typing import Any, cast

import pytest

from lawvm.finland.replay_metadata import (
    FiReplayCompileMetadata,
    FiReplayMetadataShapeError,
    FiReplayMetadataSink,
)
from lawvm.finland.replay_request import (
    ReplayXmlRequest,
    ReplayXmlSinks,
    resolve_replay_xml_request,
)


def test_replay_compile_metadata_preserves_known_and_unknown_channels() -> None:
    source = {
        "lineage": [{"statute_id": "2024/1", "included": True}],
        "cutoff_date": "2025-01-01",
        "oracle_version_amendment_id": "2024/1",
        "oracle_suspect": "editorial residue",
        "html_noncommensurable_reason": "different publication surface",
        "source_pathologies": [{"code": "missing_payload", "source_statute": "2024/1"}],
        "elaboration_observations": [{"kind": "ELAB.PAYLOAD_COMPLETENESS"}],
        "sparse_leftovers": [{"unassigned_slots": ["slot-1"]}],
        "sparse_slot_bindings": [{"payload_slot_index": 0}],
        "future_evidence_channel": [{"proof_id": "proof-1"}],
    }

    metadata = FiReplayCompileMetadata.from_legacy(source)

    assert metadata.replay_authorized is False
    assert metadata.authorizes_mutation is False
    assert metadata.cutoff_date == "2025-01-01"
    assert metadata.lineage == ({"statute_id": "2024/1", "included": True},)
    assert metadata.source_pathologies[0]["code"] == "missing_payload"
    assert metadata.to_legacy() == source
    assert tuple(metadata.to_legacy()) == tuple(source)


def test_replay_compile_metadata_round_trip_preserves_absent_known_keys() -> None:
    assert FiReplayCompileMetadata.from_legacy({}).to_legacy() == {}
    assert FiReplayCompileMetadata.from_legacy({"oracle_suspect": None}).to_legacy() == {
        "oracle_suspect": "",
    }


@pytest.mark.parametrize(
    ("key", "value", "detail"),
    [
        ("cutoff_date", 2025, "expected str or None"),
        ("lineage", {"statute_id": "2024/1"}, "expected a sequence"),
        ("lineage", ["not-a-row"], "expected mapping"),
        ("source_pathologies", [{1: "non-string-key"}], "non-string key"),
    ],
)
def test_replay_compile_metadata_rejects_malformed_known_channels(
    key: str,
    value: object,
    detail: str,
) -> None:
    with pytest.raises(FiReplayMetadataShapeError, match=detail):
        FiReplayCompileMetadata.from_legacy({key: value})


def test_replay_compile_metadata_rejects_non_string_metadata_keys() -> None:
    with pytest.raises(FiReplayMetadataShapeError, match="metadata keys must be strings"):
        FiReplayCompileMetadata.from_legacy(cast(Any, {1: "bad"}))


def test_replay_compile_metadata_is_non_positional_and_slotted() -> None:
    assert not hasattr(FiReplayCompileMetadata, "__match_args__")
    assert not hasattr(FiReplayCompileMetadata.from_legacy({}), "__dict__")
    with pytest.raises(TypeError):
        cast(Any, FiReplayCompileMetadata)("2025-01-01")


def test_replay_metadata_sink_preserves_backing_map_and_snapshots() -> None:
    backing: dict[str, object] = {"future_evidence": [{"proof_id": "p-1"}]}
    sink = FiReplayMetadataSink.wrap(backing)

    sink.clear()
    sink.update({"cutoff_date": "2025-01-01"})
    cast(list[str], sink.setdefault("invariant_violations", [])).append("tree")

    assert sink.legacy_mapping is backing
    assert backing == {
        "cutoff_date": "2025-01-01",
        "invariant_violations": ["tree"],
    }
    snapshot = sink.snapshot()
    assert snapshot.cutoff_date == "2025-01-01"
    assert snapshot.to_legacy() == backing
    assert snapshot.replay_authorized is False


def test_replay_metadata_sink_wrap_is_idempotent_and_rejects_immutable_map() -> None:
    sink = FiReplayMetadataSink.wrap({})
    assert FiReplayMetadataSink.wrap(sink) is sink
    with pytest.raises(TypeError, match="mutable mapping"):
        FiReplayMetadataSink(cast(Any, "not-a-map"))


def test_resolved_replay_call_owns_named_metadata_sink_without_copying() -> None:
    backing: dict[str, object] = {}
    resolved = resolve_replay_xml_request(
        request=ReplayXmlRequest(parent_id="2024/1"),
        sinks=ReplayXmlSinks(replay_meta_out=backing),
    )

    assert isinstance(resolved.replay_meta_out, FiReplayMetadataSink)
    assert resolved.replay_meta_out.legacy_mapping is backing
    resolved.replay_meta_out["future_evidence"] = [{"proof_id": "p-2"}]
    assert backing == {"future_evidence": [{"proof_id": "p-2"}]}
