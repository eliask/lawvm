"""Whole-corpus ``legacy_reference_fallback`` coverage census (retained-residual proof).

The typed-path goal retains a legacy construct ONLY with "full-corpus coverage
evidence proving it still load-bearing." The ``legacy_reference_fallback`` lane is
the biggest retained legacy construct: when the grammar parser declines
(:class:`~...grammar.parser.OutOfScope`), production
(:func:`~lawvm.finland.johtolause.api.parse_clause`) falls back to the legacy
``surface_parse``. This module is the COMPLETE, regenerable census that converts
"the residual is load-bearing" from a claim into checked evidence.

Where the sibling :mod:`fallback_residue` audit and the
:mod:`census_accounting` partition both run over the AMENDMENT subset only (their
denominator filters to ``old_model.verb_groups`` non-empty), THIS census runs
over the **WHOLE corpus** — every statute with a johtolause, including the ~23k
zero-amendment enactments — and classifies every statute whose production parser
lane is ``legacy_reference_fallback`` into exactly one of three coverage buckets:

  * ``NON_AMENDMENT`` — the legacy fallback emits ZERO amendment ops
    (``len(parsed_ops) == 0``). These are enactment / ``säädetään`` / decree
    clauses (and archaic ``säädetään että … muutetaan`` wrappers neither parser
    models) that legitimately decline. Retaining the fallback for them costs
    nothing: it is a no-op fallback, NOT deletion-blocking.
  * ``LOAD_BEARING`` — the legacy fallback emits >= 1 amendment op the grammar
    declines (``len(parsed_ops) >= 1``) AND the firing is NOT on the pinned
    ``MIGRATABLE`` TODO set. The fallback is genuinely doing operative work the
    deterministic grammar cannot reproduce, so it is legitimately RETAINED. This
    is the deletion-blocking residue the goal names — and now each firing carries
    a per-statute witness (its op count, generalized decline reason, and bounded
    normalized-source snippet).
  * ``MIGRATABLE`` — a firing the grammar COULD own byte-identically /
    oracle-correctly but does not yet (a real TODO, NOT yet retained-with-
    evidence). Because the grammar declined, "could own" cannot be soundly
    auto-detected from the decline alone; ``MIGRATABLE`` is therefore a
    human-adjudicated, pinned sid set (the same idiom as the
    ``census_accounting`` adjudication ledger). The guard test pins its size, so
    any NEW migratable shape (a future regression where the grammar declines
    something it should own) is caught rather than silently absorbed into
    ``LOAD_BEARING``.

The witness method is production-faithful: it runs the real production entrypoint
``parse_clause`` (not a helper) over every statute, reads ``parser_lane`` and
``parsed_ops`` off the returned :class:`~...api.ClauseParseResult`, and partitions
on those two observable production outputs. The op count is the load-bearing
witness; the generalized decline reason and bounded source snippet are per-firing
provenance evidence.

The optional ``include_replay_impact`` pass then reverses the existing amendment
index, replays each distinct affected parent once through the production Finland
entrypoint, and ranks every LOAD_BEARING firing from source-owned canonical ops,
failed ops, mutation events, write receipts, findings, and PIT timelines.  This
is amendment-level impact attribution, not a claim that every downstream op came
only from the fallback candidate list.  It changes no parsing or replay behaviour.
"""

import json
import multiprocessing
from collections import Counter
from dataclasses import dataclass, field
from enum import StrEnum
from itertools import islice
from typing import TYPE_CHECKING, TypeVar
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence

from lawvm.finland.johtolause.fallback_residue import generalize_decline_reason
from lawvm.finland.parser_facade import GrammarDeclineEvidence

if TYPE_CHECKING:
    from lawvm.finland.transparent_store import TransparentCorpusStore

_PoolInput = TypeVar("_PoolInput")
_PoolOutput = TypeVar("_PoolOutput")

# One read-only archive handle per worker process. Opening the 5.6 GiB archive
# for every statute eventually exposed transient schema-version reads and also
# retained avoidable SQLite/Farchive state. The worker process is recycled by
# ``_map_in_recycling_pool``; its handle therefore has the same bounded
# lifetime as the source-read batch.
_FALLBACK_SCAN_STORE: "TransparentCorpusStore | None" = None

def _fallback_scan_store() -> "TransparentCorpusStore":
    """Return the process-local read-only corpus store used by scan workers."""

    global _FALLBACK_SCAN_STORE
    if _FALLBACK_SCAN_STORE is None:
        from farchive import Farchive

        from lawvm.finland.transparent_store import TransparentCorpusStore
        from lawvm.finland.corpus_paths import finlex_archive_path

        _FALLBACK_SCAN_STORE = TransparentCorpusStore(
            Farchive(finlex_archive_path(), readonly=True)
        )
    return _FALLBACK_SCAN_STORE


def _map_in_recycling_pool(
    worker: Callable[[_PoolInput], _PoolOutput],
    items: Iterable[_PoolInput],
    *,
    workers: int,
    max_tasks_per_child: int,
    chunksize: int,
) -> Iterator[_PoolOutput]:
    """Map through finite spawn-pool generations.

    CPython's process executor can strand its coordinator when every worker
    reaches ``max_tasks_per_child`` while futures remain queued. The full corpus
    census hit that path: all children exited and the parent waited forever.
    ``multiprocessing.Pool`` replenishes children, but CPython 3.14 was observed
    restoring only half the requested workers after a synchronized recycle.
    Finite generations avoid both runtime replacement paths: each full-size pool
    consumes at most ``workers * max_tasks_per_child * chunksize`` items, then
    all children exit before a new full-size pool starts. This preserves the
    source-root memory lifecycle that motivated recycling.

    This bounds CPU concurrency only. Callers needing an aggregate RAM bound
    must run the command in a cgroup (for example, ``systemd-run --user --scope
    -p MemoryMax=24G``); ``RLIMIT_AS`` is inherited per process and therefore
    is not an aggregate pool cap.
    """
    context = multiprocessing.get_context("spawn")
    item_iterator = iter(items)
    generation_size = workers * max_tasks_per_child * chunksize
    while generation := tuple(islice(item_iterator, generation_size)):
        with context.Pool(processes=workers) as pool:
            yield from pool.imap(worker, generation, chunksize=chunksize)

# ---------------------------------------------------------------------------
# The three coverage buckets, in report order. Every legacy_reference_fallback
# firing maps to exactly one.
# ---------------------------------------------------------------------------
FALLBACK_COVERAGE_BUCKETS: tuple[str, ...] = (
    "NON_AMENDMENT",
    "LOAD_BEARING",
    "MIGRATABLE",
)


# ---------------------------------------------------------------------------
# MIGRATABLE TODO set. A firing whose legacy fallback emits >= 1 op AND that a
# human has determined the grammar could own byte-identically / oracle-correctly,
# but which has not yet been migrated. Empty today: every op-bearing fallback
# firing on the canonical corpus has been characterized as genuinely
# LOAD_BEARING (the grammar cannot reproduce it without an unsound recognizer)
# OR has already been migrated into the grammar (and so no longer fires the
# fallback). A human adds a sid here ONLY with an explicit one-line evidence note
# that the grammar could own it; the guard test then expects it to leave the
# fallback set once the recognizer lands.
# ---------------------------------------------------------------------------
FI_FALLBACK_MIGRATABLE_TODO_V0: frozenset[str] = frozenset()


class FallbackReplayImpactStatus(StrEnum):
    """Closed outcome partition for one load-bearing fallback firing.

    The ordering here is not a severity ordering.  Ranking is implemented
    explicitly by :func:`_impact_sort_key`, with observed PIT state and landed
    writes ahead of merely compiled candidates.
    """

    NOT_INDEXED = "NOT_INDEXED"
    PARENT_SOURCE_UNAVAILABLE = "PARENT_SOURCE_UNAVAILABLE"
    REPLAY_FAILED = "REPLAY_FAILED"
    PIT_PRODUCTS_UNAVAILABLE = "PIT_PRODUCTS_UNAVAILABLE"
    NO_CANONICAL_OPERATION = "NO_CANONICAL_OPERATION"
    COMPILED_NOT_APPLIED = "COMPILED_NOT_APPLIED"
    OPERATION_FAILED = "OPERATION_FAILED"
    LANDED_WRITE_NO_PIT_VERSION = "LANDED_WRITE_NO_PIT_VERSION"
    PIT_VERSION_EMITTED = "PIT_VERSION_EMITTED"


FALLBACK_REPLAY_IMPACT_STATUSES: tuple[str, ...] = tuple(
    status.value for status in FallbackReplayImpactStatus
)


@dataclass(frozen=True, slots=True)
class FallbackParentReplayImpact:
    """Actual replay/PIT outcome for one amendment→parent index edge."""

    amendment_id: str
    parent_statute_id: str
    status: FallbackReplayImpactStatus
    canonical_op_ids: tuple[str, ...] = ()
    failed_operation_reasons: tuple[str, ...] = ()
    applied_mutation_count: int = 0
    failed_mutation_count: int = 0
    skipped_mutation_count: int = 0
    anchored_write_receipt_op_ids: tuple[str, ...] = ()
    pit_addresses: tuple[str, ...] = ()
    finding_kinds: tuple[str, ...] = ()
    blocking_finding_count: int = 0
    diagnostic_code: str = ""
    diagnostic: str = ""

    def to_coverage_report_dict(self) -> dict[str, object]:
        return {
            "amendment_id": self.amendment_id,
            "parent_statute_id": self.parent_statute_id,
            "status": self.status.value,
            "canonical_op_ids": self.canonical_op_ids,
            "failed_operation_reasons": self.failed_operation_reasons,
            "applied_mutation_count": self.applied_mutation_count,
            "failed_mutation_count": self.failed_mutation_count,
            "skipped_mutation_count": self.skipped_mutation_count,
            "anchored_write_receipt_op_ids": self.anchored_write_receipt_op_ids,
            "pit_addresses": self.pit_addresses,
            "finding_kinds": self.finding_kinds,
            "blocking_finding_count": self.blocking_finding_count,
            "diagnostic_code": self.diagnostic_code,
            "diagnostic": self.diagnostic,
        }


@dataclass(frozen=True, slots=True)
class FallbackReplayImpactRow:
    """One ranked row per LOAD_BEARING grammar decline."""

    statute_id: str
    generalized_reason: str
    candidate_op_count: int
    status: FallbackReplayImpactStatus
    parent_impacts: tuple[FallbackParentReplayImpact, ...]

    @property
    def pit_address_count(self) -> int:
        return sum(len(parent.pit_addresses) for parent in self.parent_impacts)

    @property
    def applied_mutation_count(self) -> int:
        return sum(
            parent.applied_mutation_count for parent in self.parent_impacts
        )

    @property
    def anchored_write_receipt_count(self) -> int:
        return sum(
            len(parent.anchored_write_receipt_op_ids)
            for parent in self.parent_impacts
        )

    @property
    def canonical_op_count(self) -> int:
        return sum(
            len(parent.canonical_op_ids)
            for parent in self.parent_impacts
        )

    @property
    def failed_operation_count(self) -> int:
        return sum(
            len(parent.failed_operation_reasons)
            for parent in self.parent_impacts
        )

    def to_coverage_report_dict(self) -> dict[str, object]:
        return {
            "statute_id": self.statute_id,
            "generalized_reason": self.generalized_reason,
            "candidate_op_count": self.candidate_op_count,
            "status": self.status.value,
            "parent_impacts": [
                parent.to_coverage_report_dict()
                for parent in self.parent_impacts
            ],
            "pit_address_count": self.pit_address_count,
            "applied_mutation_count": self.applied_mutation_count,
            "anchored_write_receipt_count": self.anchored_write_receipt_count,
            "canonical_op_count": self.canonical_op_count,
            "failed_operation_count": self.failed_operation_count,
        }


@dataclass(frozen=True)
class FallbackCoverageResult:
    """Outcome of a whole-corpus legacy_reference_fallback coverage census."""

    #: total statutes with a non-empty johtolause that ``parse_clause`` returned
    #: a result for (the census denominator universe).
    total_with_johtolause: int
    #: total statutes whose production parser lane is ``legacy_reference_fallback``.
    total_fallback_firings: int
    #: bucket id -> count. Keys are exactly :data:`FALLBACK_COVERAGE_BUCKETS`.
    buckets: dict[str, int]
    #: generalized decline reason -> count, over LOAD_BEARING firings only (the
    #: per-reason witness of what the retained residue is made of).
    load_bearing_reason_counts: dict[str, int]
    #: Total candidate operations emitted by the legacy parser for LOAD_BEARING
    #: firings. This ranks downstream exposure; it does NOT assert that replay
    #: admitted or successfully applied those candidates.
    load_bearing_candidate_op_count: int
    #: Generalized decline reason -> emitted candidate-op count. A large
    #: statute-count family can be replay-light, while one complex family can
    #: expose thousands of candidate mutations; both dimensions stay explicit.
    load_bearing_reason_candidate_op_counts: dict[str, int]
    #: ``<verb>|<target-kind>`` -> candidate-op count over LOAD_BEARING firings.
    load_bearing_candidate_op_kind_counts: dict[str, int]
    #: generalized decline reason -> count, over NON_AMENDMENT firings (provenance
    #: only — these are no-op fallbacks).
    non_amendment_reason_counts: dict[str, int]
    #: (bucket, generalized reason) -> a sample statute id (for spot-audit). Keyed
    #: by bucket too, because a reason (e.g. ``not a target at target position``)
    #: legitimately appears in BOTH LOAD_BEARING and NON_AMENDMENT depending on
    #: whether the legacy fallback emitted ops, and the spot-audit witness must be
    #: drawn from the SAME bucket it labels.
    reason_samples: dict[tuple[str, str], str]
    #: sids currently classified MIGRATABLE (the pinned TODO that fired).
    migratable_sids: list[str] = field(default_factory=list)
    #: Every LOAD_BEARING firing, retained as a localized typed row rather than
    #: represented only by aggregate counts and one sample.  This is the input
    #: population for downstream replay/PIT-impact attribution; candidate-op
    #: exposure alone is explicitly not an application claim.
    load_bearing_rows: tuple["FallbackCoverageScanRow", ...] = ()
    #: Ranked actual replay/PIT attribution, one row per LOAD_BEARING firing.
    #: ``None`` means the expensive production replay pass was not requested;
    #: an empty tuple means it was requested and the LOAD_BEARING population
    #: was empty.
    load_bearing_replay_impact_rows: (
        tuple[FallbackReplayImpactRow, ...] | None
    ) = None

    @property
    def partition_total(self) -> int:
        return sum(self.buckets.values())

    def is_partition(self) -> bool:
        """The three buckets sum to the total fallback firings (no leak)."""
        return self.partition_total == self.total_fallback_firings

    def replay_impact_is_partition(self) -> bool | None:
        """Whether the optional impact pass accounts every LOAD_BEARING row."""
        if self.load_bearing_replay_impact_rows is None:
            return None
        return len(self.load_bearing_replay_impact_rows) == self.buckets[
            "LOAD_BEARING"
        ]

    def replay_impact_status_counts(self) -> dict[str, int]:
        rows = self.load_bearing_replay_impact_rows or ()
        counts = Counter(row.status.value for row in rows)
        return {
            status: counts.get(status, 0)
            for status in FALLBACK_REPLAY_IMPACT_STATUSES
        }


# ---------------------------------------------------------------------------
# Per-statute worker. Runs the PRODUCTION entrypoint ``parse_clause`` and returns
# a typed row. Lazy imports keep pool children cheap and module import
# dependency-free.
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class FallbackCoverageScanRow:
    statute_id: str
    parser_lane: str
    candidate_op_count: int
    generalized_reason: str
    candidate_op_kind_counts: tuple[tuple[str, int], ...]
    grammar_decline_evidence: GrammarDeclineEvidence | None = None


def _scan_one(sid: str) -> FallbackCoverageScanRow | None:
    from lawvm.finland.johtolause.api import parse_clause
    from lawvm.finland.metadata import get_johtolause

    store = _fallback_scan_store()
    xb = store.read_source(sid) or store.read_amendment(sid)
    if not xb:
        return None
    try:
        johto = get_johtolause(xb) or ""
    except Exception:  # lawvm-failloud: unparseable source yields no johtolause clause to census; no fallback firing to classify
        return None
    if not johto:
        return None
    try:
        result = parse_clause(johto, statute_id=sid)
    except Exception:  # lawvm-failloud: production parse crash tracked by the fallback-residue audit, not a clean fallback firing; out of census partition scope
        # A production crash is not a clean fallback firing; out of census scope
        # (the fallback-residue audit tracks crashes separately). Counted only in
        # the denominator implicitly by being excluded here.
        return None
    lane = result.parser_lane
    n_ops = len(result.parsed_ops)
    reason = generalize_decline_reason(result.grammar_decline_reason or "") if (
        lane == "legacy_reference_fallback"
    ) else ""
    op_kinds = Counter(f"{op.verb}|{op.kind}" for op in result.parsed_ops)
    return FallbackCoverageScanRow(
        statute_id=sid,
        parser_lane=lane,
        candidate_op_count=n_ops,
        generalized_reason=reason,
        candidate_op_kind_counts=tuple(sorted(op_kinds.items())),
        grammar_decline_evidence=result.grammar_decline_evidence,
    )


def _parent_impact_status(
    *,
    timelines_available: bool,
    pit_address_count: int,
    applied_mutation_count: int,
    anchored_write_receipt_count: int,
    failed_operation_count: int,
    failed_mutation_count: int,
    canonical_op_count: int,
) -> FallbackReplayImpactStatus:
    """Classify one completed production replay without inferring from text."""
    if not timelines_available:
        return FallbackReplayImpactStatus.PIT_PRODUCTS_UNAVAILABLE
    if pit_address_count:
        return FallbackReplayImpactStatus.PIT_VERSION_EMITTED
    if applied_mutation_count or anchored_write_receipt_count:
        return FallbackReplayImpactStatus.LANDED_WRITE_NO_PIT_VERSION
    if failed_operation_count or failed_mutation_count:
        return FallbackReplayImpactStatus.OPERATION_FAILED
    if canonical_op_count:
        return FallbackReplayImpactStatus.COMPILED_NOT_APPLIED
    return FallbackReplayImpactStatus.NO_CANONICAL_OPERATION


def _replay_parent_impacts(
    task: tuple[str, tuple[str, ...]],
) -> tuple[FallbackParentReplayImpact, ...]:
    """Replay one distinct parent and attribute its real products by source.

    This consumes the existing production owners: canonical-operation and
    failed-operation sinks, mutation events, source-anchored write receipts,
    replay findings, and compiled timelines.  It does not invoke a second
    parser, compare rendered text, or infer application from candidate counts.
    """
    parent_id, amendment_ids = task

    from lawvm.core.ir import LegalOperation
    from lawvm.core.mutation_events import MutationEvent
    from lawvm.core.timeline import modified_by_act
    from lawvm.finland.ops import FailedOp
    from lawvm.finland.replay_entrypoint import replay_xml
    from lawvm.finland.replay_request import (
        ReplayXmlRequest,
        ReplayXmlSinks,
        call_replay_xml,
    )

    canonical_ops: list[LegalOperation] = []
    failed_ops: list[FailedOp] = []
    mutation_events: list[MutationEvent] = []
    try:
        replay = call_replay_xml(
            replay_xml,
            request=ReplayXmlRequest(
                parent_id=parent_id,
                mode="legal_pit",
                quiet=True,
                build_full_products=True,
            ),
            sinks=ReplayXmlSinks(
                lo_ops_out=canonical_ops,
                failed_ops_out=failed_ops,
                mutation_events_out=mutation_events,
            ),
        )
    except Exception as exc:  # lawvm-failloud: report boundary emits a typed failure partition for every affected amendment
        # Named report-boundary failure partition.  A replay/compiler exception
        # is an outcome to rank, never a reason to drop every affected decline.
        diagnostic = f"{type(exc).__name__}: {exc}"[:400]
        source_unavailable = "FI_STATUTE_ID_UNRESOLVED:" in diagnostic
        status = (
            FallbackReplayImpactStatus.PARENT_SOURCE_UNAVAILABLE
            if source_unavailable
            else FallbackReplayImpactStatus.REPLAY_FAILED
        )
        diagnostic_code = (
            "fi_fallback_impact_parent_source_unavailable"
            if source_unavailable
            else "fi_fallback_impact_replay_failed"
        )
        return tuple(
            FallbackParentReplayImpact(
                amendment_id=amendment_id,
                parent_statute_id=parent_id,
                status=status,
                diagnostic_code=diagnostic_code,
                diagnostic=diagnostic,
            )
            for amendment_id in amendment_ids
        )

    impacts: list[FallbackParentReplayImpact] = []
    timelines = replay.timelines
    for amendment_id in amendment_ids:
        source_op_ids = tuple(
            op.op_id
            for op in canonical_ops
            if op.source is not None
            and op.source.statute_id == amendment_id
        )
        source_failure_reasons = tuple(
            failed.reason_code or failed.reason[:200]
            for failed in failed_ops
            if failed.amendment_id == amendment_id
        )
        source_mutation_outcomes = tuple(
            event.outcome
            for event in mutation_events
            if event.source_statute == amendment_id
        )
        source_receipt_op_ids = tuple(
            receipt.op_id
            for receipt in replay.write_receipts
            if receipt.source_anchor is not None
            and receipt.source_anchor.source_artifact_id == amendment_id
        )
        source_findings = tuple(
            finding
            for finding in replay.findings
            if finding.source_statute == amendment_id
        )
        pit_addresses = (
            tuple(
                str(address)
                for address in modified_by_act(timelines, amendment_id)
            )
            if timelines is not None
            else ()
        )
        applied_mutations = source_mutation_outcomes.count("applied")
        failed_mutations = source_mutation_outcomes.count("failed")
        skipped_mutations = source_mutation_outcomes.count("skipped")
        status = _parent_impact_status(
            timelines_available=timelines is not None,
            pit_address_count=len(pit_addresses),
            applied_mutation_count=applied_mutations,
            anchored_write_receipt_count=len(source_receipt_op_ids),
            failed_operation_count=len(source_failure_reasons),
            failed_mutation_count=failed_mutations,
            canonical_op_count=len(source_op_ids),
        )
        impacts.append(
            FallbackParentReplayImpact(
                amendment_id=amendment_id,
                parent_statute_id=parent_id,
                status=status,
                canonical_op_ids=source_op_ids,
                failed_operation_reasons=source_failure_reasons,
                applied_mutation_count=applied_mutations,
                failed_mutation_count=failed_mutations,
                skipped_mutation_count=skipped_mutations,
                anchored_write_receipt_op_ids=source_receipt_op_ids,
                pit_addresses=pit_addresses,
                finding_kinds=tuple(
                    finding.kind for finding in source_findings
                ),
                blocking_finding_count=sum(
                    finding.blocking for finding in source_findings
                ),
                diagnostic_code=(
                    "fi_fallback_impact_pit_products_unavailable"
                    if status
                    is FallbackReplayImpactStatus.PIT_PRODUCTS_UNAVAILABLE
                    else ""
                ),
                diagnostic=(
                    "production replay completed without compiled PIT timelines"
                    if status
                    is FallbackReplayImpactStatus.PIT_PRODUCTS_UNAVAILABLE
                    else ""
                ),
            )
        )
    return tuple(impacts)


_IMPACT_STATUS_PRIORITY: Mapping[FallbackReplayImpactStatus, int] = {
    FallbackReplayImpactStatus.NOT_INDEXED: 0,
    FallbackReplayImpactStatus.PARENT_SOURCE_UNAVAILABLE: 1,
    FallbackReplayImpactStatus.REPLAY_FAILED: 2,
    FallbackReplayImpactStatus.PIT_PRODUCTS_UNAVAILABLE: 3,
    FallbackReplayImpactStatus.NO_CANONICAL_OPERATION: 4,
    FallbackReplayImpactStatus.COMPILED_NOT_APPLIED: 5,
    FallbackReplayImpactStatus.OPERATION_FAILED: 6,
    FallbackReplayImpactStatus.LANDED_WRITE_NO_PIT_VERSION: 7,
    FallbackReplayImpactStatus.PIT_VERSION_EMITTED: 8,
}


def _primary_impact_status(
    parent_impacts: tuple[FallbackParentReplayImpact, ...],
) -> FallbackReplayImpactStatus:
    return max(
        (parent.status for parent in parent_impacts),
        key=_IMPACT_STATUS_PRIORITY.__getitem__,
    )


def _impact_sort_key(
    row: FallbackReplayImpactRow,
) -> tuple[int, int, int, int, int, str]:
    """Rank by observed product impact; candidates are only a late tie-break."""
    return (
        -row.pit_address_count,
        -row.applied_mutation_count,
        -row.anchored_write_receipt_count,
        -row.canonical_op_count,
        -row.candidate_op_count,
        row.statute_id,
    )


def _parents_by_amendment(
    amendment_children: Mapping[str, Sequence[str]],
) -> dict[str, tuple[str, ...]]:
    parents: dict[str, set[str]] = {}
    for parent_id, amendment_ids in amendment_children.items():
        for amendment_id in amendment_ids:
            parents.setdefault(amendment_id, set()).add(parent_id)
    return {
        amendment_id: tuple(sorted(parent_ids))
        for amendment_id, parent_ids in parents.items()
    }


def rank_load_bearing_replay_impact(
    rows: Sequence[FallbackCoverageScanRow],
    *,
    workers: int = 4,
    amendment_children: Mapping[str, Sequence[str]] | None = None,
) -> tuple[FallbackReplayImpactRow, ...]:
    """Rank every LOAD_BEARING decline by real replay/PIT impact.

    Distinct parent statutes are replayed once and their source-owned products
    are attributed to every relevant fallback amendment.  ``workers`` bounds
    CPU concurrency; callers running the corpus-wide pass should additionally
    use a cgroup for the repository's aggregate 24-GiB process memory cap.
    """
    if amendment_children is None:
        from lawvm.finland.amendment_index import get_amendment_children

        amendment_children = get_amendment_children()

    rows_by_id = {row.statute_id: row for row in rows}
    if len(rows_by_id) != len(rows):
        raise ValueError(
            "fallback replay-impact input contains duplicate statute ids"
        )
    parents_by_amendment = _parents_by_amendment(amendment_children)
    amendments_by_parent: dict[str, list[str]] = {}
    for amendment_id in rows_by_id:
        for parent_id in (parents_by_amendment[amendment_id] if amendment_id in parents_by_amendment else ()):
            amendments_by_parent.setdefault(parent_id, []).append(amendment_id)
    tasks = tuple(
        (parent_id, tuple(sorted(amendment_ids)))
        for parent_id, amendment_ids in sorted(amendments_by_parent.items())
    )

    parent_impacts_by_amendment: dict[
        str, list[FallbackParentReplayImpact]
    ] = {amendment_id: [] for amendment_id in rows_by_id}

    def _consume(
        parent_impacts: tuple[FallbackParentReplayImpact, ...],
    ) -> None:
        for impact in parent_impacts:
            parent_impacts_by_amendment[impact.amendment_id].append(impact)

    if workers and workers > 1 and len(tasks) > 1:
        for parent_impacts in _map_in_recycling_pool(
            _replay_parent_impacts,
            tasks,
            workers=workers,
            max_tasks_per_child=8,
            chunksize=1,
        ):
            _consume(parent_impacts)
    else:
        for task in tasks:
            _consume(_replay_parent_impacts(task))

    ranked: list[FallbackReplayImpactRow] = []
    for amendment_id, row in rows_by_id.items():
        parent_impacts = tuple(
            sorted(
                parent_impacts_by_amendment[amendment_id],
                key=lambda item: item.parent_statute_id,
            )
        )
        if not parent_impacts:
            parent_impacts = (
                FallbackParentReplayImpact(
                    amendment_id=amendment_id,
                    parent_statute_id="",
                    status=FallbackReplayImpactStatus.NOT_INDEXED,
                    diagnostic_code="fi_fallback_impact_amendment_not_indexed",
                    diagnostic=(
                        "amendment index has no parent statute for this "
                        "load-bearing fallback firing"
                    ),
                ),
            )
        ranked.append(
            FallbackReplayImpactRow(
                statute_id=amendment_id,
                generalized_reason=row.generalized_reason,
                candidate_op_count=row.candidate_op_count,
                status=_primary_impact_status(parent_impacts),
                parent_impacts=parent_impacts,
            )
        )
    return tuple(sorted(ranked, key=_impact_sort_key))


def census_fallback_coverage(
    limit: int = 0,
    *,
    workers: int = 8,
    migratable_todo: frozenset[str] | None = None,
    include_replay_impact: bool = False,
    replay_workers: int = 4,
) -> FallbackCoverageResult:
    """Census every ``legacy_reference_fallback`` firing over the whole corpus.

    Runs the production ``parse_clause`` over every statute (or the first
    ``limit`` ids) and partitions the fallback firings into NON_AMENDMENT /
    LOAD_BEARING / MIGRATABLE using the observable production outputs
    (``parser_lane`` + ``parsed_ops``). Requires the canonical Finlex corpus
    (``LAWVM_CANONICAL_DATA_ROOT``).
    """
    from farchive import Farchive

    from lawvm.finland.transparent_store import TransparentCorpusStore
    from lawvm.finland.corpus_paths import finlex_archive_path

    if migratable_todo is None:
        migratable_todo = FI_FALLBACK_MIGRATABLE_TODO_V0

    archive = Farchive(finlex_archive_path(), readonly=True)
    try:
        ids = TransparentCorpusStore(archive).list_statute_ids()
    finally:
        archive.close()
    if limit:
        ids = ids[:limit]

    counts: Counter[str] = Counter()
    load_bearing_reasons: Counter[str] = Counter()
    load_bearing_reason_candidate_ops: Counter[str] = Counter()
    load_bearing_candidate_op_kinds: Counter[str] = Counter()
    non_amendment_reasons: Counter[str] = Counter()
    reason_samples: dict[tuple[str, str], str] = {}
    migratable_sids: list[str] = []
    load_bearing_rows: list[FallbackCoverageScanRow] = []
    total_with_johtolause = 0
    total_fallback = 0

    def _consume(res: FallbackCoverageScanRow | None) -> None:
        nonlocal total_with_johtolause, total_fallback
        if res is None:
            return
        sid = res.statute_id
        lane = res.parser_lane
        n_ops = res.candidate_op_count
        reason = res.generalized_reason
        total_with_johtolause += 1
        if lane != "legacy_reference_fallback":
            return
        total_fallback += 1
        if sid in migratable_todo:
            counts["MIGRATABLE"] += 1
            migratable_sids.append(sid)
            reason_samples.setdefault(("MIGRATABLE", reason), sid)
        elif n_ops == 0:
            counts["NON_AMENDMENT"] += 1
            non_amendment_reasons[reason] += 1
            reason_samples.setdefault(("NON_AMENDMENT", reason), sid)
        else:
            counts["LOAD_BEARING"] += 1
            load_bearing_rows.append(res)
            load_bearing_reasons[reason] += 1
            load_bearing_reason_candidate_ops[reason] += n_ops
            load_bearing_candidate_op_kinds.update(
                dict(res.candidate_op_kind_counts)
            )
            reason_samples.setdefault(("LOAD_BEARING", reason), sid)

    if workers and workers > 1:
        for res in _map_in_recycling_pool(
            _scan_one,
            ids,
            workers=workers,
            max_tasks_per_child=64,
            chunksize=64,
        ):
            _consume(res)
    else:
        for sid in ids:
            _consume(_scan_one(sid))

    buckets = {b: counts.get(b, 0) for b in FALLBACK_COVERAGE_BUCKETS}

    replay_impact_rows = (
        rank_load_bearing_replay_impact(
            load_bearing_rows,
            workers=replay_workers,
        )
        if include_replay_impact
        else None
    )
    return FallbackCoverageResult(
        total_with_johtolause=total_with_johtolause,
        total_fallback_firings=total_fallback,
        buckets=buckets,
        load_bearing_reason_counts=dict(load_bearing_reasons),
        load_bearing_candidate_op_count=sum(
            load_bearing_reason_candidate_ops.values()
        ),
        load_bearing_reason_candidate_op_counts=dict(
            load_bearing_reason_candidate_ops
        ),
        load_bearing_candidate_op_kind_counts=dict(
            load_bearing_candidate_op_kinds
        ),
        non_amendment_reason_counts=dict(non_amendment_reasons),
        reason_samples=reason_samples,
        migratable_sids=sorted(migratable_sids),
        load_bearing_rows=tuple(
            sorted(load_bearing_rows, key=lambda row: row.statute_id)
        ),
        load_bearing_replay_impact_rows=replay_impact_rows,
    )


def result_to_json(result: FallbackCoverageResult) -> dict:
    """Render the census result as a deterministic, machine-readable dict."""
    replay_impact_rows = result.load_bearing_replay_impact_rows
    return {
        "schema": "fi_fallback_coverage_census.v3",
        "total_with_johtolause": result.total_with_johtolause,
        "total_fallback_firings": result.total_fallback_firings,
        "buckets": {b: result.buckets[b] for b in FALLBACK_COVERAGE_BUCKETS},
        "partition_ok": result.is_partition(),
        "load_bearing_reason_counts": dict(
            sorted(result.load_bearing_reason_counts.items())
        ),
        "load_bearing_candidate_op_count": result.load_bearing_candidate_op_count,
        "load_bearing_reason_candidate_op_counts": dict(
            sorted(result.load_bearing_reason_candidate_op_counts.items())
        ),
        "load_bearing_candidate_op_kind_counts": dict(
            sorted(result.load_bearing_candidate_op_kind_counts.items())
        ),
        "non_amendment_reason_counts": dict(
            sorted(result.non_amendment_reason_counts.items())
        ),
        "reason_samples": {
            f"{bucket}:{reason}": sid
            for (bucket, reason), sid in sorted(result.reason_samples.items())
        },
        "migratable_sids": result.migratable_sids,
        "load_bearing_rows": [
            {
                "statute_id": row.statute_id,
                "generalized_reason": row.generalized_reason,
                "candidate_op_count": row.candidate_op_count,
                "candidate_op_kind_counts": [
                    [kind, count] for kind, count in row.candidate_op_kind_counts
                ],
                "grammar_decline_evidence": (
                    row.grammar_decline_evidence.to_detail()
                    if row.grammar_decline_evidence is not None
                    else None
                ),
            }
            for row in result.load_bearing_rows
        ],
        "replay_impact_measured": replay_impact_rows is not None,
        "replay_impact_partition_ok": result.replay_impact_is_partition(),
        "load_bearing_replay_impact_status_counts": (
            result.replay_impact_status_counts()
            if replay_impact_rows is not None
            else {}
        ),
        "load_bearing_replay_impact_rows": (
            [
                row.to_coverage_report_dict()
                for row in replay_impact_rows
            ]
            if replay_impact_rows is not None
            else None
        ),
    }


def format_coverage_report(result: FallbackCoverageResult) -> str:
    """Render the three-bucket coverage census as human-readable text."""
    fb = result.total_fallback_firings

    def pct(n: int) -> str:
        return f"{100 * n / fb:.2f}%" if fb else "n/a"

    lines: list[str] = []
    lines.append("=" * 72)
    lines.append("FI legacy_reference_fallback COVERAGE CENSUS (whole corpus)")
    lines.append("=" * 72)
    lines.append(f"  statutes with a johtolause       : {result.total_with_johtolause}")
    lines.append(f"  legacy_reference_fallback firings: {fb}")
    lines.append("-" * 72)
    for b in FALLBACK_COVERAGE_BUCKETS:
        n = result.buckets[b]
        lines.append(f"  {b:<16}: {n:6d}  ({pct(n)})")
    lines.append("-" * 72)
    lines.append(
        f"  partition sum   : {result.partition_total:6d}  "
        f"(== fallback firings: {result.is_partition()})"
    )
    lines.append("")

    if result.load_bearing_reason_counts:
        lines.append("-" * 72)
        lines.append(
            "LOAD_BEARING — by reason "
            "(statutes / emitted candidate ops; retained residue)"
        )
        lines.append("-" * 72)
        for reason, op_count in sorted(
            result.load_bearing_reason_candidate_op_counts.items(),
            key=lambda kv: (-kv[1], kv[0]),
        ):
            sample = result.reason_samples.get(("LOAD_BEARING", reason))
            statute_count = result.load_bearing_reason_counts[reason]
            lines.append(
                f"  {statute_count:6d} / {op_count:6d}  "
                f"{reason!r}  (sample {sample})"
            )
        lines.append(
            f"  {'total':>6} / {result.load_bearing_candidate_op_count:6d}  "
            "(candidate ops are exposure, not replay admission/application proof)"
        )
        lines.append("")

    if result.non_amendment_reason_counts:
        lines.append("-" * 72)
        lines.append("NON_AMENDMENT — by generalized decline reason (no-op fallbacks)")
        lines.append("-" * 72)
        for reason, n in sorted(
            result.non_amendment_reason_counts.items(), key=lambda kv: -kv[1]
        ):
            sample = result.reason_samples.get(("NON_AMENDMENT", reason))
            lines.append(f"  {n:6d}  {reason!r}  (sample {sample})")
        lines.append("")

    if result.migratable_sids:
        lines.append("-" * 72)
        lines.append("MIGRATABLE — pinned TODO sids that still fire the fallback")
        lines.append("-" * 72)
        for sid in result.migratable_sids:
            lines.append(f"  {sid}")
        lines.append("")

    if result.load_bearing_replay_impact_rows is not None:
        impact_counts = result.replay_impact_status_counts()
        lines.append("-" * 72)
        lines.append(
            "LOAD_BEARING — actual replay/PIT impact "
            "(ranked; one row per decline)"
        )
        lines.append("-" * 72)
        for status in FALLBACK_REPLAY_IMPACT_STATUSES:
            lines.append(
                f"  {status:<31}: "
                f"{impact_counts[status]:6d}"
            )
        lines.append(
            "  impact partition: "
            f"{result.replay_impact_is_partition()}"
        )
        lines.append("")
        for row in result.load_bearing_replay_impact_rows:
            parents = ",".join(
                parent.parent_statute_id or "<not-indexed>"
                for parent in row.parent_impacts
            )
            lines.append(
                f"  {row.statute_id:<14} {row.status.value:<29} "
                f"pit={row.pit_address_count:<4d} "
                f"applied={row.applied_mutation_count:<4d} "
                f"receipts={row.anchored_write_receipt_count:<4d} "
                f"canonical={row.canonical_op_count:<4d} "
                f"failed={row.failed_operation_count:<4d} "
                f"candidates={row.candidate_op_count:<4d} "
                f"parent={parents}"
            )
        lines.append("")

    return "\n".join(lines)


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(
        description=(
            "Census Finland legacy parser fallback coverage and optionally "
            "rank every load-bearing decline through production replay/PIT"
        )
    )
    parser.add_argument("limit", nargs="?", type=int, default=0)
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "--replay-impact",
        action="store_true",
        help=(
            "run the expensive production replay/PIT attribution pass over "
            "every LOAD_BEARING firing"
        ),
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=8,
        help="bounded parser-census process workers (default: 8)",
    )
    parser.add_argument(
        "--replay-workers",
        type=int,
        default=4,
        help="bounded distinct-parent replay workers (default: 4)",
    )
    args = parser.parse_args()
    result = census_fallback_coverage(
        limit=args.limit,
        workers=args.workers,
        include_replay_impact=args.replay_impact,
        replay_workers=args.replay_workers,
    )
    if args.json:
        print(json.dumps(result_to_json(result), indent=2, ensure_ascii=False))
    else:
        print(format_coverage_report(result))
    if not result.is_partition():
        raise SystemExit(
            f"PARTITION VIOLATION: buckets sum to {result.partition_total} "
            f"but fallback firings = {result.total_fallback_firings}"
        )
    if result.replay_impact_is_partition() is False:
        raise SystemExit(
            "REPLAY IMPACT PARTITION VIOLATION: measured impact rows/statuses "
            "do not account every LOAD_BEARING firing"
        )


if __name__ == "__main__":
    main()
