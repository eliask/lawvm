"""Closed per-stage dependency schemas for cacheable compiler waists.

Dependency dimensions for a cacheable stage are owned by the stage as a
closed schema, not assembled ad hoc by each caller closure.  A declaration
is accepted only when every required role is bound and no unknown role
appears.

Cache reuse admission lives in
:mod:`lawvm.core.stage_reuse_admission` and consumes these schemas; this
module does not decide serve/reject.
"""

from collections.abc import Mapping
from dataclasses import dataclass

STAGE_DEPENDENCY_SCHEMA_ID = "lawvm.stage_dependency_schema.v1"


def _require_text(name: str, value: str) -> str:
    if type(value) is not str or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    if value != value.strip():
        raise ValueError(f"{name} must not have surrounding whitespace")
    return value


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StageDependencyDimension:
    """One dependency role a stage must bind for cache-identity completeness."""

    role: str

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "role",
            _require_text("StageDependencyDimension.role", self.role),
        )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StageDependencySchema:
    """Closed dependency-dimension universe owned by one cacheable stage.

    The dimension set is the stage's completeness theorem for caller
    declarations: every required role must appear exactly once with a root.
    Callers may not invent roles outside this universe.
    """

    schema_id: str
    stage_id: str
    dimensions: tuple[StageDependencyDimension, ...]

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "schema_id",
            _require_text("StageDependencySchema.schema_id", self.schema_id),
        )
        object.__setattr__(
            self,
            "stage_id",
            _require_text("StageDependencySchema.stage_id", self.stage_id),
        )
        dims = tuple(self.dimensions)
        if not dims:
            raise ValueError(
                "StageDependencySchema.dimensions must be a non-empty closed set"
            )
        if any(type(dim) is not StageDependencyDimension for dim in dims):
            raise TypeError(
                "StageDependencySchema.dimensions must be StageDependencyDimension"
            )
        roles = tuple(dim.role for dim in dims)
        if roles != tuple(sorted(set(roles))):
            raise ValueError(
                "StageDependencySchema.dimensions roles must be unique and sorted"
            )
        object.__setattr__(self, "dimensions", dims)

    @property
    def required_roles(self) -> frozenset[str]:
        return frozenset(dim.role for dim in self.dimensions)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StageDependencyDeclaration:
    """Caller-supplied role→root bindings awaiting schema validation."""

    roots: tuple[tuple[str, str], ...]

    def __post_init__(self) -> None:
        normalized: list[tuple[str, str]] = []
        seen: set[str] = set()
        for role, root in self.roots:
            normalized_role = _require_text(
                "StageDependencyDeclaration.roots.role", role
            )
            normalized_root = _require_text(
                f"StageDependencyDeclaration.roots[{normalized_role}]", root
            )
            if normalized_role in seen:
                raise ValueError(
                    "StageDependencyDeclaration.roots roles must be unique: "
                    f"{normalized_role!r}"
                )
            seen.add(normalized_role)
            normalized.append((normalized_role, normalized_root))
        object.__setattr__(self, "roots", tuple(sorted(normalized)))


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StageDependencyCompleteness:
    """Witness that a declaration covers a stage-owned dependency schema."""

    schema_id: str
    stage_id: str
    bound_roles: tuple[str, ...]
    roots: tuple[tuple[str, str], ...]

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "schema_id",
            _require_text("StageDependencyCompleteness.schema_id", self.schema_id),
        )
        object.__setattr__(
            self,
            "stage_id",
            _require_text("StageDependencyCompleteness.stage_id", self.stage_id),
        )
        roles = tuple(self.bound_roles)
        if roles != tuple(sorted(set(roles))):
            raise ValueError(
                "StageDependencyCompleteness.bound_roles must be unique and sorted"
            )
        object.__setattr__(self, "bound_roles", roles)
        object.__setattr__(
            self,
            "roots",
            StageDependencyDeclaration(roots=self.roots).roots,
        )


class StageDependencySchemaError(ValueError):
    """Declaration incomplete or open against the stage-owned schema."""

    def __init__(
        self,
        *,
        schema_id: str,
        stage_id: str,
        missing_roles: tuple[str, ...] = (),
        unknown_roles: tuple[str, ...] = (),
    ) -> None:
        self.schema_id = schema_id
        self.stage_id = stage_id
        self.missing_roles = tuple(sorted(set(missing_roles)))
        self.unknown_roles = tuple(sorted(set(unknown_roles)))
        parts: list[str] = []
        if self.missing_roles:
            parts.append(f"missing required roles {self.missing_roles!r}")
        if self.unknown_roles:
            parts.append(f"unknown roles {self.unknown_roles!r}")
        detail = "; ".join(parts) if parts else "invalid dependency declaration"
        super().__init__(
            f"stage dependency schema {schema_id!r} for stage {stage_id!r}: {detail}"
        )


def _as_declaration(
    declaration: StageDependencyDeclaration | tuple[tuple[str, str], ...] | Mapping[str, str],
) -> StageDependencyDeclaration:
    if isinstance(declaration, StageDependencyDeclaration):
        return declaration
    if isinstance(declaration, Mapping):
        roots: list[tuple[str, str]] = []
        for role, root in declaration.items():
            if type(role) is not str or type(root) is not str:
                raise TypeError(
                    "stage dependency declaration mapping keys and values must be str"
                )
            roots.append((role, root))
        return StageDependencyDeclaration(roots=tuple(roots))
    return StageDependencyDeclaration(roots=tuple(declaration))


def validate_stage_dependency_declaration(
    schema: StageDependencySchema,
    declaration: StageDependencyDeclaration
    | tuple[tuple[str, str], ...]
    | Mapping[str, str],
) -> StageDependencyCompleteness:
    """Fail closed when a caller omits or invents a dependency role."""

    if type(schema) is not StageDependencySchema:
        raise TypeError(
            "validate_stage_dependency_declaration expects StageDependencySchema"
        )
    declared = _as_declaration(declaration)
    declared_roles = frozenset(role for role, _root in declared.roots)
    required = schema.required_roles
    missing = tuple(sorted(required - declared_roles))
    unknown = tuple(sorted(declared_roles - required))
    if missing or unknown:
        raise StageDependencySchemaError(
            schema_id=schema.schema_id,
            stage_id=schema.stage_id,
            missing_roles=missing,
            unknown_roles=unknown,
        )
    return StageDependencyCompleteness(
        schema_id=schema.schema_id,
        stage_id=schema.stage_id,
        bound_roles=tuple(sorted(declared_roles)),
        roots=declared.roots,
    )


def bind_stage_dependencies(
    schema: StageDependencySchema,
    roots_by_role: Mapping[str, str],
) -> tuple[tuple[str, str], ...]:
    """Bind every required role from an explicit map; omit one → error.

    This is the stage-owned path for constructing ``dependency_roots``.  A
    caller that drops a semantically relevant key fails here rather than
    silently caching under an incomplete identity.
    """

    if not isinstance(roots_by_role, Mapping):
        raise TypeError("bind_stage_dependencies expects a role→root mapping")
    completeness = validate_stage_dependency_declaration(schema, roots_by_role)
    return completeness.roots


__all__ = [
    "STAGE_DEPENDENCY_SCHEMA_ID",
    "StageDependencyCompleteness",
    "StageDependencyDeclaration",
    "StageDependencyDimension",
    "StageDependencySchema",
    "StageDependencySchemaError",
    "bind_stage_dependencies",
    "validate_stage_dependency_declaration",
]
