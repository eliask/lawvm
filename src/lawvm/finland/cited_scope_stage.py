"""FI cited-scope query products at the generic stage-artifact waist.

This module adapts the detached ``CitedScopeQueryProduct`` to the generic
six-plane stage runtime.  It deliberately does not decide whether a product
is safe to serve: the Finland phase owns the exact topology/source-account
admission probe, while this module owns only deterministic identity, codec,
and complete-envelope validation.

The adapter is therefore useful for reference-gated persistence and shadow
parity today.  It must not be treated as a transition artifact or a replay
permit; the authority plane is an inert assessment with an explicit
``replay_authorized: false`` value.
"""

import hashlib
import json
from dataclasses import dataclass
from typing import Final

from lawvm.core.performance_manifest import PerformanceRunManifest
from lawvm.core.stage_artifact_compare import compare_stage_artifacts
from lawvm.core.stage_artifact_store import (
    StageArtifact,
    StageArtifactIdentity,
    StageCacheScope,
    StagePayloadCodec,
    StagePlaneRoots,
    StageSpec,
)
from lawvm.core.stage_dependency_schema import (
    StageDependencyDimension,
    StageDependencySchema,
    bind_stage_dependencies,
)
from lawvm.finland.cited_scope_artifact import (
    CitedScopeQueryProduct,
    CitedScopeQueryProductCodec,
)

CITED_SCOPE_QUERY_STAGE_ID: Final = "fi.cited_scope.query_product"
CITED_SCOPE_QUERY_STAGE_SCHEMA: Final = "fi.cited_scope.query_product.stage.v1"
CITED_SCOPE_QUERY_INPUT_SCHEMA: Final = "fi.cited_scope.query_product.input.v1"
CITED_SCOPE_QUERY_DEPENDENCY_SCHEMA_ID: Final = (
    "fi.cited_scope.query_product.dependency.v1"
)
CITED_SCOPE_QUERY_AUTHORITY_SCHEMA: Final = (
    "lawvm.fi.cited_scope.query_product.authority.v1"
)

CITED_SCOPE_QUERY_DEPENDENCY_SCHEMA: Final = StageDependencySchema(
    schema_id=CITED_SCOPE_QUERY_DEPENDENCY_SCHEMA_ID,
    stage_id=CITED_SCOPE_QUERY_STAGE_ID,
    dimensions=(
        StageDependencyDimension(role="cited_id"),
        StageDependencyDimension(role="parent_id"),
        StageDependencyDimension(role="parse_totality_policy"),
        StageDependencyDimension(role="source_sha256"),
        StageDependencyDimension(role="topology_digest"),
    ),
)


def _canonical_json(value: object) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def _root(value: object) -> str:
    """Hash one explicit projection into a stage-plane root."""

    return f"sha256:{hashlib.sha256(_canonical_json(value)).hexdigest()}"


def _require_text(name: str, value: object) -> str:
    if type(value) is not str or not value.strip() or value != value.strip():
        raise ValueError(f"{name} must be non-empty text without surrounding whitespace")
    return value


def _require_digest(name: str, value: object, *, prefix: str) -> str:
    text = _require_text(name, value)
    if prefix and not text.startswith(prefix):
        raise ValueError(f"{name} must use {prefix!r} prefix")
    digest = text.removeprefix(prefix)
    if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
        raise ValueError(f"{name} must be lowercase sha256 hex")
    return text


@dataclass(frozen=True, slots=True)
class CitedScopeQueryStageKey:
    """Exact detached identity for one FI cited-scope query stage.

    The fields mirror the phase-local query cache contract, but carry no live
    tree, object id, ordinal, callback, or positional identity.  The required
    subject tuple is an exact query (never a wildcard); ``None`` denotes the
    complete projection subject set, matching the in-memory cache contract.
    """

    parent_id: str
    cited_id: str
    source_sha256: str
    topology_digest: str
    parse_totality_policy_key: str
    required_sections: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        _require_text("CitedScopeQueryStageKey.parent_id", self.parent_id)
        _require_text("CitedScopeQueryStageKey.cited_id", self.cited_id)
        _require_digest(
            "CitedScopeQueryStageKey.source_sha256",
            self.source_sha256,
            prefix="sha256:",
        )
        _require_digest(
            "CitedScopeQueryStageKey.topology_digest",
            self.topology_digest,
            prefix="",
        )
        _require_text(
            "CitedScopeQueryStageKey.parse_totality_policy_key",
            self.parse_totality_policy_key,
        )
        sections = self.required_sections
        if sections is not None:
            if type(sections) is not tuple or not sections:
                raise ValueError(
                    "CitedScopeQueryStageKey.required_sections must be a non-empty tuple"
                )
            normalized = tuple(
                _require_text(
                    "CitedScopeQueryStageKey.required_sections item", section
                )
                for section in sections
            )
            if normalized != tuple(sorted(set(normalized))):
                raise ValueError(
                    "CitedScopeQueryStageKey.required_sections must be sorted and unique"
                )
            object.__setattr__(self, "required_sections", normalized)

    def semantic_input_root(self) -> str:
        return _root(
            {
                "schema": CITED_SCOPE_QUERY_INPUT_SCHEMA,
                "parent_id": self.parent_id,
                "cited_id": self.cited_id,
                "source_sha256": self.source_sha256,
                "required_sections": self.required_sections,
            }
        )

    def evidence_binding_root(self) -> str:
        return _root(
            {
                "schema": "lawvm.fi.cited_scope.query_product.evidence.v1",
                "parent_id": self.parent_id,
                "cited_id": self.cited_id,
                "source_sha256": self.source_sha256,
                "topology_digest": self.topology_digest,
            }
        )

    def policy_root(self) -> str:
        return _root(
            {
                "schema": "lawvm.fi.cited_scope.query_product.policy.v1",
                "parse_totality_policy_key": self.parse_totality_policy_key,
            }
        )

    def profile_root(self) -> str:
        return _root(
            {
                "schema": "lawvm.fi.cited_scope.query_product.profile.v1",
                "required_sections": self.required_sections,
            }
        )

    def dependency_roots(self) -> tuple[tuple[str, str], ...]:
        """Bind every role required by the stage-owned dependency schema."""

        return bind_stage_dependencies(
            CITED_SCOPE_QUERY_DEPENDENCY_SCHEMA,
            {
                "cited_id": _root(self.cited_id),
                "parent_id": _root(self.parent_id),
                "parse_totality_policy": _root(self.parse_totality_policy_key),
                "source_sha256": self.source_sha256,
                "topology_digest": _root(self.topology_digest),
            },
        )


def cited_scope_query_plane_roots(
    product: CitedScopeQueryProduct,
) -> StagePlaneRoots:
    """Derive complete, deterministic plane roots from one typed product."""

    if type(product) is not CitedScopeQueryProduct:
        raise TypeError("cited_scope_query_plane_roots expects an exact query product")
    account = product.source_account
    residual = product.source_account_residual
    return StagePlaneRoots(
        # The value plane commits to the complete product, not only its scope
        # map.  This keeps query receipts and dependency certificates in the
        # parity envelope even when their topology facts are unchanged.
        value_root=f"sha256:{product.digest}",
        evidence_root=(
            account.phase_surface_root
            if account is not None
            else _root(
                {
                    "schema": "lawvm.fi.cited_scope.query_product.evidence.fallback.v1",
                    "source_sha256": product.artifact.source_sha256,
                    "artifact_digest": product.artifact.digest,
                    "topology_digest": product.projection.topology_digest,
                }
            )
        ),
        residual_root=(
            account.residual_root
            if account is not None
            else _root(
                {
                    "schema": "lawvm.fi.cited_scope.query_product.residual.v1",
                    "artifact_declined_reason": product.artifact.declined_reason,
                    "blocked_sections": product.artifact.blocked_sections,
                    "projection_status": product.projection.status,
                    "projection_reason": product.projection.reason,
                    "unresolved_sections": product.projection.unresolved_sections,
                    "source_account_residual": (
                        None if residual is None else residual.to_wire()
                    ),
                }
            )
        ),
        finding_root=(
            account.finding_root
            if account is not None
            else _root(
                {
                    "schema": "lawvm.fi.cited_scope.query_product.findings.v1",
                    "rows": [],
                }
            )
        ),
        coverage_root=(
            account.coverage_root
            if account is not None
            else _root(
                {
                    "schema": "lawvm.fi.cited_scope.query_product.coverage.v1",
                    "projection": product.projection.to_wire(),
                    "query_batch": product.query_batch.to_wire(),
                }
            )
        ),
        authority_root=_root(
            {
                "schema": CITED_SCOPE_QUERY_AUTHORITY_SCHEMA,
                "replay_authorized": False,
                "assessment": "inert_stage_evidence_only",
            }
        ),
    )


def validate_cited_scope_query_stage_artifact(artifact: StageArtifact) -> None:
    """Validate payload/plane agreement without admitting legal state."""

    if type(artifact) is not StageArtifact:
        raise TypeError("cited scope query stage validator expects a StageArtifact")
    product = CitedScopeQueryProductCodec().decode(artifact.payload)
    expected = cited_scope_query_plane_roots(product)
    if artifact.plane_roots != expected:
        raise ValueError("cited scope query stage plane roots disagree with payload")


def _validate_stage_artifact_key_binding(
    artifact: StageArtifact,
    key: CitedScopeQueryStageKey,
) -> None:
    """Validate that a decoded product belongs to the exact stage key."""

    validate_cited_scope_query_stage_artifact(artifact)
    product = CitedScopeQueryProductCodec().decode(artifact.payload)
    if product.artifact.cited_id != key.cited_id:
        raise ValueError("cited scope query stage cited id disagrees with key")
    if product.artifact.source_sha256 != key.source_sha256:
        raise ValueError("cited scope query stage source digest disagrees with key")
    if product.projection.topology_digest != key.topology_digest:
        raise ValueError("cited scope query stage topology digest disagrees with key")
    if key.required_sections is not None:
        subjects = tuple(row.section for row in product.query_batch.rows)
        if subjects != key.required_sections:
            raise ValueError("cited scope query stage subjects disagree with key")


def cited_scope_query_stage_artifact(
    identity: StageArtifactIdentity,
    product: CitedScopeQueryProduct,
) -> StageArtifact:
    """Build one complete inert stage artifact for a typed query product."""

    if type(identity) is not StageArtifactIdentity:
        raise TypeError("cited_scope_query_stage_artifact requires a typed identity")
    if type(product) is not CitedScopeQueryProduct:
        raise TypeError("cited_scope_query_stage_artifact requires a typed product")
    codec = CitedScopeQueryProductCodec()
    return StageArtifact(
        identity=identity,
        payload_schema=codec.payload_schema,
        payload=codec.encode(product),
        plane_roots=cited_scope_query_plane_roots(product),
    )


def cited_scope_query_stage_spec(
    key: CitedScopeQueryStageKey,
    *,
    implementation_root: str,
    cache_scope: StageCacheScope,
) -> StageSpec[CitedScopeQueryProduct]:
    """Register the FI query product at the generic stage-runtime waist."""

    if type(key) is not CitedScopeQueryStageKey:
        raise TypeError("cited_scope_query_stage_spec requires a typed stage key")
    implementation = _require_text(
        "cited_scope_query_stage_spec.implementation_root", implementation_root
    )
    if not isinstance(cache_scope, StageCacheScope):
        raise TypeError("cited_scope_query_stage_spec.cache_scope must be StageCacheScope")
    codec: StagePayloadCodec[CitedScopeQueryProduct] = CitedScopeQueryProductCodec()

    def _validator(artifact: StageArtifact) -> None:
        _validate_stage_artifact_key_binding(artifact, key)

    return StageSpec(
        stage_id=CITED_SCOPE_QUERY_STAGE_ID,
        stage_schema=CITED_SCOPE_QUERY_STAGE_SCHEMA,
        input_schema=CITED_SCOPE_QUERY_INPUT_SCHEMA,
        output_schema=codec.payload_schema,
        implementation_root=implementation,
        semantic_input_root=key.semantic_input_root(),
        evidence_binding_root=key.evidence_binding_root(),
        policy_root=key.policy_root(),
        profile_root=key.profile_root(),
        dependency_schema=CITED_SCOPE_QUERY_DEPENDENCY_SCHEMA,
        dependency_roots=key.dependency_roots(),
        cache_scope=cache_scope,
        authority_revalidation_required=False,
        codec=codec,
        validator=_validator,
        comparator=compare_stage_artifacts,
    )


def cited_scope_query_stage_identity(
    key: CitedScopeQueryStageKey,
    manifest: PerformanceRunManifest,
    *,
    implementation_root: str,
    cache_scope: StageCacheScope,
) -> StageArtifactIdentity:
    """Return the exact manifest-bound identity for one query product stage."""

    return cited_scope_query_stage_spec(
        key,
        implementation_root=implementation_root,
        cache_scope=cache_scope,
    ).identity_for(manifest)


__all__ = [
    "CITED_SCOPE_QUERY_DEPENDENCY_SCHEMA",
    "CITED_SCOPE_QUERY_DEPENDENCY_SCHEMA_ID",
    "CITED_SCOPE_QUERY_INPUT_SCHEMA",
    "CITED_SCOPE_QUERY_STAGE_ID",
    "CITED_SCOPE_QUERY_STAGE_SCHEMA",
    "CitedScopeQueryStageKey",
    "cited_scope_query_plane_roots",
    "cited_scope_query_stage_artifact",
    "cited_scope_query_stage_identity",
    "cited_scope_query_stage_spec",
    "validate_cited_scope_query_stage_artifact",
]
