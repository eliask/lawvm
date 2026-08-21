"""Production-path determinism matrix (IAE-04 elevation).

For each supported production path, this owner declares:

* the **bound inputs** that must yield bit-identical (or declared-kind)
  outputs when held fixed;
* every **ambient / non-deterministic ingress** dimension with a closed
  disposition: bound into identity, proven irrelevant by metamorphic
  comparison, or typed as an ambient residual when unbound.

A dimension may be declared ``proven_irrelevant`` only when a registered
metamorphic witness exists.  Unbound ambient ingress that is not proven
irrelevant must surface as a :class:`~lawvm.core.stage_result.Residual` —
never as silent divergence.

This module extends the existing harness owners rather than inventing
parallel ones:

* stage CAS identity roots / closed dependency schemas
  (:mod:`lawvm.core.stage_dependency_schema`,
  :class:`~lawvm.core.stage_artifact_store.StageSpec`);
* run-twice bit-identity
  (:mod:`lawvm.core.replay_determinism_audit`);
* certificate leaf hashing
  (:func:`lawvm.core.certificate_hashing.leaf_hash`).

It does **not** own retry/idempotence budgets, projection-loss receipts,
immutable source snapshots, or distribution/branch gates.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from lawvm.core.stage_result import Residual

DETERMINISM_MATRIX_SCHEMA_ID: Final = "lawvm.determinism_matrix.v1"
AMBIENT_INGRESS_RESIDUAL_KIND: Final = "ambient_ingress_unbound"

# ---------------------------------------------------------------------------
# Closed ambient-dimension universe (Pro §20)
# ---------------------------------------------------------------------------


class AmbientDimension(StrEnum):
    """Environment / scheduling ingress that can perturb durable outputs."""

    PROCESS_SCHEDULING = "process_scheduling"
    WORKER_COUNT = "worker_count"
    INPUT_PERMUTATION = "input_permutation"
    HASH_SEED = "hash_seed"
    LOCALE = "locale"
    TIMEZONE_CLOCK = "timezone_clock"
    FILESYSTEM_ENUMERATION = "filesystem_enumeration"
    CACHE_STATE = "cache_state"
    OPTIONAL_DEPENDENCIES = "optional_dependencies"
    INTERPRETER_VERSION = "interpreter_version"
    EXTERNAL_TOOL_VERSION = "external_tool_version"
    CPU_PLATFORM = "cpu_platform"


class DimensionDisposition(StrEnum):
    """How one ambient dimension is owned for one production path."""

    BOUND = "bound"
    PROVEN_IRRELEVANT = "proven_irrelevant"
    AMBIENT_RESIDUAL = "ambient_residual"


class OutputIdentityKind(StrEnum):
    """What "identical outputs" means for the path (IAE-04 classification)."""

    BIT_IDENTICAL = "bit_identical"
    SET_ROOT = "set_root"
    NAMED = "named"
    IMPLEMENTATION_PRIVATE = "implementation_private"


class MetamorphicComparison(StrEnum):
    """What a metamorphic irrelevance witness must prove equal."""

    IDENTITY_EQUAL = "identity_equal"
    CONTENT_HASH_EQUAL = "content_hash_equal"


# Production path ids (stable; no lane/queue coordinates).
PATH_STAGE_CAS_IDENTITY: Final = "stage.cas_identity"
PATH_STAGE_CITED_SCOPE_QUERY: Final = "stage.cited_scope_query"
PATH_REPLAY_MATERIALIZATION: Final = "replay.materialization"
PATH_CERTIFICATE_LEAF_HASH: Final = "certificate.leaf_hash"
PATH_COMPILE_DOSSIER_IDENTITY: Final = "compile.dossier_identity"

_ALL_AMBIENT: Final[tuple[AmbientDimension, ...]] = tuple(AmbientDimension)


def _require_text(name: str, value: str) -> str:
    if type(value) is not str or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    if value != value.strip():
        raise ValueError(f"{name} must not have surrounding whitespace")
    return value


@dataclass(frozen=True, slots=True, match_args=False)
class BoundInputRole:
    """One declared input role that must be held fixed for path determinism."""

    role: str

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "role",
            _require_text("BoundInputRole.role", self.role),
        )


@dataclass(frozen=True, slots=True, match_args=False)
class MetamorphicWitness:
    """Registered proof that a dimension does not affect a path's identity.

    Construction of the matrix refuses ``proven_irrelevant`` without a
    witness whose ``path_id`` and ``dimension`` match.  Runtime checks use
    :func:`assert_metamorphic_irrelevance`.
    """

    witness_id: str
    path_id: str
    dimension: AmbientDimension
    comparison: MetamorphicComparison

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "witness_id",
            _require_text("MetamorphicWitness.witness_id", self.witness_id),
        )
        object.__setattr__(
            self,
            "path_id",
            _require_text("MetamorphicWitness.path_id", self.path_id),
        )
        if type(self.dimension) is not AmbientDimension:
            raise TypeError("MetamorphicWitness.dimension must be AmbientDimension")
        if type(self.comparison) is not MetamorphicComparison:
            raise TypeError(
                "MetamorphicWitness.comparison must be MetamorphicComparison"
            )


@dataclass(frozen=True, slots=True, match_args=False)
class ProductionPathDeterminismRow:
    """Determinism contract for one supported production path."""

    path_id: str
    owner_module: str
    bound_inputs: tuple[BoundInputRole, ...]
    ambient_dispositions: tuple[tuple[AmbientDimension, DimensionDisposition], ...]
    output_identity: OutputIdentityKind

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "path_id",
            _require_text("ProductionPathDeterminismRow.path_id", self.path_id),
        )
        object.__setattr__(
            self,
            "owner_module",
            _require_text(
                "ProductionPathDeterminismRow.owner_module", self.owner_module
            ),
        )
        inputs = tuple(self.bound_inputs)
        if not inputs:
            raise ValueError(
                "ProductionPathDeterminismRow.bound_inputs must be non-empty"
            )
        if any(type(item) is not BoundInputRole for item in inputs):
            raise TypeError(
                "ProductionPathDeterminismRow.bound_inputs must be BoundInputRole"
            )
        roles = tuple(item.role for item in inputs)
        if roles != tuple(sorted(set(roles))):
            raise ValueError(
                "ProductionPathDeterminismRow.bound_inputs roles must be "
                "unique and sorted"
            )
        object.__setattr__(self, "bound_inputs", inputs)
        if type(self.output_identity) is not OutputIdentityKind:
            raise TypeError(
                "ProductionPathDeterminismRow.output_identity must be "
                "OutputIdentityKind"
            )
        pairs = tuple(self.ambient_dispositions)
        if any(
            type(dim) is not AmbientDimension
            or type(disp) is not DimensionDisposition
            for dim, disp in pairs
        ):
            raise TypeError(
                "ambient_dispositions must be (AmbientDimension, "
                "DimensionDisposition) pairs"
            )
        dims = tuple(dim for dim, _disp in pairs)
        if dims != tuple(sorted(set(dims), key=lambda d: d.value)):
            raise ValueError(
                "ambient_dispositions dimensions must be unique and sorted "
                "by value"
            )
        missing = tuple(
            sorted(
                (dim for dim in _ALL_AMBIENT if dim not in dims),
                key=lambda d: d.value,
            )
        )
        if missing:
            raise ValueError(
                f"ProductionPathDeterminismRow {self.path_id!r} missing "
                f"ambient dispositions for {tuple(d.value for d in missing)!r}"
            )
        object.__setattr__(self, "ambient_dispositions", pairs)

    def disposition_for(self, dimension: AmbientDimension) -> DimensionDisposition:
        for dim, disp in self.ambient_dispositions:
            if dim is dimension:
                return disp
        raise KeyError(dimension)

    @property
    def bound_roles(self) -> frozenset[str]:
        return frozenset(item.role for item in self.bound_inputs)


class DeterminismMatrixError(ValueError):
    """Matrix incomplete, open, or missing a required metamorphic witness."""


@dataclass(frozen=True, slots=True, match_args=False)
class DeterminismMatrix:
    """Closed registry of production-path determinism rows + witnesses."""

    schema_id: str
    rows: tuple[ProductionPathDeterminismRow, ...]
    witnesses: tuple[MetamorphicWitness, ...]

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "schema_id",
            _require_text("DeterminismMatrix.schema_id", self.schema_id),
        )
        rows = tuple(self.rows)
        if not rows:
            raise ValueError("DeterminismMatrix.rows must be non-empty")
        if any(type(row) is not ProductionPathDeterminismRow for row in rows):
            raise TypeError("DeterminismMatrix.rows must be ProductionPathDeterminismRow")
        path_ids = tuple(row.path_id for row in rows)
        if path_ids != tuple(sorted(set(path_ids))):
            raise ValueError(
                "DeterminismMatrix.rows path_id values must be unique and sorted"
            )
        object.__setattr__(self, "rows", rows)
        witnesses = tuple(self.witnesses)
        if any(type(item) is not MetamorphicWitness for item in witnesses):
            raise TypeError(
                "DeterminismMatrix.witnesses must be MetamorphicWitness"
            )
        witness_ids = tuple(item.witness_id for item in witnesses)
        if len(witness_ids) != len(set(witness_ids)):
            raise ValueError("DeterminismMatrix.witnesses witness_id must be unique")
        object.__setattr__(self, "witnesses", witnesses)
        self._require_witnesses_for_proven_irrelevant()

    def _require_witnesses_for_proven_irrelevant(self) -> None:
        covered = {
            (item.path_id, item.dimension) for item in self.witnesses
        }
        missing: list[tuple[str, str]] = []
        for row in self.rows:
            for dim, disp in row.ambient_dispositions:
                if disp is DimensionDisposition.PROVEN_IRRELEVANT:
                    if (row.path_id, dim) not in covered:
                        missing.append((row.path_id, dim.value))
        if missing:
            raise DeterminismMatrixError(
                "proven_irrelevant ambient dimensions require a registered "
                f"metamorphic witness: {tuple(missing)!r}"
            )
        for item in self.witnesses:
            row = self.row_for(item.path_id)
            if row.disposition_for(item.dimension) is not (
                DimensionDisposition.PROVEN_IRRELEVANT
            ):
                raise DeterminismMatrixError(
                    f"witness {item.witness_id!r} targets dimension "
                    f"{item.dimension.value!r} on {item.path_id!r} that is "
                    "not proven_irrelevant"
                )

    def row_for(self, path_id: str) -> ProductionPathDeterminismRow:
        for row in self.rows:
            if row.path_id == path_id:
                return row
        raise KeyError(f"unknown production path {path_id!r}")

    def witnesses_for(
        self, path_id: str, dimension: AmbientDimension
    ) -> tuple[MetamorphicWitness, ...]:
        return tuple(
            item
            for item in self.witnesses
            if item.path_id == path_id and item.dimension is dimension
        )


def _sorted_ambient(
    mapping: Mapping[AmbientDimension, DimensionDisposition],
) -> tuple[tuple[AmbientDimension, DimensionDisposition], ...]:
    return tuple(
        sorted(mapping.items(), key=lambda pair: pair[0].value)
    )


def _sorted_roles(*roles: str) -> tuple[BoundInputRole, ...]:
    return tuple(BoundInputRole(role=role) for role in sorted(set(roles)))


def _stage_cas_ambient() -> Mapping[AmbientDimension, DimensionDisposition]:
    # Stage CAS identity binds repository/ABI/source/policy roots explicitly
    # (see StageSpec.identity_for). Worker/schedule/cache/locale/clock are
    # either proven irrelevant to the identity key or ambient residuals.
    return {
        AmbientDimension.PROCESS_SCHEDULING: DimensionDisposition.PROVEN_IRRELEVANT,
        AmbientDimension.WORKER_COUNT: DimensionDisposition.PROVEN_IRRELEVANT,
        AmbientDimension.INPUT_PERMUTATION: DimensionDisposition.PROVEN_IRRELEVANT,
        AmbientDimension.HASH_SEED: DimensionDisposition.PROVEN_IRRELEVANT,
        AmbientDimension.LOCALE: DimensionDisposition.AMBIENT_RESIDUAL,
        AmbientDimension.TIMEZONE_CLOCK: DimensionDisposition.AMBIENT_RESIDUAL,
        AmbientDimension.FILESYSTEM_ENUMERATION: DimensionDisposition.PROVEN_IRRELEVANT,
        AmbientDimension.CACHE_STATE: DimensionDisposition.PROVEN_IRRELEVANT,
        AmbientDimension.OPTIONAL_DEPENDENCIES: DimensionDisposition.AMBIENT_RESIDUAL,
        AmbientDimension.INTERPRETER_VERSION: DimensionDisposition.BOUND,
        AmbientDimension.EXTERNAL_TOOL_VERSION: DimensionDisposition.AMBIENT_RESIDUAL,
        AmbientDimension.CPU_PLATFORM: DimensionDisposition.PROVEN_IRRELEVANT,
    }


def _cited_scope_ambient() -> Mapping[AmbientDimension, DimensionDisposition]:
    # Closed StageDependencySchema roles bind source/topology/policy; ambient
    # schedule dims follow the stage CAS identity contract.
    return _stage_cas_ambient()


def _replay_ambient() -> Mapping[AmbientDimension, DimensionDisposition]:
    return {
        AmbientDimension.PROCESS_SCHEDULING: DimensionDisposition.PROVEN_IRRELEVANT,
        AmbientDimension.WORKER_COUNT: DimensionDisposition.PROVEN_IRRELEVANT,
        AmbientDimension.INPUT_PERMUTATION: DimensionDisposition.BOUND,
        AmbientDimension.HASH_SEED: DimensionDisposition.PROVEN_IRRELEVANT,
        AmbientDimension.LOCALE: DimensionDisposition.AMBIENT_RESIDUAL,
        AmbientDimension.TIMEZONE_CLOCK: DimensionDisposition.AMBIENT_RESIDUAL,
        AmbientDimension.FILESYSTEM_ENUMERATION: DimensionDisposition.PROVEN_IRRELEVANT,
        AmbientDimension.CACHE_STATE: DimensionDisposition.PROVEN_IRRELEVANT,
        AmbientDimension.OPTIONAL_DEPENDENCIES: DimensionDisposition.AMBIENT_RESIDUAL,
        AmbientDimension.INTERPRETER_VERSION: DimensionDisposition.AMBIENT_RESIDUAL,
        AmbientDimension.EXTERNAL_TOOL_VERSION: DimensionDisposition.AMBIENT_RESIDUAL,
        AmbientDimension.CPU_PLATFORM: DimensionDisposition.PROVEN_IRRELEVANT,
    }


def _certificate_ambient() -> Mapping[AmbientDimension, DimensionDisposition]:
    return {
        AmbientDimension.PROCESS_SCHEDULING: DimensionDisposition.PROVEN_IRRELEVANT,
        AmbientDimension.WORKER_COUNT: DimensionDisposition.PROVEN_IRRELEVANT,
        AmbientDimension.INPUT_PERMUTATION: DimensionDisposition.BOUND,
        AmbientDimension.HASH_SEED: DimensionDisposition.PROVEN_IRRELEVANT,
        AmbientDimension.LOCALE: DimensionDisposition.AMBIENT_RESIDUAL,
        AmbientDimension.TIMEZONE_CLOCK: DimensionDisposition.AMBIENT_RESIDUAL,
        AmbientDimension.FILESYSTEM_ENUMERATION: DimensionDisposition.PROVEN_IRRELEVANT,
        AmbientDimension.CACHE_STATE: DimensionDisposition.PROVEN_IRRELEVANT,
        AmbientDimension.OPTIONAL_DEPENDENCIES: DimensionDisposition.AMBIENT_RESIDUAL,
        AmbientDimension.INTERPRETER_VERSION: DimensionDisposition.AMBIENT_RESIDUAL,
        AmbientDimension.EXTERNAL_TOOL_VERSION: DimensionDisposition.AMBIENT_RESIDUAL,
        AmbientDimension.CPU_PLATFORM: DimensionDisposition.PROVEN_IRRELEVANT,
    }


def _dossier_ambient() -> Mapping[AmbientDimension, DimensionDisposition]:
    return _certificate_ambient()


def _build_supported_matrix() -> DeterminismMatrix:
    rows = (
        ProductionPathDeterminismRow(
            path_id=PATH_CERTIFICATE_LEAF_HASH,
            owner_module="lawvm.core.certificate_hashing",
            bound_inputs=_sorted_roles("domain", "object"),
            ambient_dispositions=_sorted_ambient(_certificate_ambient()),
            output_identity=OutputIdentityKind.BIT_IDENTICAL,
        ),
        ProductionPathDeterminismRow(
            path_id=PATH_COMPILE_DOSSIER_IDENTITY,
            owner_module="lawvm.core.compile_facade",
            bound_inputs=_sorted_roles(
                "evidence_plane",
                "phase_result",
                "strict_profile_name",
                "value_availability",
            ),
            ambient_dispositions=_sorted_ambient(_dossier_ambient()),
            output_identity=OutputIdentityKind.BIT_IDENTICAL,
        ),
        ProductionPathDeterminismRow(
            path_id=PATH_REPLAY_MATERIALIZATION,
            owner_module="lawvm.core.replay_determinism_audit",
            bound_inputs=_sorted_roles(
                "authorized_ops",
                "base_ir_statute",
                "pit_date",
            ),
            ambient_dispositions=_sorted_ambient(_replay_ambient()),
            output_identity=OutputIdentityKind.BIT_IDENTICAL,
        ),
        ProductionPathDeterminismRow(
            path_id=PATH_STAGE_CAS_IDENTITY,
            owner_module="lawvm.core.stage_artifact_store",
            bound_inputs=_sorted_roles(
                "dependency_roots",
                "evidence_binding_root",
                "implementation_root",
                "manifest.dependency_lock",
                "manifest.dirty_diff",
                "manifest.git_commit",
                "manifest.python_abi",
                "manifest.repository_tree",
                "manifest.source_bundle",
                "policy_root",
                "profile_root",
                "semantic_input_root",
                "stage_id",
                "stage_schema",
            ),
            ambient_dispositions=_sorted_ambient(_stage_cas_ambient()),
            output_identity=OutputIdentityKind.BIT_IDENTICAL,
        ),
        ProductionPathDeterminismRow(
            path_id=PATH_STAGE_CITED_SCOPE_QUERY,
            owner_module="lawvm.finland.cited_scope_stage",
            bound_inputs=_sorted_roles(
                "cited_id",
                "parent_id",
                "parse_totality_policy",
                "source_sha256",
                "topology_digest",
            ),
            ambient_dispositions=_sorted_ambient(_cited_scope_ambient()),
            output_identity=OutputIdentityKind.BIT_IDENTICAL,
        ),
    )
    witnesses = (
        MetamorphicWitness(
            witness_id="stage.cas_identity.cache_state",
            path_id=PATH_STAGE_CAS_IDENTITY,
            dimension=AmbientDimension.CACHE_STATE,
            comparison=MetamorphicComparison.IDENTITY_EQUAL,
        ),
        MetamorphicWitness(
            witness_id="stage.cas_identity.cpu_platform",
            path_id=PATH_STAGE_CAS_IDENTITY,
            dimension=AmbientDimension.CPU_PLATFORM,
            comparison=MetamorphicComparison.IDENTITY_EQUAL,
        ),
        MetamorphicWitness(
            witness_id="stage.cas_identity.filesystem_enumeration",
            path_id=PATH_STAGE_CAS_IDENTITY,
            dimension=AmbientDimension.FILESYSTEM_ENUMERATION,
            comparison=MetamorphicComparison.IDENTITY_EQUAL,
        ),
        MetamorphicWitness(
            witness_id="stage.cas_identity.hash_seed",
            path_id=PATH_STAGE_CAS_IDENTITY,
            dimension=AmbientDimension.HASH_SEED,
            comparison=MetamorphicComparison.IDENTITY_EQUAL,
        ),
        MetamorphicWitness(
            witness_id="stage.cas_identity.input_permutation",
            path_id=PATH_STAGE_CAS_IDENTITY,
            dimension=AmbientDimension.INPUT_PERMUTATION,
            comparison=MetamorphicComparison.IDENTITY_EQUAL,
        ),
        MetamorphicWitness(
            witness_id="stage.cas_identity.process_scheduling",
            path_id=PATH_STAGE_CAS_IDENTITY,
            dimension=AmbientDimension.PROCESS_SCHEDULING,
            comparison=MetamorphicComparison.IDENTITY_EQUAL,
        ),
        MetamorphicWitness(
            witness_id="stage.cas_identity.worker_count",
            path_id=PATH_STAGE_CAS_IDENTITY,
            dimension=AmbientDimension.WORKER_COUNT,
            comparison=MetamorphicComparison.IDENTITY_EQUAL,
        ),
        MetamorphicWitness(
            witness_id="stage.cited_scope_query.cache_state",
            path_id=PATH_STAGE_CITED_SCOPE_QUERY,
            dimension=AmbientDimension.CACHE_STATE,
            comparison=MetamorphicComparison.IDENTITY_EQUAL,
        ),
        MetamorphicWitness(
            witness_id="stage.cited_scope_query.cpu_platform",
            path_id=PATH_STAGE_CITED_SCOPE_QUERY,
            dimension=AmbientDimension.CPU_PLATFORM,
            comparison=MetamorphicComparison.IDENTITY_EQUAL,
        ),
        MetamorphicWitness(
            witness_id="stage.cited_scope_query.filesystem_enumeration",
            path_id=PATH_STAGE_CITED_SCOPE_QUERY,
            dimension=AmbientDimension.FILESYSTEM_ENUMERATION,
            comparison=MetamorphicComparison.IDENTITY_EQUAL,
        ),
        MetamorphicWitness(
            witness_id="stage.cited_scope_query.hash_seed",
            path_id=PATH_STAGE_CITED_SCOPE_QUERY,
            dimension=AmbientDimension.HASH_SEED,
            comparison=MetamorphicComparison.IDENTITY_EQUAL,
        ),
        MetamorphicWitness(
            witness_id="stage.cited_scope_query.input_permutation",
            path_id=PATH_STAGE_CITED_SCOPE_QUERY,
            dimension=AmbientDimension.INPUT_PERMUTATION,
            comparison=MetamorphicComparison.IDENTITY_EQUAL,
        ),
        MetamorphicWitness(
            witness_id="stage.cited_scope_query.process_scheduling",
            path_id=PATH_STAGE_CITED_SCOPE_QUERY,
            dimension=AmbientDimension.PROCESS_SCHEDULING,
            comparison=MetamorphicComparison.IDENTITY_EQUAL,
        ),
        MetamorphicWitness(
            witness_id="stage.cited_scope_query.worker_count",
            path_id=PATH_STAGE_CITED_SCOPE_QUERY,
            dimension=AmbientDimension.WORKER_COUNT,
            comparison=MetamorphicComparison.IDENTITY_EQUAL,
        ),
        MetamorphicWitness(
            witness_id="replay.materialization.cache_state",
            path_id=PATH_REPLAY_MATERIALIZATION,
            dimension=AmbientDimension.CACHE_STATE,
            comparison=MetamorphicComparison.CONTENT_HASH_EQUAL,
        ),
        MetamorphicWitness(
            witness_id="replay.materialization.cpu_platform",
            path_id=PATH_REPLAY_MATERIALIZATION,
            dimension=AmbientDimension.CPU_PLATFORM,
            comparison=MetamorphicComparison.CONTENT_HASH_EQUAL,
        ),
        MetamorphicWitness(
            witness_id="replay.materialization.filesystem_enumeration",
            path_id=PATH_REPLAY_MATERIALIZATION,
            dimension=AmbientDimension.FILESYSTEM_ENUMERATION,
            comparison=MetamorphicComparison.CONTENT_HASH_EQUAL,
        ),
        MetamorphicWitness(
            witness_id="replay.materialization.hash_seed",
            path_id=PATH_REPLAY_MATERIALIZATION,
            dimension=AmbientDimension.HASH_SEED,
            comparison=MetamorphicComparison.CONTENT_HASH_EQUAL,
        ),
        MetamorphicWitness(
            witness_id="replay.materialization.process_scheduling",
            path_id=PATH_REPLAY_MATERIALIZATION,
            dimension=AmbientDimension.PROCESS_SCHEDULING,
            comparison=MetamorphicComparison.CONTENT_HASH_EQUAL,
        ),
        MetamorphicWitness(
            witness_id="replay.materialization.worker_count",
            path_id=PATH_REPLAY_MATERIALIZATION,
            dimension=AmbientDimension.WORKER_COUNT,
            comparison=MetamorphicComparison.CONTENT_HASH_EQUAL,
        ),
        MetamorphicWitness(
            witness_id="certificate.leaf_hash.cache_state",
            path_id=PATH_CERTIFICATE_LEAF_HASH,
            dimension=AmbientDimension.CACHE_STATE,
            comparison=MetamorphicComparison.CONTENT_HASH_EQUAL,
        ),
        MetamorphicWitness(
            witness_id="certificate.leaf_hash.cpu_platform",
            path_id=PATH_CERTIFICATE_LEAF_HASH,
            dimension=AmbientDimension.CPU_PLATFORM,
            comparison=MetamorphicComparison.CONTENT_HASH_EQUAL,
        ),
        MetamorphicWitness(
            witness_id="certificate.leaf_hash.filesystem_enumeration",
            path_id=PATH_CERTIFICATE_LEAF_HASH,
            dimension=AmbientDimension.FILESYSTEM_ENUMERATION,
            comparison=MetamorphicComparison.CONTENT_HASH_EQUAL,
        ),
        MetamorphicWitness(
            witness_id="certificate.leaf_hash.hash_seed",
            path_id=PATH_CERTIFICATE_LEAF_HASH,
            dimension=AmbientDimension.HASH_SEED,
            comparison=MetamorphicComparison.CONTENT_HASH_EQUAL,
        ),
        MetamorphicWitness(
            witness_id="certificate.leaf_hash.process_scheduling",
            path_id=PATH_CERTIFICATE_LEAF_HASH,
            dimension=AmbientDimension.PROCESS_SCHEDULING,
            comparison=MetamorphicComparison.CONTENT_HASH_EQUAL,
        ),
        MetamorphicWitness(
            witness_id="certificate.leaf_hash.worker_count",
            path_id=PATH_CERTIFICATE_LEAF_HASH,
            dimension=AmbientDimension.WORKER_COUNT,
            comparison=MetamorphicComparison.CONTENT_HASH_EQUAL,
        ),
        MetamorphicWitness(
            witness_id="compile.dossier_identity.cache_state",
            path_id=PATH_COMPILE_DOSSIER_IDENTITY,
            dimension=AmbientDimension.CACHE_STATE,
            comparison=MetamorphicComparison.CONTENT_HASH_EQUAL,
        ),
        MetamorphicWitness(
            witness_id="compile.dossier_identity.cpu_platform",
            path_id=PATH_COMPILE_DOSSIER_IDENTITY,
            dimension=AmbientDimension.CPU_PLATFORM,
            comparison=MetamorphicComparison.CONTENT_HASH_EQUAL,
        ),
        MetamorphicWitness(
            witness_id="compile.dossier_identity.filesystem_enumeration",
            path_id=PATH_COMPILE_DOSSIER_IDENTITY,
            dimension=AmbientDimension.FILESYSTEM_ENUMERATION,
            comparison=MetamorphicComparison.CONTENT_HASH_EQUAL,
        ),
        MetamorphicWitness(
            witness_id="compile.dossier_identity.hash_seed",
            path_id=PATH_COMPILE_DOSSIER_IDENTITY,
            dimension=AmbientDimension.HASH_SEED,
            comparison=MetamorphicComparison.CONTENT_HASH_EQUAL,
        ),
        MetamorphicWitness(
            witness_id="compile.dossier_identity.process_scheduling",
            path_id=PATH_COMPILE_DOSSIER_IDENTITY,
            dimension=AmbientDimension.PROCESS_SCHEDULING,
            comparison=MetamorphicComparison.CONTENT_HASH_EQUAL,
        ),
        MetamorphicWitness(
            witness_id="compile.dossier_identity.worker_count",
            path_id=PATH_COMPILE_DOSSIER_IDENTITY,
            dimension=AmbientDimension.WORKER_COUNT,
            comparison=MetamorphicComparison.CONTENT_HASH_EQUAL,
        ),
    )
    return DeterminismMatrix(
        schema_id=DETERMINISM_MATRIX_SCHEMA_ID,
        rows=rows,
        witnesses=witnesses,
    )


SUPPORTED_DETERMINISM_MATRIX: Final[DeterminismMatrix] = _build_supported_matrix()

# Manifest fields excluded from StageSpec.identity_for; must stay aligned with
# proven_irrelevant dispositions for PATH_STAGE_CAS_IDENTITY.
STAGE_CAS_IDENTITY_EXCLUDED_MANIFEST_FIELDS: Final[frozenset[str]] = frozenset(
    {
        "command",
        "worker_count",
        "memory_limit_bytes",
        "swap_limit_bytes",
        "cold_or_warm",
        "filesystem_cache_state",
    }
)


def residual_for_unbound_ambient(
    *,
    path_id: str,
    dimension: AmbientDimension,
    detail: str,
    blocking: bool = True,
) -> Residual:
    """Type an unbound ambient ingress as a residual (never silent)."""

    row = SUPPORTED_DETERMINISM_MATRIX.row_for(path_id)
    if row.disposition_for(dimension) is not DimensionDisposition.AMBIENT_RESIDUAL:
        raise DeterminismMatrixError(
            f"dimension {dimension.value!r} on {path_id!r} is not "
            "ambient_residual; refuse residual mint for other dispositions"
        )
    reason = _require_text("detail", detail)
    return Residual(
        kind=AMBIENT_INGRESS_RESIDUAL_KIND,
        reason=(
            f"unbound ambient ingress {dimension.value!r} on production path "
            f"{path_id!r}: {reason}"
        ),
        scope=path_id,
        text=dimension.value,
        blocking=blocking,
    )


def account_ambient_ingresses(
    *,
    path_id: str,
    bound_dimensions: Sequence[AmbientDimension] | frozenset[AmbientDimension],
    observed_unbound: Sequence[AmbientDimension] | frozenset[AmbientDimension],
) -> tuple[Residual, ...]:
    """Emit residuals for unbound ambient dims that require residual typing.

    ``bound_dimensions`` are dimensions the caller explicitly supplied (for
    ``BOUND`` dispositions) or has proven fixed.  ``observed_unbound`` are
    ambient ingresses present without a binding.  Proven-irrelevant dimensions
    never residualise; bound dispositions that appear unbound fail closed.
    """

    row = SUPPORTED_DETERMINISM_MATRIX.row_for(path_id)
    bound = frozenset(bound_dimensions)
    unbound = frozenset(observed_unbound)
    residuals: list[Residual] = []
    for dim, disp in row.ambient_dispositions:
        if disp is DimensionDisposition.PROVEN_IRRELEVANT:
            continue
        if disp is DimensionDisposition.BOUND:
            if dim in unbound and dim not in bound:
                raise DeterminismMatrixError(
                    f"bound ambient dimension {dim.value!r} on {path_id!r} "
                    "was observed unbound; bind it into path inputs"
                )
            continue
        # ambient_residual
        if dim in unbound and dim not in bound:
            residuals.append(
                residual_for_unbound_ambient(
                    path_id=path_id,
                    dimension=dim,
                    detail="ingress observed without explicit binding",
                )
            )
    return tuple(residuals)


def assert_metamorphic_irrelevance(
    *,
    path_id: str,
    dimension: AmbientDimension,
    baseline: object,
    perturbed: object,
    comparison: MetamorphicComparison | None = None,
) -> None:
    """Fail closed when a claimed-irrelevant perturbation changes the surface."""

    row = SUPPORTED_DETERMINISM_MATRIX.row_for(path_id)
    if row.disposition_for(dimension) is not DimensionDisposition.PROVEN_IRRELEVANT:
        raise DeterminismMatrixError(
            f"dimension {dimension.value!r} on {path_id!r} is not "
            "proven_irrelevant"
        )
    witnesses = SUPPORTED_DETERMINISM_MATRIX.witnesses_for(path_id, dimension)
    if not witnesses:
        raise DeterminismMatrixError(
            f"no metamorphic witness for {path_id!r}/{dimension.value!r}"
        )
    expected = comparison if comparison is not None else witnesses[0].comparison
    if baseline != perturbed:
        raise DeterminismMatrixError(
            f"metamorphic irrelevance failed for {path_id!r} dimension "
            f"{dimension.value!r} ({expected.value}): baseline and perturbed "
            "surfaces differ"
        )


def run_metamorphic_identity_probe(
    *,
    path_id: str,
    dimension: AmbientDimension,
    build: Callable[[], object],
    perturb: Callable[[], object],
) -> None:
    """Build baseline and perturbed surfaces; require identity equality."""

    assert_metamorphic_irrelevance(
        path_id=path_id,
        dimension=dimension,
        baseline=build(),
        perturbed=perturb(),
        comparison=MetamorphicComparison.IDENTITY_EQUAL,
    )


def supported_production_path_ids() -> tuple[str, ...]:
    return tuple(row.path_id for row in SUPPORTED_DETERMINISM_MATRIX.rows)


__all__ = [
    "AMBIENT_INGRESS_RESIDUAL_KIND",
    "AmbientDimension",
    "BoundInputRole",
    "DETERMINISM_MATRIX_SCHEMA_ID",
    "DeterminismMatrix",
    "DeterminismMatrixError",
    "DimensionDisposition",
    "MetamorphicComparison",
    "MetamorphicWitness",
    "OutputIdentityKind",
    "PATH_CERTIFICATE_LEAF_HASH",
    "PATH_COMPILE_DOSSIER_IDENTITY",
    "PATH_REPLAY_MATERIALIZATION",
    "PATH_STAGE_CAS_IDENTITY",
    "PATH_STAGE_CITED_SCOPE_QUERY",
    "ProductionPathDeterminismRow",
    "STAGE_CAS_IDENTITY_EXCLUDED_MANIFEST_FIELDS",
    "SUPPORTED_DETERMINISM_MATRIX",
    "account_ambient_ingresses",
    "assert_metamorphic_irrelevance",
    "residual_for_unbound_ambient",
    "run_metamorphic_identity_probe",
    "supported_production_path_ids",
]
