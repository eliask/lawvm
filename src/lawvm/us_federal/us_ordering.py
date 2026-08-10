"""us_ordering.py — US federal enactment-order ordering profile (task #105).

US joined the apply seam at char-span (task #86), but same-moment / ``order_ops``
was explicitly DEFERRED: ``us_federal/dry_run.py`` sorted its lowered Public-Law
reports by ``(enacted_date, statute_id)`` and applied them in that list order, so
a same-moment cross-act collision (two acts amending the SAME section at the SAME
effective moment with incompatible whole-target payloads) was silently
materialized by iteration order with ZERO finding. EU got same-moment detection
in its Increment 0 (``eu/eu_ordering.py``); the tree frontends in Wave 0. US was
the last ordering-cascade gap.

This module supplies the US :class:`OrderingProfile` so the lowered op stream
routes through the shared :func:`lawvm.core.op_ordering.order_ops`.  The shared
detector remains evidence-only; the US dry-run admission seam below withholds
unresolved participants before they can reach replay.

  - ``temporal_key`` = ``(enacted-or-statute-id, statute_id, sequence)`` — EXACTLY
    the prior ``dry_run.py`` ``lowered_reports.sort(key=lambda x: (x[0] or x[1],
    x[1]))`` plus the within-report instruction order (``op.sequence``, which the
    lowerer assigns monotonically per Public Law). So ``order_ops`` returns the
    ops in the SAME application order the old sort + per-report iteration
    produced — byte-identical where no collision exists.
  - ``same_moment_effective_date_of`` = ``effective or enacted`` — the shared
    detector buckets same-moment conflicts by ``OperationSource.effective``, but
    the dominant US case is an undated-effective amendment that applies AT
    ENACTMENT (``effective`` empty). The US "same moment" is therefore the
    enactment date when no explicit effective date is parsed; this accessor makes
    the detector bucket by exactly the application moment the
    ``(enacted_date, statute_id)`` order already uses, so a genuine
    same-enacted-date cross-act collision on one section is surfaced rather than
    silently order-resolved.
  - ``finder_kind_prefix="us"`` — keeps US same-moment findings frontend-distinct
    (kind ``us_same_moment_cross_act_incompatible_payload_ambiguous``), mirroring
    EU/EE/NO.
  - default incompatible-payload predicate (no US-specific re-implementation): US
    ops carry ``StructuralAction`` enum actions, which the shared default
    conservative predicate classifies directly. US has no validated
    precedence-rule registry, so every detected conflict emits
    ``resolution: "sequence_order_unproven"`` (AGENTS.md §1.7 — preserve
    uncertainty; do not magically pick a winner).

The ordering detector remains ADDITIVE: ``order_ops`` never reorders or drops an
op, and apply order stays the deterministic temporal+sequence order (byte-identical
to the old sort for non-colliding ops). The US production admission seam consumes
that blocking evidence and withholds every unresolved participant before replay;
it never selects a winner. No core algebra change is needed for this admission
policy, and other frontends remain byte-identical.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from lawvm.core.filter_result import FilterResult, RejectedItem
from lawvm.core.ir import LegalOperation
from lawvm.core.op_ordering import OrderedOps, OrderingProfile, order_ops
from lawvm.replay_adjudication import CompileAdjudication

__all__ = [
    "US_SAME_MOMENT_CONFLICT_KIND",
    "US_SAME_MOMENT_WITHHELD_RULE_ID",
    "admit_us_same_moment_conflicts",
    "us_temporal_key",
    "us_same_moment_effective_date",
    "us_ordering_profile",
    "order_us_ops",
]

# Keep the frontend rule id explicit and catalog-discoverable.  The shared helper
# currently derives this exact reason code, but the US ledger/evidence surfaces need a
# stable named witness rather than an opaque dynamically minted string.
US_SAME_MOMENT_CONFLICT_KIND = (
    "us_same_moment_cross_act_incompatible_payload_ambiguous"
)
# A blocking conflict is not replay authority.  This per-operation rule owns the
# conserved refusal emitted when the phase-local admission seam withholds every
# unresolved participant instead of letting sequence order choose a winner.
US_SAME_MOMENT_WITHHELD_RULE_ID = (
    "us_same_moment_cross_act_incompatible_payload_withheld"
)


@dataclass(frozen=True, slots=True)
class _USSameMomentFindingParticipants:
    """Typed participant witness consumed by the US admission seam.

    The shared ordering kernel emits the conflict as a ``CompileAdjudication``
    evidence carrier.  Admission consumes only its typed ``conflicting_ops``
    witness to *deny* replay; it never chooses or reorders a winner.
    """

    op_ids: tuple[str, ...]


def _finding_participants(
    finding: CompileAdjudication,
) -> _USSameMomentFindingParticipants:
    """Extract and validate a blocking US conflict's operation witnesses.

    This is deliberately a narrow schema gate rather than a permissive ``get``
    fallback.  If the shared detector changes its detail shape, fail loudly at
    the phase boundary instead of silently applying one participant.
    """
    if finding.kind != US_SAME_MOMENT_CONFLICT_KIND:
        raise ValueError(
            "US same-moment admission received a non-US conflict finding"
        )
    if not isinstance(finding.detail, Mapping):
        raise ValueError(
            "US same-moment conflict finding detail must be a mapping"
        )
    raw_ops = finding.detail.get("conflicting_ops")
    if not isinstance(raw_ops, (tuple, list)) or not raw_ops:
        raise ValueError(
            "US same-moment conflict finding must carry conflicting_ops"
        )
    op_ids: list[str] = []
    for entry in raw_ops:
        if not isinstance(entry, Mapping):
            raise ValueError(
                "US same-moment conflict participant must be a mapping"
            )
        op_id = entry.get("op_id")
        if not isinstance(op_id, str) or not op_id:
            raise ValueError(
                "US same-moment conflict participant must carry a non-empty op_id"
            )
        op_ids.append(op_id)
    return _USSameMomentFindingParticipants(op_ids=tuple(op_ids))


def admit_us_same_moment_conflicts(
    ordered_result: OrderedOps,
) -> FilterResult[LegalOperation]:
    """Withhold unresolved same-moment participants before US replay.

    ``order_us_ops`` deliberately preserves the shared detector's additive
    evidence behavior for ordering-parity callers.  The production dry-run must
    then cross the explicit admission seam: every blocking conflict participant
    is conserved in a typed, blocking rejection lane, while unrelated operations
    remain in their original order.  There is no winner selection here; a future
    validated precedence claim would need a separate admission rule.
    """
    blocked_ids: set[str] = set()
    for finding in ordered_result.findings:
        if not finding.blocking:
            continue
        if finding.kind != US_SAME_MOMENT_CONFLICT_KIND:
            continue
        participants = _finding_participants(finding)
        blocked_ids.update(participants.op_ids)

    # ``order_ops`` is now the canonical admission owner.  Its accepted stream
    # therefore omits unresolved participants, while its conserved dispositions
    # already carry their rejection receipts.  Treat those receipts as known so
    # this compatibility helper is idempotent for callers that still invoke the
    # older US-local seam after the shared kernel.
    known_ids = {operation.op_id for operation in ordered_result.ops}
    pre_rejected = tuple(ordered_result.dispositions.rejected_items)
    known_ids.update(rejected.item.op_id for rejected in pre_rejected)
    unknown_ids = blocked_ids - known_ids
    if unknown_ids:
        raise ValueError(
            "US same-moment conflict names operations absent from the ordered stream: "
            + ", ".join(sorted(unknown_ids))
        )

    reason = (
        "same effective date and target carry incompatible whole-target payloads "
        "from distinct affecting acts; replay is withheld until a validated "
        "precedence claim proves the prevailing act"
    )
    newly_rejected = tuple(
        RejectedItem(
            item=operation,
            reason=reason,
            reason_code=US_SAME_MOMENT_WITHHELD_RULE_ID,
            blocking=True,
        )
        for operation in ordered_result.ops
        if operation.op_id in blocked_ids
    )
    rejected = (*pre_rejected, *newly_rejected)
    accepted = tuple(
        operation
        for operation in ordered_result.ops
        if operation.op_id not in blocked_ids
    )
    return FilterResult(
        accepted_items=accepted,
        rejected_items=rejected,
        pending_items=ordered_result.dispositions.pending_items,
    )


def us_temporal_key(op: LegalOperation) -> tuple[str, str, int]:
    """US temporal sort key: ``(enacted_or_statute_id, statute_id, sequence)``.

    Reproduces ``dry_run.py``'s prior ``lowered_reports.sort`` key
    ``(report.enacted or statute_id, statute_id)`` (the enactment-order Public-Law
    sort) followed by ``op.sequence`` — the lowerer's per-Public-Law instruction
    sequence, which is the within-report application order the old per-report
    iteration used. ``op.source.enacted`` mirrors ``report.enacted`` and
    ``op.source.statute_id`` mirrors ``report.statute_id`` for every op of a
    report, so this key is the exact tuple the old sort + iteration applied in.
    """
    enacted = op.source.enacted if op.source and op.source.enacted else ""
    statute_id = op.source.statute_id if op.source and op.source.statute_id else ""
    # ``report.enacted or statute_id`` — fall back to statute id when the act
    # carries no parsed enactment date (mirrors the prior ``x[0] or x[1]``).
    primary = enacted or statute_id
    return (primary, statute_id, op.sequence)


def us_same_moment_effective_date(op: LegalOperation) -> str:
    """US same-moment bucketing date: ``effective or enacted`` (``""`` if neither).

    The shared detector groups same-moment conflicts by this date. US amendments
    that carry no parsed future-effective date apply AT ENACTMENT, so the
    enactment date is their same-moment key; an explicit parsed ``effective`` date
    (future-effective / sunset-conditioned amendment) takes precedence when
    present. Ops with neither date sort out of same-moment bucketing entirely
    (the shared detector excludes empty-date records — an honest gap, never a
    manufactured collision).
    """
    source = op.source
    if source is None:
        return ""
    effective = source.effective
    if effective:
        return effective
    return source.enacted


def us_ordering_profile() -> OrderingProfile:
    """The US federal ordering profile fed to the unified kernel (task #105).

    Encodes the prior ``dry_run.py`` enactment-order contract so
    ``order_ops(ops, us_ordering_profile())`` returns the ops in the SAME
    application order the old ``lowered_reports.sort`` + per-report iteration
    produced (byte-identical for non-colliding ops), while ADDING the shared
    same-moment cross-act conflict finding (bucketed by ``effective or enacted``)
    that the old order-dependent path silently resolved. The production dry-run
    passes that result through :func:`admit_us_same_moment_conflicts`.

    - ``finder_kind_prefix="us"`` — US-distinct finding kind / rule ids.
    - ``temporal_key=us_temporal_key`` — ``(enacted_or_statute_id, statute_id,
      sequence)``, the old sort key + within-report instruction order.
    - ``same_moment_effective_date_of=us_same_moment_effective_date`` —
      ``effective or enacted`` (US applies undated amendments at enactment).
    - ``incompatible_payload_predicate=None`` — the shared default conservative
      predicate (no US re-implementation).
    - no ``precedence_claims`` — US has no validated precedence-rule registry yet
      (every conflict emits ``resolution: "sequence_order_unproven"``).
    - ``lex_posterior=False``, ``prospective_gate``/``renumber_vacate`` unset.
    """
    return OrderingProfile(
        finder_kind_prefix="us",
        temporal_key=us_temporal_key,
        same_moment_effective_date_of=us_same_moment_effective_date,
    )


def order_us_ops(ops: list[LegalOperation]) -> OrderedOps:
    """Order US lowered ops in enactment order via the shared core algebra.

    Returns the ordered op tuple (byte-identical application order to the prior
    enactment sort for non-colliding ops) plus any same-moment cross-act conflict
    findings (the gap the old order-dependent path silently resolved). Callers
    entering replay must pass the result through
    :func:`admit_us_same_moment_conflicts`.
    """
    return order_ops(ops, us_ordering_profile())
