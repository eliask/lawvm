"""eu_acquire_closure.py — immediate-amender acquisition into the farchive.

``eu_acquire.acquire_celex`` acquires ONE CELEX's notice + manifestation. This
module asks ``eu_amendment_graph`` for the acts that directly amend or correct
that base and fetches those immediate amenders' FMX4 bytes. It does not walk
a further hop. C correcting B, where B amends A, is not acquired by fetching
B, and that fetch is not a closed amendment chain.

When the graph has no edge into an immediate amender, that amender's further
dependencies are recorded as unresolved. Missing edges are not proof that no
further act exists, and this module does not query for them.

The Cellar SPARQL endpoint is the graph source. The REST manifestation lane
intermittently returns HTTP 500 (``Unable to acquire JDBC Connection``). Each
acquisition's typed ``CelexIngestRun`` records failures — never a silent skip.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from collections.abc import Callable

from lawvm.eu import eu_acquire
from lawvm.eu.eu_amendment_graph import (
    AmendmentGraph,
    AmendmentGraphError,
    build_amendment_graph,
)
from lawvm.eu_lex.celex import is_well_formed_celex

@dataclass
class ClosureAcquisitionRun:
    """Provenance for one immediate-amender fetch (not a transitive chain)."""

    base_celex: str
    fetched_at: datetime
    graph: AmendmentGraph | None = None
    graph_error: str = ""
    base_run: eu_acquire.CelexIngestRun | None = None
    amender_runs: list[eu_acquire.CelexIngestRun] = field(default_factory=list)
    acquired_celexes: list[str] = field(default_factory=list)
    skipped_non_act_amenders: list[str] = field(default_factory=list)
    failed_celexes: list[str] = field(default_factory=list)
    immediate_amenders: list[str] = field(default_factory=list)
    unresolved_further_dependencies: list[str] = field(default_factory=list)
    bounded_out_immediate_amenders: list[str] = field(default_factory=list)

    @property
    def total_added(self) -> int:
        runs = ([self.base_run] if self.base_run else []) + self.amender_runs
        return sum(r.added for r in runs)

    @property
    def total_failed(self) -> int:
        runs = ([self.base_run] if self.base_run else []) + self.amender_runs
        return sum(r.failed for r in runs)

    @property
    def fully_acquired(self) -> bool:
        """True only when the graph's amendment chain was acquired.

        False when an immediate amender was fetched but its further
        dependencies are not in the graph, when a further act that is in
        the graph was not fetched, or when the fetch failed or was bounded.
        An immediate-only fetch of B is not the chain C correcting B.
        """
        if self.graph is None or self.graph_error:
            return False
        if self.failed_celexes or self.bounded_out_immediate_amenders:
            return False
        if self.unresolved_further_dependencies:
            return False
        if self.base_celex not in self.acquired_celexes:
            return False
        acquired = set(self.acquired_celexes)
        for edge in self.graph.edges:
            if edge.base_celex == self.base_celex:
                continue
            if edge.amending_celex not in acquired:
                return False
        return True


def acquire_amendment_closure(
    base_celex: str,
    *,
    fetched_at: datetime,
    language: str = "eng",
    fmt: str = "fmx4",
    farchive: Any = None,
    farchive_path: str | None = None,
    max_amenders: int | None = None,
    _build_graph: Callable[[str], AmendmentGraph] | None = None,
    _acquire_celex: Callable[..., eu_acquire.CelexIngestRun] | None = None,
) -> ClosureAcquisitionRun:
    """Acquire the base act and its immediate amenders into the farchive.

    Parameters
    ----------
    base_celex:
        The pilot base CELEX, e.g. ``'32016R0679'``.
    language / fmt:
        Expression + manifestation slug. Default EN/fmx4 (the replay base — the
        amendment grammar is least ambiguous in EN, per design §2.4).
    max_amenders:
        Optional bound on how many immediate act amenders to fetch. Acts past
        the bound are recorded on ``bounded_out_immediate_amenders`` and the
        run is not fully acquired. None fetches every immediate act amender.
        Neither value walks a further hop.
    _build_graph / _acquire_celex:
        Test seams. ``_build_graph(base_celex) -> AmendmentGraph`` and
        ``_acquire_celex(celex, **kw) -> CelexIngestRun``. When None, the live
        SPARQL graph build + Cellar acquisition are used.
    """
    if not is_well_formed_celex(base_celex):
        raise ValueError(f"not a well-formed base CELEX: {base_celex!r}")

    run = ClosureAcquisitionRun(base_celex=base_celex, fetched_at=fetched_at)
    build = _build_graph or (lambda c: build_amendment_graph(c))
    acquire = _acquire_celex or eu_acquire.acquire_celex

    def _do_acquire(celex: str) -> eu_acquire.CelexIngestRun:
        return acquire(
            celex,
            fetched_at=fetched_at,
            language=language,
            fmt=fmt,
            farchive=farchive,
            farchive_path=farchive_path,
        )

    # --- 1. Acquire the base act's own bytes -------------------------------
    run.base_run = _do_acquire(base_celex)
    if run.base_run.added:
        run.acquired_celexes.append(base_celex)
    if run.base_run.failed:
        run.failed_celexes.append(base_celex)

    # --- 2. Build the dated DAG (fail loud on a non-results body) -----------
    try:
        run.graph = build(base_celex)
    except (AmendmentGraphError, OSError) as exc:
        run.graph_error = f"{type(exc).__name__}: {exc}"
        return run  # base acquired; closure recorded as a gap, not fabricated

    # --- 3. Fetch immediate act amenders only ------------------------------
    # Not the transitive chain. An edge into an amender (C correcting B) is
    # left unfetched. ``max_amenders`` caps immediate ACT amenders after the
    # non-act partition, so corrigenda do not consume the bound. Acts past
    # the bound stay on ``bounded_out_immediate_amenders``.
    run.immediate_amenders = list(run.graph.immediate_amenders())
    run.unresolved_further_dependencies = list(
        run.graph.unresolved_further_dependencies()
    )
    act_amenders: list[str] = []
    for celex in run.immediate_amenders:
        if is_well_formed_celex(celex):
            act_amenders.append(celex)
        else:
            # Corrigenda are not well-formed ACT CELEXes; record honestly.
            run.skipped_non_act_amenders.append(celex)
    if max_amenders is not None:
        run.bounded_out_immediate_amenders = act_amenders[max_amenders:]
        act_amenders = act_amenders[:max_amenders]
    for celex in act_amenders:
        amender_run = _do_acquire(celex)
        run.amender_runs.append(amender_run)
        if amender_run.added:
            run.acquired_celexes.append(celex)
        if amender_run.failed:
            run.failed_celexes.append(celex)

    return run
