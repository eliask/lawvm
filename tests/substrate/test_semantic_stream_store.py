"""Conformance tests for the storage-neutral two-consumer stream boundary."""

from datetime import UTC, datetime
from pathlib import Path
import hashlib
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from typing import cast

import pytest

from lawvm.core.semantic_stream_store import (
    SemanticRecordReference,
    SemanticStoreError,
    SemanticStoreErrorCode,
    SemanticStoreFault,
    SemanticStoreFaultPhase,
    SemanticStoreHeadConflict,
    SemanticStoreIdempotencyConflict,
    SemanticStoreLostResponse,
    SemanticStreamAppendRequest,
    SemanticStreamCommitReceipt,
    SemanticStreamStore,
)
from lawvm.finland.bench_run_manifest import (
    FinlandBenchVerificationObservationCodec,
    FinlandBenchVerificationIdentityInputs,
    FinlandBenchVerificationStreamAdapter,
    build_finland_bench_verification_identity,
)
from lawvm.new_zealand.source_history_adapter import (
    NZSourceHistoryStreamAdapter,
    NZSourceVersionTransitionEvidence,
)
from lawvm.new_zealand.version_diff import NZNodeChange, NZVersionDiff

_TEST_FIXED_NOW = datetime(2026, 8, 20, 14, 30, 45, 123456, tzinfo=UTC)
def _test_fixed_clock():
    return _TEST_FIXED_NOW


def _payload_reference(
    store: SemanticStreamStore, payload: bytes = b"record-1"
) -> SemanticRecordReference:
    object_id = "sha256:" + hashlib.sha256(payload).hexdigest()
    return store.put_object(
        schema_id="lawvm.test.record.v1",
        object_id=object_id,
        payload=payload,
    )


def _request(
    reference: SemanticRecordReference,
    *,
    stream: str = "test:stream",
    head: str | None = None,
    generation: int = 0,
    key: str = "request-1",
) -> SemanticStreamAppendRequest:
    return SemanticStreamAppendRequest(
        stream_id=stream,
        expected_head_hash=head,
        expected_generation=generation,
        record=reference,
        idempotency_key=key,
        actor="tests",
    )


def test_object_publication_is_content_addressed_and_reopenable(tmp_path: Path) -> None:
    path = tmp_path / "semantic.sqlite"
    store = SemanticStreamStore(path, clock=_test_fixed_clock)
    reference = _payload_reference(store)
    assert store.read_object(schema_id=reference.schema_id, object_id=reference.object_id) == b"record-1"
    store.close()

    reopened = SemanticStreamStore(path, clock=_test_fixed_clock)
    assert reopened.read_object(schema_id=reference.schema_id, object_id=reference.object_id) == b"record-1"


def test_object_schema_and_bytes_conflict_is_not_overwritten(tmp_path: Path) -> None:
    store = SemanticStreamStore(tmp_path / "semantic.sqlite", clock=_test_fixed_clock)
    reference = _payload_reference(store)
    with pytest.raises(SemanticStoreError) as error:
        store.put_object(
            schema_id="lawvm.other.v1",
            object_id=reference.object_id,
            payload=b"record-1",
        )
    assert error.value.code is SemanticStoreErrorCode.OBJECT_CONFLICT


def test_append_updates_head_and_rebuilds_projection(tmp_path: Path) -> None:
    store = SemanticStreamStore(tmp_path / "semantic.sqlite", clock=_test_fixed_clock)
    reference = _payload_reference(store)
    receipt = store.append(_request(reference))
    assert receipt.generation == 1
    assert receipt.head_hash == receipt.event_hash
    head = store.read_head(stream_id="test:stream")
    assert head.head_hash == receipt.event_hash
    assert head.generation == 1
    events = store.rebuild_projection(stream_id="test:stream")
    assert len(events) == 1
    assert events[0].record == reference


def test_identical_retry_is_idempotent_after_lost_response(tmp_path: Path) -> None:
    lost = True

    def fault(phase: SemanticStoreFaultPhase) -> None:
        nonlocal lost
        if phase is SemanticStoreFaultPhase.AFTER_CAS and lost:
            lost = False
            raise SemanticStoreFault(phase)

    store = SemanticStreamStore(tmp_path / "semantic.sqlite", fault_injector=fault, clock=_test_fixed_clock)
    reference = _payload_reference(store)
    request = _request(reference)
    with pytest.raises(SemanticStoreLostResponse) as error:
        store.append(request)
    assert error.value.receipt.replayed is False
    retry = store.append(request)
    assert retry.replayed is True
    assert retry.event_hash == error.value.receipt.event_hash
    assert store.read_head(stream_id="test:stream").generation == 1


def test_before_cas_failure_publishes_no_event(tmp_path: Path) -> None:
    def fault(phase: SemanticStoreFaultPhase) -> None:
        if phase is SemanticStoreFaultPhase.BEFORE_CAS:
            raise SemanticStoreFault(phase)

    store = SemanticStreamStore(tmp_path / "semantic.sqlite", fault_injector=fault, clock=_test_fixed_clock)
    reference = _payload_reference(store)
    with pytest.raises(SemanticStoreFault):
        store.append(_request(reference))
    assert store.read_head(stream_id="test:stream").generation == 0
    assert store.read_stream(stream_id="test:stream") == ()


def test_stale_head_is_a_typed_conflict_and_does_not_substitute(tmp_path: Path) -> None:
    store = SemanticStreamStore(tmp_path / "semantic.sqlite", clock=_test_fixed_clock)
    first = store.append(_request(_payload_reference(store)))
    second_reference = _payload_reference(store, b"record-2")
    with pytest.raises(SemanticStoreHeadConflict) as error:
        store.append(_request(second_reference, key="request-2"))
    assert error.value.actual_generation == 1
    assert first.event_hash == error.value.actual_head_hash
    assert len(store.read_stream(stream_id="test:stream")) == 1


def test_concurrent_contenders_have_one_cas_winner(tmp_path: Path) -> None:
    store = SemanticStreamStore(tmp_path / "semantic.sqlite", clock=_test_fixed_clock)
    first = _payload_reference(store, b"concurrent-1")
    second = _payload_reference(store, b"concurrent-2")
    requests = (
        _request(first, key="concurrent-1"),
        _request(second, key="concurrent-2"),
    )

    def attempt(request: SemanticStreamAppendRequest) -> object:
        try:
            return store.append(request)
        except SemanticStoreError as error:
            return error

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = tuple(executor.map(attempt, requests))
    assert sum(isinstance(result, SemanticStreamCommitReceipt) for result in results) == 1
    assert sum(isinstance(result, SemanticStoreHeadConflict) for result in results) == 1
    assert len(store.read_stream(stream_id="test:stream")) == 1


def test_idempotency_key_reuse_for_different_record_is_hard_conflict(tmp_path: Path) -> None:
    store = SemanticStreamStore(tmp_path / "semantic.sqlite", clock=_test_fixed_clock)
    first = _request(_payload_reference(store), key="same-key")
    store.append(first)
    different = _request(_payload_reference(store, b"other"), key="same-key")
    with pytest.raises(SemanticStoreIdempotencyConflict):
        store.append(different)


def test_event_and_object_corruption_fail_closed(tmp_path: Path) -> None:
    path = tmp_path / "semantic.sqlite"
    store = SemanticStreamStore(path, clock=_test_fixed_clock)
    reference = _payload_reference(store)
    receipt = store.append(_request(reference))
    store.close()

    connection = sqlite3.connect(path)
    connection.execute(
        "UPDATE semantic_objects SET payload_hash = ? WHERE object_id = ?",
        ("sha256:" + "f" * 64, reference.object_id),
    )
    connection.commit()
    connection.close()
    reopened = SemanticStreamStore(path, clock=_test_fixed_clock)
    with pytest.raises(SemanticStoreError) as error:
        reopened.read_stream(stream_id="test:stream")
    assert error.value.code is SemanticStoreErrorCode.CORRUPT_OBJECT
    assert receipt.generation == 1


def test_stream_link_corruption_is_distinct_from_object_corruption(tmp_path: Path) -> None:
    path = tmp_path / "semantic.sqlite"
    store = SemanticStreamStore(path, clock=_test_fixed_clock)
    reference = _payload_reference(store)
    store.append(_request(reference))
    store.close()
    connection = sqlite3.connect(path)
    connection.execute(
        "UPDATE semantic_events SET previous_head_hash = ?",
        ("sha256:" + "e" * 64,),
    )
    connection.commit()
    connection.close()
    reopened = SemanticStreamStore(path, clock=_test_fixed_clock)
    with pytest.raises(SemanticStoreError) as error:
        reopened.read_stream(stream_id="test:stream")
    assert error.value.code is SemanticStoreErrorCode.CORRUPT_STREAM


def test_target_generation_rebuild_is_a_verified_prefix(tmp_path: Path) -> None:
    store = SemanticStreamStore(tmp_path / "semantic.sqlite", clock=_test_fixed_clock)
    first = store.append(_request(_payload_reference(store), key="one"))
    second_reference = _payload_reference(store, b"record-2")
    store.append(
        _request(
            second_reference,
            head=first.event_hash,
            generation=1,
            key="two",
        )
    )
    assert len(store.rebuild_projection(stream_id="test:stream", target_generation=1)) == 1


def test_nz_source_history_adapter_uses_existing_typed_codec(tmp_path: Path) -> None:
    store = SemanticStreamStore(tmp_path / "semantic.sqlite", clock=_test_fixed_clock)
    transition = NZSourceVersionTransitionEvidence(
        work_id="act_public_1908_196",
        before_version_id="v1",
        after_version_id="v2",
        before_manifestation_id="sha256:" + "a" * 64,
        after_manifestation_id="sha256:" + "b" * 64,
        before_raw_witness_hash="sha256:" + "c" * 64,
        after_raw_witness_hash="sha256:" + "d" * 64,
        diff=NZVersionDiff(
            before_version_id="v1",
            after_version_id="v2",
            before_xml_locator="nz://v1",
            after_xml_locator="nz://v2",
            changes=(NZNodeChange(path=("section", "1"), change_type="changed"),),
        ),
        before_history_witness_ids=("history-before",),
        after_history_witness_ids=("history-after",),
    )
    stream = NZSourceHistoryStreamAdapter.stream_id(transition.work_id)
    receipt = NZSourceHistoryStreamAdapter.append_transition(
        store=store,
        transition=transition,
        expected_head=store.read_head(stream_id=stream),
        idempotency_key="nz-transition-1",
        actor="tests",
    )
    assert receipt.generation == 1
    assert NZSourceHistoryStreamAdapter.read_transitions(
        store=store, work_id=transition.work_id
    ) == (transition,)


def test_gb5_verification_adapter_preserves_identity_observation_only(tmp_path: Path) -> None:
    store = SemanticStreamStore(tmp_path / "semantic.sqlite", clock=_test_fixed_clock)
    identity = build_finland_bench_verification_identity(
        run_label="missing-fixture-run",
        inputs=FinlandBenchVerificationIdentityInputs(
            corpus_snapshot=None,
            source_bundle_version=None,
            execution_environment=None,
            capability_profile=None,
            checker_profile_id=None,
            checker_profile_root=None,
            selection_policy_id=None,
            verification_scope=None,
        ),
    )
    stream = "fi:verification:fixture"
    receipt = FinlandBenchVerificationStreamAdapter.append_observation(
        store=store,
        stream_id=stream,
        identity=identity,
        expected_head=store.read_head(stream_id=stream),
        idempotency_key="fi-verification-1",
        actor="tests",
    )
    observations = FinlandBenchVerificationStreamAdapter.read_observations(
        store=store, stream_id=stream
    )
    assert receipt.generation == 1
    assert observations[0]["schema"] == FinlandBenchVerificationObservationCodec.schema_id
    identity_projection = cast(dict[str, object], observations[0]["identity"])
    assert identity_projection["status"] == "missing"
    assert "valid" not in identity_projection
