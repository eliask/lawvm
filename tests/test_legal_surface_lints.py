from __future__ import annotations

from types import SimpleNamespace
from typing import cast

import pytest

from lawvm.core.legal_surface_graph import LegalSurfaceGraph
from lawvm.core.legal_surface_lints import (
    SurfaceLint,
    SurfaceLintError,
    SurfaceLintPass,
    SurfaceLintPassRegistry,
    run_lint_passes,
)


class _MissingSurfaceOnly:
    lint_pass_id = "missing_surface_only"
    jurisdiction = None

    def run(self, graph: LegalSurfaceGraph) -> tuple[SurfaceLint, ...]:
        return ()


class _NonSurfaceOnly:
    lint_pass_id = "non_surface_only"
    jurisdiction = None
    surface_only = False

    def run(self, graph: LegalSurfaceGraph) -> tuple[SurfaceLint, ...]:
        return ()


class _SurfaceOnlyPass:
    lint_pass_id = "surface_only"
    jurisdiction = None
    surface_only = True

    def run(self, graph: LegalSurfaceGraph) -> tuple[SurfaceLint, ...]:
        return ()


def test_named_lint_pass_registry_preserves_declared_order() -> None:
    first = _SurfaceOnlyPass()
    second = _SurfaceOnlyPass()
    registry = SurfaceLintPassRegistry(passes=(first, second))

    assert len(registry) == 2
    assert registry[0] is first
    assert tuple(registry) == (first, second)
    graph = cast(LegalSurfaceGraph, SimpleNamespace(nodes={}))
    assert run_lint_passes(graph, registry).lints == ()


def test_lint_runner_rejects_a_pass_without_the_typed_surface_protocol() -> None:
    graph = cast(LegalSurfaceGraph, SimpleNamespace(nodes={}))

    with pytest.raises(SurfaceLintError, match="does not implement SurfaceLintPass"):
        run_lint_passes(graph, (cast(SurfaceLintPass, _MissingSurfaceOnly()),))


def test_lint_runner_preserves_surface_only_firewall_rejection() -> None:
    graph = cast(LegalSurfaceGraph, SimpleNamespace(nodes={}))

    with pytest.raises(SurfaceLintError, match="surface_only=True"):
        run_lint_passes(graph, (cast(SurfaceLintPass, _NonSurfaceOnly()),))
