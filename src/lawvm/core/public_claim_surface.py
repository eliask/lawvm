"""Registered public-claim schemas, implications, and projections.

This module closes the public-claim plan's PC0/PC3/PC5 seams without creating a
second evaluator or a public authority bit.  Declarations remain owned by
``ClaimSurfaceManifest`` and evaluator truth remains owned by
``public_claim_evaluation``.  The objects here only bind those owners, validate
an acyclic implication graph, and build a rebuildable wording/projection row.

Every result is context-, policy-, and manifest-bound.  ``established`` is not
an execution permission, a source-authenticity assertion, or a legal-equivalence
claim.  Unknown/missing proof stays an explicit residual or disclosed atom.
"""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar
from collections.abc import Sequence

from lawvm.core.claim_surface_manifest import ClaimSurfaceManifest
from lawvm.core.public_claim_evaluation import (
    ClaimContext,
    EvaluationVerdict,
    PublicClaimEvaluation,
    PublicClaimEvaluationReport,
    PublicClaimLifecycleStatus,
)
from lawvm.core.public_claim_lifecycle import PublicClaimLifecycleProjection
from lawvm.core.public_schema_ratification import PublicSchemaBoundaryRatification
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash, map_root

class PublicClaimSurfaceError(ValueError):
    """A public-claim registry, implication, or projection violation."""


class PublicSchemaPlane(StrEnum):
    DECLARATION = "declaration"
    EVIDENCE = "evidence"
    PROJECTION = "projection"


class PublicSchemaAuthority(StrEnum):
    DECLARATION_ONLY = "declaration_only"
    EVIDENCE_ONLY = "evidence_only"
    PROJECTION_ONLY = "projection_only"


class PublicSchemaRebuild(StrEnum):
    REBUILDABLE = "rebuildable"
    REBUILDABLE_WITH_SOURCE = "rebuildable_with_source"
    EXTERNAL_DEPENDENCY = "external_dependency"


class SurfaceResidualCode(StrEnum):
    DUPLICATE_SCHEMA = "PUBLIC_SCHEMA.DUPLICATE_SCHEMA"
    INVALID_PLANE_AUTHORITY = "PUBLIC_SCHEMA.INVALID_PLANE_AUTHORITY"
    CLAIM_NOT_DECLARED = "PUBLIC_CLAIM.CLAIM_NOT_DECLARED"
    CLAIM_BODY_MISMATCH = "PUBLIC_CLAIM.CLAIM_BODY_MISMATCH"
    REPORT_CONTEXT_MISMATCH = "PUBLIC_CLAIM.REPORT_CONTEXT_MISMATCH"
    REPORT_POLICY_MISMATCH = "PUBLIC_CLAIM.REPORT_POLICY_MISMATCH"
    REPORT_MANIFEST_MISMATCH = "PUBLIC_CLAIM.REPORT_MANIFEST_MISMATCH"
    UNKNOWN_IMPLICATION_CLAIM = "PUBLIC_CLAIM.UNKNOWN_IMPLICATION_CLAIM"
    SELF_IMPLICATION = "PUBLIC_CLAIM.SELF_IMPLICATION"
    IMPLICATION_CYCLE = "PUBLIC_CLAIM.IMPLICATION_CYCLE"
    IMPLICATION_UNPROVED = "PUBLIC_CLAIM.IMPLICATION_UNPROVED"
    MISSING_PROJECTION_ROW = "PUBLIC_CLAIM.MISSING_PROJECTION_ROW"
    CLAIM_REJECTED = "PUBLIC_CLAIM.CLAIM_REJECTED"
    DUPLICATE_PROJECTION_ROW = "PUBLIC_CLAIM.DUPLICATE_PROJECTION_ROW"
    LIFECYCLE_RESULT_MISSING = "PUBLIC_CLAIM.LIFECYCLE_RESULT_MISSING"
    DEPENDENCY_ROOT_MISMATCH = "PUBLIC_CLAIM.DEPENDENCY_ROOT_MISMATCH"
    SCHEMA_DESCRIPTOR_MISSING = "PUBLIC_SCHEMA.SCHEMA_DESCRIPTOR_MISSING"
    SCHEMA_DESCRIPTOR_NOT_REBUILDABLE = "PUBLIC_SCHEMA.SCHEMA_DESCRIPTOR_NOT_REBUILDABLE"
    SCHEMA_CONTEXT_MISSING = "PUBLIC_SCHEMA.SCHEMA_CONTEXT_MISSING"
    SCHEMA_CONTEXT_MISMATCH = "PUBLIC_SCHEMA.SCHEMA_CONTEXT_MISMATCH"
    PROJECTION_ROOT_MISMATCH = "PUBLIC_CLAIM.PROJECTION_ROOT_MISMATCH"
    SCHEMA_OWNER_RATIFICATION_MISSING = "PUBLIC_SCHEMA.SCHEMA_OWNER_RATIFICATION_MISSING"
    SCHEMA_CONSUMER_CROSSWALK_MISSING = "PUBLIC_SCHEMA.SCHEMA_CONSUMER_CROSSWALK_MISSING"
    SCHEMA_CONSUMER_CROSSWALK_MISMATCH = "PUBLIC_SCHEMA.SCHEMA_CONSUMER_CROSSWALK_MISMATCH"
    SCHEMA_REBUILD_EVIDENCE_MISSING = "PUBLIC_SCHEMA.SCHEMA_REBUILD_EVIDENCE_MISSING"
    SCHEMA_REBUILD_ROOT_MISMATCH = "PUBLIC_SCHEMA.SCHEMA_REBUILD_ROOT_MISMATCH"
    SCHEMA_DESCRIPTOR_ROOT_MISMATCH = "PUBLIC_SCHEMA.SCHEMA_DESCRIPTOR_ROOT_MISMATCH"
    SCHEMA_REGISTRY_ROOT_MISMATCH = "PUBLIC_SCHEMA.SCHEMA_REGISTRY_ROOT_MISMATCH"
    SCHEMA_RATIFICATION_BINDING_MISMATCH = "PUBLIC_SCHEMA.SCHEMA_RATIFICATION_BINDING_MISMATCH"
    SCHEMA_VERSION_POLICY_VIOLATION = "PUBLIC_SCHEMA.SCHEMA_VERSION_POLICY_VIOLATION"
    SCHEMA_CONSUMER_CENSUS_MISMATCH = "PUBLIC_SCHEMA.SCHEMA_CONSUMER_CENSUS_MISMATCH"
    SCHEMA_MIGRATION_EVIDENCE_MISMATCH = "PUBLIC_SCHEMA.SCHEMA_MIGRATION_EVIDENCE_MISMATCH"
    SCHEMA_RATIFICATION_ROOT_MISMATCH = "PUBLIC_SCHEMA.SCHEMA_RATIFICATION_ROOT_MISMATCH"
    REPORT_EVALUATION_BODY_MISMATCH = "PUBLIC_CLAIM.REPORT_EVALUATION_BODY_MISMATCH"
    CONTEXT_ID_MISMATCH = "PUBLIC_CLAIM.CONTEXT_ID_MISMATCH"
    DUPLICATE_IMPLICATION_RESULT = "PUBLIC_CLAIM.DUPLICATE_IMPLICATION_RESULT"
    CONTRADICTORY_IMPLICATION_RESULT = "PUBLIC_CLAIM.CONTRADICTORY_IMPLICATION_RESULT"
    CONTEXT_PROJECTION_MISSING = "PUBLIC_CLAIM.CONTEXT_PROJECTION_MISSING"
    CONTEXT_PROJECTION_MISMATCH = "PUBLIC_CLAIM.CONTEXT_PROJECTION_MISMATCH"
    CONTEXT_PROJECTION_ROOT_MISMATCH = "PUBLIC_CLAIM.CONTEXT_PROJECTION_ROOT_MISMATCH"
    IMPLICATION_RULE_REGISTRY_MISSING = "PUBLIC_CLAIM.IMPLICATION_RULE_REGISTRY_MISSING"
    IMPLICATION_RULE_REGISTRY_MISMATCH = "PUBLIC_CLAIM.IMPLICATION_RULE_REGISTRY_MISMATCH"
    IMPLICATION_RULE_UNREGISTERED = "PUBLIC_CLAIM.IMPLICATION_RULE_UNREGISTERED"


_HASH_PREFIX = "sha256:"
_HASH_LENGTH = 71
_SURFACE_DOMAIN = "lawvm.public_claim_surface.v1"
_SCHEMA_DOMAIN = f"{_SURFACE_DOMAIN}.schema"
_IMPLICATION_DOMAIN = f"{_SURFACE_DOMAIN}.implication"
_BINDING_DOMAIN = f"{_SURFACE_DOMAIN}.binding"
_PROJECTION_DOMAIN = f"{_SURFACE_DOMAIN}.projection"
_DEPENDENCY_DOMAIN = f"{_SURFACE_DOMAIN}.dependency"
_CONTEXT_PROJECTION_DOMAIN = f"{_SURFACE_DOMAIN}.context_projection"
_IMPLICATION_REGISTRY_DOMAIN = f"{_SURFACE_DOMAIN}.implication_registry"


def _text(value: JsonValue, field_name: str, *, allow_empty: bool = False) -> str:
    if type(value) is not str:
        raise PublicClaimSurfaceError(f"{field_name} must be exactly str")
    if not allow_empty and not value.strip():
        raise PublicClaimSurfaceError(f"{field_name} must be non-empty")
    if value != value.strip() or "\x00" in value:
        raise PublicClaimSurfaceError(f"{field_name} must be canonical text")
    return value


def _token(value: JsonValue, field_name: str) -> str:
    text = _text(value, field_name)
    if any(char.isspace() for char in text):
        raise PublicClaimSurfaceError(f"{field_name} must not contain whitespace")
    return text


def _hash(value: JsonValue, field_name: str) -> str:
    text = _token(value, field_name)
    if not text.startswith(_HASH_PREFIX) or len(text) != _HASH_LENGTH:
        raise PublicClaimSurfaceError(f"{field_name} must be a sha256 content hash")
    try:
        int(text[len(_HASH_PREFIX) :], 16)
    except ValueError as exc:
        raise PublicClaimSurfaceError(f"{field_name} must contain hexadecimal digest") from exc
    return text


def _tokens(values: JsonValue, field_name: str) -> tuple[str, ...]:
    if type(values) is not tuple:
        raise PublicClaimSurfaceError(f"{field_name} must be exactly tuple[str, ...]")
    result = tuple(_token(value, f"{field_name}[{index}]") for index, value in enumerate(values))
    if len(result) != len(set(result)):
        raise PublicClaimSurfaceError(f"{field_name} must not contain duplicates")
    return result


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PublicSchemaDescriptor:
    """One registered, non-authorizing public schema descriptor."""

    schema_id: str
    version: str
    plane: PublicSchemaPlane
    authority: PublicSchemaAuthority
    coverage: tuple[str, ...]
    rebuild: PublicSchemaRebuild
    import_policy: str
    compatibility: tuple[str, ...] = ()
    consumers: tuple[str, ...] = ()
    descriptor_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        schema_id = _token(self.schema_id, "PublicSchemaDescriptor.schema_id")
        version = _token(self.version, "PublicSchemaDescriptor.version")
        if not isinstance(self.plane, PublicSchemaPlane):
            raise PublicClaimSurfaceError("descriptor plane must be PublicSchemaPlane")
        if not isinstance(self.authority, PublicSchemaAuthority):
            raise PublicClaimSurfaceError("descriptor authority must be PublicSchemaAuthority")
        if not isinstance(self.rebuild, PublicSchemaRebuild):
            raise PublicClaimSurfaceError("descriptor rebuild must be PublicSchemaRebuild")
        coverage = _tokens(self.coverage, "PublicSchemaDescriptor.coverage")
        compatibility = _tokens(self.compatibility, "PublicSchemaDescriptor.compatibility")
        consumers = _tokens(self.consumers, "PublicSchemaDescriptor.consumers")
        import_policy = _token(self.import_policy, "PublicSchemaDescriptor.import_policy")
        if self.plane is PublicSchemaPlane.DECLARATION and self.authority is not PublicSchemaAuthority.DECLARATION_ONLY:
            raise PublicClaimSurfaceError("declaration-plane schema must be declaration_only")
        if self.plane is PublicSchemaPlane.EVIDENCE and self.authority is not PublicSchemaAuthority.EVIDENCE_ONLY:
            raise PublicClaimSurfaceError("evidence-plane schema must be evidence_only")
        if self.plane is PublicSchemaPlane.PROJECTION and self.authority is not PublicSchemaAuthority.PROJECTION_ONLY:
            raise PublicClaimSurfaceError("projection-plane schema must be projection_only")
        object.__setattr__(self, "schema_id", schema_id)
        object.__setattr__(self, "version", version)
        object.__setattr__(self, "coverage", coverage)
        object.__setattr__(self, "compatibility", compatibility)
        object.__setattr__(self, "consumers", consumers)
        object.__setattr__(self, "import_policy", import_policy)
        object.__setattr__(self, "descriptor_root", self.recompute_descriptor_root())

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema_id": self.schema_id,
            "version": self.version,
            "plane": self.plane.value,
            "authority": self.authority.value,
            "coverage": list(self.coverage),
            "rebuild": self.rebuild.value,
            "import_policy": self.import_policy,
            "compatibility": list(self.compatibility),
            "consumers": list(self.consumers),
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {"schema": "lawvm.public_schema_descriptor.v1", **self._body(), "descriptor_root": self.descriptor_root}

    def recompute_descriptor_root(self) -> str:
        """Re-derive the descriptor commitment from its typed semantic body."""

        return leaf_hash(_SCHEMA_DOMAIN, self._body())


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PublicSchemaRegistryResidual:
    code: SurfaceResidualCode
    schema_id: str
    detail: str

    def __post_init__(self) -> None:
        if not isinstance(self.code, SurfaceResidualCode):
            raise PublicClaimSurfaceError("schema residual code must be SurfaceResidualCode")
        _text(self.schema_id, "schema residual schema_id", allow_empty=True)
        _text(self.detail, "schema residual detail")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PublicSchemaRegistry:
    descriptors: tuple[PublicSchemaDescriptor, ...]
    registry_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.descriptors) is not tuple or not all(
            type(item) is PublicSchemaDescriptor for item in self.descriptors
        ):
            raise PublicClaimSurfaceError("registry descriptors must be exactly typed tuple")
        ids = tuple(item.schema_id for item in self.descriptors)
        if len(ids) != len(set(ids)):
            raise PublicClaimSurfaceError("registry schema ids must be unique")
        ordered = tuple(sorted(self.descriptors, key=lambda item: item.schema_id))
        object.__setattr__(self, "descriptors", ordered)
        object.__setattr__(self, "registry_root", self.recompute_registry_root())

    def descriptor_for(self, schema_id: str) -> PublicSchemaDescriptor | None:
        for descriptor in self.descriptors:
            if descriptor.schema_id == schema_id:
                return descriptor
        return None

    def recompute_registry_root(self) -> str:
        """Re-derive the registry commitment from descriptor bodies, not stored roots."""

        return map_root(
            "lawvm.public_schema_registry.v1",
            {
                item.schema_id: item.recompute_descriptor_root()
                for item in self.descriptors
            },
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.public_schema_registry.v1",
            "registry_root": self.registry_root,
            "descriptors": [item.to_canonical_dict() for item in self.descriptors],
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PublicSchemaConsumerCrosswalk:
    """A caller-supplied, read-only consumer-to-descriptor crosswalk row.

    Crosswalk rows are migration/consumer evidence.  They do not ratify a
    schema by themselves; ratification requires an explicit
    ``PublicSchemaBoundaryRatification`` bound to the same descriptor.
    """

    consumer_id: str
    descriptor_schema_id: str
    descriptor_version: str
    descriptor_root: str
    registry_root: str
    rule_id: str
    crosswalk_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        consumer_id = _token(self.consumer_id, "schema crosswalk.consumer_id")
        descriptor_schema_id = _token(
            self.descriptor_schema_id,
            "schema crosswalk.descriptor_schema_id",
        )
        descriptor_version = _token(
            self.descriptor_version,
            "schema crosswalk.descriptor_version",
        )
        descriptor_root = _hash(
            self.descriptor_root,
            "schema crosswalk.descriptor_root",
        )
        registry_root = _hash(self.registry_root, "schema crosswalk.registry_root")
        rule_id = _token(self.rule_id, "schema crosswalk.rule_id")
        object.__setattr__(self, "consumer_id", consumer_id)
        object.__setattr__(self, "descriptor_schema_id", descriptor_schema_id)
        object.__setattr__(self, "descriptor_version", descriptor_version)
        object.__setattr__(self, "descriptor_root", descriptor_root)
        object.__setattr__(self, "registry_root", registry_root)
        object.__setattr__(self, "rule_id", rule_id)
        object.__setattr__(
            self,
            "crosswalk_root",
            leaf_hash(
                _SCHEMA_DOMAIN + ".consumer_crosswalk",
                self.to_canonical_dict(),
            ),
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.public_schema_consumer_crosswalk.internal.v0",
            "consumer_id": self.consumer_id,
            "descriptor_schema_id": self.descriptor_schema_id,
            "descriptor_version": self.descriptor_version,
            "descriptor_root": self.descriptor_root,
            "registry_root": self.registry_root,
            "rule_id": self.rule_id,
        }


class PublicSchemaQualificationStatus(StrEnum):
    """Schema-governance disposition for one projection consumer audit.

    ``CANDIDATE_CONSISTENT`` means a caller-built ratification object checks
    internally against registry/crosswalk/rebuild evidence.  It is **not** an
    owner act and does not freeze a schema.

    ``OWNER_RATIFIED`` requires a separate owner-accountable admission with an
    independently derived consumer census.  It does not grant mutation, replay,
    or execution authority.
    """

    BLOCKED_OWNER_FRONTIER = "blocked_owner_frontier"
    CANDIDATE_CONSISTENT = "candidate_consistent"
    OWNER_RATIFIED = "owner_ratified"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PublicSchemaQualificationReport:
    """Read-only audit report for one real public-claim projection consumer."""

    status: PublicSchemaQualificationStatus
    registry_root: str
    descriptor_schema_id: str
    projection_root: str
    rebuilt_projection_root: str | None
    crosswalk_root: str | None
    residuals: tuple[PublicSchemaRegistryResidual, ...]
    ratification_root: str | None = None
    report_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.status, PublicSchemaQualificationStatus):
            raise PublicClaimSurfaceError(
                "schema qualification status must PublicSchemaQualificationStatus"
            )
        registry_root = _hash(self.registry_root, "schema qualification.registry_root")
        descriptor_schema_id = _token(
            self.descriptor_schema_id,
            "schema qualification.descriptor_schema_id",
        )
        projection_root = _hash(
            self.projection_root,
            "schema qualification.projection_root",
        )
        rebuilt_projection_root = (
            None
            if self.rebuilt_projection_root is None
            else _hash(
                self.rebuilt_projection_root,
                "schema qualification.rebuilt_projection_root",
            )
        )
        crosswalk_root = (
            None
            if self.crosswalk_root is None
            else _hash(self.crosswalk_root, "schema qualification.crosswalk_root")
        )
        ratification_root = (
            None
            if self.ratification_root is None
            else _hash(
                self.ratification_root,
                "schema qualification.ratification_root",
            )
        )
        if type(self.residuals) is not tuple or any(
            type(item) is not PublicSchemaRegistryResidual for item in self.residuals
        ):
            raise PublicClaimSurfaceError(
                "schema qualification.residuals must be typed tuple"
            )
        if (
            self.status is PublicSchemaQualificationStatus.OWNER_RATIFIED
            and ratification_root is None
        ):
            raise PublicClaimSurfaceError(
                "owner-ratified qualification requires ratification_root"
            )
        if self.status is PublicSchemaQualificationStatus.OWNER_RATIFIED and self.residuals:
            raise PublicClaimSurfaceError(
                "owner-ratified qualification must not carry residuals"
            )
        if (
            self.status is PublicSchemaQualificationStatus.CANDIDATE_CONSISTENT
            and self.residuals
        ):
            raise PublicClaimSurfaceError(
                "candidate-consistent qualification must not carry residuals"
            )
        if (
            self.status is PublicSchemaQualificationStatus.CANDIDATE_CONSISTENT
            and ratification_root is None
        ):
            raise PublicClaimSurfaceError(
                "candidate-consistent qualification requires ratification_root"
            )
        object.__setattr__(self, "registry_root", registry_root)
        object.__setattr__(self, "descriptor_schema_id", descriptor_schema_id)
        object.__setattr__(self, "projection_root", projection_root)
        object.__setattr__(self, "rebuilt_projection_root", rebuilt_projection_root)
        object.__setattr__(self, "crosswalk_root", crosswalk_root)
        object.__setattr__(self, "ratification_root", ratification_root)
        object.__setattr__(
            self,
            "report_root",
            leaf_hash(_SCHEMA_DOMAIN + ".qualification", self._body()),
        )

    @property
    def qualified(self) -> bool:
        """True only after separate owner-accountable admission (not candidate)."""

        return self.status is PublicSchemaQualificationStatus.OWNER_RATIFIED

    @property
    def schema_freeze(self) -> bool:
        """Boundary-local freeze bit; never a universal schema authority.

        Candidate-consistent reports never freeze; only owner-admitted
        ``OWNER_RATIFIED`` does.
        """

        return self.status is PublicSchemaQualificationStatus.OWNER_RATIFIED

    def has_code(self, code: SurfaceResidualCode) -> bool:
        if not isinstance(code, SurfaceResidualCode):
            raise PublicClaimSurfaceError(
                "schema qualification code must SurfaceResidualCode"
            )
        return any(item.code is code for item in self.residuals)

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.public_schema_qualification.internal.v0",
            "status": self.status.value,
            "registry_root": self.registry_root,
            "descriptor_schema_id": self.descriptor_schema_id,
            "projection_root": self.projection_root,
            "rebuilt_projection_root": self.rebuilt_projection_root,
            "crosswalk_root": self.crosswalk_root,
            "ratification_root": self.ratification_root,
            "residuals": [
                {
                    "code": item.code.value,
                    "schema_id": item.schema_id,
                    "detail": item.detail,
                }
                for item in self.residuals
            ],
            "authorizes_mutation": False,
            "replay_authorized": False,
            "grants_execution_permit": False,
            "schema_freeze": self.status is PublicSchemaQualificationStatus.OWNER_RATIFIED,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "report_root": self.report_root}


def build_public_claim_projection_ratification(
    descriptor: PublicSchemaDescriptor,
    registry: PublicSchemaRegistry,
    *,
    owner_id: str | None = None,
) -> PublicSchemaBoundaryRatification:
    """Build a *candidate* public-claim projection ratification carrier.

    The census is copied from the descriptor's declared consumers.  This helper
    proposes facts for consistency checking only; it does **not** mint owner
    admission or authorize ``schema_freeze``.  First candidate uses
    ``NO_PREDECESSOR`` migration evidence.
    """

    from lawvm.core.public_schema_ratification import (
        PUBLIC_CLAIM_PROJECTION_MIGRATION_RULE_ID,
        PUBLIC_CLAIM_PROJECTION_SCHEMA_OWNER_ID,
        PUBLIC_CLAIM_PROJECTION_VERSION_POLICY_ID,
        PublicSchemaBoundaryRatification,
        PublicSchemaMigrationDisposition,
        PublicSchemaMigrationEvidence,
        PublicSchemaRatificationError,
        PublicSchemaVersionPolicyKind,
    )

    if owner_id is None:
        owner_id = PUBLIC_CLAIM_PROJECTION_SCHEMA_OWNER_ID
    if type(descriptor) is not PublicSchemaDescriptor:
        raise PublicSchemaRatificationError(
            "projection ratification requires PublicSchemaDescriptor"
        )
    if type(registry) is not PublicSchemaRegistry:
        raise PublicSchemaRatificationError(
            "projection ratification requires PublicSchemaRegistry"
        )
    registered = registry.descriptor_for(descriptor.schema_id)
    if registered is None or registered.descriptor_root != descriptor.descriptor_root:
        raise PublicSchemaRatificationError(
            "projection ratification descriptor must be registered at its root"
        )
    if not descriptor.consumers:
        raise PublicSchemaRatificationError(
            "projection ratification requires a non-empty descriptor consumer census"
        )
    return PublicSchemaBoundaryRatification(
        schema_id=descriptor.schema_id,
        version=descriptor.version,
        descriptor_root=descriptor.descriptor_root,
        registry_root=registry.registry_root,
        owner_id=owner_id,
        version_policy=PublicSchemaVersionPolicyKind.EXACT,
        version_policy_id=PUBLIC_CLAIM_PROJECTION_VERSION_POLICY_ID,
        consumer_census=descriptor.consumers,
        migration=PublicSchemaMigrationEvidence(
            disposition=PublicSchemaMigrationDisposition.NO_PREDECESSOR,
            predecessor_schema_id=None,
            migration_implementation_root=None,
            crosswalk_rule_id=PUBLIC_CLAIM_PROJECTION_MIGRATION_RULE_ID,
            old_population_account_root=None,
            new_population_account_root=None,
        ),
        rebuild=descriptor.rebuild.value,
        retirement_criteria=(
            "retire_when_successor_boundary_ratified_and_predecessor_writers_deleted"
        ),
    )


def check_public_schema_boundary_ratification(
    ratification: PublicSchemaBoundaryRatification,
    registry: PublicSchemaRegistry,
    descriptor: PublicSchemaDescriptor | None,
    *,
    crosswalk: PublicSchemaConsumerCrosswalk | None,
    rebuilt_projection_root: str | None,
    projection_root: str | None,
) -> tuple[PublicSchemaRegistryResidual, ...]:
    """Check one boundary ratification against registry, crosswalk, and rebuild."""

    from lawvm.core.public_schema_ratification import (
        PUBLIC_SCHEMA_RATIFICATION_DOMAIN,
        PublicSchemaBoundaryRatification,
        PublicSchemaMigrationDisposition,
        PublicSchemaRatificationError,
        PublicSchemaVersionPolicyKind,
    )

    if type(ratification) is not PublicSchemaBoundaryRatification:
        raise PublicSchemaRatificationError(
            "ratification must be PublicSchemaBoundaryRatification"
        )
    if type(registry) is not PublicSchemaRegistry:
        raise PublicSchemaRatificationError("registry must be PublicSchemaRegistry")
    if crosswalk is not None and type(crosswalk) is not PublicSchemaConsumerCrosswalk:
        raise PublicSchemaRatificationError(
            "crosswalk must be PublicSchemaConsumerCrosswalk"
        )

    residuals: list[PublicSchemaRegistryResidual] = []
    if ratification.registry_root != registry.registry_root:
        residuals.append(
            PublicSchemaRegistryResidual(
                code=SurfaceResidualCode.SCHEMA_RATIFICATION_BINDING_MISMATCH,
                schema_id=ratification.schema_id,
                detail="ratification registry root differs from the supplied registry",
            )
        )
    if descriptor is None:
        residuals.append(
            PublicSchemaRegistryResidual(
                code=SurfaceResidualCode.SCHEMA_DESCRIPTOR_MISSING,
                schema_id=ratification.schema_id,
                detail="ratification names a schema absent from the registry",
            )
        )
        return tuple(residuals)

    if ratification.schema_id != descriptor.schema_id:
        residuals.append(
            PublicSchemaRegistryResidual(
                code=SurfaceResidualCode.SCHEMA_RATIFICATION_BINDING_MISMATCH,
                schema_id=ratification.schema_id,
                detail="ratification schema_id differs from the registered descriptor",
            )
        )
    if ratification.descriptor_root != descriptor.descriptor_root:
        residuals.append(
            PublicSchemaRegistryResidual(
                code=SurfaceResidualCode.SCHEMA_RATIFICATION_BINDING_MISMATCH,
                schema_id=ratification.schema_id,
                detail="ratification descriptor root differs from the registered descriptor",
            )
        )
    if ratification.version_policy is PublicSchemaVersionPolicyKind.EXACT:
        if ratification.version != descriptor.version:
            residuals.append(
                PublicSchemaRegistryResidual(
                    code=SurfaceResidualCode.SCHEMA_VERSION_POLICY_VIOLATION,
                    schema_id=ratification.schema_id,
                    detail="exact version policy requires ratification version to match descriptor",
                )
            )
    if tuple(sorted(ratification.consumer_census)) != tuple(sorted(descriptor.consumers)):
        residuals.append(
            PublicSchemaRegistryResidual(
                code=SurfaceResidualCode.SCHEMA_CONSUMER_CENSUS_MISMATCH,
                schema_id=ratification.schema_id,
                detail="ratification consumer census differs from the descriptor census",
            )
        )
    if ratification.rebuild != descriptor.rebuild.value:
        residuals.append(
            PublicSchemaRegistryResidual(
                code=SurfaceResidualCode.SCHEMA_RATIFICATION_BINDING_MISMATCH,
                schema_id=ratification.schema_id,
                detail="ratification rebuild class differs from the registered descriptor",
            )
        )
    if not ratification.owner_id.strip():
        residuals.append(
            PublicSchemaRegistryResidual(
                code=SurfaceResidualCode.SCHEMA_OWNER_RATIFICATION_MISSING,
                schema_id=ratification.schema_id,
                detail="ratification owner_id is empty",
            )
        )

    if crosswalk is None:
        residuals.append(
            PublicSchemaRegistryResidual(
                code=SurfaceResidualCode.SCHEMA_CONSUMER_CROSSWALK_MISSING,
                schema_id=ratification.schema_id,
                detail="ratified boundary still requires a consumer crosswalk for migration evidence",
            )
        )
    else:
        if crosswalk.descriptor_schema_id != ratification.schema_id:
            residuals.append(
                PublicSchemaRegistryResidual(
                    code=SurfaceResidualCode.SCHEMA_MIGRATION_EVIDENCE_MISMATCH,
                    schema_id=ratification.schema_id,
                    detail="consumer crosswalk schema differs from the ratified boundary",
                )
            )
        if (
            ratification.migration.crosswalk_rule_id is not None
            and crosswalk.rule_id != ratification.migration.crosswalk_rule_id
            and ratification.migration.disposition
            is PublicSchemaMigrationDisposition.CROSSWALK
        ):
            residuals.append(
                PublicSchemaRegistryResidual(
                    code=SurfaceResidualCode.SCHEMA_MIGRATION_EVIDENCE_MISMATCH,
                    schema_id=ratification.schema_id,
                    detail="consumer crosswalk rule_id differs from ratified migration evidence",
                )
            )
        if crosswalk.consumer_id not in ratification.consumer_census:
            residuals.append(
                PublicSchemaRegistryResidual(
                    code=SurfaceResidualCode.SCHEMA_CONSUMER_CENSUS_MISMATCH,
                    schema_id=ratification.schema_id,
                    detail="crosswalk consumer_id is absent from the ratified consumer census",
                )
            )

    if rebuilt_projection_root is None or projection_root is None:
        residuals.append(
            PublicSchemaRegistryResidual(
                code=SurfaceResidualCode.SCHEMA_REBUILD_EVIDENCE_MISSING,
                schema_id=ratification.schema_id,
                detail="ratified boundary requires rebuild proof against the projection root",
            )
        )
    elif rebuilt_projection_root != projection_root:
        residuals.append(
            PublicSchemaRegistryResidual(
                code=SurfaceResidualCode.SCHEMA_REBUILD_ROOT_MISMATCH,
                schema_id=ratification.schema_id,
                detail="rebuild proof root differs from the projection root",
            )
        )
    elif descriptor.rebuild is PublicSchemaRebuild.EXTERNAL_DEPENDENCY:
        residuals.append(
            PublicSchemaRegistryResidual(
                code=SurfaceResidualCode.SCHEMA_DESCRIPTOR_NOT_REBUILDABLE,
                schema_id=ratification.schema_id,
                detail="external-dependency rebuild class cannot supply rebuild proof",
            )
        )

    recomputed = leaf_hash(PUBLIC_SCHEMA_RATIFICATION_DOMAIN, ratification._body())
    if recomputed != ratification.ratification_root:
        residuals.append(
            PublicSchemaRegistryResidual(
                code=SurfaceResidualCode.SCHEMA_RATIFICATION_ROOT_MISMATCH,
                schema_id=ratification.schema_id,
                detail="ratification root does not rederive from its typed body",
            )
        )

    ordered = tuple(
        sorted(
            {
                (item.code.value, item.schema_id, item.detail): item
                for item in residuals
            }.values(),
            key=lambda item: (item.code.value, item.schema_id, item.detail),
        )
    )
    return ordered


def qualify_public_schema_projection(
    registry: PublicSchemaRegistry,
    projection: PublicClaimProjection,
    *,
    crosswalk: PublicSchemaConsumerCrosswalk | None = None,
    rebuilt_projection_root: str | None = None,
    ratification: PublicSchemaBoundaryRatification | None = None,
) -> PublicSchemaQualificationReport:
    """Audit one real projection consumer against registry and optional owner.

    Without a boundary ratification the report stays
    ``BLOCKED_OWNER_FRONTIER``.  A complete
    ``PublicSchemaBoundaryRatification`` for the bound schema can close that
    frontier for that boundary only; it never grants mutation or replay
    authority.  ``rebuilt_projection_root`` remains rebuild evidence from
    :func:`rebuild_public_claim_projection`.
    """

    from lawvm.core.public_schema_ratification import (
        PublicSchemaBoundaryRatification,
    )

    if type(registry) is not PublicSchemaRegistry:
        raise PublicClaimSurfaceError("schema registry must be exactly PublicSchemaRegistry")
    if type(projection) is not PublicClaimProjection:
        raise PublicClaimSurfaceError(
            "schema projection must be exactly PublicClaimProjection"
        )
    if crosswalk is not None and type(crosswalk) is not PublicSchemaConsumerCrosswalk:
        raise PublicClaimSurfaceError(
            "schema crosswalk must be exactly PublicSchemaConsumerCrosswalk"
        )
    if ratification is not None and type(ratification) is not PublicSchemaBoundaryRatification:
        raise PublicClaimSurfaceError(
            "schema ratification must be exactly PublicSchemaBoundaryRatification"
        )
    if rebuilt_projection_root is not None:
        rebuilt_projection_root = _hash(
            rebuilt_projection_root,
            "schema qualification.rebuilt_projection_root",
        )

    residuals = list(check_public_schema_registry(registry.descriptors))
    # The registry root is a persisted commitment, not a trusted lookup key.
    # Re-derive it from descriptor bodies before treating the registry as the
    # exact owner frontier.  Skip the map-root comparison when duplicate ids
    # are already present: the duplicate lane has no unambiguous map root and
    # remains represented by its typed residual below.
    if not any(item.code is SurfaceResidualCode.DUPLICATE_SCHEMA for item in residuals):
        recomputed_registry_root = registry.recompute_registry_root()
        if recomputed_registry_root != registry.registry_root:
            residuals.append(
                PublicSchemaRegistryResidual(
                    code=SurfaceResidualCode.SCHEMA_REGISTRY_ROOT_MISMATCH,
                    schema_id="registry",
                    detail="schema registry root does not rederive from descriptor bodies",
                )
            )
    binding = projection.schema_binding
    descriptor_schema_id = crosswalk.descriptor_schema_id if crosswalk is not None else "unbound"
    registered_descriptor: PublicSchemaDescriptor | None = None
    if binding is None:
        residuals.append(
            PublicSchemaRegistryResidual(
                code=SurfaceResidualCode.SCHEMA_CONTEXT_MISSING,
                schema_id=projection.binding.claim_id,
                detail="real projection consumer has no exact public schema binding",
            )
        )
        if crosswalk is not None:
            registered_descriptor = registry.descriptor_for(
                crosswalk.descriptor_schema_id
            )
    else:
        descriptor_schema_id = binding.schema_id
        if binding.registry_root != registry.registry_root:
            residuals.append(
                PublicSchemaRegistryResidual(
                code=SurfaceResidualCode.SCHEMA_CONTEXT_MISMATCH,
                    schema_id=binding.schema_id,
                    detail="projection consumer names a different schema registry root",
                )
            )
        registered_descriptor = registry.descriptor_for(binding.schema_id)
        if registered_descriptor is None:
            residuals.append(
                PublicSchemaRegistryResidual(
                    code=SurfaceResidualCode.SCHEMA_DESCRIPTOR_MISSING,
                    schema_id=binding.schema_id,
                    detail="projection consumer schema binding is absent from the registry",
                )
            )
        elif registered_descriptor.rebuild is PublicSchemaRebuild.EXTERNAL_DEPENDENCY:
            residuals.append(
                PublicSchemaRegistryResidual(
                    code=SurfaceResidualCode.SCHEMA_DESCRIPTOR_NOT_REBUILDABLE,
                    schema_id=binding.schema_id,
                    detail="projection descriptor declares an external dependency and is not rebuildable",
                )
            )
    if crosswalk is None:
        residuals.append(
            PublicSchemaRegistryResidual(
                code=SurfaceResidualCode.SCHEMA_CONSUMER_CROSSWALK_MISSING,
                schema_id=descriptor_schema_id,
                detail="real projection consumer has no owner-supplied descriptor crosswalk",
            )
        )
    else:
        crosswalk_matches_id = crosswalk.descriptor_schema_id == descriptor_schema_id
        if not crosswalk_matches_id:
            residuals.append(
                PublicSchemaRegistryResidual(
                    code=SurfaceResidualCode.SCHEMA_CONSUMER_CROSSWALK_MISMATCH,
                    schema_id=crosswalk.consumer_id,
                    detail="consumer crosswalk descriptor differs from the exact projection binding",
                )
            )
        if crosswalk.registry_root != registry.registry_root:
            residuals.append(
                PublicSchemaRegistryResidual(
                    code=SurfaceResidualCode.SCHEMA_CONSUMER_CROSSWALK_MISMATCH,
                    schema_id=crosswalk.consumer_id,
                    detail="consumer crosswalk names a different descriptor registry root",
                )
            )
        if crosswalk_matches_id and registered_descriptor is not None:
            if crosswalk.descriptor_root != registered_descriptor.descriptor_root:
                residuals.append(
                    PublicSchemaRegistryResidual(
                        code=SurfaceResidualCode.SCHEMA_CONSUMER_CROSSWALK_MISMATCH,
                        schema_id=crosswalk.consumer_id,
                        detail="consumer crosswalk descriptor root differs from the registered descriptor",
                    )
                )
            if crosswalk.descriptor_version != registered_descriptor.version:
                residuals.append(
                    PublicSchemaRegistryResidual(
                        code=SurfaceResidualCode.SCHEMA_CONSUMER_CROSSWALK_MISMATCH,
                        schema_id=crosswalk.consumer_id,
                        detail="consumer crosswalk version differs from the registered descriptor",
                    )
                )
        if binding is not None:
            if crosswalk.descriptor_root != binding.descriptor_root:
                residuals.append(
                    PublicSchemaRegistryResidual(
                        code=SurfaceResidualCode.SCHEMA_CONSUMER_CROSSWALK_MISMATCH,
                        schema_id=crosswalk.consumer_id,
                        detail="consumer crosswalk descriptor root differs from the exact projection binding",
                    )
                )
            if crosswalk.descriptor_version != binding.version:
                residuals.append(
                    PublicSchemaRegistryResidual(
                        code=SurfaceResidualCode.SCHEMA_CONSUMER_CROSSWALK_MISMATCH,
                        schema_id=crosswalk.consumer_id,
                        detail="consumer crosswalk version differs from the exact projection binding",
                    )
                )
    if rebuilt_projection_root is None:
        residuals.append(
            PublicSchemaRegistryResidual(
                code=SurfaceResidualCode.SCHEMA_REBUILD_EVIDENCE_MISSING,
                schema_id=descriptor_schema_id,
                detail="projection descriptor declares rebuild behavior but no rebuild root was supplied",
            )
        )
    elif rebuilt_projection_root != projection.projection_root:
        residuals.append(
            PublicSchemaRegistryResidual(
                code=SurfaceResidualCode.SCHEMA_REBUILD_ROOT_MISMATCH,
                schema_id=descriptor_schema_id,
                detail="projection rebuild root differs from the real consumer projection root",
            )
        )

    ratification_root: str | None = None
    if ratification is None:
        residuals.append(
            PublicSchemaRegistryResidual(
                code=SurfaceResidualCode.SCHEMA_OWNER_RATIFICATION_MISSING,
                schema_id=descriptor_schema_id,
                detail="descriptor registry has no owner-ratified schema decision; public schema freeze remains blocked",
            )
        )
    else:
        ratification_root = ratification.ratification_root
        residuals.extend(
            check_public_schema_boundary_ratification(
                ratification,
                registry,
                registered_descriptor,
                crosswalk=crosswalk,
                rebuilt_projection_root=rebuilt_projection_root,
                projection_root=projection.projection_root,
            )
        )

    ordered = tuple(
        sorted(
            {
                (item.code.value, item.schema_id, item.detail): item
                for item in residuals
            }.values(),
            key=lambda item: (item.code.value, item.schema_id, item.detail),
        )
    )
    # Caller-built ratification + internal consistency is only a candidate.
    # schema_freeze / OWNER_RATIFIED require admit_owner_public_schema_qualification.
    if ratification is not None and not ordered:
        status = PublicSchemaQualificationStatus.CANDIDATE_CONSISTENT
        ratification_root_out: str | None = ratification_root
    else:
        status = PublicSchemaQualificationStatus.BLOCKED_OWNER_FRONTIER
        ratification_root_out = None
    return PublicSchemaQualificationReport(
        status=status,
        registry_root=registry.registry_root,
        descriptor_schema_id=descriptor_schema_id,
        projection_root=projection.projection_root,
        rebuilt_projection_root=rebuilt_projection_root,
        crosswalk_root=crosswalk.crosswalk_root if crosswalk is not None else None,
        residuals=ordered,
        ratification_root=ratification_root_out,
    )


def admit_owner_public_schema_qualification(
    candidate: PublicSchemaQualificationReport,
    *,
    owner_admission_root: str,
    independent_consumer_census: tuple[str, ...],
    expected_consumer_census: tuple[str, ...],
) -> PublicSchemaQualificationReport:
    """Promote a candidate-consistent report only under separate owner admission.

    ``owner_admission_root`` must be a distinct content hash from the candidate
    ratification root (caller-built ratification is not the owner act).
    ``independent_consumer_census`` must equal ``expected_consumer_census`` and
    must not be empty.
    """

    if type(candidate) is not PublicSchemaQualificationReport:
        raise PublicClaimSurfaceError(
            "owner admission requires PublicSchemaQualificationReport"
        )
    if candidate.status is not PublicSchemaQualificationStatus.CANDIDATE_CONSISTENT:
        raise PublicClaimSurfaceError(
            "owner admission requires a candidate-consistent qualification report"
        )
    if candidate.ratification_root is None:
        raise PublicClaimSurfaceError(
            "owner admission requires candidate ratification_root"
        )
    admission = _hash(owner_admission_root, "owner_admission_root")
    if admission == candidate.ratification_root:
        raise PublicClaimSurfaceError(
            "owner_admission_root must be distinct from candidate ratification_root"
        )
    if type(independent_consumer_census) is not tuple or not independent_consumer_census:
        raise PublicClaimSurfaceError(
            "independent_consumer_census must be a non-empty tuple"
        )
    if type(expected_consumer_census) is not tuple or not expected_consumer_census:
        raise PublicClaimSurfaceError(
            "expected_consumer_census must be a non-empty tuple"
        )
    if independent_consumer_census != expected_consumer_census:
        raise PublicClaimSurfaceError(
            "independent_consumer_census must equal expected_consumer_census"
        )
    return PublicSchemaQualificationReport(
        status=PublicSchemaQualificationStatus.OWNER_RATIFIED,
        registry_root=candidate.registry_root,
        descriptor_schema_id=candidate.descriptor_schema_id,
        projection_root=candidate.projection_root,
        rebuilt_projection_root=candidate.rebuilt_projection_root,
        crosswalk_root=candidate.crosswalk_root,
        residuals=(),
        ratification_root=admission,
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PublicSchemaContextBinding:
    """Bind one registered schema descriptor to one exact claim context."""

    schema_id: str
    version: str
    descriptor_root: str
    registry_root: str
    context_id: str
    binding_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        schema_id = _token(self.schema_id, "schema binding.schema_id")
        version = _token(self.version, "schema binding.version")
        for name, value in (
            ("descriptor_root", self.descriptor_root),
            ("registry_root", self.registry_root),
            ("context_id", self.context_id),
        ):
            _hash(value, f"schema binding.{name}")
        object.__setattr__(self, "schema_id", schema_id)
        object.__setattr__(self, "version", version)
        object.__setattr__(self, "binding_root", leaf_hash(_BINDING_DOMAIN, self._body()))

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema_id": self.schema_id,
            "version": self.version,
            "descriptor_root": self.descriptor_root,
            "registry_root": self.registry_root,
            "context_id": self.context_id,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.public_schema_context_binding.internal.v0",
            **self._body(),
            "binding_root": self.binding_root,
        }


def bind_public_schema_context(
    context: ClaimContext,
    registry: PublicSchemaRegistry,
    schema_id: str,
) -> tuple[PublicSchemaContextBinding | None, tuple[PublicClaimSurfaceResidual, ...]]:
    """Bind a registered rebuildable descriptor to exact context roots.

    Context roots are required to be supplied by the context owner.  This
    helper never fills a missing root from the registry, because doing so
    would turn a descriptor lookup into an unstated scope expansion.
    """

    residuals: list[PublicClaimSurfaceResidual] = []
    if type(context) is not ClaimContext:
        raise PublicClaimSurfaceError("schema context must be exactly ClaimContext")
    if type(registry) is not PublicSchemaRegistry:
        raise PublicClaimSurfaceError("schema registry must be exactly PublicSchemaRegistry")
    if not context.context_id_matches_body():
        # ``context_id`` is the exact-context owner commitment.  A caller can
        # still mutate a frozen carrier through an unsafe decoder or
        # object-level write; do not let the stale id bind schema roots to a
        # different context body.
        residuals.append(
            PublicClaimSurfaceResidual(
                code=SurfaceResidualCode.CONTEXT_ID_MISMATCH,
                subject=schema_id,
                detail="schema context id does not rederive from the exact typed context bindings",
                references=(),
            )
        )
    descriptor = registry.descriptor_for(schema_id)
    if descriptor is None:
        residuals.append(
            PublicClaimSurfaceResidual(
                code=SurfaceResidualCode.SCHEMA_DESCRIPTOR_MISSING,
                subject=schema_id,
                detail="schema id is not present in the supplied descriptor registry",
            )
        )
        return None, tuple(residuals)
    if descriptor.rebuild is PublicSchemaRebuild.EXTERNAL_DEPENDENCY:
        residuals.append(
            PublicClaimSurfaceResidual(
                code=SurfaceResidualCode.SCHEMA_DESCRIPTOR_NOT_REBUILDABLE,
                subject=schema_id,
                detail="external-dependency schema cannot be used by a rebuildable projection",
                references=(descriptor.descriptor_root,),
            )
        )
    registry_root = context.get("public_schema_registry_root")
    descriptor_root = context.get("public_schema_descriptor_root")
    if registry_root is None:
        residuals.append(
            PublicClaimSurfaceResidual(
                code=SurfaceResidualCode.SCHEMA_CONTEXT_MISSING,
                subject=schema_id,
                detail="exact context lacks public_schema_registry_root",
                references=(context.context_id,),
            )
        )
    elif registry_root != registry.registry_root:
        residuals.append(
            PublicClaimSurfaceResidual(
                code=SurfaceResidualCode.SCHEMA_CONTEXT_MISMATCH,
                subject=schema_id,
                detail="context schema registry root differs from the supplied registry",
                references=(registry.registry_root, registry_root),
            )
        )
    if descriptor_root is None:
        residuals.append(
            PublicClaimSurfaceResidual(
                code=SurfaceResidualCode.SCHEMA_CONTEXT_MISSING,
                subject=schema_id,
                detail="exact context lacks public_schema_descriptor_root",
                references=(context.context_id,),
            )
        )
    elif descriptor_root != descriptor.descriptor_root:
        residuals.append(
            PublicClaimSurfaceResidual(
                code=SurfaceResidualCode.SCHEMA_CONTEXT_MISMATCH,
                subject=schema_id,
                detail="context schema descriptor root differs from the registered descriptor",
                references=(descriptor.descriptor_root, descriptor_root),
            )
        )
    if residuals:
        return None, tuple(residuals)
    return (
        PublicSchemaContextBinding(
            schema_id=descriptor.schema_id,
            version=descriptor.version,
            descriptor_root=descriptor.descriptor_root,
            registry_root=registry.registry_root,
            context_id=context.context_id,
        ),
        (),
    )


def check_public_schema_registry(
    descriptors: Sequence[PublicSchemaDescriptor],
) -> tuple[PublicSchemaRegistryResidual, ...]:
    """Return all registry defects without dropping duplicate descriptors."""

    residuals: list[PublicSchemaRegistryResidual] = []
    seen: dict[str, PublicSchemaDescriptor] = {}
    for descriptor in descriptors:
        if type(descriptor) is not PublicSchemaDescriptor:
            raise PublicClaimSurfaceError(
                "schema registry descriptors must be exactly PublicSchemaDescriptor"
            )
        previous = seen.get(descriptor.schema_id)
        if previous is not None:
            residuals.append(
                PublicSchemaRegistryResidual(
                    code=SurfaceResidualCode.DUPLICATE_SCHEMA,
                    schema_id=descriptor.schema_id,
                    detail="schema id occurs more than once in the registry",
                )
            )
        else:
            seen[descriptor.schema_id] = descriptor
        recomputed_descriptor_root = descriptor.recompute_descriptor_root()
        if recomputed_descriptor_root != descriptor.descriptor_root:
            residuals.append(
                PublicSchemaRegistryResidual(
                    code=SurfaceResidualCode.SCHEMA_DESCRIPTOR_ROOT_MISMATCH,
                    schema_id=descriptor.schema_id,
                    detail="schema descriptor root does not rederive from its typed body",
                )
            )
        expected_authority = {
            PublicSchemaPlane.DECLARATION: PublicSchemaAuthority.DECLARATION_ONLY,
            PublicSchemaPlane.EVIDENCE: PublicSchemaAuthority.EVIDENCE_ONLY,
            PublicSchemaPlane.PROJECTION: PublicSchemaAuthority.PROJECTION_ONLY,
        }[descriptor.plane]
        if descriptor.authority is not expected_authority:
            residuals.append(
                PublicSchemaRegistryResidual(
                    code=SurfaceResidualCode.INVALID_PLANE_AUTHORITY,
                    schema_id=descriptor.schema_id,
                    detail="schema authority is incompatible with its plane",
                )
            )
    return tuple(residuals)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PublicClaimImplication:
    """One exact-context declaration implication edge."""

    antecedent_claim_id: str
    consequent_claim_id: str
    context_projection_root: str
    rule_id: str

    def __post_init__(self) -> None:
        antecedent = _token(self.antecedent_claim_id, "implication.antecedent_claim_id")
        consequent = _token(self.consequent_claim_id, "implication.consequent_claim_id")
        context_root = _hash(self.context_projection_root, "implication.context_projection_root")
        rule_id = _token(self.rule_id, "implication.rule_id")
        if antecedent == consequent:
            raise PublicClaimSurfaceError("implication cannot target itself")
        object.__setattr__(self, "antecedent_claim_id", antecedent)
        object.__setattr__(self, "consequent_claim_id", consequent)
        object.__setattr__(self, "context_projection_root", context_root)
        object.__setattr__(self, "rule_id", rule_id)

    @property
    def implication_root(self) -> str:
        return self.recompute_implication_root()

    def recompute_implication_root(self) -> str:
        """Re-derive the edge commitment from its typed semantic body."""

        return leaf_hash(_IMPLICATION_DOMAIN, self.to_canonical_dict())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.public_claim_implication.v1",
            "antecedent_claim_id": self.antecedent_claim_id,
            "consequent_claim_id": self.consequent_claim_id,
            "context_projection_root": self.context_projection_root,
            "rule_id": self.rule_id,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PublicClaimContextProjection:
    """Typed witness for the context map named by one implication edge.

    ``PublicClaimImplication.context_projection_root`` is only a reference.
    A positive implication cannot consume that caller-carried hash by itself:
    this carrier commits the exact antecedent/consequent context ids and the
    registered implication rule.  The result checker accepts an edge only
    when the witness root and rule id match exactly.  This is evidence only;
    it never grants authority or changes either evaluation.
    """

    antecedent_context_id: str
    consequent_context_id: str
    rule_id: str
    projection_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        antecedent_context_id = _hash(
            self.antecedent_context_id,
            "context projection.antecedent_context_id",
        )
        consequent_context_id = _hash(
            self.consequent_context_id,
            "context projection.consequent_context_id",
        )
        rule_id = _token(self.rule_id, "context projection.rule_id")
        object.__setattr__(self, "antecedent_context_id", antecedent_context_id)
        object.__setattr__(self, "consequent_context_id", consequent_context_id)
        object.__setattr__(self, "rule_id", rule_id)
        object.__setattr__(self, "projection_root", self.recompute_projection_root())

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.public_claim_context_projection.v1",
            "antecedent_context_id": self.antecedent_context_id,
            "consequent_context_id": self.consequent_context_id,
            "rule_id": self.rule_id,
        }

    def recompute_projection_root(self) -> str:
        """Re-derive the witness commitment from exact context/rule fields."""

        return leaf_hash(_CONTEXT_PROJECTION_DOMAIN, self._body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "projection_root": self.projection_root}


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PublicClaimImplicationRegistry:
    """Validated, manifest-bound registry of implication rules.

    An edge's ``rule_id`` is a caller-carried label until this registry binds
    the exact edge body to the declaration manifest.  The registry is an
    evidence/projection carrier only; supplying it never makes an implication
    an execution permission.
    """

    manifest_root: str
    rules: tuple[PublicClaimImplication, ...]
    registry_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        manifest_root = _hash(self.manifest_root, "implication registry.manifest_root")
        if type(self.rules) is not tuple or any(
            type(rule) is not PublicClaimImplication for rule in self.rules
        ):
            raise PublicClaimSurfaceError(
                "implication registry.rules must be exactly tuple[PublicClaimImplication, ...]"
            )
        rule_ids = tuple(rule.rule_id for rule in self.rules)
        if len(rule_ids) != len(set(rule_ids)):
            raise PublicClaimSurfaceError("implication registry rule ids must be unique")
        rules = tuple(sorted(self.rules, key=lambda rule: rule.rule_id))
        object.__setattr__(self, "manifest_root", manifest_root)
        object.__setattr__(self, "rules", rules)
        object.__setattr__(self, "registry_root", self.recompute_registry_root())

    @property
    def implications(self) -> tuple[PublicClaimImplication, ...]:
        """Compatibility spelling for callers that use the edge vocabulary."""

        return self.rules

    def rule_for(self, rule_id: str) -> PublicClaimImplication | None:
        for rule in self.rules:
            if rule.rule_id == rule_id:
                return rule
        return None

    def recompute_registry_root(self) -> str:
        return map_root(
            _IMPLICATION_REGISTRY_DOMAIN,
            {rule.rule_id: rule.recompute_implication_root() for rule in self.rules},
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.public_claim_implication_registry.v1",
            "manifest_root": self.manifest_root,
            "rules": [rule.to_canonical_dict() for rule in self.rules],
            "registry_root": self.registry_root,
        }


# Explicit compatibility spelling for the plan's "rule registry" language.
PublicClaimRuleRegistry = PublicClaimImplicationRegistry


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PublicClaimSurfaceResidual:
    code: SurfaceResidualCode
    subject: str
    detail: str
    references: tuple[str, ...] = ()
    residual_id: str = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.code, SurfaceResidualCode):
            raise PublicClaimSurfaceError("surface residual code must SurfaceResidualCode")
        subject = _text(self.subject, "surface residual subject")
        detail = _text(self.detail, "surface residual detail")
        references = _tokens(self.references, "surface residual references")
        object.__setattr__(self, "subject", subject)
        object.__setattr__(self, "detail", detail)
        object.__setattr__(self, "references", references)
        object.__setattr__(self, "residual_id", leaf_hash(_SURFACE_DOMAIN, self._body()))

    def _body(self) -> dict[str, JsonValue]:
        return {
            "code": self.code.value,
            "subject": self.subject,
            "detail": self.detail,
            "references": list(self.references),
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {"schema": "lawvm.public_claim_surface_residual.v1", **self._body(), "residual_id": self.residual_id}


def validate_implication_rule_registry(
    manifest: ClaimSurfaceManifest,
    rule_registry: PublicClaimImplicationRegistry | None,
) -> tuple[PublicClaimSurfaceResidual, ...]:
    """Validate the exact manifest/root binding of an implication registry.

    A rule id is not semantic authority merely because it is a non-empty
    token on an edge.  The registry must commit the exact edge body and the
    manifest root, and its own stored root is re-derived before it is used.
    """

    if type(manifest) is not ClaimSurfaceManifest:
        raise PublicClaimSurfaceError("manifest must be exactly ClaimSurfaceManifest")
    if rule_registry is None:
        return (
            PublicClaimSurfaceResidual(
                code=SurfaceResidualCode.IMPLICATION_RULE_REGISTRY_MISSING,
                subject=manifest.manifest_root,
                detail="positive implication checking requires a manifest-bound implication rule registry",
            ),
        )
    if type(rule_registry) is not PublicClaimImplicationRegistry:
        raise PublicClaimSurfaceError(
            "rule_registry must be exactly PublicClaimImplicationRegistry"
        )

    residuals: list[PublicClaimSurfaceResidual] = []
    if rule_registry.manifest_root != manifest.manifest_root:
        residuals.append(
            PublicClaimSurfaceResidual(
                code=SurfaceResidualCode.IMPLICATION_RULE_REGISTRY_MISMATCH,
                subject=rule_registry.manifest_root,
                detail="implication rule registry is bound to a different declaration manifest",
                references=(manifest.manifest_root, rule_registry.manifest_root),
            )
        )
    recomputed_registry_root = rule_registry.recompute_registry_root()
    if recomputed_registry_root != rule_registry.registry_root:
        residuals.append(
            PublicClaimSurfaceResidual(
                code=SurfaceResidualCode.IMPLICATION_RULE_REGISTRY_MISMATCH,
                subject=rule_registry.manifest_root,
                detail="implication rule registry root does not rederive from its exact rules",
                references=(rule_registry.registry_root, recomputed_registry_root),
            )
        )
    residuals.extend(validate_implication_graph(manifest, rule_registry.rules))
    return tuple(
        sorted(
            {item.residual_id: item for item in residuals}.values(),
            key=lambda item: item.residual_id,
        )
    )


def validate_implication_graph(
    manifest: ClaimSurfaceManifest,
    implications: Sequence[PublicClaimImplication],
    rule_registry: PublicClaimImplicationRegistry | None = None,
) -> tuple[PublicClaimSurfaceResidual, ...]:
    """Validate exact claim membership and acyclicity without selecting winners.

    When supplied, ``rule_registry`` is also checked.  The result remains a
    residual report; no edge is selected or promoted by this function.
    """

    if type(manifest) is not ClaimSurfaceManifest:
        raise PublicClaimSurfaceError(
            "manifest must be exactly ClaimSurfaceManifest"
        )
    if any(type(edge) is not PublicClaimImplication for edge in implications):
        raise PublicClaimSurfaceError(
            "implications must contain exact PublicClaimImplication carriers"
        )
    claim_ids = set(manifest.claim_ids)
    edges: dict[str, list[str]] = {}
    residuals: list[PublicClaimSurfaceResidual] = []
    for edge in implications:
        if edge.antecedent_claim_id not in claim_ids:
            residuals.append(
                PublicClaimSurfaceResidual(
                    code=SurfaceResidualCode.UNKNOWN_IMPLICATION_CLAIM,
                    subject=edge.antecedent_claim_id,
                    detail="implication antecedent is not in the exact declaration manifest",
                    references=(edge.rule_id,),
                )
            )
        if edge.consequent_claim_id not in claim_ids:
            residuals.append(
                PublicClaimSurfaceResidual(
                    code=SurfaceResidualCode.UNKNOWN_IMPLICATION_CLAIM,
                    subject=edge.consequent_claim_id,
                    detail="implication consequent is not in the exact declaration manifest",
                    references=(edge.rule_id,),
                )
            )
        if edge.antecedent_claim_id == edge.consequent_claim_id:
            residuals.append(
                PublicClaimSurfaceResidual(
                    code=SurfaceResidualCode.SELF_IMPLICATION,
                    subject=edge.antecedent_claim_id,
                    detail="self-implication cannot establish a narrower claim",
                    references=(edge.rule_id,),
                )
            )
        edges.setdefault(edge.antecedent_claim_id, []).append(edge.consequent_claim_id)

    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node: str, path: tuple[str, ...]) -> None:
        if node in visiting:
            cycle = (*path, node)
            residuals.append(
                PublicClaimSurfaceResidual(
                    code=SurfaceResidualCode.IMPLICATION_CYCLE,
                    subject=node,
                    detail="implication graph contains a cycle; no Python/list order selects a winner",
                    references=cycle,
                )
            )
            return
        if node in visited:
            return
        visiting.add(node)
        for child in sorted(edges[node] if node in edges else ()):
            visit(child, (*path, node))
        visiting.remove(node)
        visited.add(node)

    for claim_id in sorted(claim_ids | set(edges)):
        visit(claim_id, ())
    if rule_registry is not None:
        residuals.extend(validate_implication_rule_registry(manifest, rule_registry))
        for edge in implications:
            registered_rule = rule_registry.rule_for(edge.rule_id)
            if registered_rule is None:
                residuals.append(
                    PublicClaimSurfaceResidual(
                        code=SurfaceResidualCode.IMPLICATION_RULE_UNREGISTERED,
                        subject=edge.rule_id,
                        detail="supplied implication edge is absent from the validated manifest-bound registry",
                        references=(edge.implication_root,),
                    )
                )
            elif registered_rule.recompute_implication_root() != edge.recompute_implication_root():
                residuals.append(
                    PublicClaimSurfaceResidual(
                        code=SurfaceResidualCode.IMPLICATION_RULE_REGISTRY_MISMATCH,
                        subject=edge.rule_id,
                        detail="supplied implication edge body differs from its registered rule body",
                        references=(registered_rule.implication_root, edge.implication_root),
                    )
                )
    return tuple(sorted({item.residual_id: item for item in residuals}.values(), key=lambda item: item.residual_id))


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ClaimDependencyObservation:
    """Derived dependency status; it is not itself a lifecycle event."""

    evaluation_id: str
    dependency_kind: str
    expected_root: str
    observed_root: str | None
    status: str
    observation_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        evaluation_id = _hash(self.evaluation_id, "dependency.evaluation_id")
        kind = _token(self.dependency_kind, "dependency.dependency_kind")
        expected = _hash(self.expected_root, "dependency.expected_root")
        observed = None if self.observed_root is None else _hash(self.observed_root, "dependency.observed_root")
        status = _token(self.status, "dependency.status")
        if status not in {"stable", "stale", "missing", "invalid"}:
            raise PublicClaimSurfaceError("dependency.status must be stable, stale, missing, or invalid")
        if status == "stable" and observed != expected:
            raise PublicClaimSurfaceError("stable dependency must have equal expected/observed roots")
        if status == "missing" and observed is not None:
            raise PublicClaimSurfaceError("missing dependency cannot carry an observed root")
        object.__setattr__(self, "evaluation_id", evaluation_id)
        object.__setattr__(self, "dependency_kind", kind)
        object.__setattr__(self, "expected_root", expected)
        object.__setattr__(self, "observed_root", observed)
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "observation_root", leaf_hash(_DEPENDENCY_DOMAIN, self._body()))

    def _body(self) -> dict[str, JsonValue]:
        return {
            "evaluation_id": self.evaluation_id,
            "dependency_kind": self.dependency_kind,
            "expected_root": self.expected_root,
            "observed_root": self.observed_root,
            "status": self.status,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {"schema": "lawvm.public_claim_dependency.v1", **self._body(), "observation_root": self.observation_root}


def derive_dependency_observation(
    evaluation_id: str,
    dependency_kind: str,
    expected_root: str,
    observed_root: str | None,
) -> ClaimDependencyObservation:
    """Derive a status from exact roots; no source/prose fallback is allowed."""

    if observed_root is None:
        status = "missing"
    else:
        try:
            _hash(observed_root, "observed_root")
        except PublicClaimSurfaceError:
            status = "invalid"
        else:
            status = "stable" if observed_root == expected_root else "stale"
    return ClaimDependencyObservation(evaluation_id=evaluation_id, dependency_kind=dependency_kind, expected_root=expected_root, observed_root=observed_root, status=status)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PublicClaimBinding:
    """Exact declaration/result/report binding used by projections."""

    manifest_root: str
    claim_id: str
    claim_body_hash: str
    evaluation_id: str
    report_root: str
    context_id: str
    policy_root: str
    binding_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        fields = (
            ("manifest_root", self.manifest_root),
            ("claim_body_hash", self.claim_body_hash),
            ("evaluation_id", self.evaluation_id),
            ("report_root", self.report_root),
            ("context_id", self.context_id),
            ("policy_root", self.policy_root),
        )
        for field_name, value in fields:
            _hash(value, f"binding.{field_name}")
        claim_id = _token(self.claim_id, "binding.claim_id")
        object.__setattr__(self, "claim_id", claim_id)
        object.__setattr__(self, "binding_root", leaf_hash(_BINDING_DOMAIN, self._body()))

    def _body(self) -> dict[str, JsonValue]:
        return {
            "manifest_root": self.manifest_root,
            "claim_id": self.claim_id,
            "claim_body_hash": self.claim_body_hash,
            "evaluation_id": self.evaluation_id,
            "report_root": self.report_root,
            "context_id": self.context_id,
            "policy_root": self.policy_root,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {"schema": "lawvm.public_claim_binding.v1", **self._body(), "binding_root": self.binding_root}


def bind_public_claim_evaluation(
    manifest: ClaimSurfaceManifest,
    report: PublicClaimEvaluationReport,
    evaluation: PublicClaimEvaluation,
) -> tuple[PublicClaimBinding | None, tuple[PublicClaimSurfaceResidual, ...]]:
    """Bind one row only after checking declaration, context, policy, and report."""

    residuals: list[PublicClaimSurfaceResidual] = []
    declared = next((claim for claim in manifest.claims if claim.claim_id == evaluation.claim_id), None)
    if declared is None:
        residuals.append(
            PublicClaimSurfaceResidual(
                code=SurfaceResidualCode.CLAIM_NOT_DECLARED,
                subject=evaluation.claim_id,
                detail="evaluation claim id is absent from the exact declaration manifest",
            )
        )
    elif declared.claim_body_hash != evaluation.claim_body_hash:
        residuals.append(
            PublicClaimSurfaceResidual(
                code=SurfaceResidualCode.CLAIM_BODY_MISMATCH,
                subject=evaluation.claim_id,
                detail="evaluation claim body hash differs from the declared ClaimSpec",
            )
        )
    if report.manifest_root != manifest.manifest_root or evaluation.manifest_root != manifest.manifest_root:
        residuals.append(
            PublicClaimSurfaceResidual(
                code=SurfaceResidualCode.REPORT_MANIFEST_MISMATCH,
                subject=evaluation.claim_id,
                detail="report/evaluation manifest root is not the exact declaration root",
            )
        )
    if report.context_id != evaluation.context_id:
        residuals.append(
            PublicClaimSurfaceResidual(
                code=SurfaceResidualCode.REPORT_CONTEXT_MISMATCH,
                subject=evaluation.claim_id,
                detail="report context does not match the evaluation context",
            )
        )
    if report.policy_root != evaluation.policy_root:
        residuals.append(
            PublicClaimSurfaceResidual(
                code=SurfaceResidualCode.REPORT_POLICY_MISMATCH,
                subject=evaluation.claim_id,
                detail="report policy does not match the evaluation policy",
            )
        )
    report_row = next(
        (row for row in report.rows if row.evaluation_id == evaluation.evaluation_id),
        None,
    )
    if report_row is None:
        residuals.append(
            PublicClaimSurfaceResidual(
                code=SurfaceResidualCode.MISSING_PROJECTION_ROW,
                subject=evaluation.claim_id,
                detail="evaluation is not present in the committed report rows",
                references=(evaluation.evaluation_id,),
            )
        )
    elif report_row._semantic_body() != evaluation._semantic_body():
        # The report commits row ids, while the supplied evaluation carries
        # the wording/result payload used by projection.  A hostile or stale
        # row can retain its old id after its semantic body is changed; do
        # not let an id-only join project that uncommitted payload.
        residuals.append(
            PublicClaimSurfaceResidual(
                code=SurfaceResidualCode.REPORT_EVALUATION_BODY_MISMATCH,
                subject=evaluation.claim_id,
                detail="report row semantic body differs from the supplied evaluation",
                references=(evaluation.evaluation_id,),
            )
        )
    if residuals:
        return None, tuple(residuals)
    return (
        PublicClaimBinding(
            manifest_root=manifest.manifest_root,
            claim_id=evaluation.claim_id,
            claim_body_hash=evaluation.claim_body_hash,
            evaluation_id=evaluation.evaluation_id,
            report_root=report.report_root,
            context_id=evaluation.context_id,
            policy_root=evaluation.policy_root,
        ),
        (),
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PublicClaimProjection:
    """Rebuildable wording/projection row; never a semantic authority carrier."""

    binding: PublicClaimBinding
    public_sentence: str
    result_state: EvaluationVerdict
    lifecycle_status: PublicClaimLifecycleStatus
    context_bindings: tuple[tuple[str, str], ...]
    disclosed_atoms: tuple[str, ...]
    non_guarantees: tuple[str, ...]
    schema_binding: PublicSchemaContextBinding | None = None
    projection_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.binding) is not PublicClaimBinding:
            raise PublicClaimSurfaceError("projection binding must be PublicClaimBinding")
        sentence = _text(self.public_sentence, "projection.public_sentence")
        if not isinstance(self.result_state, EvaluationVerdict):
            raise PublicClaimSurfaceError("projection result_state must EvaluationVerdict")
        if not isinstance(self.lifecycle_status, PublicClaimLifecycleStatus):
            raise PublicClaimSurfaceError("projection lifecycle_status must PublicClaimLifecycleStatus")
        if self.schema_binding is not None and type(self.schema_binding) is not PublicSchemaContextBinding:
            raise PublicClaimSurfaceError("projection schema_binding must PublicSchemaContextBinding or None")
        if type(self.context_bindings) is not tuple:
            raise PublicClaimSurfaceError("projection context_bindings must be tuple")
        context = tuple((_token(key, "projection.context key"), _text(value, "projection.context value")) for key, value in self.context_bindings)
        if len({key for key, _ in context}) != len(context):
            raise PublicClaimSurfaceError("projection context keys must be unique")
        disclosed = _tokens(self.disclosed_atoms, "projection.disclosed_atoms")
        non_guarantees = _tokens(self.non_guarantees, "projection.non_guarantees")
        object.__setattr__(self, "public_sentence", sentence)
        object.__setattr__(self, "context_bindings", tuple(sorted(context)))
        object.__setattr__(self, "disclosed_atoms", disclosed)
        object.__setattr__(self, "non_guarantees", non_guarantees)
        object.__setattr__(self, "projection_root", leaf_hash(_PROJECTION_DOMAIN, self._body()))

    def _body(self) -> dict[str, JsonValue]:
        return {
            "binding_root": self.binding.binding_root,
            "public_sentence": self.public_sentence,
            "result_state": self.result_state.value,
            "lifecycle_status": self.lifecycle_status.value,
            "context_bindings": [[key, value] for key, value in self.context_bindings],
            "disclosed_atoms": list(self.disclosed_atoms),
            "non_guarantees": list(self.non_guarantees),
            "schema_binding_root": self.schema_binding.binding_root if self.schema_binding is not None else None,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.public_claim_projection.v1",
            **self._body(),
            "schema_binding": self.schema_binding.to_canonical_dict() if self.schema_binding is not None else None,
            "projection_root": self.projection_root,
        }


def project_public_claim(
    manifest: ClaimSurfaceManifest,
    report: PublicClaimEvaluationReport,
    evaluation: PublicClaimEvaluation,
    context: ClaimContext,
    *,
    lifecycle: PublicClaimLifecycleProjection | None = None,
    schema_registry: PublicSchemaRegistry | None = None,
    schema_id: str | None = None,
) -> tuple[PublicClaimProjection | None, tuple[PublicClaimSurfaceResidual, ...]]:
    """Project one exact evaluation using declaration wording and lifecycle state."""

    binding, residuals = bind_public_claim_evaluation(manifest, report, evaluation)
    if binding is None:
        return None, residuals
    if context.context_id != evaluation.context_id:
        return None, (
            *residuals,
            PublicClaimSurfaceResidual(
                code=SurfaceResidualCode.REPORT_CONTEXT_MISMATCH,
                subject=evaluation.claim_id,
                detail="supplied ClaimContext is not the exact evaluation context",
            ),
        )
    if not context.context_id_matches_body():
        # The projection carries context bindings as disclosed evidence.  A
        # stale context commitment must be rejected before those bindings can
        # reach a rebuildable public row, even when the old id still matches
        # the report/evaluation.
        return None, (
            *residuals,
            PublicClaimSurfaceResidual(
                code=SurfaceResidualCode.CONTEXT_ID_MISMATCH,
                subject=evaluation.claim_id,
                detail="supplied ClaimContext context_id does not rederive from the exact typed context bindings",
                references=(),
            ),
        )
    claim = next(item for item in manifest.claims if item.claim_id == evaluation.claim_id)
    schema_binding: PublicSchemaContextBinding | None = None
    if schema_registry is not None or schema_id is not None:
        if schema_registry is None or schema_id is None:
            return None, (
                PublicClaimSurfaceResidual(
                    code=SurfaceResidualCode.SCHEMA_DESCRIPTOR_MISSING,
                    subject=evaluation.claim_id,
                    detail="schema_registry and schema_id must be supplied together",
                ),
            )
        schema_binding, schema_residuals = bind_public_schema_context(
            context,
            schema_registry,
            schema_id,
        )
        if schema_binding is None:
            return None, schema_residuals
    lifecycle_status = evaluation.lifecycle_status
    if lifecycle is not None:
        status = lifecycle.status_for(evaluation.evaluation_id)
        if status is None:
            return None, (
                PublicClaimSurfaceResidual(
                    code=SurfaceResidualCode.LIFECYCLE_RESULT_MISSING,
                    subject=evaluation.claim_id,
                    detail="lifecycle projection has no status for the evaluation",
                    references=(evaluation.evaluation_id,),
                ),
            )
        lifecycle_status = status.status
    disclosed = tuple(
        sorted(
            {
                assessment.atom.value
                for assessment in (*evaluation.requirements, *evaluation.disclosures)
                if assessment.verdict
                in {
                    EvaluationVerdict.NOT_COMPUTED,
                    EvaluationVerdict.UNSUPPORTED,
                    EvaluationVerdict.UNCHECKABLE,
                    EvaluationVerdict.BLOCKED,
                }
            }
        )
    )
    return (
        PublicClaimProjection(
            binding=binding,
            public_sentence=claim.public_sentence,
            result_state=evaluation.evaluator_verdict,
            lifecycle_status=lifecycle_status,
            context_bindings=tuple((item.key, item.value) for item in context.bindings),
            disclosed_atoms=disclosed,
            non_guarantees=tuple(sorted(set((*claim.allowed_non_guarantees, *evaluation.non_guarantees)))),
            schema_binding=schema_binding,
        ),
        (),
    )


def check_implication_results(
    manifest: ClaimSurfaceManifest,
    implications: Sequence[PublicClaimImplication],
    evaluations: Sequence[PublicClaimEvaluation],
    context_projections: Sequence[PublicClaimContextProjection] = (),
    rule_registry: PublicClaimImplicationRegistry | None = None,
) -> tuple[PublicClaimSurfaceResidual, ...]:
    """Check positive implication edges without changing any evaluation.

    An implication's context root is a reference, not a proof.  The optional
    typed projection tuple is therefore required for a positive edge to be
    established.  The same applies to ``rule_id``: only an exact edge bound
    by the manifest-rooted registry may establish a positive implication.
    Keeping both inputs optional preserves the read-only audit API: omitted
    owners become typed residuals rather than guessed authority.
    """

    if type(manifest) is not ClaimSurfaceManifest:
        raise PublicClaimSurfaceError(
            "manifest must be exactly ClaimSurfaceManifest"
        )
    if any(type(edge) is not PublicClaimImplication for edge in implications):
        raise PublicClaimSurfaceError(
            "implications must contain exact PublicClaimImplication carriers"
        )
    if any(type(row) is not PublicClaimEvaluation for row in evaluations):
        raise PublicClaimSurfaceError(
            "evaluations must contain exact PublicClaimEvaluation carriers"
        )
    if type(context_projections) is not tuple or any(
        type(item) is not PublicClaimContextProjection for item in context_projections
    ):
        raise PublicClaimSurfaceError(
            "context_projections must be exactly tuple[PublicClaimContextProjection, ...]"
        )

    residuals = list(validate_implication_graph(manifest, implications))
    registry_residuals = validate_implication_rule_registry(manifest, rule_registry)
    residuals.extend(registry_residuals)
    registry_valid = not registry_residuals

    # The stored projection root is a commitment, not an authority-bearing
    # field.  Re-derive it at this waist so a tampered frozen carrier cannot
    # match an edge merely by retaining its old root value.
    valid_context_projections: list[PublicClaimContextProjection] = []
    for projection in context_projections:
        recomputed_root = projection.recompute_projection_root()
        if recomputed_root != projection.projection_root:
            residuals.append(
                PublicClaimSurfaceResidual(
                    code=SurfaceResidualCode.CONTEXT_PROJECTION_ROOT_MISMATCH,
                    subject=projection.rule_id,
                    detail="context projection root does not rederive from its exact typed body",
                    references=(projection.projection_root, recomputed_root),
                )
            )
            continue
        valid_context_projections.append(projection)
    # Keep every result for an exact claim/context subject.  A mapping
    # comprehension here would silently let list order choose a winner when
    # two current evaluator rows are supplied, which would erase a duplicate
    # or contradiction before the typed surface can report it.
    rows: dict[tuple[str, str], list[PublicClaimEvaluation]] = {}
    residuals_by_subject: dict[tuple[str, str], PublicClaimSurfaceResidual] = {}
    for row in evaluations:
        rows.setdefault((row.claim_id, row.context_id), []).append(row)
    for (claim_id, context_id), subject_rows in rows.items():
        if len(subject_rows) < 2:
            continue
        verdicts = {row.evaluator_verdict for row in subject_rows}
        contradictory = len(verdicts) > 1
        code = (
            SurfaceResidualCode.CONTRADICTORY_IMPLICATION_RESULT
            if contradictory
            else SurfaceResidualCode.DUPLICATE_IMPLICATION_RESULT
        )
        detail = (
            "multiple current evaluator rows for one exact claim/context have incompatible verdicts"
            if contradictory
            else "multiple current evaluator rows for one exact claim/context cannot be ordered by input"
        )
        residuals_by_subject[(claim_id, context_id)] = PublicClaimSurfaceResidual(
            code=code,
            subject=claim_id,
            detail=detail,
            references=(
                *sorted({row.evaluation_id for row in subject_rows}),
                f"count:{len(subject_rows)}",
            ),
        )
    residuals.extend(residuals_by_subject.values())
    for edge in implications:
        for (claim_id, context_id), subject_rows in tuple(rows.items()):
            if claim_id != edge.antecedent_claim_id:
                continue
            # A duplicate/contradictory subject was retained above as a
            # residual; it cannot establish an implication by incidental row
            # order.
            if len(subject_rows) != 1:
                continue
            row = subject_rows[0]
            if row.evaluator_verdict not in {EvaluationVerdict.ESTABLISHED, EvaluationVerdict.QUALIFIED}:
                continue
            if not registry_valid:
                continue
            registered_rule = rule_registry.rule_for(edge.rule_id) if rule_registry is not None else None
            if registered_rule is None:
                residuals.append(
                    PublicClaimSurfaceResidual(
                        code=SurfaceResidualCode.IMPLICATION_RULE_UNREGISTERED,
                        subject=edge.rule_id,
                        detail="positive implication rule id is absent from the validated manifest-bound registry",
                        references=(edge.implication_root,),
                    )
                )
                continue
            if registered_rule.recompute_implication_root() != edge.recompute_implication_root():
                residuals.append(
                    PublicClaimSurfaceResidual(
                        code=SurfaceResidualCode.IMPLICATION_RULE_REGISTRY_MISMATCH,
                        subject=edge.rule_id,
                        detail="positive implication edge body differs from its registered rule body",
                        references=(registered_rule.implication_root, edge.implication_root),
                    )
                )
                continue
            edge_projections = tuple(
                projection
                for projection in valid_context_projections
                if projection.rule_id == edge.rule_id
                and projection.projection_root == edge.context_projection_root
            )
            if not edge_projections:
                residuals.append(
                    PublicClaimSurfaceResidual(
                        code=SurfaceResidualCode.CONTEXT_PROJECTION_MISSING,
                        subject=edge.antecedent_claim_id,
                        detail="positive implication has no exact typed context projection witness",
                        references=(edge.rule_id, edge.context_projection_root, context_id),
                    )
                )
                continue
            matching_projections = tuple(
                projection
                for projection in edge_projections
                if projection.antecedent_context_id == context_id
            )
            if not matching_projections:
                residuals.append(
                    PublicClaimSurfaceResidual(
                        code=SurfaceResidualCode.CONTEXT_PROJECTION_MISMATCH,
                        subject=edge.antecedent_claim_id,
                        detail="context projection witness does not bind the positive antecedent context",
                        references=(edge.rule_id, edge.context_projection_root, context_id),
                    )
                )
                continue
            if len(matching_projections) != 1:
                # ``PublicClaimContextProjection`` roots are content-addressed,
                # so duplicate identical witnesses are harmless; distinct
                # witnesses cannot share a root.  The explicit count keeps a
                # future mutable/lookalike carrier from selecting by order.
                residuals.append(
                    PublicClaimSurfaceResidual(
                        code=SurfaceResidualCode.CONTEXT_PROJECTION_MISMATCH,
                        subject=edge.antecedent_claim_id,
                        detail="positive implication has multiple exact context projection witnesses",
                        references=(
                            edge.rule_id,
                            edge.context_projection_root,
                            f"count:{len(matching_projections)}",
                        ),
                    )
                )
                continue
            consequent_context_id = matching_projections[0].consequent_context_id
            consequent_rows = rows[
                (edge.consequent_claim_id, consequent_context_id)
            ] if (edge.consequent_claim_id, consequent_context_id) in rows else []
            if len(consequent_rows) != 1 or consequent_rows[0].evaluator_verdict not in {EvaluationVerdict.ESTABLISHED, EvaluationVerdict.QUALIFIED}:
                residuals.append(
                    PublicClaimSurfaceResidual(
                        code=SurfaceResidualCode.IMPLICATION_UNPROVED,
                        subject=edge.antecedent_claim_id,
                        detail="positive antecedent does not have a positive projected-context consequent",
                        references=(edge.rule_id, edge.consequent_claim_id, consequent_context_id),
                    )
                )
    return tuple(sorted({item.residual_id: item for item in residuals}.values(), key=lambda item: item.residual_id))


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PublicClaimProjectionBatch:
    rows: tuple[PublicClaimProjection, ...]
    residuals: tuple[PublicClaimSurfaceResidual, ...]
    projection_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.rows) is not tuple or not all(type(row) is PublicClaimProjection for row in self.rows):
            raise PublicClaimSurfaceError("projection batch rows must be typed tuple")
        if type(self.residuals) is not tuple or not all(type(item) is PublicClaimSurfaceResidual for item in self.residuals):
            raise PublicClaimSurfaceError("projection batch residuals must be typed tuple")
        keys = tuple(row.binding.evaluation_id for row in self.rows)
        if len(keys) != len(set(keys)):
            raise PublicClaimSurfaceError("projection batch cannot contain duplicate evaluation ids")
        object.__setattr__(self, "projection_root", leaf_hash(_PROJECTION_DOMAIN, self._body()))

    def _body(self) -> dict[str, JsonValue]:
        return {
            "rows": [row.projection_root for row in self.rows],
            "residuals": [item.residual_id for item in self.residuals],
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.public_claim_projection_batch.v1",
            "rows": [row.to_canonical_dict() for row in self.rows],
            "residuals": [item.to_canonical_dict() for item in self.residuals],
            "projection_root": self.projection_root,
        }


def project_public_claim_report(
    manifest: ClaimSurfaceManifest,
    report: PublicClaimEvaluationReport,
    context: ClaimContext,
    *,
    lifecycle: PublicClaimLifecycleProjection | None = None,
    schema_registry: PublicSchemaRegistry | None = None,
    schema_id: str | None = None,
) -> PublicClaimProjectionBatch:
    """Project every report row, retaining rejected/missing rows as residuals."""

    rows: list[PublicClaimProjection] = []
    residuals: list[PublicClaimSurfaceResidual] = []
    for evaluation in report.rows:
        projection, row_residuals = project_public_claim(
            manifest,
            report,
            evaluation,
            context,
            lifecycle=lifecycle,
            schema_registry=schema_registry,
            schema_id=schema_id,
        )
        residuals.extend(row_residuals)
        if projection is not None:
            rows.append(projection)
    # The canonical evaluation report conserves every declaration across the
    # row and rejection lanes.  A rejection has no wording/result row to
    # project, but dropping it here would make the downstream projection
    # account claim a smaller universe than the committed report.  Retain the
    # typed rejection id as a read-only residual; never synthesize a public
    # sentence or result state for a rejected claim.
    for rejection in report.rejections:
        residuals.append(
            PublicClaimSurfaceResidual(
                code=SurfaceResidualCode.CLAIM_REJECTED,
                subject=rejection.claim_id,
                detail="manifest claim was retained as a typed evaluation rejection; no projection row is emitted",
                references=(rejection.rejection_id,),
            )
        )
    represented = {row.claim_id for row in report.rows}
    for claim in manifest.claims:
        if claim.claim_id not in represented and not any(item.claim_id == claim.claim_id for item in report.rejections):
            residuals.append(
                PublicClaimSurfaceResidual(
                    code=SurfaceResidualCode.MISSING_PROJECTION_ROW,
                    subject=claim.claim_id,
                    detail="manifest claim has neither an evaluation row nor a typed rejection",
                )
            )
    return PublicClaimProjectionBatch(rows=tuple(sorted(rows, key=lambda row: row.binding.claim_id)), residuals=tuple(residuals))


def rebuild_public_claim_projection(
    manifest: ClaimSurfaceManifest,
    report: PublicClaimEvaluationReport,
    evaluation: PublicClaimEvaluation,
    context: ClaimContext,
    expected: PublicClaimProjection,
    *,
    lifecycle: PublicClaimLifecycleProjection | None = None,
    schema_registry: PublicSchemaRegistry | None = None,
    schema_id: str | None = None,
) -> tuple[PublicClaimProjection | None, tuple[PublicClaimSurfaceResidual, ...]]:
    """Rebuild one projection and retain a mutated-root residual.

    The expected row is never used as an input to derive wording or result
    state.  It is only a committed output commitment against which the fresh
    projection is compared.
    """

    if type(expected) is not PublicClaimProjection:
        raise PublicClaimSurfaceError("expected projection must be exactly PublicClaimProjection")
    rebuilt, residuals = project_public_claim(
        manifest,
        report,
        evaluation,
        context,
        lifecycle=lifecycle,
        schema_registry=schema_registry,
        schema_id=schema_id,
    )
    if rebuilt is None:
        return None, residuals
    if rebuilt.projection_root != expected.projection_root:
        return rebuilt, (
            *residuals,
            PublicClaimSurfaceResidual(
                code=SurfaceResidualCode.PROJECTION_ROOT_MISMATCH,
                subject=evaluation.claim_id,
                detail="projection root does not rederive from the exact declaration/report/context carriers",
                references=(expected.projection_root, rebuilt.projection_root),
            ),
        )
    return rebuilt, residuals


def rebuild_public_claim_report(
    manifest: ClaimSurfaceManifest,
    report: PublicClaimEvaluationReport,
    context: ClaimContext,
    expected: PublicClaimProjectionBatch,
    *,
    lifecycle: PublicClaimLifecycleProjection | None = None,
    schema_registry: PublicSchemaRegistry | None = None,
    schema_id: str | None = None,
) -> tuple[PublicClaimProjectionBatch, tuple[PublicClaimSurfaceResidual, ...]]:
    """Rebuild a projection batch and check its committed batch root."""

    if type(expected) is not PublicClaimProjectionBatch:
        raise PublicClaimSurfaceError("expected projection batch must be exactly PublicClaimProjectionBatch")
    rebuilt = project_public_claim_report(
        manifest,
        report,
        context,
        lifecycle=lifecycle,
        schema_registry=schema_registry,
        schema_id=schema_id,
    )
    residuals = list(rebuilt.residuals)
    if rebuilt.projection_root != expected.projection_root:
        residuals.append(
            PublicClaimSurfaceResidual(
                code=SurfaceResidualCode.PROJECTION_ROOT_MISMATCH,
                subject=report.context_id,
                detail="projection batch root does not rederive from the exact report/context carriers",
                references=(expected.projection_root, rebuilt.projection_root),
            )
        )
    return rebuilt, tuple(sorted({item.residual_id: item for item in residuals}.values(), key=lambda item: item.residual_id))


__all__ = [
    "ClaimDependencyObservation",
    "PublicClaimBinding",
    "PublicClaimContextProjection",
    "PublicClaimImplication",
    "PublicClaimImplicationRegistry",
    "PublicClaimRuleRegistry",
    "PublicClaimProjection",
    "PublicClaimProjectionBatch",
    "PublicClaimSurfaceError",
    "PublicClaimSurfaceResidual",
    "PublicSchemaAuthority",
    "PublicSchemaContextBinding",
    "PublicSchemaConsumerCrosswalk",
    "PublicSchemaDescriptor",
    "PublicSchemaPlane",
    "PublicSchemaQualificationReport",
    "PublicSchemaQualificationStatus",
    "PublicSchemaRebuild",
    "PublicSchemaRegistry",
    "PublicSchemaRegistryResidual",
    "SurfaceResidualCode",
    "bind_public_claim_evaluation",
    "bind_public_schema_context",
    "build_public_claim_projection_ratification",
    "admit_owner_public_schema_qualification",
    "check_implication_results",
    "check_public_schema_boundary_ratification",
    "check_public_schema_registry",
    "derive_dependency_observation",
    "project_public_claim",
    "project_public_claim_report",
    "qualify_public_schema_projection",
    "rebuild_public_claim_projection",
    "rebuild_public_claim_report",
    "validate_implication_graph",
    "validate_implication_rule_registry",
]
