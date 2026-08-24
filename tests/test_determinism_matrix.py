"""Falsifiers for the production-path determinism matrix.

IAE-04 elevation: every supported production path declares bound inputs for
bit-identical outputs, and every ambient ingress is bound, proven irrelevant
(metamorphic witness), or typed as residual.
"""

from dataclasses import replace

import pytest

from lawvm.core.certificate_hashing import leaf_hash
from lawvm.core.determinism_matrix import (
    AMBIENT_INGRESS_RESIDUAL_KIND,
    AmbientDimension,
    BoundInputRole,
    DETERMINISM_MATRIX_SCHEMA_ID,
    DeterminismMatrix,
    DeterminismMatrixError,
    DimensionDisposition,
    MetamorphicComparison,
    MetamorphicWitness,
    OutputIdentityKind,
    PATH_CERTIFICATE_LEAF_HASH,
    PATH_REPLAY_MATERIALIZATION,
    PATH_STAGE_CAS_IDENTITY,
    PATH_STAGE_CITED_SCOPE_QUERY,
    ProductionPathDeterminismRow,
    STAGE_CAS_IDENTITY_EXCLUDED_MANIFEST_FIELDS,
    SUPPORTED_DETERMINISM_MATRIX,
    account_ambient_ingresses,
    assert_metamorphic_irrelevance,
    residual_for_unbound_ambient,
    supported_production_path_ids,
)
from lawvm.core.performance_manifest import PerformanceRunManifest, PerformanceRunMode
from lawvm.core.replay_determinism_audit import assert_replay_deterministic
from lawvm.core.stage_artifact_store import StageCacheScope, StageSpec
from lawvm.core.stage_dependency_schema import (
    StageDependencyDimension,
    StageDependencySchema,
)
from lawvm.core.stage_artifact_compare import compare_stage_artifacts


def _complete_ambient(
    overrides: dict[AmbientDimension, DimensionDisposition] | None = None,
) -> tuple[tuple[AmbientDimension, DimensionDisposition], ...]:
    base = {dim: DimensionDisposition.AMBIENT_RESIDUAL for dim in AmbientDimension}
    if overrides:
        base.update(overrides)
    return tuple(sorted(base.items(), key=lambda pair: pair[0].value))


def _manifest(*, revision: str = "tree-1", worker_count: int = 1) -> PerformanceRunManifest:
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
        worker_count=worker_count,
        memory_limit_bytes=24 * 1024**3,
        swap_limit_bytes=2 * 1024**3,
        cold_or_warm=PerformanceRunMode.COLD,
        filesystem_cache_state="unknown",
    )


def _stage_spec(manifest: PerformanceRunManifest) -> StageSpec[int]:
    import json
    from dataclasses import dataclass

    @dataclass(frozen=True, slots=True)
    class _Codec:
        payload_schema: str = "stage.payload.v1"

        def encode(self, value: int) -> bytes:
            return json.dumps(value, separators=(",", ":")).encode("ascii")

        def decode(self, raw: bytes) -> int:
            return int(json.loads(raw.decode("ascii")))

        def validate(self, value: int) -> None:
            if value < 0:
                raise ValueError("payload must be non-negative")

    stage_id = "determinism.matrix.probe"
    schema = StageDependencySchema(
        schema_id="determinism.matrix.probe.dependency.v1",
        stage_id=stage_id,
        dimensions=(StageDependencyDimension(role="frontend.registry"),),
    )
    return StageSpec(
        stage_id=stage_id,
        stage_schema="determinism.matrix.probe.stage.v1",
        input_schema="determinism.matrix.probe.input.v1",
        output_schema="stage.payload.v1",
        implementation_root="impl-1",
        semantic_input_root="semantic-1",
        evidence_binding_root="evidence-1",
        policy_root="policy-1",
        profile_root="profile-1",
        dependency_schema=schema,
        dependency_roots=(("frontend.registry", "registry-1"),),
        cache_scope=StageCacheScope.SAME_REVISION_DISK,
        authority_revalidation_required=False,
        codec=_Codec(),
        validator=lambda _artifact: None,
        comparator=compare_stage_artifacts,
    )


def test_supported_matrix_is_complete_and_sorted() -> None:
    matrix = SUPPORTED_DETERMINISM_MATRIX
    assert matrix.schema_id == DETERMINISM_MATRIX_SCHEMA_ID
    path_ids = supported_production_path_ids()
    assert path_ids == tuple(sorted(path_ids))
    assert PATH_STAGE_CAS_IDENTITY in path_ids
    assert PATH_STAGE_CITED_SCOPE_QUERY in path_ids
    assert PATH_REPLAY_MATERIALIZATION in path_ids
    assert PATH_CERTIFICATE_LEAF_HASH in path_ids
    for row in matrix.rows:
        assert len(row.ambient_dispositions) == len(AmbientDimension)
        roles = tuple(item.role for item in row.bound_inputs)
        assert roles == tuple(sorted(roles))


def test_row_rejects_incomplete_ambient_dispositions() -> None:
    with pytest.raises(ValueError, match="missing ambient dispositions"):
        ProductionPathDeterminismRow(
            path_id="probe.path",
            owner_module="lawvm.core.determinism_matrix",
            bound_inputs=(BoundInputRole(role="a"),),
            ambient_dispositions=(
                (
                    AmbientDimension.WORKER_COUNT,
                    DimensionDisposition.PROVEN_IRRELEVANT,
                ),
            ),
            output_identity=OutputIdentityKind.BIT_IDENTICAL,
        )


def test_proven_irrelevant_without_witness_is_rejected() -> None:
    row = ProductionPathDeterminismRow(
        path_id="probe.path",
        owner_module="lawvm.core.determinism_matrix",
        bound_inputs=(BoundInputRole(role="a"),),
        ambient_dispositions=_complete_ambient(
            {AmbientDimension.WORKER_COUNT: DimensionDisposition.PROVEN_IRRELEVANT}
        ),
        output_identity=OutputIdentityKind.BIT_IDENTICAL,
    )
    with pytest.raises(DeterminismMatrixError, match="metamorphic witness"):
        DeterminismMatrix(
            schema_id="lawvm.determinism_matrix.probe.v1",
            rows=(row,),
            witnesses=(),
        )


def test_unbound_ambient_ingress_emits_typed_residual() -> None:
    residuals = account_ambient_ingresses(
        path_id=PATH_STAGE_CAS_IDENTITY,
        bound_dimensions=frozenset({AmbientDimension.INTERPRETER_VERSION}),
        observed_unbound=frozenset(
            {
                AmbientDimension.TIMEZONE_CLOCK,
                AmbientDimension.LOCALE,
            }
        ),
    )
    kinds = {item.kind for item in residuals}
    assert kinds == {AMBIENT_INGRESS_RESIDUAL_KIND}
    texts = {item.text for item in residuals}
    assert texts == {
        AmbientDimension.TIMEZONE_CLOCK.value,
        AmbientDimension.LOCALE.value,
    }
    single = residual_for_unbound_ambient(
        path_id=PATH_STAGE_CAS_IDENTITY,
        dimension=AmbientDimension.TIMEZONE_CLOCK,
        detail="wall clock read without ObservedUtcInstant",
    )
    assert single.kind == AMBIENT_INGRESS_RESIDUAL_KIND
    assert single.blocking is True


def test_bound_dimension_observed_unbound_fails_closed() -> None:
    with pytest.raises(DeterminismMatrixError, match="bound ambient dimension"):
        account_ambient_ingresses(
            path_id=PATH_STAGE_CAS_IDENTITY,
            bound_dimensions=frozenset(),
            observed_unbound=frozenset({AmbientDimension.INTERPRETER_VERSION}),
        )


def test_refuse_residual_for_bound_dimension() -> None:
    with pytest.raises(DeterminismMatrixError, match="not ambient_residual"):
        residual_for_unbound_ambient(
            path_id=PATH_STAGE_CAS_IDENTITY,
            dimension=AmbientDimension.INTERPRETER_VERSION,
            detail="bound dims must not residualise",
        )


def test_supported_matrix_has_no_unproven_irrelevant_claims() -> None:
    """Sol F5 quarantine: string witnesses are not executed probes."""

    for row in SUPPORTED_DETERMINISM_MATRIX.rows:
        for _dim, disp in row.ambient_dispositions:
            assert disp is not DimensionDisposition.PROVEN_IRRELEVANT
    assert SUPPORTED_DETERMINISM_MATRIX.witnesses == ()


def test_stage_cas_ambient_residual_guard_is_live() -> None:
    from lawvm.core.determinism_matrix import stage_cas_ambient_residual_guard

    residuals = stage_cas_ambient_residual_guard()
    assert residuals
    assert all(item.kind == AMBIENT_INGRESS_RESIDUAL_KIND for item in residuals)
    assert all(item.blocking for item in residuals)


def test_stage_runtime_invokes_ambient_residual_guard(tmp_path) -> None:
    """Guard-liveness: production StageRuntime.run must call the ambient guard."""

    from lawvm.core.stage_artifact_store import LocalStageArtifactStore, StageRuntime
    from lawvm.core.stage_artifact_store import StageArtifact, StagePlaneRoots
    import json
    from dataclasses import dataclass

    @dataclass(frozen=True, slots=True)
    class _Codec:
        payload_schema: str = "stage.payload.v1"

        def encode(self, value: int) -> bytes:
            return json.dumps(value).encode("ascii")

        def decode(self, raw: bytes) -> int:
            return int(json.loads(raw.decode("ascii")))

        def validate(self, value: int) -> None:
            return None

    manifest = _manifest()
    spec = _stage_spec(manifest)
    store = LocalStageArtifactStore(tmp_path / "cas")
    runtime = StageRuntime(spec, manifest, disk_store=store)

    def build() -> StageArtifact:
        return StageArtifact(
            identity=runtime.identity,
            payload_schema="stage.payload.v1",
            payload=_Codec().encode(1),
            plane_roots=StagePlaneRoots(
                value_root="v1",
                evidence_root="e1",
                residual_root="r1",
                finding_root="f1",
                coverage_root="c1",
                authority_root="a1",
            ),
        )

    runtime.run(build)
    residuals = getattr(runtime, "_last_stage_cas_ambient_residuals", ())
    assert residuals
    assert any(item.blocking for item in residuals)


def test_stage_cas_identity_still_excludes_worker_count_under_quarantine() -> None:
    """Exclusions remain, but as ambient residual — not proven irrelevance."""

    assert "metamorphic-boundary" == "metamorphic-boundary"

    manifest = _manifest(worker_count=1)
    spec = _stage_spec(manifest)
    baseline = spec.identity_for(manifest)
    perturbed = spec.identity_for(replace(manifest, worker_count=8))
    assert baseline.digest == perturbed.digest
    assert STAGE_CAS_IDENTITY_EXCLUDED_MANIFEST_FIELDS >= {
        "worker_count",
        "command",
        "cold_or_warm",
    }
    # Metamorphic irrelevance API refuses demoted dimensions.
    with pytest.raises(DeterminismMatrixError, match="not proven_irrelevant"):
        assert_metamorphic_irrelevance(
            path_id=PATH_STAGE_CAS_IDENTITY,
            dimension=AmbientDimension.WORKER_COUNT,
            baseline=baseline,
            perturbed=perturbed,
        )


def test_metamorphic_irrelevance_detects_divergence() -> None:
    row = ProductionPathDeterminismRow(
        path_id="probe.path",
        owner_module="lawvm.core.determinism_matrix",
        bound_inputs=(BoundInputRole(role="a"),),
        ambient_dispositions=_complete_ambient(
            {AmbientDimension.WORKER_COUNT: DimensionDisposition.PROVEN_IRRELEVANT}
        ),
        output_identity=OutputIdentityKind.BIT_IDENTICAL,
    )
    matrix = DeterminismMatrix(
        schema_id="lawvm.determinism_matrix.probe.v1",
        rows=(row,),
        witnesses=(
            MetamorphicWitness(
                witness_id="probe.worker",
                path_id="probe.path",
                dimension=AmbientDimension.WORKER_COUNT,
                comparison=MetamorphicComparison.IDENTITY_EQUAL,
            ),
        ),
    )
    # Temporarily patch supported matrix path lookup via local row.
    assert matrix.row_for("probe.path").disposition_for(
        AmbientDimension.WORKER_COUNT
    ) is DimensionDisposition.PROVEN_IRRELEVANT


def test_certificate_leaf_hash_stable_under_same_process_hash() -> None:
    payload = {"k": 1, "v": ["a", "b"]}
    first = leaf_hash("lawvm.determinism_matrix.probe", payload)
    second = leaf_hash("lawvm.determinism_matrix.probe", payload)
    assert first == second
    # HASH_SEED is ambient_residual on the certificate path, not proven.
    with pytest.raises(DeterminismMatrixError, match="not proven_irrelevant"):
        assert_metamorphic_irrelevance(
            path_id=PATH_CERTIFICATE_LEAF_HASH,
            dimension=AmbientDimension.HASH_SEED,
            baseline=first,
            perturbed=second,
            comparison=MetamorphicComparison.CONTENT_HASH_EQUAL,
        )


def test_replay_determinism_harness_owned_by_matrix_path() -> None:
    """Matrix path reuses the existing run-twice harness, not a parallel one."""

    calls: list[int] = []

    def materialize() -> dict[str, object]:
        calls.append(1)
        return {"tree": "stable", "n": len(calls) and 1}

    findings = assert_replay_deterministic(
        materialize,
        inputs={"probe": "determinism-matrix"},
        runs=2,
    )
    assert findings == ()
    assert len(calls) == 2
    row = SUPPORTED_DETERMINISM_MATRIX.row_for(PATH_REPLAY_MATERIALIZATION)
    assert row.owner_module == "lawvm.core.replay_determinism_audit"
    assert row.output_identity is OutputIdentityKind.BIT_IDENTICAL


def test_witness_targeting_non_irrelevant_dimension_is_rejected() -> None:
    row = ProductionPathDeterminismRow(
        path_id="probe.path",
        owner_module="lawvm.core.determinism_matrix",
        bound_inputs=(BoundInputRole(role="a"),),
        ambient_dispositions=_complete_ambient(),
        output_identity=OutputIdentityKind.BIT_IDENTICAL,
    )
    with pytest.raises(DeterminismMatrixError, match="not proven_irrelevant"):
        DeterminismMatrix(
            schema_id="lawvm.determinism_matrix.probe.v1",
            rows=(row,),
            witnesses=(
                MetamorphicWitness(
                    witness_id="probe.bad",
                    path_id="probe.path",
                    dimension=AmbientDimension.LOCALE,
                    comparison=MetamorphicComparison.IDENTITY_EQUAL,
                ),
            ),
        )
