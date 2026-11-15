"""SurfaceLint type, lint-pass protocol, and a deterministic lint runner.

Authoritative design:  §D6.

Lints are DERIVED graph-query results, not lens outputs. Core owns the
``SurfaceLint`` type and the query harness; Finland supplies the lint
definitions (Phase 5+). Phase 0 ships the harness only — no lint definitions.

Authority discipline (§D6/§D7): a lint is a *source-surface static-analysis*
observation, never a legal conclusion or replay authority. The type therefore
defaults:

    legal_conclusion = False
    effect_execution_authorization = False
    surface_only      = True

and every lint must carry ``forbidden_overclaims`` naming the conclusions it
must never be read as making (e.g. "the statute is legally defective").
"""
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal, Protocol, runtime_checkable

from lawvm.core.legal_surface_graph import LegalSurfaceGraph, SourceSpanRef

LINT_SEVERITIES: frozenset[str] = frozenset({"info", "warning", "blocker", "bug"})
LINT_STATUSES: frozenset[str] = frozenset({"active", "suppressed", "not_applicable"})

class SurfaceLintError(Exception):
    """A lint pass produced an invalid SurfaceLint. Typed; never silent."""


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SurfaceLint:
    """A derived surface-static-analysis observation over the graph (§D6).

    NOT a legal conclusion and NOT replay authority — see the firewall defaults.
    """

    lint_id: str
    lint_kind: str
    jurisdiction: str
    rule_id: str
    severity: str  # info | warning | blocker | bug
    subject_node_id: str
    support_node_ids: tuple[str, ...]
    source_refs: tuple[SourceSpanRef, ...]
    message: str
    lint_status: Literal["active", "suppressed", "not_applicable"]
    surface_only: bool = True
    legal_conclusion: bool = False
    effect_execution_authorization: bool = False
    forbidden_overclaims: tuple[str, ...] = ()


@runtime_checkable
class SurfaceLintPass(Protocol):
    """A registered graph-query lint pass (§D6).

    ``surface_only`` must be declared True: the pass certifies that its lints
    are source-surface observations, never legal/replay claims.
    """

    @property
    def lint_pass_id(self) -> str: ...
    @property
    def jurisdiction(self) -> str | None: ...
    @property
    def surface_only(self) -> bool: ...

    def run(self, graph: LegalSurfaceGraph) -> tuple[SurfaceLint, ...]: ...


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SurfaceLintPassRegistry:
    """Named, ordered carrier for a surface-lint pass set.

    The pass order is part of the surface-analysis contract, but the registry
    is still a passive collection: it cannot authorize replay or legal state.
    Keeping the collection behind a named carrier avoids exposing a positional
    tuple of phase-boundary objects. Iterate ``passes`` and read ``pass_count``
    instead of protocol ``__iter__`` / ``__len__``.
    """

    passes: tuple[SurfaceLintPass, ...]

    @property
    def pass_count(self) -> int:
        """Named population size; prefer this over protocol ``len(self)``."""
        return len(self.passes)

    def __getitem__(self, index: int) -> SurfaceLintPass:
        return self.passes[index]


def _validate_lint(lint: SurfaceLint, *, origin: str) -> None:
    if lint.severity not in LINT_SEVERITIES:
        raise SurfaceLintError(
            f"{origin}: lint {lint.lint_id!r} has unknown severity {lint.severity!r}; "
            f"allowed={sorted(LINT_SEVERITIES)}"
        )
    if lint.lint_status not in LINT_STATUSES:
        raise SurfaceLintError(
            f"{origin}: lint {lint.lint_id!r} has unknown status {lint.lint_status!r}; "
            f"allowed={sorted(LINT_STATUSES)}"
        )
    # Firewall (§D6/§D7): a lint can never claim legal/replay authority.
    if lint.effect_execution_authorization:
        raise SurfaceLintError(
            f"{origin}: lint {lint.lint_id!r} has effect_execution_authorization=True; "
            f"surface lints can never authorize replay (§D7)"
        )
    if lint.legal_conclusion:
        raise SurfaceLintError(
            f"{origin}: lint {lint.lint_id!r} has legal_conclusion=True; "
            f"surface lints are static-analysis observations, not legal conclusions (§D6)"
        )
    if not lint.surface_only:
        raise SurfaceLintError(
            f"{origin}: lint {lint.lint_id!r} has surface_only=False; "
            f"surface lints must be surface_only (§D6)"
        )
    if not lint.forbidden_overclaims:
        raise SurfaceLintError(
            f"{origin}: lint {lint.lint_id!r} must declare forbidden_overclaims "
            f"(the conclusions it must never be read as making) (§D6)"
        )
    if not lint.subject_node_id:
        raise SurfaceLintError(
            f"{origin}: lint {lint.lint_id!r} has empty subject_node_id"
        )
    # subject/support node-id membership is validated against the graph in
    # run_lint_passes (the only place with both the lint and the graph).


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LintRunReport:
    """Result of running lint passes over a graph."""

    lints: tuple[SurfaceLint, ...]


def run_lint_passes(
    graph: LegalSurfaceGraph,
    lint_passes: Iterable[SurfaceLintPass],
) -> LintRunReport:
    """Run lint passes in declared order; validate each lint; fail loud.

    Subject/support node ids are validated against the graph here (the runner is
    the only place with both the lint and the graph). Lints are returned sorted
    by ``lint_id`` for determinism.
    """
    collected: dict[str, SurfaceLint] = {}
    node_ids = frozenset(graph.nodes)
    for lint_pass in lint_passes:
        origin = f"lint_pass {lint_pass.lint_pass_id!r}"
        if not isinstance(lint_pass, SurfaceLintPass):
            raise SurfaceLintError(
                f"{origin}: lint pass does not implement SurfaceLintPass"
            )
        if not lint_pass.surface_only:
            raise SurfaceLintError(
                f"{origin}: lint passes must declare surface_only=True (§D6)"
            )
        for lint in lint_pass.run(graph):
            _validate_lint(lint, origin=origin)
            if lint.subject_node_id not in node_ids:
                raise SurfaceLintError(
                    f"{origin}: lint {lint.lint_id!r} subject_node_id "
                    f"{lint.subject_node_id!r} is not in the graph"
                )
            missing = [n for n in lint.support_node_ids if n not in node_ids]
            if missing:
                raise SurfaceLintError(
                    f"{origin}: lint {lint.lint_id!r} support_node_ids not in graph: {missing}"
                )
            existing = collected.get(lint.lint_id)
            if existing is not None and existing != lint:
                raise SurfaceLintError(
                    f"{origin}: lint id collision with divergent content for {lint.lint_id!r}"
                )
            collected[lint.lint_id] = lint
    return LintRunReport(lints=tuple(collected[lid] for lid in sorted(collected)))
