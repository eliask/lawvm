"""Reference-gated StageSpec/runtime witnesses.

These tests exercise the production-shaped runtime seam rather than a fake
compiler: cache records are complete ``StageArtifact`` values, and every
would-be hit still runs the reference builder and complete comparator.
"""

import json
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from lawvm.core.performance_manifest import PerformanceRunManifest, PerformanceRunMode
from lawvm.core.stage_artifact_compare import compare_stage_artifacts
from lawvm.core.stage_artifact_store import (
    LocalStageArtifactStore,
    StageArtifact,
    StageArtifactIdentity,
    StageAuthorityRevalidationRequired,
    StageCacheScope,
    StagePlaneRoots,
    StageRuntime,
    StageSpec,
)
from lawvm.core.stage_dependency_schema import (
    StageDependencyDimension,
    StageDependencySchema,
)
from lawvm.core.stage_reuse_admission import build_stage_reuse_request


def _manifest(*, revision: str = "tree-1") -> PerformanceRunManifest:
    return PerformanceRunManifest(
        workload_id="fi:1992/1535",
        repository_tree_root=revision,
        git_commit="commit-1",
        dirty_diff_root="clean",
        dependency_lock_root="lock-1",
        python_abi="cp314",
        source_bundle_root="source-bundle-1",
        stage_profile_roots=(("compile", "profile-compile"),),
        policy_roots=(("strict", "policy-strict"),),
        registry_roots=(("finding", "registry-finding"),),
        command=("lawvm", "profile", "fi:1992/1535"),
        worker_count=1,
        memory_limit_bytes=24 * 1024**3,
        swap_limit_bytes=2 * 1024**3,
        cold_or_warm=PerformanceRunMode.COLD,
        filesystem_cache_state="unknown",
    )


@dataclass(frozen=True, slots=True)
class _JsonIntCodec:
    payload_schema: str = "stage.payload.v1"

    def encode(self, value: int) -> bytes:
        if type(value) is not int:
            raise TypeError("payload must be an int")
        return json.dumps(value, separators=(",", ":")).encode("ascii")

    def decode(self, raw: bytes) -> int:
        value = json.loads(raw.decode("ascii"))
        if type(value) is not int:
            raise ValueError("payload is not an integer")
        return value

    def validate(self, value: int) -> None:
        if value < 0:
            raise ValueError("payload must be non-negative")


_RUNTIME_STAGE_ID = "fi.cited_scope"
_RUNTIME_DEPENDENCY_SCHEMA = StageDependencySchema(
    schema_id="fi.cited_scope.dependency.v1",
    stage_id=_RUNTIME_STAGE_ID,
    dimensions=(StageDependencyDimension(role="frontend.registry"),),
)


def _reuse_request(runtime: StageRuntime[int]):
    return build_stage_reuse_request(
        artifact_identity=runtime.identity,
        request_root="request-1",
        subject_root="subject-1",
        upstream_roots=runtime.spec.dependency_roots,
        # Enumerated live heads required for every bound root (P0 quarantine).
        upstream_heads=runtime.spec.dependency_roots,
        policy_root=runtime.spec.policy_root,
        profile_root=runtime.spec.profile_root,
        lifecycle_root="lifecycle-1",
        dependency_schema=runtime.spec.dependency_schema,
    )


def _spec(
    manifest: PerformanceRunManifest,
    *,
    scope: StageCacheScope = StageCacheScope.SAME_REVISION_DISK,
    authority_required: bool = False,
) -> StageSpec[int]:
    return StageSpec(
        stage_id=_RUNTIME_STAGE_ID,
        stage_schema="fi.cited_scope.v1",
        input_schema="fi.cited_scope.input.v1",
        output_schema="stage.payload.v1",
        implementation_root="impl-cited-scope-1",
        semantic_input_root="semantic-input-1",
        evidence_binding_root="evidence-input-1",
        policy_root="policy-root-1",
        profile_root="profile-root-1",
        dependency_schema=_RUNTIME_DEPENDENCY_SCHEMA,
        dependency_roots=(("frontend.registry", "registry-1"),),
        cache_scope=scope,
        authority_revalidation_required=authority_required,
        codec=_JsonIntCodec(),
        validator=lambda artifact: None,
        comparator=compare_stage_artifacts,
    )


def _artifact(identity: StageArtifactIdentity, value: int) -> StageArtifact:
    payload = _JsonIntCodec().encode(value)
    return StageArtifact(
        identity=identity,
        payload_schema="stage.payload.v1",
        payload=payload,
        plane_roots=StagePlaneRoots(
            value_root=f"value-{value}",
            evidence_root="evidence-1",
            residual_root="residual-1",
            finding_root="finding-1",
            coverage_root="coverage-1",
            authority_root="authority-1",
        ),
    )


def test_disabled_cache_is_explicit_and_reference_only() -> None:
    manifest = _manifest()
    spec = _spec(manifest, scope=StageCacheScope.NONE)
    runtime = StageRuntime(spec, manifest)
    calls = 0

    def build() -> StageArtifact:
        nonlocal calls
        calls += 1
        return _artifact(runtime.identity, 4)

    result = runtime.run(build)
    assert calls == 1
    assert result.metrics.cache_status == "disabled"
    assert result.metrics.parity_status == "not_checked"
    assert result.cache_explanation is None
    assert runtime.totals.runs == 1
    assert runtime.totals.cache_reads == 0


def test_disk_hit_is_recomputed_compared_and_reference_is_served(tmp_path: Path) -> None:
    manifest = _manifest()
    store = LocalStageArtifactStore(tmp_path / "cas")
    spec = _spec(manifest)
    first_runtime = StageRuntime(spec, manifest, disk_store=store)
    first = first_runtime.run(lambda: _artifact(first_runtime.identity, 4))
    assert first.metrics.cache_status == "miss"
    assert first.metrics.cache_writes == 1

    second_runtime = StageRuntime(spec, manifest, disk_store=store)
    calls = 0

    def build_again() -> StageArtifact:
        nonlocal calls
        calls += 1
        return _artifact(second_runtime.identity, 4)

    second = second_runtime.run(build_again)
    assert calls == 1
    assert second.metrics.cache_status == "hit"
    assert second.metrics.parity_status == "equivalent"
    assert second.comparison is not None and second.comparison.equivalent
    assert second.served_result == "reference"
    assert second_runtime.totals.cache_hits == 1
    assert second_runtime.totals.parity_checks == 1


def test_verified_cache_serve_requires_positive_reuse_decision(
    tmp_path: Path,
) -> None:
    manifest = _manifest()
    store = LocalStageArtifactStore(tmp_path / "cas")
    first_runtime = StageRuntime(_spec(manifest), manifest, disk_store=store)
    first_runtime.run(lambda: _artifact(first_runtime.identity, 4))

    second_runtime = StageRuntime(_spec(manifest), manifest, disk_store=store)

    def must_not_build() -> StageArtifact:
        raise AssertionError("reference builder ran despite an admitted cache hit")

    result = second_runtime.run(
        must_not_build,
        reuse_request=_reuse_request(second_runtime),
    )
    assert result.served_result == "cache"
    assert result.metrics.served_result == "cache"
    assert result.metrics.reference_runs == 0
    assert result.metrics.parity_status == "not_checked"
    assert result.cache_explanation is not None
    assert result.cache_explanation.status == "hit"
    assert result.reuse_account is not None
    assert result.reuse_account.decision.disposition == "admitted"
    assert second_runtime.totals.cache_served == 1
    assert second_runtime.totals.reference_runs == 0


def test_cache_hit_without_reuse_request_stays_reference_gated(tmp_path: Path) -> None:
    manifest = _manifest()
    store = LocalStageArtifactStore(tmp_path / "cas")
    runtime = StageRuntime(_spec(manifest), manifest, disk_store=store)
    runtime.run(lambda: _artifact(runtime.identity, 4))

    second = StageRuntime(_spec(manifest), manifest, disk_store=store)
    result = second.run(lambda: _artifact(second.identity, 4))
    assert result.served_result == "reference"
    assert result.reuse_account is None
    assert result.metrics.parity_status == "equivalent"


def test_cache_reuse_rejection_recomputes_and_repairs(tmp_path: Path) -> None:
    manifest = _manifest()
    store = LocalStageArtifactStore(tmp_path / "cas")
    first_runtime = StageRuntime(_spec(manifest), manifest, disk_store=store)
    first_runtime.run(lambda: _artifact(first_runtime.identity, 4))

    second_runtime = StageRuntime(_spec(manifest), manifest, disk_store=store)
    calls = 0

    def rebuild() -> StageArtifact:
        nonlocal calls
        calls += 1
        return _artifact(second_runtime.identity, 5)

    result = second_runtime.run(
        rebuild,
        reuse_request=build_stage_reuse_request(
            artifact_identity=second_runtime.identity,
            request_root="request-1",
            subject_root="subject-1",
            upstream_roots=second_runtime.spec.dependency_roots,
            upstream_heads=(("frontend.registry", "registry-moved"),),
            policy_root=second_runtime.spec.policy_root,
            profile_root=second_runtime.spec.profile_root,
            lifecycle_root="lifecycle-1",
            dependency_schema=second_runtime.spec.dependency_schema,
        ),
    )
    assert calls == 1
    assert result.served_result == "reference"
    assert result.metrics.cache_status == "rejected"
    assert result.cache_explanation is not None
    assert result.cache_explanation.reason == (
        "stage_reuse:stage_reuse_upstream_head_stale"
    )
    assert result.reuse_account is not None
    assert result.reuse_account.decision.disposition == "rejected"
    assert store.read(second_runtime.identity).artifact == result.artifact


def test_reuse_checker_failures_are_not_silently_swallowed(tmp_path: Path) -> None:
    from lawvm.core.stage_reuse_admission import StageReuseError

    manifest = _manifest()
    store = LocalStageArtifactStore(tmp_path / "cas")
    first_runtime = StageRuntime(_spec(manifest), manifest, disk_store=store)
    first_runtime.run(lambda: _artifact(first_runtime.identity, 4))
    runtime = StageRuntime(_spec(manifest), manifest, disk_store=store)
    other = StageRuntime(
        _spec(_manifest(revision="tree-other")),
        _manifest(revision="tree-other"),
        disk_store=store,
    )

    with pytest.raises(StageReuseError, match="artifact_identity"):
        runtime.run(
            lambda: _artifact(runtime.identity, 4),
            reuse_request=_reuse_request(other),
        )


def test_cache_parity_mismatch_is_visible_and_does_not_serve_cache(tmp_path: Path) -> None:
    manifest = _manifest()
    store = LocalStageArtifactStore(tmp_path / "cas")
    spec = _spec(manifest)
    first_runtime = StageRuntime(spec, manifest, disk_store=store)
    first_runtime.run(lambda: _artifact(first_runtime.identity, 4))

    second_runtime = StageRuntime(spec, manifest, disk_store=store)
    second = second_runtime.run(lambda: _artifact(second_runtime.identity, 5))
    assert second.metrics.cache_status == "hit"
    assert second.metrics.parity_status == "mismatch"
    assert second.comparison is not None
    assert not second.comparison.equivalent
    assert second.artifact.plane_roots.value_root == "value-5"
    assert second_runtime.totals.parity_mismatches == 1
    # A valid but non-deterministic record is retained as evidence; it is not
    # silently overwritten by the reference result.
    assert store.read(second_runtime.identity).artifact == first_runtime.run(
        lambda: _artifact(first_runtime.identity, 4)
    ).artifact


def test_semantically_invalid_hit_is_rejected_then_repaired(tmp_path: Path) -> None:
    manifest = _manifest()
    store = LocalStageArtifactStore(tmp_path / "cas")
    spec = _spec(manifest)
    runtime = StageRuntime(spec, manifest, disk_store=store)
    invalid = StageArtifact(
        identity=runtime.identity,
        payload_schema="stage.payload.v1",
        payload=b"not-json",
        plane_roots=StagePlaneRoots(
            value_root="value-invalid",
            evidence_root="evidence-1",
            residual_root="residual-1",
            finding_root="finding-1",
            coverage_root="coverage-1",
            authority_root="authority-1",
        ),
    )
    store.write(invalid)

    result = runtime.run(lambda: _artifact(runtime.identity, 4))
    assert result.metrics.cache_status == "rejected"
    assert result.cache_explanation is not None
    assert result.cache_explanation.reason == "artifact_validation:JSONDecodeError"
    repaired = store.read(runtime.identity)
    assert repaired.status == "hit"
    assert repaired.artifact == result.artifact


def test_authority_sensitive_stage_requires_and_runs_current_probe(tmp_path: Path) -> None:
    manifest = _manifest()
    spec = _spec(manifest, authority_required=True)
    store = LocalStageArtifactStore(tmp_path / "cas")
    runtime = StageRuntime(spec, manifest, disk_store=store)

    with pytest.raises(StageAuthorityRevalidationRequired):
        runtime.run(lambda: _artifact(runtime.identity, 4))

    checks: list[str] = []

    def revalidate(artifact: StageArtifact) -> None:
        checks.append(artifact.payload.decode("ascii"))

    first = runtime.run(
        lambda: _artifact(runtime.identity, 4),
        authority_revalidator=revalidate,
    )
    assert first.metrics.cache_status == "miss"
    assert checks == ["4"]

    second = runtime.run(
        lambda: _artifact(runtime.identity, 4),
        authority_revalidator=revalidate,
    )
    assert second.metrics.parity_status == "equivalent"
    # Both the loaded candidate and the newly computed reference are checked;
    # the cached authority plane is never treated as a bearer permit.
    assert checks == ["4", "4", "4"]


def test_stage_identity_binds_manifest_revision_but_not_worker_mode() -> None:
    manifest = _manifest(revision="tree-1")
    spec = _spec(manifest)
    first = spec.identity_for(manifest)
    second_manifest = replace(
        manifest,
        command=("lawvm", "profile", "different"),
        worker_count=4,
        cold_or_warm=PerformanceRunMode.WARM,
    )
    assert spec.identity_for(second_manifest) == first
    assert spec.identity_for(_manifest(revision="tree-2")) != first


def test_process_scope_uses_only_explicit_injected_memory_cache() -> None:
    manifest = _manifest()
    spec = _spec(manifest, scope=StageCacheScope.PROCESS)
    runtime = StageRuntime(spec, manifest)
    first = runtime.run(lambda: _artifact(runtime.identity, 4))
    second = runtime.run(lambda: _artifact(runtime.identity, 4))
    assert first.metrics.cache_status == "miss"
    assert second.metrics.cache_status == "hit"
    assert second.metrics.parity_status == "equivalent"
    assert runtime.totals.retained_bytes == len(first.artifact.payload) * 2


def test_spec_rejects_codec_schema_mismatch() -> None:
    with pytest.raises(ValueError, match="output_schema"):
        StageSpec(
            stage_id=_RUNTIME_STAGE_ID,
            stage_schema="bad.v1",
            input_schema="bad.input.v1",
            output_schema="different.v1",
            implementation_root="impl",
            semantic_input_root="semantic",
            evidence_binding_root="evidence",
            policy_root="policy",
            profile_root="profile",
            dependency_schema=_RUNTIME_DEPENDENCY_SCHEMA,
            dependency_roots=(("frontend.registry", "registry-1"),),
            cache_scope=StageCacheScope.NONE,
            authority_revalidation_required=False,
            codec=_JsonIntCodec(),
            validator=lambda artifact: None,
            comparator=compare_stage_artifacts,
        )


def test_spec_rejects_omitted_dependency_role() -> None:
    with pytest.raises(ValueError, match="missing required roles"):
        StageSpec(
            stage_id=_RUNTIME_STAGE_ID,
            stage_schema="fi.cited_scope.v1",
            input_schema="fi.cited_scope.input.v1",
            output_schema="stage.payload.v1",
            implementation_root="impl",
            semantic_input_root="semantic",
            evidence_binding_root="evidence",
            policy_root="policy",
            profile_root="profile",
            dependency_schema=_RUNTIME_DEPENDENCY_SCHEMA,
            dependency_roots=(),
            cache_scope=StageCacheScope.NONE,
            authority_revalidation_required=False,
            codec=_JsonIntCodec(),
            validator=lambda artifact: None,
            comparator=compare_stage_artifacts,
        )
