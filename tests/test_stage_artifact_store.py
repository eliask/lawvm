"""Integrity, determinism, and publication witnesses for the local stage CAS."""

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


def test_conflicting_process_publication_retains_both_and_excludes_the_key(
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
    assert final.status == "rejected" and final.reason == "artifact_contradiction"
    import base64
    evidence = json.loads((store.quarantine / f"{first.key()}.json").read_bytes())
    retained = {StageArtifact.from_bytes(base64.b64decode(evidence[k])) for k in ("first", "second")}
    assert retained == {first, second}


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


@pytest.mark.parametrize("memory", (False, True))
def test_contradiction_is_absorbing_and_preserves_first_pair(tmp_path: Path, memory: bool) -> None:
    from lawvm.core.stage_artifact_store import InMemoryStageArtifactStore

    store = InMemoryStageArtifactStore() if memory else LocalStageArtifactStore(tmp_path / "cas")
    first, second, third = (_artifact(payload=str(n).encode()) for n in (1, 2, 3))
    store.write(first)
    observed = store.read(first.identity)
    store.record_contradiction(first, second)
    def evidence():
        if isinstance(store, InMemoryStageArtifactStore):
            return store._contradictions[first.key()]
        return (store.quarantine / f"{first.key()}.json").read_bytes()
    original = evidence()
    store.record_contradiction(first, third)
    assert evidence() == original
    for proposed in (first, second, third):
        with pytest.raises(StageArtifactDeterminismError, match="artifact_contradiction"):
            store.write(proposed)
        with pytest.raises(StageArtifactDeterminismError, match="artifact_contradiction"):
            store.repair_rejected(proposed, observed)
    assert store.read(first.identity).reason == "artifact_contradiction"
    healthy = _artifact(identity=_identity(dependencies=(("healthy", "1"),)))
    store.write(healthy)
    assert store.read(healthy.identity).artifact == healthy


@pytest.mark.parametrize("mutation", ("unknown", "missing", "schema", "primitive", "base64", "equivalent", "foreign", "artifact", "noncanonical"))
def test_malformed_quarantine_never_heals(tmp_path: Path, mutation: str) -> None:
    import base64
    from lawvm.core.stage_artifact_store import _contradiction_bytes

    store = LocalStageArtifactStore(tmp_path / "cas")
    first, second = _artifact(), _artifact(payload=b"different")
    store.write(first)
    observed = store.read(first.identity)
    raw = _contradiction_bytes(first, second)
    wire = json.loads(raw)
    if mutation == "unknown": wire["extra"] = "x"
    elif mutation == "missing": del wire["first"]
    elif mutation == "schema": wire["schema"] = "other"
    elif mutation == "primitive": wire["first"] = True
    elif mutation == "base64": wire["first"] = "!invalid"
    elif mutation == "equivalent": wire["second"] = wire["first"]
    elif mutation == "foreign":
        wire["second"] = base64.b64encode(_artifact(identity=_identity(dependencies=(("foreign", "1"),))).canonical_bytes()).decode()
    elif mutation == "artifact": wire["second"] = base64.b64encode(b"{}").decode()
    raw = json.dumps(wire, sort_keys=True, separators=(",", ":")).encode()
    if mutation == "noncanonical": raw += b"\n"
    store.quarantine.mkdir()
    path = store.quarantine / f"{first.key()}.json"
    path.write_bytes(raw)
    assert store.read(first.identity).reason.startswith("artifact_contradiction:invalid")
    for action in (lambda: store.write(first), lambda: store.repair_rejected(second, observed), lambda: store.record_contradiction(first, second)):
        with pytest.raises(StageArtifactDeterminismError): action()
    assert path.read_bytes() == raw


def test_unreadable_quarantine_is_not_a_miss_or_repair(tmp_path: Path, monkeypatch) -> None:
    store = LocalStageArtifactStore(tmp_path / "cas")
    first = _artifact()
    store.write(first)
    observed = store.read(first.identity)
    original = Path.read_bytes
    def read(path):
        if path.parent == store.quarantine: raise PermissionError("evidence unavailable")
        return original(path)
    monkeypatch.setattr(Path, "read_bytes", read)
    assert store.read(first.identity).reason == "artifact_contradiction:read_error:PermissionError"
    with pytest.raises(StageArtifactDeterminismError): store.repair_rejected(first, observed)


def test_evidence_persistence_failure_propagates(tmp_path: Path, monkeypatch) -> None:
    import lawvm.core.stage_artifact_store as owner
    store = LocalStageArtifactStore(tmp_path / "cas")
    first, second = _artifact(), _artifact(payload=b"second")
    store.write(first)
    real_replace = owner.os.replace
    def fail(source, target):
        if Path(target).parent == store.quarantine: raise OSError("evidence replace failed")
        real_replace(source, target)
    monkeypatch.setattr(owner.os, "replace", fail)
    with pytest.raises(OSError, match="evidence replace failed"):
        store.record_contradiction(first, second)
    assert StageArtifact.from_bytes(store._path(first.key()).read_bytes()) == first


def test_mismatch_retains_original_snapshot_not_later_manifest(tmp_path: Path) -> None:
    import base64
    store = LocalStageArtifactStore(tmp_path / "cas")
    first, reference, replacement = (_artifact(payload=str(n).encode()) for n in (1, 2, 3))
    store.write(first)
    observed = store.read(first.identity).artifact
    store._path(first.key()).write_bytes(replacement.canonical_bytes())
    assert observed is not None
    store.record_contradiction(observed, reference)
    wire = json.loads((store.quarantine / f"{first.key()}.json").read_bytes())
    assert StageArtifact.from_bytes(base64.b64decode(wire["first"])) == first


@pytest.mark.parametrize("failure", ("file_fsync", "directory_fsync"))
def test_evidence_fsync_failure_is_not_success(tmp_path: Path, monkeypatch, failure: str) -> None:
    import lawvm.core.stage_artifact_store as owner
    store = LocalStageArtifactStore(tmp_path / "cas")
    first, second = _artifact(), _artifact(payload=b"second")
    store.write(first)
    # Precreate stable directories so the injection targets evidence publication.
    store.quarantine.mkdir()
    if failure == "file_fsync":
        def fail(fd): raise OSError("file fsync failed")
        monkeypatch.setattr(owner.os, "fsync", fail)
    else:
        def fail(path): raise OSError("directory fsync failed")
        monkeypatch.setattr(owner, "_fsync_directory", fail)
    with pytest.raises(OSError, match="fsync failed"):
        store.record_contradiction(first, second)


def test_new_evidence_directories_and_replace_are_synced(tmp_path: Path, monkeypatch) -> None:
    import lawvm.core.stage_artifact_store as owner
    calls = []
    original = owner._fsync_directory
    def sync(path):
        calls.append(path)
        original(path)
    monkeypatch.setattr(owner, "_fsync_directory", sync)
    store = LocalStageArtifactStore(tmp_path / "new" / "cas")
    store.record_contradiction(_artifact(), _artifact(payload=b"second"))
    assert tmp_path in calls and tmp_path / "new" in calls and store.root in calls
    assert calls[-1] == store.quarantine


def _repair_after_conflict(root: str, observed_bytes: bytes, proposed_bytes: bytes, result) -> None:
    from lawvm.core.stage_artifact_store import CacheExplanation
    observed = StageArtifact.from_bytes(observed_bytes)
    proposed = StageArtifact.from_bytes(proposed_bytes)
    store = LocalStageArtifactStore(Path(root))
    try:
        store.repair_rejected(proposed, CacheExplanation("hit", observed.key(), "artifact_verified", observed))
    except StageArtifactDeterminismError:
        result.put("excluded")
    else:
        result.put("unexpected repair")


def test_delayed_repair_process_cannot_clear_published_contradiction(tmp_path: Path) -> None:
    context = get_context("spawn")
    store = LocalStageArtifactStore(tmp_path / "cas")
    first, second = _artifact(), _artifact(payload=b"different")
    store.write(first)
    observed = store.read(first.identity).artifact
    assert observed == first
    with pytest.raises(StageArtifactDeterminismError): store.write(second)
    result = context.Queue()
    process = context.Process(target=_repair_after_conflict, args=(str(store.root), first.canonical_bytes(), second.canonical_bytes(), result))
    process.start()
    process.join(15)
    if process.is_alive():
        process.terminate()
        process.join(2)
        pytest.fail("nested publication lock deadlocked")
    assert process.exitcode == 0 and result.get(timeout=2) == "excluded"
    assert store.read(first.identity).reason == "artifact_contradiction"


@pytest.mark.parametrize("third_result", (False, True))
def test_existing_pair_retry_completes_failed_directory_barrier(tmp_path: Path, monkeypatch, third_result: bool) -> None:
    import lawvm.core.stage_artifact_store as owner
    store = LocalStageArtifactStore(tmp_path / "cas")
    first, second, third = (_artifact(payload=str(n).encode()) for n in (1, 2, 3))
    store.write(first)
    store.quarantine.mkdir()
    real_sync = owner._fsync_directory
    def failure(path): raise OSError("post-replace directory sync failure")
    monkeypatch.setattr(owner, "_fsync_directory", failure)
    with pytest.raises(OSError, match="post-replace"):
        store.record_contradiction(first, second)
    path = store.quarantine / f"{first.key()}.json"
    original = path.read_bytes()
    # A second failed attempt must also refuse to report success.
    with pytest.raises(OSError, match="post-replace"):
        store.record_contradiction(first, third if third_result else second)
    calls = []
    def sync(directory):
        calls.append(directory)
        real_sync(directory)
    monkeypatch.setattr(owner, "_fsync_directory", sync)
    def no_replace(*args): raise AssertionError("retry must preserve the first evidence pair")
    monkeypatch.setattr(owner.os, "replace", no_replace)
    store.record_contradiction(first, third if third_result else second)
    assert calls == [*store.quarantine.parents, store.quarantine]
    assert path.read_bytes() == original
    assert store.read(first.identity).reason == "artifact_contradiction"
