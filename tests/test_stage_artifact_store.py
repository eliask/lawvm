"""Integrity, determinism, and publication witnesses for the local stage CAS."""

from __future__ import annotations

import json
from multiprocessing import get_context
from pathlib import Path
from typing import Callable, Protocol, cast

import pytest

from lawvm.core.stage_artifact_store import (
    LocalStageArtifactStore,
    StageArtifact,
    StageArtifactDeterminismError,
    StageArtifactIdentity,
    StagePlaneRoots,
)
from lawvm.core.stage_artifact_compare import (
    StageArtifactComparison,
    StageArtifactMismatch,
    compare_stage_artifacts,
)


class _ProcessEvent(Protocol):
    def set(self) -> None: ...

    def wait(self, timeout: float | None = None) -> bool: ...


class _ProcessResultQueue(Protocol):
    def put(self, value: tuple[str, str]) -> None: ...


def _identity(*, dependencies: tuple[tuple[str, str], ...] = ()) -> StageArtifactIdentity:
    return StageArtifactIdentity(
        stage_id="parse.fi",
        stage_schema="parse.fi.v1",
        implementation_root="impl-1",
        semantic_input_root="source-1",
        evidence_binding_root="evidence-1",
        policy_root="policy-1",
        profile_root="profile-1",
        dependency_roots=dependencies,
    )


def _artifact(
    payload: bytes = b'{"value": 7}',
    *,
    identity: StageArtifactIdentity | None = None,
    value_root: str = "value-1",
) -> StageArtifact:
    return StageArtifact(
        identity=identity or _identity(),
        payload_schema="parse.fi.payload.v1",
        payload=payload,
        plane_roots=StagePlaneRoots(
            value_root=value_root,
            evidence_root="evidence-1",
            residual_root="residual-1",
            finding_root="finding-1",
            coverage_root="coverage-1",
            authority_root="authority-1",
        ),
    )


def _publish_from_process(
    root: str,
    artifact_bytes: bytes,
    ready: _ProcessEvent,
    start: _ProcessEvent,
    results: _ProcessResultQueue,
) -> None:
    """Publish one artifact from a separate process for CAS qualification.

    The helper is intentionally a process-boundary witness only.  It does not
    reinterpret the artifact or participate in replay; the parent validates the
    final local-CAS result after both writers have completed.
    """

    artifact = StageArtifact.from_bytes(artifact_bytes)
    ready.set()
    if not start.wait(10):
        results.put(("error", "publication start barrier timed out"))
        return
    try:
        path = LocalStageArtifactStore(Path(root)).write(artifact)
    except Exception as error:  # pragma: no cover - asserted through the queue
        results.put((type(error).__name__, str(error)))
    else:
        results.put(("ok", str(path)))


def test_identity_and_artifact_encoding_are_canonical_and_round_trip() -> None:
    first = _identity(dependencies=(("z", "3"), ("a", "1")))
    second = _identity(dependencies=(("a", "1"), ("z", "3")))
    assert first == second
    assert first.canonical_bytes() == second.canonical_bytes()

    artifact = _artifact(identity=first)
    restored = StageArtifact.from_bytes(artifact.canonical_bytes())
    assert restored == artifact
    assert json.loads(artifact.canonical_bytes()) == json.loads(
        restored.canonical_bytes()
    )


def test_complete_artifact_comparator_reports_plane_and_payload_differences() -> None:
    first = _artifact()
    same = compare_stage_artifacts(first, StageArtifact.from_bytes(first.canonical_bytes()))
    assert same.equivalent is True
    assert same.mismatches == ()

    different = compare_stage_artifacts(
        first,
        _artifact(payload=b'{"value": 8}', value_root="value-2"),
    )
    assert different.equivalent is False
    assert [item.field for item in different.mismatches] == [
        "payload",
        "plane.value",
    ]


def test_stage_artifact_comparison_carriers_use_non_positional_semantic_waist() -> None:
    assert not hasattr(StageArtifactMismatch, "__match_args__")
    assert not hasattr(StageArtifactComparison, "__match_args__")
    mismatch_ctor = cast(Callable[..., object], StageArtifactMismatch)
    comparison_ctor = cast(Callable[..., object], StageArtifactComparison)
    with pytest.raises(TypeError):
        mismatch_ctor("identity", "expected", "actual")
    with pytest.raises(TypeError):
        comparison_ctor(False, ())


def test_local_store_reports_miss_write_and_verified_hit(tmp_path: Path) -> None:
    store = LocalStageArtifactStore(tmp_path / "cas")
    artifact = _artifact()

    miss = store.read(artifact.identity)
    assert miss.status == "miss"
    assert miss.reason == "artifact_not_present"

    path = store.write(artifact)
    assert path.is_file()
    hit = store.read(artifact.identity)
    assert hit.status == "hit"
    assert hit.artifact == artifact

    # A second identical publication is an idempotent no-op.
    assert store.write(artifact) == path
    assert list((tmp_path / "cas" / "tmp").iterdir()) == []


def test_corrupt_manifest_is_rejected_and_can_be_repaired(tmp_path: Path) -> None:
    store = LocalStageArtifactStore(tmp_path / "cas")
    artifact = _artifact()
    path = store.write(artifact)
    path.write_bytes(
        path.read_bytes().replace(
            b'"payload_digest":"', b'"payload_digest":"0', 1
        )
    )

    rejected = store.read(artifact.identity)
    assert rejected.status == "rejected"
    assert rejected.reason.startswith("artifact_invalid:")

    store.write(artifact)
    assert store.read(artifact.identity).status == "hit"


def test_same_key_different_complete_artifact_is_rejected(tmp_path: Path) -> None:
    store = LocalStageArtifactStore(tmp_path / "cas")
    first = _artifact()
    second = _artifact(value_root="value-2")
    assert first.identity == second.identity

    store.write(first)
    with pytest.raises(StageArtifactDeterminismError, match="same stage key"):
        store.write(second)


def test_same_key_publication_is_atomic_across_processes(tmp_path: Path) -> None:
    """Prove same-key publication and determinism under real process races."""

    context = get_context("fork")
    store = LocalStageArtifactStore(tmp_path / "cas")
    artifact = _artifact()
    ready_events = [context.Event(), context.Event()]
    start = context.Event()
    results = context.Queue()
    processes = [
        context.Process(
            target=_publish_from_process,
            args=(
                str(store.root),
                artifact.canonical_bytes(),
                ready_events[index],
                start,
                results,
            ),
        )
        for index in range(2)
    ]
    for process in processes:
        process.start()
    # Both children must have constructed their detached artifact before the
    # shared start signal is released; otherwise the test would not exercise a
    # publication race.
    assert all(event.wait(10) for event in ready_events)
    start.set()
    for process in processes:
        process.join(10)
        if process.is_alive():
            process.terminate()
            process.join(2)
        assert process.exitcode == 0
    outcomes = [results.get(timeout=2) for _ in processes]
    assert all(kind == "ok" for kind, _ in outcomes)
    assert store.read(artifact.identity).artifact == artifact


def test_conflicting_process_publication_keeps_one_complete_winner(
    tmp_path: Path,
) -> None:
    """A conflicting same-key process is rejected, never partially published."""

    context = get_context("fork")
    store = LocalStageArtifactStore(tmp_path / "cas")
    first = _artifact(value_root="value-1")
    second = _artifact(value_root="value-2")
    ready_events = [context.Event(), context.Event()]
    start = context.Event()
    results = context.Queue()
    processes = [
        context.Process(
            target=_publish_from_process,
            args=(
                str(store.root),
                artifact.canonical_bytes(),
                ready_events[index],
                start,
                results,
            ),
        )
        for index, artifact in enumerate((first, second))
    ]
    for process in processes:
        process.start()
    assert all(event.wait(10) for event in ready_events)
    start.set()
    for process in processes:
        process.join(10)
        if process.is_alive():
            process.terminate()
            process.join(2)
        assert process.exitcode == 0
    outcomes = [results.get(timeout=2) for _ in processes]
    kinds = sorted(kind for kind, _ in outcomes)
    assert kinds == ["StageArtifactDeterminismError", "ok"]
    final = store.read(first.identity)
    assert final.status == "hit"
    assert final.artifact in {first, second}


def test_identity_rejects_duplicate_dependency_roles() -> None:
    with pytest.raises(ValueError, match="roles must be unique"):
        _identity(dependencies=(("source", "one"), ("source", "two")))


def test_manifest_identity_mismatch_is_not_a_hit(tmp_path: Path) -> None:
    store = LocalStageArtifactStore(tmp_path / "cas")
    first = _artifact()
    second_identity = _identity(dependencies=(("other", "root"),))
    path = store.write(first)

    # Move a valid artifact under another identity's key to exercise the
    # identity firewall rather than treating a valid payload as interchangeable.
    other_path = store._path(second_identity.digest)
    other_path.write_bytes(path.read_bytes())
    result = store.read(second_identity)
    assert result.status == "rejected"
    assert result.reason == "identity_mismatch"


def test_payload_integrity_rejects_noncanonical_or_tampered_wire() -> None:
    artifact = _artifact()
    wire = json.loads(artifact.canonical_bytes())
    wire["payload_length"] = True
    with pytest.raises(ValueError, match="integrity fields"):
        StageArtifact.from_bytes(json.dumps(wire, separators=(",", ":")).encode())
