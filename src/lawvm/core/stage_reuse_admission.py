"""Typed stage-cache reuse admission.

Serving a cached ``StageArtifact`` requires a positive
:class:`StageReuseDecision` bound to the active :class:`StageReuseRequest`.
Serve/reject is a typed disposition on the decision — not an exception.
Exceptions from this module signal checker/protocol failure only.

Dependency completeness reuses the closed
:class:`~lawvm.core.stage_dependency_schema.StageDependencySchema` owner;
this module does not rebuild that schema surface.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, TypeAlias

from lawvm.core.stage_dependency_schema import (
    StageDependencyCompleteness,
    StageDependencySchema,
    validate_stage_dependency_declaration,
)

if TYPE_CHECKING:
    from lawvm.core.stage_artifact_store import StageArtifact, StageArtifactIdentity

STAGE_REUSE_SCHEMA_ID = "lawvm.stage_reuse_admission.v1"
STAGE_REUSE_PROTOCOL_ID = "lawvm.stage_reuse.exact_context.v1"
STAGE_REUSE_RULE_ID = "lawvm.stage_reuse.require_positive_decision.v1"

StageReuseDisposition: TypeAlias = Literal["admitted", "rejected", "unchecked"]


def _require_text(name: str, value: str) -> str:
    if type(value) is not str or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    if value != value.strip():
        raise ValueError(f"{name} must not have surrounding whitespace")
    return value


def _normalize_root_pairs(
    name: str,
    pairs: Sequence[tuple[str, str]] | Mapping[str, str],
) -> tuple[tuple[str, str], ...]:
    if isinstance(pairs, Mapping):
        items = list(pairs.items())
    else:
        items = list(pairs)
    normalized: list[tuple[str, str]] = []
    seen: set[str] = set()
    for item in items:
        if type(item) is not tuple or len(item) != 2:
            raise TypeError(f"{name} entries must be (role, root) pairs")
        role, root = item[0], item[1]
        if type(role) is not str or type(root) is not str:
            raise TypeError(f"{name} role and root must be str")
        role_text = _require_text(f"{name}.role", role)
        root_text = _require_text(f"{name}[{role_text}]", root)
        if role_text in seen:
            raise ValueError(f"{name} roles must be unique: {role_text!r}")
        seen.add(role_text)
        normalized.append((role_text, root_text))
    return tuple(sorted(normalized))


def _normalize_roles(name: str, roles_value: Sequence[str]) -> tuple[str, ...]:
    """Validate one closed, sorted role-list field for a reuse carrier."""

    roles = tuple(roles_value)
    if roles != tuple(sorted(set(roles))):
        raise ValueError(f"{name} must be unique and sorted")
    if any(type(role) is not str or not role.strip() for role in roles):
        raise ValueError(f"{name} must be non-empty text")
    return roles


def _stage_artifact_types() -> tuple[type, type]:
    from lawvm.core.stage_artifact_store import StageArtifact, StageArtifactIdentity

    return StageArtifact, StageArtifactIdentity


class StageReuseError(RuntimeError):
    """Checker or protocol failure — not a serve/reject disposition."""


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StageReuseRequest:
    """Exact contextual claim against which a cached artifact may be served.

    Carries artifact identity, request/subject roots, current upstream
    roots and heads, policy/profile, lifecycle, and the stage-owned
    dependency universe.  Construction validates dependency roots against
    that universe; omitting a required role fails closed here.
    """

    artifact_identity: "StageArtifactIdentity"  # pep649-forward-ref: import cycle with stage_artifact_store
    request_root: str
    subject_root: str
    upstream_roots: tuple[tuple[str, str], ...]
    upstream_heads: tuple[tuple[str, str], ...]
    policy_root: str
    profile_root: str
    lifecycle_root: str
    dependency_schema: StageDependencySchema
    dependency_completeness: StageDependencyCompleteness

    def __post_init__(self) -> None:
        _artifact, identity_cls = _stage_artifact_types()
        del _artifact
        if type(self.artifact_identity) is not identity_cls:
            raise TypeError(
                "StageReuseRequest.artifact_identity must be StageArtifactIdentity"
            )
        if type(self.dependency_schema) is not StageDependencySchema:
            raise TypeError(
                "StageReuseRequest.dependency_schema must be StageDependencySchema"
            )
        if type(self.dependency_completeness) is not StageDependencyCompleteness:
            raise TypeError(
                "StageReuseRequest.dependency_completeness must be "
                "StageDependencyCompleteness"
            )
        object.__setattr__(
            self,
            "request_root",
            _require_text("StageReuseRequest.request_root", self.request_root),
        )
        object.__setattr__(
            self,
            "subject_root",
            _require_text("StageReuseRequest.subject_root", self.subject_root),
        )
        object.__setattr__(
            self,
            "policy_root",
            _require_text("StageReuseRequest.policy_root", self.policy_root),
        )
        object.__setattr__(
            self,
            "profile_root",
            _require_text("StageReuseRequest.profile_root", self.profile_root),
        )
        object.__setattr__(
            self,
            "lifecycle_root",
            _require_text("StageReuseRequest.lifecycle_root", self.lifecycle_root),
        )
        object.__setattr__(
            self,
            "upstream_roots",
            _normalize_root_pairs("StageReuseRequest.upstream_roots", self.upstream_roots),
        )
        object.__setattr__(
            self,
            "upstream_heads",
            _normalize_root_pairs("StageReuseRequest.upstream_heads", self.upstream_heads),
        )
        if self.dependency_schema.stage_id != self.artifact_identity.stage_id:
            raise ValueError(
                "StageReuseRequest.dependency_schema.stage_id must equal "
                "artifact_identity.stage_id"
            )
        if self.dependency_completeness.schema_id != self.dependency_schema.schema_id:
            raise ValueError(
                "StageReuseRequest.dependency_completeness.schema_id must equal "
                "dependency_schema.schema_id"
            )
        if self.dependency_completeness.stage_id != self.dependency_schema.stage_id:
            raise ValueError(
                "StageReuseRequest.dependency_completeness.stage_id must equal "
                "dependency_schema.stage_id"
            )
        if self.dependency_completeness.roots != self.upstream_roots:
            raise ValueError(
                "StageReuseRequest.upstream_roots must equal dependency_completeness.roots"
            )
        if self.policy_root != self.artifact_identity.policy_root:
            raise ValueError(
                "StageReuseRequest.policy_root must equal artifact_identity.policy_root"
            )
        if self.profile_root != self.artifact_identity.profile_root:
            raise ValueError(
                "StageReuseRequest.profile_root must equal artifact_identity.profile_root"
            )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StageReuseDependencyComparison:
    """Role-level comparison of request upstream roots vs candidate identity."""

    request_roots: tuple[tuple[str, str], ...]
    candidate_roots: tuple[tuple[str, str], ...]
    missing_roles: tuple[str, ...]
    stale_roles: tuple[str, ...]
    matched_roles: tuple[str, ...]

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "request_roots",
            _normalize_root_pairs(
                "StageReuseDependencyComparison.request_roots", self.request_roots
            ),
        )
        object.__setattr__(
            self,
            "candidate_roots",
            _normalize_root_pairs(
                "StageReuseDependencyComparison.candidate_roots",
                self.candidate_roots,
            ),
        )
        object.__setattr__(
            self,
            "missing_roles",
            _normalize_roles(
                "StageReuseDependencyComparison.missing_roles", self.missing_roles
            ),
        )
        object.__setattr__(
            self,
            "stale_roles",
            _normalize_roles(
                "StageReuseDependencyComparison.stale_roles", self.stale_roles
            ),
        )
        object.__setattr__(
            self,
            "matched_roles",
            _normalize_roles(
                "StageReuseDependencyComparison.matched_roles", self.matched_roles
            ),
        )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StageReuseDecision:
    """Typed reuse disposition for one exact request binding.

    ``admitted`` / ``rejected`` / ``unchecked`` are the only serve semantics.
    Raising is reserved for checker failure, not for ordinary rejection.
    """

    disposition: StageReuseDisposition
    request_root: str
    subject_root: str
    protocol_id: str
    rule_id: str
    artifact_identity_digest: str
    lifecycle_root: str
    policy_root: str
    profile_root: str
    missing_dependency_roles: tuple[str, ...]
    stale_dependency_roles: tuple[str, ...]
    reason_code: str

    def __post_init__(self) -> None:
        if self.disposition not in {"admitted", "rejected", "unchecked"}:
            raise ValueError("StageReuseDecision.disposition is invalid")
        object.__setattr__(
            self,
            "request_root",
            _require_text("StageReuseDecision.request_root", self.request_root),
        )
        object.__setattr__(
            self,
            "subject_root",
            _require_text("StageReuseDecision.subject_root", self.subject_root),
        )
        object.__setattr__(
            self,
            "protocol_id",
            _require_text("StageReuseDecision.protocol_id", self.protocol_id),
        )
        object.__setattr__(
            self,
            "rule_id",
            _require_text("StageReuseDecision.rule_id", self.rule_id),
        )
        object.__setattr__(
            self,
            "artifact_identity_digest",
            _require_text(
                "StageReuseDecision.artifact_identity_digest",
                self.artifact_identity_digest,
            ),
        )
        object.__setattr__(
            self,
            "lifecycle_root",
            _require_text("StageReuseDecision.lifecycle_root", self.lifecycle_root),
        )
        object.__setattr__(
            self,
            "policy_root",
            _require_text("StageReuseDecision.policy_root", self.policy_root),
        )
        object.__setattr__(
            self,
            "profile_root",
            _require_text("StageReuseDecision.profile_root", self.profile_root),
        )
        object.__setattr__(
            self,
            "reason_code",
            _require_text("StageReuseDecision.reason_code", self.reason_code),
        )
        object.__setattr__(
            self,
            "missing_dependency_roles",
            _normalize_roles(
                "StageReuseDecision.missing_dependency_roles",
                self.missing_dependency_roles,
            ),
        )
        object.__setattr__(
            self,
            "stale_dependency_roles",
            _normalize_roles(
                "StageReuseDecision.stale_dependency_roles",
                self.stale_dependency_roles,
            ),
        )
        if self.disposition == "admitted":
            if self.missing_dependency_roles or self.stale_dependency_roles:
                raise ValueError(
                    "admitted StageReuseDecision cannot carry missing or stale roles"
                )
            if self.reason_code != "stage_reuse_context_verified":
                raise ValueError(
                    "admitted StageReuseDecision.reason_code must be "
                    "'stage_reuse_context_verified'"
                )
        if self.disposition != "admitted" and self.reason_code == (
            "stage_reuse_context_verified"
        ):
            raise ValueError(
                "non-admitted StageReuseDecision cannot claim context verified"
            )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StageReuseAccount:
    """Retained decision plus dependency comparison for one runtime attempt."""

    request: StageReuseRequest
    decision: StageReuseDecision
    dependency_comparison: StageReuseDependencyComparison | None

    def __post_init__(self) -> None:
        if type(self.request) is not StageReuseRequest:
            raise TypeError("StageReuseAccount.request must be StageReuseRequest")
        if type(self.decision) is not StageReuseDecision:
            raise TypeError("StageReuseAccount.decision must be StageReuseDecision")
        if self.dependency_comparison is not None and type(
            self.dependency_comparison
        ) is not StageReuseDependencyComparison:
            raise TypeError(
                "StageReuseAccount.dependency_comparison must be "
                "StageReuseDependencyComparison or None"
            )
        if not decision_binds_request(self.decision, self.request):
            raise ValueError(
                "StageReuseAccount.decision must bind the retained request"
            )


def build_stage_reuse_request(
    *,
    artifact_identity: "StageArtifactIdentity",  # pep649-forward-ref: import cycle with stage_artifact_store
    request_root: str,
    subject_root: str,
    upstream_roots: tuple[tuple[str, str], ...] | Mapping[str, str],
    upstream_heads: tuple[tuple[str, str], ...] | Mapping[str, str],
    policy_root: str,
    profile_root: str,
    lifecycle_root: str,
    dependency_schema: StageDependencySchema,
) -> StageReuseRequest:
    """Build a request; omitting a required dependency role fails closed."""

    completeness = validate_stage_dependency_declaration(
        dependency_schema, upstream_roots
    )
    return StageReuseRequest(
        artifact_identity=artifact_identity,
        request_root=request_root,
        subject_root=subject_root,
        upstream_roots=completeness.roots,
        upstream_heads=_normalize_root_pairs(
            "build_stage_reuse_request.upstream_heads", upstream_heads
        ),
        policy_root=policy_root,
        profile_root=profile_root,
        lifecycle_root=lifecycle_root,
        dependency_schema=dependency_schema,
        dependency_completeness=completeness,
    )


def compare_stage_reuse_dependencies(
    request: StageReuseRequest,
    candidate: "StageArtifact",  # pep649-forward-ref: import cycle with stage_artifact_store
) -> StageReuseDependencyComparison:
    """Compare request upstream roots to the candidate identity dependency map."""

    artifact_cls, _identity_cls = _stage_artifact_types()
    if type(request) is not StageReuseRequest:
        raise TypeError("compare_stage_reuse_dependencies expects StageReuseRequest")
    if type(candidate) is not artifact_cls:
        raise TypeError("compare_stage_reuse_dependencies expects StageArtifact")
    candidate_map = dict(candidate.identity.dependency_roots)
    missing: list[str] = []
    stale: list[str] = []
    matched: list[str] = []
    for role, root in request.upstream_roots:
        observed = candidate_map.get(role)
        if observed is None:
            missing.append(role)
        elif observed != root:
            stale.append(role)
        else:
            matched.append(role)
    return StageReuseDependencyComparison(
        request_roots=request.upstream_roots,
        candidate_roots=tuple(
            (role, root)
            for role, root in candidate.identity.dependency_roots
            if role in request.dependency_schema.required_roles
        ),
        missing_roles=tuple(sorted(missing)),
        stale_roles=tuple(sorted(stale)),
        matched_roles=tuple(sorted(matched)),
    )


def decide_stage_reuse(
    request: StageReuseRequest,
    candidate: "StageArtifact | None",  # pep649-forward-ref: import cycle with stage_artifact_store
) -> StageReuseDecision:
    """Evaluate reuse. Returns a disposition; does not raise for reject."""

    artifact_cls, _identity_cls = _stage_artifact_types()
    if type(request) is not StageReuseRequest:
        raise TypeError("decide_stage_reuse expects StageReuseRequest")
    if candidate is not None and type(candidate) is not artifact_cls:
        raise TypeError("decide_stage_reuse candidate must be StageArtifact or None")

    base = dict(
        request_root=request.request_root,
        subject_root=request.subject_root,
        protocol_id=STAGE_REUSE_PROTOCOL_ID,
        rule_id=STAGE_REUSE_RULE_ID,
        artifact_identity_digest=request.artifact_identity.digest,
        lifecycle_root=request.lifecycle_root,
        policy_root=request.policy_root,
        profile_root=request.profile_root,
    )

    if candidate is None:
        return StageReuseDecision(
            disposition="unchecked",
            missing_dependency_roles=(),
            stale_dependency_roles=(),
            reason_code="stage_reuse_no_candidate",
            **base,
        )

    if candidate.identity != request.artifact_identity:
        return StageReuseDecision(
            disposition="rejected",
            missing_dependency_roles=(),
            stale_dependency_roles=(),
            reason_code="stage_reuse_identity_mismatch",
            **base,
        )

    comparison = compare_stage_reuse_dependencies(request, candidate)
    if comparison.missing_roles or comparison.stale_roles:
        return StageReuseDecision(
            disposition="rejected",
            missing_dependency_roles=comparison.missing_roles,
            stale_dependency_roles=comparison.stale_roles,
            reason_code="stage_reuse_dependency_mismatch",
            **base,
        )

    head_map = dict(request.upstream_heads)
    root_roles = {role for role, _root in request.upstream_roots}
    head_roles = set(head_map)
    # Empty or partial live-head population must not vacuously admit reuse.
    # Bound dependency roots prove identity equality only; currentness requires
    # an owner-enumerated head for every bound upstream role.
    missing_heads = tuple(sorted(root_roles - head_roles))
    if missing_heads:
        return StageReuseDecision(
            disposition="rejected",
            missing_dependency_roles=missing_heads,
            stale_dependency_roles=(),
            reason_code="stage_reuse_live_heads_unenumerated",
            **base,
        )

    stale_heads: list[str] = []
    for role, head in head_map.items():
        root = dict(request.upstream_roots).get(role)
        # A live head that disagrees with the bound upstream root is stale
        # context even when the identity envelope still matches.
        if root is not None and head != root:
            stale_heads.append(role)
    if stale_heads:
        return StageReuseDecision(
            disposition="rejected",
            missing_dependency_roles=(),
            stale_dependency_roles=tuple(sorted(stale_heads)),
            reason_code="stage_reuse_upstream_head_stale",
            **base,
        )

    return StageReuseDecision(
        disposition="admitted",
        missing_dependency_roles=(),
        stale_dependency_roles=(),
        reason_code="stage_reuse_context_verified",
        **base,
    )


def decision_binds_request(
    decision: StageReuseDecision,
    request: StageReuseRequest,
) -> bool:
    """True only when the decision is bound to this exact active request."""

    if type(decision) is not StageReuseDecision or type(request) is not StageReuseRequest:
        raise TypeError("decision_binds_request expects decision and request carriers")
    return (
        decision.request_root == request.request_root
        and decision.subject_root == request.subject_root
        and decision.lifecycle_root == request.lifecycle_root
        and decision.policy_root == request.policy_root
        and decision.profile_root == request.profile_root
        and decision.artifact_identity_digest == request.artifact_identity.digest
        and decision.protocol_id == STAGE_REUSE_PROTOCOL_ID
        and decision.rule_id == STAGE_REUSE_RULE_ID
    )


def decision_admits_serve(
    decision: StageReuseDecision,
    request: StageReuseRequest,
) -> bool:
    """Serving gate: positive disposition bound to the active request."""

    return (
        decision.disposition == "admitted"
        and decision_binds_request(decision, request)
    )


def account_stage_reuse(
    request: StageReuseRequest,
    candidate: "StageArtifact | None",  # pep649-forward-ref: import cycle with stage_artifact_store
) -> StageReuseAccount:
    """Decide and retain the typed reuse account for one attempt."""

    decision = decide_stage_reuse(request, candidate)
    comparison = (
        compare_stage_reuse_dependencies(request, candidate)
        if candidate is not None and candidate.identity == request.artifact_identity
        else None
    )
    return StageReuseAccount(
        request=request,
        decision=decision,
        dependency_comparison=comparison,
    )


__all__ = [
    "STAGE_REUSE_PROTOCOL_ID",
    "STAGE_REUSE_RULE_ID",
    "STAGE_REUSE_SCHEMA_ID",
    "StageReuseAccount",
    "StageReuseDecision",
    "StageReuseDependencyComparison",
    "StageReuseDisposition",
    "StageReuseError",
    "StageReuseRequest",
    "account_stage_reuse",
    "build_stage_reuse_request",
    "compare_stage_reuse_dependencies",
    "decide_stage_reuse",
    "decision_admits_serve",
    "decision_binds_request",
]
