"""Jurisdiction adapter registry for transition-graph exports."""
from __future__ import annotations

from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any
from collections.abc import Iterator

from lawvm.tools.transition_graph_interlinks import LawvmInterlinkExportProvider
from lawvm.tools.transition_graph_overlays import LawvmSurfaceOverlayExportProvider
from lawvm.tools.transition_graph_profile import (
    TitleMetadataResolver,
    TransitionGraphExportProfile,
)

TransitionGraphReplayRunner = Callable[..., Any]
TransitionGraphTreeMaterializer = Callable[[Any, str], Any]
TransitionGraphTaskCleanup = Callable[[], None]


@dataclass(frozen=True, slots=True)
class TransitionGraphJurisdictionAdapter:
    profile: TransitionGraphExportProfile
    replay_runner: TransitionGraphReplayRunner
    tree_materializer: TransitionGraphTreeMaterializer
    interlink_provider: LawvmInterlinkExportProvider | None = None
    overlay_provider: LawvmSurfaceOverlayExportProvider | None = None
    # Optional language-specific source-heading projection.  The generic
    # exporter keeps replay titles when an adapter has no source resolver;
    # callers can still inspect the explicit title-source status in the
    # manifest rather than mistaking a fallback for localized source data.
    title_resolver: TitleMetadataResolver | None = None
    # Resource teardown is deliberately part of the adapter boundary.  A
    # replay runner may own jurisdiction-local caches (including caches keyed
    # by parsed XML roots) that cannot be discovered or safely cleared by the
    # generic exporter.  The callback is cleanup-only: it never changes legal
    # state or the exported projection.
    task_cleanup: TransitionGraphTaskCleanup | None = None


@contextmanager
def transition_graph_task_scope(
    adapter: TransitionGraphJurisdictionAdapter,
) -> Iterator[None]:
    """Release adapter-owned resources at the end of one export task.

    This is the exporter equivalent of RAII.  It is intentionally a narrow
    callback rather than a generic ``gc.collect`` sweep: each jurisdiction
    names the caches it owns, and the ``finally`` guarantee also covers failed
    exports.  Process recycling remains an outer safety net for resources a
    future adapter has not yet classified.
    """

    try:
        yield
    finally:
        cleanup = adapter.task_cleanup
        if cleanup is not None:
            cleanup()


def transition_graph_adapter_for_jurisdiction(
    jurisdiction: str,
) -> TransitionGraphJurisdictionAdapter:
    code = str(jurisdiction or "").strip().lower()
    if code == "fi":
        from lawvm.finland.interlink_targets import (
            fi_transition_graph_interlink_provider,
            fi_transition_graph_overlay_provider,
        )
        from lawvm.finland.transition_graph_profile import finland_transition_graph_export_profile
        from lawvm.finland.transition_graph_replay import (
            clear_fi_transition_graph_task_caches,
            materialize_fi_transition_graph_tree,
            run_fi_transition_graph_replay,
        )
        from lawvm.finland.title_metadata import finlex_title_metadata

        return TransitionGraphJurisdictionAdapter(
            profile=finland_transition_graph_export_profile(),
            replay_runner=run_fi_transition_graph_replay,
            tree_materializer=materialize_fi_transition_graph_tree,
            interlink_provider=fi_transition_graph_interlink_provider(),
            overlay_provider=fi_transition_graph_overlay_provider(),
            title_resolver=finlex_title_metadata,
            task_cleanup=clear_fi_transition_graph_task_caches,
        )
    if code == "uk":
        from lawvm.uk_legislation.transition_graph_profile import (
            uk_transition_graph_export_profile,
        )
        from lawvm.uk_legislation.transition_graph_replay import (
            clear_uk_transition_graph_task_caches,
            materialize_uk_transition_graph_tree,
            run_uk_transition_graph_replay,
        )

        return TransitionGraphJurisdictionAdapter(
            profile=uk_transition_graph_export_profile(),
            replay_runner=run_uk_transition_graph_replay,
            tree_materializer=materialize_uk_transition_graph_tree,
            interlink_provider=None,
            task_cleanup=clear_uk_transition_graph_task_caches,
        )
    supported = ", ".join(supported_transition_graph_jurisdictions())
    raise ValueError(
        f"transition graph export is not implemented for jurisdiction {jurisdiction!r}; "
        f"supported: {supported}"
    )


def supported_transition_graph_jurisdictions() -> tuple[str, ...]:
    return ("fi", "uk")
