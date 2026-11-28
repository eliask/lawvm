"""Conformance tests for the storage-neutral two-consumer stream boundary."""

from datetime import UTC, datetime
from dataclasses import replace
import inspect
import sys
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


def test_requested_prefix_and_head_require_complete_population(tmp_path: Path) -> None:
    store = SemanticStreamStore(tmp_path / "stream.sqlite", clock=_test_fixed_clock)
    with pytest.raises(SemanticStoreError):
        store.read_stream(stream_id="test:absent", target_generation=1)
    assert store.read_stream(stream_id="test:absent", target_generation=0) == ()
    ref = _payload_reference(store)
    first = store.append(_request(ref))
    store.append(_request(ref, head=first.head_hash, generation=1, key="request-2"))
    with sqlite3.connect(store.path) as connection:
        connection.execute("DELETE FROM semantic_requests WHERE generation = 2")
        connection.execute("DELETE FROM semantic_events WHERE generation = 2")
    assert len(store.read_stream(stream_id="test:stream", target_generation=1)) == 1
    with pytest.raises(SemanticStoreError):
        store.read_stream(stream_id="test:stream", target_generation=2)
    # The hash agrees with event 1, but the recorded head generation does not.
    with sqlite3.connect(store.path) as connection:
        connection.execute("UPDATE semantic_streams SET head_hash = ?", (first.head_hash,))
    with pytest.raises(SemanticStoreError):
        store.read_stream(stream_id="test:stream")


def test_append_rejects_reference_length_and_request_row_disagreement(tmp_path: Path) -> None:
    store = SemanticStreamStore(tmp_path / "stream.sqlite", clock=_test_fixed_clock)
    ref = _payload_reference(store)
    with pytest.raises(SemanticStoreError):
        store.append(_request(replace(ref, payload_length=ref.payload_length + 1)))
    request = _request(ref)
    store.append(request)
    with sqlite3.connect(store.path) as connection:
        connection.execute("UPDATE semantic_requests SET generation = 7")
    with pytest.raises(SemanticStoreError):
        store.read_stream(stream_id="test:stream")
    with pytest.raises(SemanticStoreError):
        store.append(request)


def test_resealed_event_must_still_match_its_original_request(tmp_path: Path) -> None:
    store = SemanticStreamStore(tmp_path / "stream.sqlite", clock=_test_fixed_clock)
    request = _request(_payload_reference(store))
    store.append(request)
    event = store.read_stream(stream_id=request.stream_id)[0]
    forged = replace(event, actor="foreign-actor", event_hash="")
    with sqlite3.connect(store.path) as connection:
        connection.execute(
            "UPDATE semantic_events SET actor = ?, event_hash = ? WHERE event_hash = ?",
            (forged.actor, forged.event_hash, event.event_hash),
        )
        connection.execute(
            "UPDATE semantic_requests SET event_hash = ? WHERE event_hash = ?",
            (forged.event_hash, event.event_hash),
        )
        connection.execute(
            "UPDATE semantic_streams SET head_hash = ? WHERE stream_id = ?",
            (forged.event_hash, event.stream_id),
        )
    with pytest.raises(SemanticStoreError):
        store.read_stream(stream_id=request.stream_id)
    with pytest.raises(SemanticStoreError):
        store.append(request)


@pytest.mark.parametrize("remove_head", (True, False))
def test_fi_observation_reader_rejects_orphaned_current_events(
    tmp_path: Path, remove_head: bool,
) -> None:
    store = SemanticStreamStore(tmp_path / "stream.sqlite", clock=_test_fixed_clock)
    identity = build_finland_bench_verification_identity(
        run_label="fixture",
        inputs=FinlandBenchVerificationIdentityInputs(
            corpus_snapshot=None, source_bundle_version=None, execution_environment=None,
            capability_profile=None, checker_profile_id=None, checker_profile_root=None,
            selection_policy_id=None, verification_scope=None,
        ),
    )
    stream = "fi:verification:fixture"
    FinlandBenchVerificationStreamAdapter.append_observation(
        store=store, stream_id=stream, identity=identity,
        expected_head=store.read_head(stream_id=stream), idempotency_key="one", actor="tests",
    )
    assert len(FinlandBenchVerificationStreamAdapter.read_observations(store=store, stream_id=stream)) == 1
    with sqlite3.connect(store.path) as connection:
        if remove_head:
            connection.execute("DELETE FROM semantic_streams WHERE stream_id = ?", (stream,))
        else:
            connection.execute(
                "UPDATE semantic_streams SET generation = 0, head_hash = NULL WHERE stream_id = ?",
                (stream,),
            )
    with pytest.raises(SemanticStoreError):
        FinlandBenchVerificationStreamAdapter.read_observations(store=store, stream_id=stream)
    assert store.read_stream(stream_id=stream, target_generation=0) == ()


def test_full_read_uses_one_snapshot_across_concurrent_append(tmp_path: Path) -> None:
    path = tmp_path / "stream.sqlite"
    reader = SemanticStreamStore(path, clock=_test_fixed_clock)
    first = reader.append(_request(_payload_reference(reader)))
    writer = SemanticStreamStore(path, clock=_test_fixed_clock)
    second_ref = _payload_reference(writer, b"second")
    second_request = _request(second_ref, head=first.head_hash, generation=1, key="two")
    appended = False

    def trace(statement: str) -> None:
        nonlocal appended
        if not appended and statement.startswith("SELECT * FROM semantic_events"):
            appended = True
            writer.append(second_request)

    assert reader._connection is not None
    reader._connection.set_trace_callback(trace)
    try:
        assert len(reader.read_stream(stream_id="test:stream")) == 1
    finally:
        reader._connection.set_trace_callback(None)
    assert appended
    assert len(reader.read_stream(stream_id="test:stream")) == 2


def test_interrupted_snapshot_acquisition_does_not_leave_transaction_open(tmp_path: Path) -> None:
    store = SemanticStreamStore(tmp_path / "stream.sqlite", clock=_test_fixed_clock)
    ref = _payload_reference(store)
    lines, first_line = inspect.getsourcelines(SemanticStreamStore.read_stream)
    target = next(
        first_line + offset
        for offset, line in enumerate(lines)
        if line.strip() == "stream_row = connection.execute("
    )

    def interrupt(frame, event, arg):
        if frame.f_code is SemanticStreamStore.read_stream.__code__ and event == "line" and frame.f_lineno == target:
            sys.settrace(None)
            raise KeyboardInterrupt("after BEGIN")
        return interrupt

    try:
        sys.settrace(interrupt)
        with pytest.raises(KeyboardInterrupt):
            store.read_stream(stream_id="test:stream")
    finally:
        sys.settrace(None)
    assert store._connection is not None and not store._connection.in_transaction
    assert store.append(_request(ref)).generation == 1


@pytest.mark.parametrize("fail_insert", (False, True))
def test_reentrant_read_does_not_end_callers_write_transaction(
    tmp_path: Path, fail_insert: bool,
) -> None:
    reading = False
    observed: list[int] = []

    def clock() -> datetime:
        if reading:
            observed.append(len(store.read_stream(stream_id="test:stream")))
        return _TEST_FIXED_NOW

    store = SemanticStreamStore(tmp_path / "stream.sqlite", clock=clock)
    ref = _payload_reference(store)
    if fail_insert:
        with sqlite3.connect(store.path) as connection:
            connection.execute(
                "CREATE TRIGGER reject_request BEFORE INSERT ON semantic_requests "
                "BEGIN SELECT RAISE(ABORT, 'injected failure'); END"
            )
    reading = True
    if fail_insert:
        with pytest.raises(SemanticStoreError):
            store.append(_request(ref))
    else:
        assert store.append(_request(ref)).generation == 1
    assert observed == [0]
    assert len(store.read_stream(stream_id="test:stream")) == (0 if fail_insert else 1)


@pytest.mark.parametrize("error_type", (ValueError, KeyboardInterrupt))
@pytest.mark.parametrize("operation", ("object", "append"))
def test_uncommitted_exit_is_rolled_back_before_next_write(
    tmp_path: Path, error_type: type[BaseException], operation: str,
) -> None:
    fail = False

    def clock() -> datetime:
        if fail:
            raise error_type("clock interrupted")
        return _TEST_FIXED_NOW

    store = SemanticStreamStore(tmp_path / "stream.sqlite", clock=clock)
    ref = _payload_reference(store) if operation == "append" else None
    fail = True
    with pytest.raises(error_type):
        if ref is None:
            _payload_reference(store)
        else:
            store.append(_request(ref))
    assert store._connection is not None and not store._connection.in_transaction
    fail = False
    if ref is None:
        assert _payload_reference(store).payload_length == len(b"record-1")
    else:
        assert store.append(_request(ref)).generation == 1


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
            raise SemanticStoreFault(phase=phase)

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
            raise SemanticStoreFault(phase=phase)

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
