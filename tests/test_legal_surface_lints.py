from __future__ import annotations

from types import SimpleNamespace

import pytest

from lawvm.core.legal_surface_lints import (
    SurfaceLintError,
    SurfaceLintPassRegistry,
    run_lint_passes,
)


class _MissingSurfaceOnly:
    lint_pass_id = "missing_surface_only"
    jurisdiction = None

    def run(self, graph: object) -> tuple[object, ...]:
        return ()


class _NonSurfaceOnly:
    lint_pass_id = "non_surface_only"
    jurisdiction = None
    surface_only = False

    def run(self, graph: object) -> tuple[object, ...]:
        return ()


class _SurfaceOnlyPass:
    lint_pass_id = "surface_only"
    jurisdiction = None
    surface_only = True

    def run(self, graph: object) -> tuple[object, ...]:
        return ()


def test_named_lint_pass_registry_preserves_declared_order() -> None:
    first = _SurfaceOnlyPass()
    second = _SurfaceOnlyPass()
    registry = SurfaceLintPassRegistry(passes=(first, second))

    assert len(registry) == 2
    assert registry[0] is first
    assert tuple(registry) == (first, second)
    assert run_lint_passes(SimpleNamespace(nodes={}), registry).lints == ()


def test_lint_runner_rejects_a_pass_without_the_typed_surface_protocol() -> None:
    graph = SimpleNamespace(nodes={})

    with pytest.raises(SurfaceLintError, match="does not implement SurfaceLintPass"):
        run_lint_passes(graph, (_MissingSurfaceOnly(),))  # type: ignore[arg-type]


def test_lint_runner_preserves_surface_only_firewall_rejection() -> None:
    graph = SimpleNamespace(nodes={})

    with pytest.raises(SurfaceLintError, match="surface_only=True"):
        run_lint_passes(graph, (_NonSurfaceOnly(),))  # type: ignore[arg-type]
