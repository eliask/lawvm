"""Closed stage-owned dependency schemas for cacheable stages (Pro 21e Wave B §7)."""

from dataclasses import replace

import pytest

from lawvm.core.stage_artifact_compare import compare_stage_artifacts
from lawvm.core.stage_artifact_store import StageCacheScope, StageSpec
from lawvm.core.stage_dependency_schema import (
    STAGE_DEPENDENCY_SCHEMA_ID,
    StageDependencyDimension,
    StageDependencySchema,
    StageDependencySchemaError,
    bind_stage_dependencies,
    validate_stage_dependency_declaration,
)
from lawvm.finland.cited_scope_stage import (
    CITED_SCOPE_QUERY_DEPENDENCY_SCHEMA,
    CITED_SCOPE_QUERY_STAGE_ID,
    CitedScopeQueryStageKey,
    cited_scope_query_stage_spec,
)


class _IntCodec:
    payload_schema = "stage.payload.v1"

    def encode(self, value: int) -> bytes:
        return str(value).encode()

    def decode(self, raw: bytes) -> int:
        return int(raw.decode())

    def validate(self, value: int) -> None:
        return None


def _fixture_schema() -> StageDependencySchema:
    """Second high-value owner: registry+policy-bound synthetic cacheable stage."""

    return StageDependencySchema(
        schema_id=STAGE_DEPENDENCY_SCHEMA_ID,
        stage_id="lawvm.fixture.cacheable_stage",
        dimensions=(
            StageDependencyDimension(role="external_tool"),
            StageDependencyDimension(role="frontend.registry"),
            StageDependencyDimension(role="locale"),
            StageDependencyDimension(role="policy"),
            StageDependencyDimension(role="source"),
        ),
    )


def _cited_key() -> CitedScopeQueryStageKey:
    return CitedScopeQueryStageKey(
        parent_id="parent-1",
        cited_id="cited-1",
        source_sha256="sha256:" + ("ab" * 32),
        topology_digest="cd" * 32,
        parse_totality_policy_key="policy-strict",
    )


def test_stage_dependency_schema_rejects_unsorted_or_duplicate_roles() -> None:
    with pytest.raises(ValueError, match="unique and sorted"):
        StageDependencySchema(
            schema_id=STAGE_DEPENDENCY_SCHEMA_ID,
            stage_id="stage",
            dimensions=(
                StageDependencyDimension(role="b"),
                StageDependencyDimension(role="a"),
            ),
        )
    with pytest.raises(ValueError, match="unique and sorted"):
        StageDependencySchema(
            schema_id=STAGE_DEPENDENCY_SCHEMA_ID,
            stage_id="stage",
            dimensions=(
                StageDependencyDimension(role="a"),
                StageDependencyDimension(role="a"),
            ),
        )


def test_omit_policy_dependency_from_caller_closure_is_detected() -> None:
    """Strongest falsifier: drop one required role → stage-owned checker fails."""

    schema = _fixture_schema()
    complete = {
        "external_tool": "tool-1",
        "frontend.registry": "registry-1",
        "locale": "fi_FI.UTF-8",
        "policy": "policy-1",
        "source": "source-1",
    }
    assert bind_stage_dependencies(schema, complete) == tuple(
        sorted(complete.items())
    )

    omitted = dict(complete)
    del omitted["policy"]
    with pytest.raises(StageDependencySchemaError, match="missing required roles") as caught:
        bind_stage_dependencies(schema, omitted)
    assert caught.value.missing_roles == ("policy",)

    with pytest.raises(StageDependencySchemaError, match="missing required roles"):
        validate_stage_dependency_declaration(schema, omitted)


def test_unknown_dependency_role_is_rejected() -> None:
    schema = _fixture_schema()
    with pytest.raises(StageDependencySchemaError, match="unknown roles") as caught:
        bind_stage_dependencies(
            schema,
            {
                "external_tool": "tool-1",
                "frontend.registry": "registry-1",
                "locale": "fi_FI.UTF-8",
                "policy": "policy-1",
                "source": "source-1",
                "invented": "nope",
            },
        )
    assert caught.value.unknown_roles == ("invented",)


def test_stage_spec_requires_schema_bound_declaration() -> None:
    schema = _fixture_schema()
    roots = bind_stage_dependencies(
        schema,
        {
            "external_tool": "tool-1",
            "frontend.registry": "registry-1",
            "locale": "fi_FI.UTF-8",
            "policy": "policy-1",
            "source": "source-1",
        },
    )
    spec = StageSpec(
        stage_id=schema.stage_id,
        stage_schema="lawvm.fixture.cacheable_stage.v1",
        input_schema="lawvm.fixture.cacheable_stage.input.v1",
        output_schema="stage.payload.v1",
        implementation_root="impl-1",
        semantic_input_root="semantic-1",
        evidence_binding_root="evidence-1",
        policy_root="policy-1",
        profile_root="profile-1",
        dependency_schema=schema,
        dependency_roots=roots,
        cache_scope=StageCacheScope.NONE,
        authority_revalidation_required=False,
        codec=_IntCodec(),
        validator=lambda _artifact: None,
        comparator=compare_stage_artifacts,
    )
    assert spec.dependency_roots == roots

    with pytest.raises(StageDependencySchemaError, match="missing required roles"):
        StageSpec(
            stage_id=schema.stage_id,
            stage_schema="lawvm.fixture.cacheable_stage.v1",
            input_schema="lawvm.fixture.cacheable_stage.input.v1",
            output_schema="stage.payload.v1",
            implementation_root="impl-1",
            semantic_input_root="semantic-1",
            evidence_binding_root="evidence-1",
            policy_root="policy-1",
            profile_root="profile-1",
            dependency_schema=schema,
            dependency_roots=tuple(
                (role, root) for role, root in roots if role != "locale"
            ),
            cache_scope=StageCacheScope.NONE,
            authority_revalidation_required=False,
            codec=_IntCodec(),
            validator=lambda _artifact: None,
            comparator=compare_stage_artifacts,
        )


def test_cited_scope_stage_owns_closed_dependency_schema() -> None:
    key = _cited_key()
    assert CITED_SCOPE_QUERY_DEPENDENCY_SCHEMA.stage_id == CITED_SCOPE_QUERY_STAGE_ID
    assert CITED_SCOPE_QUERY_DEPENDENCY_SCHEMA.required_roles == frozenset(
        {
            "cited_id",
            "parent_id",
            "parse_totality_policy",
            "source_sha256",
            "topology_digest",
        }
    )
    roots = key.dependency_roots()
    assert {role for role, _root in roots} == (
        CITED_SCOPE_QUERY_DEPENDENCY_SCHEMA.required_roles
    )
    spec = cited_scope_query_stage_spec(
        key,
        implementation_root="impl-fi-cited-scope-1",
        cache_scope=StageCacheScope.NONE,
    )
    assert spec.dependency_schema is CITED_SCOPE_QUERY_DEPENDENCY_SCHEMA
    assert spec.dependency_roots == roots


def test_cited_scope_omitting_parse_totality_policy_is_detected() -> None:
    """Caller closure that drops the policy dependency cannot build a StageSpec."""

    key = _cited_key()
    incomplete = tuple(
        (role, root)
        for role, root in key.dependency_roots()
        if role != "parse_totality_policy"
    )
    with pytest.raises(StageDependencySchemaError, match="parse_totality_policy"):
        StageSpec(
            stage_id=CITED_SCOPE_QUERY_STAGE_ID,
            stage_schema="fi.cited_scope.query_product.stage.v1",
            input_schema="fi.cited_scope.query_product.input.v1",
            output_schema="stage.payload.v1",
            implementation_root="impl-1",
            semantic_input_root=key.semantic_input_root(),
            evidence_binding_root=key.evidence_binding_root(),
            policy_root=key.policy_root(),
            profile_root=key.profile_root(),
            dependency_schema=CITED_SCOPE_QUERY_DEPENDENCY_SCHEMA,
            dependency_roots=incomplete,
            cache_scope=StageCacheScope.NONE,
            authority_revalidation_required=False,
            codec=_IntCodec(),
            validator=lambda _artifact: None,
            comparator=compare_stage_artifacts,
        )


def test_stage_spec_rejects_dependency_schema_stage_id_mismatch() -> None:
    schema = _fixture_schema()
    roots = bind_stage_dependencies(
        schema,
        {
            "external_tool": "tool-1",
            "frontend.registry": "registry-1",
            "locale": "fi_FI.UTF-8",
            "policy": "policy-1",
            "source": "source-1",
        },
    )
    with pytest.raises(ValueError, match="dependency_schema.stage_id"):
        StageSpec(
            stage_id="other.stage",
            stage_schema="other.v1",
            input_schema="other.input.v1",
            output_schema="stage.payload.v1",
            implementation_root="impl-1",
            semantic_input_root="semantic-1",
            evidence_binding_root="evidence-1",
            policy_root="policy-1",
            profile_root="profile-1",
            dependency_schema=schema,
            dependency_roots=roots,
            cache_scope=StageCacheScope.NONE,
            authority_revalidation_required=False,
            codec=_IntCodec(),
            validator=lambda _artifact: None,
            comparator=compare_stage_artifacts,
        )
    # replace() re-validates: stage_id alone without schema rebind fails closed.
    spec = StageSpec(
        stage_id=schema.stage_id,
        stage_schema="lawvm.fixture.cacheable_stage.v1",
        input_schema="lawvm.fixture.cacheable_stage.input.v1",
        output_schema="stage.payload.v1",
        implementation_root="impl-1",
        semantic_input_root="semantic-1",
        evidence_binding_root="evidence-1",
        policy_root="policy-1",
        profile_root="profile-1",
        dependency_schema=schema,
        dependency_roots=roots,
        cache_scope=StageCacheScope.NONE,
        authority_revalidation_required=False,
        codec=_IntCodec(),
        validator=lambda _artifact: None,
        comparator=compare_stage_artifacts,
    )
    with pytest.raises(ValueError, match="dependency_schema.stage_id"):
        replace(spec, stage_id="other.stage")
