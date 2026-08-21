"""Per-boundary public-schema owner ratification carriers.

Shared machinery for naming an owner, version policy, consumer census,
migration/crosswalk evidence, and rebuild proof on one public schema
boundary.  Checkers and registry binding live in
:mod:`lawvm.core.public_claim_surface` so this module stays a carrier
surface without importing the registry owner (avoids universal ownership
and keeps import reachability honest).

Ratification never grants mutation, replay, or execution authority.
"""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar

from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash

PUBLIC_SCHEMA_RATIFICATION_SCHEMA_ID = "lawvm.public_schema_boundary_ratification.v1"
PUBLIC_SCHEMA_RATIFICATION_DOMAIN = "lawvm.public_schema_ratification.v1"

# Landed owner for the public-claim projection boundary exercised by
# ``project_public_claim`` / ``qualify_public_schema_projection``.
PUBLIC_CLAIM_PROJECTION_SCHEMA_OWNER_ID = (
    "lawvm.core.public_claim_surface.project_public_claim"
)
PUBLIC_CLAIM_PROJECTION_VERSION_POLICY_ID = (
    "lawvm.public_schema.version_policy.exact.v1"
)
PUBLIC_CLAIM_PROJECTION_MIGRATION_RULE_ID = (
    "lawvm.public_schema.migration.no_predecessor.v1"
)


class PublicSchemaRatificationError(ValueError):
    """Malformed ratification carrier or checker protocol failure."""


class PublicSchemaVersionPolicyKind(StrEnum):
    """How a ratified boundary admits version identity."""

    EXACT = "exact"


class PublicSchemaMigrationDisposition(StrEnum):
    """Collision/split/merge/retirement posture for one boundary migration."""

    NO_PREDECESSOR = "no_predecessor"
    CROSSWALK = "crosswalk"
    RETIRED = "retired"


def _token(value: str, field_name: str) -> str:
    if type(value) is not str:
        raise PublicSchemaRatificationError(f"{field_name} must be exactly str")
    if not value.strip() or value != value.strip() or "\x00" in value:
        raise PublicSchemaRatificationError(f"{field_name} must be canonical text")
    if any(char.isspace() for char in value):
        raise PublicSchemaRatificationError(f"{field_name} must not contain whitespace")
    return value


def _hash(value: str, field_name: str) -> str:
    text = _token(value, field_name)
    if not text.startswith("sha256:") or len(text) != 71:
        raise PublicSchemaRatificationError(f"{field_name} must be a sha256 content hash")
    try:
        int(text[len("sha256:") :], 16)
    except ValueError as exc:
        raise PublicSchemaRatificationError(
            f"{field_name} must contain hexadecimal digest"
        ) from exc
    return text


def _tokens(values: tuple[str, ...], field_name: str) -> tuple[str, ...]:
    if type(values) is not tuple:
        raise PublicSchemaRatificationError(f"{field_name} must be exactly tuple[str, ...]")
    result = tuple(_token(item, f"{field_name}[{index}]") for index, item in enumerate(values))
    if len(result) != len(set(result)):
        raise PublicSchemaRatificationError(f"{field_name} must not contain duplicates")
    return result


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PublicSchemaMigrationEvidence:
    """Migration/crosswalk evidence for one ratified boundary.

    ``NO_PREDECESSOR`` is the first-owner case: no migration implementation
    root is required.  ``CROSSWALK`` requires an implementation root and a
    crosswalk rule id bound to the consumer crosswalk.
    """

    disposition: PublicSchemaMigrationDisposition
    predecessor_schema_id: str | None
    migration_implementation_root: str | None
    crosswalk_rule_id: str | None
    old_population_account_root: str | None
    new_population_account_root: str | None
    evidence_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.disposition, PublicSchemaMigrationDisposition):
            raise PublicSchemaRatificationError(
                "migration disposition must be PublicSchemaMigrationDisposition"
            )
        predecessor = (
            None
            if self.predecessor_schema_id is None
            else _token(self.predecessor_schema_id, "migration.predecessor_schema_id")
        )
        migration_root = (
            None
            if self.migration_implementation_root is None
            else _hash(
                self.migration_implementation_root,
                "migration.migration_implementation_root",
            )
        )
        crosswalk_rule = (
            None
            if self.crosswalk_rule_id is None
            else _token(self.crosswalk_rule_id, "migration.crosswalk_rule_id")
        )
        old_pop = (
            None
            if self.old_population_account_root is None
            else _hash(
                self.old_population_account_root,
                "migration.old_population_account_root",
            )
        )
        new_pop = (
            None
            if self.new_population_account_root is None
            else _hash(
                self.new_population_account_root,
                "migration.new_population_account_root",
            )
        )
        if self.disposition is PublicSchemaMigrationDisposition.NO_PREDECESSOR:
            if predecessor is not None:
                raise PublicSchemaRatificationError(
                    "no_predecessor migration must omit predecessor_schema_id"
                )
            if migration_root is not None:
                raise PublicSchemaRatificationError(
                    "no_predecessor migration must omit migration_implementation_root"
                )
            if old_pop is not None or new_pop is not None:
                raise PublicSchemaRatificationError(
                    "no_predecessor migration must omit population account roots"
                )
        elif self.disposition is PublicSchemaMigrationDisposition.CROSSWALK:
            if predecessor is None:
                raise PublicSchemaRatificationError(
                    "crosswalk migration requires predecessor_schema_id"
                )
            if migration_root is None:
                raise PublicSchemaRatificationError(
                    "crosswalk migration requires migration_implementation_root"
                )
            if crosswalk_rule is None:
                raise PublicSchemaRatificationError(
                    "crosswalk migration requires crosswalk_rule_id"
                )
        elif self.disposition is PublicSchemaMigrationDisposition.RETIRED:
            if predecessor is None:
                raise PublicSchemaRatificationError(
                    "retired migration requires predecessor_schema_id"
                )
        object.__setattr__(self, "predecessor_schema_id", predecessor)
        object.__setattr__(self, "migration_implementation_root", migration_root)
        object.__setattr__(self, "crosswalk_rule_id", crosswalk_rule)
        object.__setattr__(self, "old_population_account_root", old_pop)
        object.__setattr__(self, "new_population_account_root", new_pop)
        object.__setattr__(
            self,
            "evidence_root",
            leaf_hash(PUBLIC_SCHEMA_RATIFICATION_DOMAIN + ".migration", self._body()),
        )

    def _body(self) -> dict[str, JsonValue]:
        return {
            "disposition": self.disposition.value,
            "predecessor_schema_id": self.predecessor_schema_id,
            "migration_implementation_root": self.migration_implementation_root,
            "crosswalk_rule_id": self.crosswalk_rule_id,
            "old_population_account_root": self.old_population_account_root,
            "new_population_account_root": self.new_population_account_root,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.public_schema_migration_evidence.v1",
            **self._body(),
            "evidence_root": self.evidence_root,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PublicSchemaBoundaryRatification:
    """Owner-ratified decision for exactly one public schema boundary.

    Shared ratification machinery binds owner, version policy, consumer
    census, migration evidence, and rebuild class to one descriptor root.
    It does not own every public schema in the process.
    """

    schema_id: str
    version: str
    descriptor_root: str
    registry_root: str
    owner_id: str
    version_policy: PublicSchemaVersionPolicyKind
    version_policy_id: str
    consumer_census: tuple[str, ...]
    migration: PublicSchemaMigrationEvidence
    rebuild: str
    retirement_criteria: str
    ratification_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        schema_id = _token(self.schema_id, "ratification.schema_id")
        version = _token(self.version, "ratification.version")
        descriptor_root = _hash(self.descriptor_root, "ratification.descriptor_root")
        registry_root = _hash(self.registry_root, "ratification.registry_root")
        owner_id = _token(self.owner_id, "ratification.owner_id")
        if not isinstance(self.version_policy, PublicSchemaVersionPolicyKind):
            raise PublicSchemaRatificationError(
                "ratification.version_policy must be PublicSchemaVersionPolicyKind"
            )
        version_policy_id = _token(
            self.version_policy_id, "ratification.version_policy_id"
        )
        consumers = _tokens(self.consumer_census, "ratification.consumer_census")
        if not consumers:
            raise PublicSchemaRatificationError(
                "ratification.consumer_census must be non-empty"
            )
        if type(self.migration) is not PublicSchemaMigrationEvidence:
            raise PublicSchemaRatificationError(
                "ratification.migration must be PublicSchemaMigrationEvidence"
            )
        rebuild = _token(self.rebuild, "ratification.rebuild")
        retirement = _token(self.retirement_criteria, "ratification.retirement_criteria")
        object.__setattr__(self, "schema_id", schema_id)
        object.__setattr__(self, "version", version)
        object.__setattr__(self, "descriptor_root", descriptor_root)
        object.__setattr__(self, "registry_root", registry_root)
        object.__setattr__(self, "owner_id", owner_id)
        object.__setattr__(self, "version_policy_id", version_policy_id)
        object.__setattr__(self, "consumer_census", tuple(sorted(consumers)))
        object.__setattr__(self, "rebuild", rebuild)
        object.__setattr__(self, "retirement_criteria", retirement)
        object.__setattr__(
            self,
            "ratification_root",
            leaf_hash(PUBLIC_SCHEMA_RATIFICATION_DOMAIN, self._body()),
        )

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema_id": self.schema_id,
            "version": self.version,
            "descriptor_root": self.descriptor_root,
            "registry_root": self.registry_root,
            "owner_id": self.owner_id,
            "version_policy": self.version_policy.value,
            "version_policy_id": self.version_policy_id,
            "consumer_census": list(self.consumer_census),
            "migration_root": self.migration.evidence_root,
            "rebuild": self.rebuild,
            "retirement_criteria": self.retirement_criteria,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": PUBLIC_SCHEMA_RATIFICATION_SCHEMA_ID,
            **self._body(),
            "migration": self.migration.to_canonical_dict(),
            "ratification_root": self.ratification_root,
            "authorizes_mutation": False,
            "replay_authorized": False,
            "grants_execution_permit": False,
        }


__all__ = [
    "PUBLIC_CLAIM_PROJECTION_MIGRATION_RULE_ID",
    "PUBLIC_CLAIM_PROJECTION_SCHEMA_OWNER_ID",
    "PUBLIC_CLAIM_PROJECTION_VERSION_POLICY_ID",
    "PUBLIC_SCHEMA_RATIFICATION_DOMAIN",
    "PUBLIC_SCHEMA_RATIFICATION_SCHEMA_ID",
    "PublicSchemaBoundaryRatification",
    "PublicSchemaMigrationDisposition",
    "PublicSchemaMigrationEvidence",
    "PublicSchemaRatificationError",
    "PublicSchemaVersionPolicyKind",
]
