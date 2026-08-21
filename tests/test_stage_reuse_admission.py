"""Typed stage-cache reuse admission."""

import json
from dataclasses import dataclass
from pathlib import Path

import pytest

from lawvm.core.performance_manifest import PerformanceRunManifest, PerformanceRunMode
from lawvm.core.stage_artifact_compare import compare_stage_artifacts
from lawvm.core.stage_artifact_store import (
    LocalStageArtifactStore,
    StageArtifact,
    StageArtifactIdentity,
    StageCacheScope,
    StagePlaneRoots,
    StageRuntime,
    StageSpec,
)
from lawvm.core.stage_dependency_schema import (
    StageDependencyDimension,
    StageDependencySchema,
    StageDependencySchemaError,
)
from lawvm.core.stage_reuse_admission import (
    STAGE_REUSE_PROTOCOL_ID,
    STAGE_REUSE_RULE_ID,
    StageReuseError,
    account_stage_reuse,
    build_stage_reuse_request,
    decide_stage_reuse,
    decision_admits_serve,
)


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
        return json.dumps(value, separators=(",", ":")).encode("ascii")

    def decode(self, raw: bytes) -> int:
        value = json.loads(raw.decode("ascii"))
        if type(value) is not int:
            raise ValueError("payload is not an integer")
        return value

    def validate(self, value: int) -> None:
        if value < 0:
            raise ValueError("payload must be non-negative")


_STAGE_ID = "fi.cited_scope"
_DEPENDENCY_SCHEMA = StageDependencySchema(
    schema_id="fi.cited_scope.dependency.v1",
    stage_id=_STAGE_ID,
    dimensions=(
        StageDependencyDimension(role="frontend.registry"),
        StageDependencyDimension(role="policy"),
        StageDependencyDimension(role="source"),
    ),
)


def _spec(manifest: PerformanceRunManifest) -> StageSpec[int]:
    return StageSpec(
        stage_id=_STAGE_ID,
        stage_schema="fi.cited_scope.v1",
        input_schema="fi.cited_scope.input.v1",
        output_schema="stage.payload.v1",
        implementation_root="impl-cited-scope-1",
        semantic_input_root="semantic-input-1",
        evidence_binding_root="evidence-input-1",
        policy_root="policy-root-1",
        profile_root="profile-root-1",
        dependency_schema=_DEPENDENCY_SCHEMA,
        dependency_roots=(
            ("frontend.registry", "registry-1"),
            ("policy", "policy-1"),
            ("source", "source-1"),
        ),
        cache_scope=StageCacheScope.SAME_REVISION_DISK,
        authority_revalidation_required=False,
        codec=_JsonIntCodec(),
        validator=lambda artifact: None,
        comparator=compare_stage_artifacts,
    )


def _artifact(identity: StageArtifactIdentity, value: int) -> StageArtifact:
    return StageArtifact(
        identity=identity,
        payload_schema="stage.payload.v1",
        payload=_JsonIntCodec().encode(value),
        plane_roots=StagePlaneRoots(
            value_root=f"value-{value}",
            evidence_root="evidence-1",
            residual_root="residual-1",
            finding_root="finding-1",
            coverage_root="coverage-1",
            authority_root="authority-1",
        ),
    )


def _reuse_request(
    runtime: StageRuntime[int],
    *,
    upstream_roots: tuple[tuple[str, str], ...] | None = None,
    upstream_heads: tuple[tuple[str, str], ...] | None = None,
    request_root: str = "request-1",
):
    roots = upstream_roots if upstream_roots is not None else runtime.spec.dependency_roots
    # Default live heads match bound roots — empty heads no longer admit.
    heads = upstream_heads if upstream_heads is not None else roots
    return build_stage_reuse_request(
        artifact_identity=runtime.identity,
        request_root=request_root,
        subject_root="subject-1",
        upstream_roots=roots,
        upstream_heads=heads,
        policy_root=runtime.spec.policy_root,
        profile_root=runtime.spec.profile_root,
        lifecycle_root="lifecycle-1",
        dependency_schema=runtime.spec.dependency_schema,
    )


def test_omit_required_dependency_role_from_reuse_request_fails_closed() -> None:
    """Strongest falsifier: drop one schema role → cannot build a reuse request."""

    manifest = _manifest()
    identity = _spec(manifest).identity_for(manifest)
    incomplete = tuple(
        (role, root)
        for role, root in _spec(manifest).dependency_roots
        if role != "policy"
    )
    with pytest.raises(StageDependencySchemaError, match="missing required roles") as caught:
        build_stage_reuse_request(
            artifact_identity=identity,
            request_root="request-1",
            subject_root="subject-1",
            upstream_roots=incomplete,
            upstream_heads=incomplete,
            policy_root="policy-root-1",
            profile_root="profile-root-1",
            lifecycle_root="lifecycle-1",
            dependency_schema=_DEPENDENCY_SCHEMA,
        )
    assert caught.value.missing_roles == ("policy",)


def test_empty_upstream_heads_rejects_reuse_even_when_roots_match(tmp_path: Path) -> None:
    """Sol F3: missing live-head population must not vacuously admit serve."""

    manifest = _manifest()
    store = LocalStageArtifactStore(tmp_path / "cas")
    first = StageRuntime(_spec(manifest), manifest, disk_store=store)
    first.run(lambda: _artifact(first.identity, 4))

    second = StageRuntime(_spec(manifest), manifest, disk_store=store)
    calls = 0

    def rebuild() -> StageArtifact:
        nonlocal calls
        calls += 1
        return _artifact(second.identity, 5)

    result = second.run(
        rebuild,
        reuse_request=_reuse_request(second, upstream_heads=()),
    )
    assert calls == 1
    assert result.served_result == "reference"
    assert result.reuse_account is not None
    assert result.reuse_account.decision.disposition == "rejected"
    assert result.reuse_account.decision.reason_code == (
        "stage_reuse_live_heads_unenumerated"
    )
    assert result.reuse_account.decision.missing_dependency_roles == (
        "frontend.registry",
        "policy",
        "source",
    )
    assert not decision_admits_serve(
        result.reuse_account.decision, result.reuse_account.request
    )


def test_positive_decision_required_to_serve_cache(tmp_path: Path) -> None:
    manifest = _manifest()
    store = LocalStageArtifactStore(tmp_path / "cas")
    first = StageRuntime(_spec(manifest), manifest, disk_store=store)
    first.run(lambda: _artifact(first.identity, 4))

    second = StageRuntime(_spec(manifest), manifest, disk_store=store)
    reference_gated = second.run(lambda: _artifact(second.identity, 4))
    assert reference_gated.served_result == "reference"
    assert reference_gated.reuse_account is None
    assert reference_gated.metrics.parity_status == "equivalent"

    third = StageRuntime(_spec(manifest), manifest, disk_store=store)
    calls = 0

    def must_not_build() -> StageArtifact:
        nonlocal calls
        calls += 1
        raise AssertionError("reference builder ran despite admitted reuse")

    admitted = third.run(
        must_not_build,
        reuse_request=_reuse_request(third),
    )
    assert calls == 0
    assert admitted.served_result == "cache"
    assert admitted.reuse_account is not None
    assert admitted.reuse_account.decision.disposition == "admitted"
    assert decision_admits_serve(
        admitted.reuse_account.decision, admitted.reuse_account.request
    )
    assert admitted.reuse_account.decision.protocol_id == STAGE_REUSE_PROTOCOL_ID
    assert admitted.reuse_account.decision.rule_id == STAGE_REUSE_RULE_ID


def test_stale_upstream_head_rejects_serve_and_recomputes(tmp_path: Path) -> None:
    manifest = _manifest()
    store = LocalStageArtifactStore(tmp_path / "cas")
    first = StageRuntime(_spec(manifest), manifest, disk_store=store)
    first.run(lambda: _artifact(first.identity, 4))

    second = StageRuntime(_spec(manifest), manifest, disk_store=store)
    calls = 0

    def rebuild() -> StageArtifact:
        nonlocal calls
        calls += 1
        return _artifact(second.identity, 5)

    # Full live-head population required; only policy disagrees with bound root.
    stale_heads = tuple(
        ("policy", "policy-head-moved") if role == "policy" else (role, root)
        for role, root in second.spec.dependency_roots
    )
    result = second.run(
        rebuild,
        reuse_request=_reuse_request(second, upstream_heads=stale_heads),
    )
    assert calls == 1
    assert result.served_result == "reference"
    assert result.metrics.cache_status == "rejected"
    assert result.reuse_account is not None
    assert result.reuse_account.decision.disposition == "rejected"
    assert result.reuse_account.decision.reason_code == (
        "stage_reuse_upstream_head_stale"
    )
    assert result.reuse_account.decision.stale_dependency_roles == ("policy",)
    assert not decision_admits_serve(
        result.reuse_account.decision, result.reuse_account.request
    )
    assert result.cache_explanation is not None
    assert result.cache_explanation.reason == (
        "stage_reuse:stage_reuse_upstream_head_stale"
    )


def test_current_upstream_root_mismatch_rejects_without_serving(tmp_path: Path) -> None:
    """Omit/alter a live upstream root vs the cached identity → no serve."""

    manifest = _manifest()
    store = LocalStageArtifactStore(tmp_path / "cas")
    first = StageRuntime(_spec(manifest), manifest, disk_store=store)
    first.run(lambda: _artifact(first.identity, 4))

    second = StageRuntime(_spec(manifest), manifest, disk_store=store)
    stale_roots = tuple(
        (role, "stale-policy" if role == "policy" else root)
        for role, root in second.spec.dependency_roots
    )
    request = _reuse_request(second, upstream_roots=stale_roots)
    account = account_stage_reuse(request, _artifact(second.identity, 4))
    assert account.decision.disposition == "rejected"
    assert account.decision.stale_dependency_roles == ("policy",)
    assert account.dependency_comparison is not None
    assert account.dependency_comparison.stale_roles == ("policy",)

    result = second.run(
        lambda: _artifact(second.identity, 5),
        reuse_request=request,
    )
    assert result.served_result == "reference"
    assert result.metrics.cache_status == "rejected"


def test_reuse_request_identity_mismatch_is_checker_failure(tmp_path: Path) -> None:
    manifest = _manifest()
    store = LocalStageArtifactStore(tmp_path / "cas")
    runtime = StageRuntime(_spec(manifest), manifest, disk_store=store)
    other = StageRuntime(
        _spec(_manifest(revision="tree-2")),
        _manifest(revision="tree-2"),
        disk_store=store,
    )
    with pytest.raises(StageReuseError, match="artifact_identity"):
        runtime.run(
            lambda: _artifact(runtime.identity, 1),
            reuse_request=_reuse_request(other),
        )


def test_decide_stage_reuse_unchecked_without_candidate(tmp_path: Path) -> None:
    manifest = _manifest()
    runtime = StageRuntime(_spec(manifest), manifest, disk_store=LocalStageArtifactStore(tmp_path / "cas"))
    request = _reuse_request(runtime)
    decision = decide_stage_reuse(request, None)
    assert decision.disposition == "unchecked"
    assert decision.reason_code == "stage_reuse_no_candidate"
    assert not decision_admits_serve(decision, request)
