"""Shared lossless filter-result carriers.

Filtering legal operations is a semantic act: accepted and rejected lanes must
both remain inspectable. These records standardize that shape without deciding
frontend-local rejection policy.
"""

from collections import Counter
from collections.abc import Iterable as IterableABC
from dataclasses import dataclass
from typing import Literal
from collections.abc import Callable, Iterable, Sequence

#: Witness reason-code stamped on a member that is flipped accepted→rejected by
#: the group-atomicity rule (Fable UNIVERSAL_ALGEBRA §5.5, §7 delta #7). This is a
#: :class:`RejectedItem.reason_code` in the ``core.`` namespace, NOT a
#: jurisdiction ``CompileAdjudication`` kind (so it does not collide with any
#: per-frontend ``*_replay_*`` adjudication-kind ownership registry): a group is
#: an ATOMIC legal act, so a single rejected member rejects the WHOLE group with
#: no half-applied compound instruction.
GROUP_ATOMIC_MEMBER_REJECTED_CODE: str = "core.group_atomic_member_rejected"


#: The closed vocabulary of §6.3 pending classes (Fable UNIVERSAL_ALGEBRA §6.3,
#: delta #3 carrier half). A pending item is neither accepted nor rejected: it is
#: an op whose applicability is TEMPORALLY DEFERRED — adjudication is postponed
#: until a triggering condition of one of these kinds resolves.
#:   * ``later_instrument`` — deferred to a later instrument resolvable in-corpus
#:     (a UK SI / FI decree that will commence or fill in the operation).
#:   * ``computed`` — deferred to a date/quantity groundable at parse time
#:     (e.g. "18 months after enactment").
#:   * ``external_event`` — deferred to an event never groundable in-corpus
#:     (e.g. "when the Secretary determines").
PENDING_CONDITIONS: frozenset[str] = frozenset({"later_instrument", "computed", "external_event"})


# Stable diagnostic for malformed phase-boundary carriers.  Filter lanes may
# intentionally normalize lists/generators to tuples, but a scalar string or a
# non-iterable is not a lane: accepting one would split text into individual
# characters (or fail later with an opaque ``tuple(...)`` error).
FILTER_RESULT_CARRIER_SHAPE_RULE_ID: str = "filter_result.carrier_shape"

FilterConservationStatus = Literal["proved", "violated"]


@dataclass(frozen=True, slots=True, match_args=False)
class FilterConservationReport:
    """Exact-instance conservation report for one typed partition.

    This report proves a local transport property only: every input Python
    carrier appears in exactly one accepted/rejected/pending lane and no foreign
    carrier appears.  Runtime object identity is used transiently by the checker
    to distinguish duplicate/equal inputs; it is never serialized or presented
    as legal/provision identity (AGENTS.md §2.8).  Semantic identity remains the
    owning phase's separate obligation.
    """

    input_count: int
    accepted_count: int
    rejected_count: int
    pending_count: int
    missing_count: int
    duplicated_or_foreign_count: int
    conservation_status: FilterConservationStatus

    def __post_init__(self) -> None:
        counts = (
            self.input_count,
            self.accepted_count,
            self.rejected_count,
            self.pending_count,
            self.missing_count,
            self.duplicated_or_foreign_count,
        )
        if any(type(count) is not int or count < 0 for count in counts):
            raise ValueError("FilterConservationReport counts must be non-negative ints")
        if self.missing_count > self.input_count:
            raise ValueError(
                "FilterConservationReport missing_count cannot exceed input_count"
            )
        output_count = self.accepted_count + self.rejected_count + self.pending_count
        if self.duplicated_or_foreign_count > output_count:
            raise ValueError(
                "FilterConservationReport duplicated_or_foreign_count cannot exceed "
                "the output lane count"
            )
        expected_output_count = (
            self.input_count - self.missing_count + self.duplicated_or_foreign_count
        )
        if output_count != expected_output_count:
            raise ValueError(
                "FilterConservationReport lane counts contradict its "
                "missing/duplicate accounting"
            )
        expected = (
            "proved"
            if self.missing_count == 0 and self.duplicated_or_foreign_count == 0
            else "violated"
        )
        if self.conservation_status != expected:
            raise ValueError(
                "FilterConservationReport status contradicts missing/duplicate counts"
            )

    @property
    def is_conserved(self) -> bool:
        return self.conservation_status == "proved"


@dataclass(frozen=True, slots=True, match_args=False)
class RejectedItem[T]:
    item: T
    reason: str
    reason_code: str = ""
    blocking: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.reason, str):
            raise TypeError(
                "RejectedItem.reason must be a string; "
                f"rule_id={FILTER_RESULT_CARRIER_SHAPE_RULE_ID}"
            )
        if not self.reason.strip():
            raise ValueError(
                "RejectedItem.reason must be non-empty; "
                f"rule_id={FILTER_RESULT_CARRIER_SHAPE_RULE_ID}"
            )
        if not isinstance(self.reason_code, str):
            raise TypeError(
                "RejectedItem.reason_code must be a string; "
                f"rule_id={FILTER_RESULT_CARRIER_SHAPE_RULE_ID}"
            )
        if not isinstance(self.blocking, bool):
            raise ValueError(
                "RejectedItem.blocking must be a boolean; "
                f"rule_id={FILTER_RESULT_CARRIER_SHAPE_RULE_ID}"
            )


@dataclass(frozen=True, slots=True, match_args=False)
class PendingItem[T]:
    """A temporally-deferred op (Fable UNIVERSAL_ALGEBRA §6.3 pending cell).

    The third conservation cell, disjoint from accepted and rejected: a pending
    item is neither applied nor refused, its adjudication is POSTPONED until a
    ``condition`` of one of the closed :data:`PENDING_CONDITIONS` classes resolves.
    Deliberately carries NO ``blocking`` field — pending is orthogonal to the
    accept/reject axis that ``blocking`` modulates; modeling it as a rejected item
    would corrupt the distinction this cell exists to create.
    """

    item: T
    reason: str
    reason_code: str = ""
    condition: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.reason, str):
            raise TypeError(
                "PendingItem.reason must be a string; "
                f"rule_id={FILTER_RESULT_CARRIER_SHAPE_RULE_ID}"
            )
        if not self.reason.strip():
            raise ValueError(
                "PendingItem.reason must be non-empty; "
                f"rule_id={FILTER_RESULT_CARRIER_SHAPE_RULE_ID}"
            )
        if not isinstance(self.reason_code, str):
            raise TypeError(
                "PendingItem.reason_code must be a string; "
                f"rule_id={FILTER_RESULT_CARRIER_SHAPE_RULE_ID}"
            )
        if not isinstance(self.condition, str):
            raise TypeError(
                "PendingItem.condition must be a string; "
                f"rule_id={FILTER_RESULT_CARRIER_SHAPE_RULE_ID}"
            )
        if self.condition not in PENDING_CONDITIONS:
            raise ValueError(
                "PendingItem.condition must be one of "
                f"{sorted(PENDING_CONDITIONS)}, got {self.condition!r}; "
                f"rule_id={FILTER_RESULT_CARRIER_SHAPE_RULE_ID}"
            )


def _coerce_lane[T](value: Iterable[T], *, field_name: str) -> tuple[T, ...]:
    """Normalize a lane while rejecting scalar values at the carrier seam."""

    if isinstance(value, (str, bytes, bytearray)) or not isinstance(value, IterableABC):
        raise TypeError(
            f"{field_name} must be an iterable of typed carriers; "
            f"rule_id={FILTER_RESULT_CARRIER_SHAPE_RULE_ID}"
        )
    return tuple(value)


@dataclass(frozen=True, slots=True, match_args=False)
class FilterResult[T]:
    accepted_items: tuple[T, ...] = ()
    rejected_items: tuple[RejectedItem[T], ...] = ()
    pending_items: tuple[PendingItem[T], ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "accepted_items",
            _coerce_lane(self.accepted_items, field_name="FilterResult.accepted_items"),
        )
        rejected_items = _coerce_lane(
            self.rejected_items,
            field_name="FilterResult.rejected_items",
        )
        if not all(isinstance(rejected, RejectedItem) for rejected in rejected_items):
            raise ValueError("FilterResult.rejected_items must contain RejectedItem records")
        object.__setattr__(self, "rejected_items", rejected_items)
        pending_items = _coerce_lane(
            self.pending_items,
            field_name="FilterResult.pending_items",
        )
        if not all(isinstance(pending, PendingItem) for pending in pending_items):
            raise ValueError("FilterResult.pending_items must contain PendingItem records")
        object.__setattr__(self, "pending_items", pending_items)

    @property
    def rejected_payloads(self) -> tuple[T, ...]:
        return tuple(rejected.item for rejected in self.rejected_items)

    @property
    def pending_payloads(self) -> tuple[T, ...]:
        return tuple(pending.item for pending in self.pending_items)

    def rejected_reason_counts(self) -> dict[str, int]:
        return dict(Counter(rejected.reason for rejected in self.rejected_items if rejected.reason))

    def pending_reason_counts(self) -> dict[str, int]:
        return dict(Counter(pending.reason for pending in self.pending_items if pending.reason))


class FilterConservationError(ValueError):
    """A FilterResult dropped, duplicated, or introduced an input carrier."""


def check_filter_result_conservation[T](
    input_items: Sequence[T],
    result: FilterResult[T],
) -> FilterConservationReport:
    """Check exact-instance totality/disjointness of a ``FilterResult``.

    Equal-looking and duplicate inputs are counted independently.  This avoids
    relying on ``op_id`` (which may itself be blank/duplicated) or equality
    (which could collapse two distinct source units).  The ``id`` tokens exist
    only inside this call and never cross the phase boundary.
    """
    input_counts = Counter(id(item) for item in input_items)
    output_items = (
        *result.accepted_items,
        *result.rejected_payloads,
        *result.pending_payloads,
    )
    output_counts = Counter(id(item) for item in output_items)
    missing_count = sum((input_counts - output_counts).values())
    duplicated_or_foreign_count = sum((output_counts - input_counts).values())
    return FilterConservationReport(
        input_count=len(input_items),
        accepted_count=len(result.accepted_items),
        rejected_count=len(result.rejected_items),
        pending_count=len(result.pending_items),
        missing_count=missing_count,
        duplicated_or_foreign_count=duplicated_or_foreign_count,
        conservation_status=(
            "proved"
            if missing_count == 0 and duplicated_or_foreign_count == 0
            else "violated"
        ),
    )


def assert_filter_result_conservation[T](
    input_items: Sequence[T],
    result: FilterResult[T],
) -> FilterConservationReport:
    """Return the conservation proof or fail loud with concrete counts."""
    report = check_filter_result_conservation(input_items, result)
    if not report.is_conserved:
        raise FilterConservationError(
            "FilterResult is not a total disjoint partition of its input: "
            f"input={report.input_count}, accepted={report.accepted_count}, "
            f"rejected={report.rejected_count}, pending={report.pending_count}, "
            f"missing={report.missing_count}, "
            f"duplicated_or_foreign={report.duplicated_or_foreign_count}"
        )
    return report


def assert_filter_conservation_report_matches_result[T](
    result: FilterResult[T],
    report: FilterConservationReport,
) -> None:
    """Fail if a stored conservation proof does not describe ``result``.

    The exact-instance check happens while the input sequence is still in
    scope.  This boundary check prevents a carrier from later pairing that
    proof with a different accepted/rejected/pending partition.
    """
    actual_counts = (
        len(result.accepted_items),
        len(result.rejected_items),
        len(result.pending_items),
    )
    reported_counts = (
        report.accepted_count,
        report.rejected_count,
        report.pending_count,
    )
    if not report.is_conserved or actual_counts != reported_counts:
        raise FilterConservationError(
            "FilterConservationReport does not prove the attached FilterResult: "
            f"actual_lanes={actual_counts}, reported_lanes={reported_counts}, "
            f"status={report.conservation_status}"
        )


def filter_result_from_parts[T](
    *,
    accepted_items: Iterable[T] = (),
    rejected_items: Iterable[RejectedItem[T]] = (),
    pending_items: Iterable[PendingItem[T]] = (),
) -> FilterResult[T]:
    """Build a normalized immutable filter result from iterable parts."""

    return FilterResult(
        accepted_items=_coerce_lane(accepted_items, field_name="filter_result_from_parts.accepted_items"),
        rejected_items=_coerce_lane(rejected_items, field_name="filter_result_from_parts.rejected_items"),
        pending_items=_coerce_lane(pending_items, field_name="filter_result_from_parts.pending_items"),
    )


def compose_filter_results[T](
    input_items: Sequence[T],
    upstream: FilterResult[T],
    downstream: FilterResult[T],
) -> FilterResult[T]:
    """Compose two forward-only conserved partitions without losing a lane.

    ``downstream`` must partition exactly the upstream accepted lane; it may not
    revisit or re-admit an upstream rejection/pending item. The returned result
    retains upstream residual lanes and appends downstream residuals, then proves
    conservation again against the original input.
    """
    assert_filter_result_conservation(input_items, upstream)
    assert_filter_result_conservation(upstream.accepted_items, downstream)
    composed = FilterResult(
        accepted_items=downstream.accepted_items,
        rejected_items=(*upstream.rejected_items, *downstream.rejected_items),
        pending_items=(*upstream.pending_items, *downstream.pending_items),
    )
    assert_filter_result_conservation(input_items, composed)
    return composed


def enforce_group_atomicity[T](
    result: FilterResult[T],
    group_id_of: Callable[[T], str | None],
    *,
    member_label: Callable[[T], str] = repr,
) -> FilterResult[T]:
    """Apply the §5.5 group-atomicity rule over an already-partitioned result.

    A ``group_id`` names an ATOMIC compound legal act (Fable UNIVERSAL_ALGEBRA
    §5.5 / §7 delta #7): all members apply together or none do — there is no
    half-applied compound instruction (US "striking X and inserting <block>" as
    one legal act; FI multi-op johtolause items). This function composes with the
    per-op θ dispositions (§2.3) that already produced ``result``: after the
    accepted / rejected / pending partition is computed, for every ``group_id``
    that has AT LEAST ONE member NOT accepted (a rejected OR pending member — a
    pending member means the whole act cannot yet land), EVERY member of that
    group is moved to the rejected lane, carrying a
    :data:`GROUP_ATOMIC_MEMBER_REJECTED_CODE` witness that names the group and the
    failing member.

    Conservation (invariant I1). The transform is a permutation of cells that is
    TOTAL and DISJOINT-preserving: it only ever moves an item accepted→rejected or
    pending→rejected, never drops or duplicates one, and an item already in the
    rejected lane keeps its own (more specific) witness. The output multiset of
    items equals the input multiset.

    Byte-identical for the common case. ``group_id_of`` returning ``None`` (or an
    empty string) for an item excludes it from every group, so group-less ops are
    untouched. A group whose members are ALL accepted is untouched. A
    single-member group with an accepted member is untouched. Only a group with a
    genuinely failing member is flipped — nothing else moves.

    :param group_id_of: extracts an item's group key; ``None``/empty ⇒ ungrouped.
    :param member_label: renders a member for the witness reason (default ``repr``).
    """

    def _key(item: T) -> str | None:
        gid = group_id_of(item)
        if gid is None:
            return None
        if not isinstance(gid, str):
            raise TypeError(
                "group_id_of must return str or None; "
                f"got {type(gid).__name__}; "
                f"rule_id={FILTER_RESULT_CARRIER_SHAPE_RULE_ID}"
            )
        return gid or None

    # First pass: which groups have a non-accepted member? Rejected and pending
    # members both count as "the compound act cannot land in full".
    failing_groups: dict[str, T] = {}

    def _note_failure(item: T) -> None:
        gid = _key(item)
        if gid is not None and gid not in failing_groups:
            failing_groups[gid] = item

    for rejected in result.rejected_items:
        _note_failure(rejected.item)
    for pending in result.pending_items:
        _note_failure(pending.item)

    if not failing_groups:
        # No grouped failure anywhere — byte-identical passthrough (the common
        # case, including every group-less corpus op).
        return result

    kept_accepted: list[T] = []
    new_rejected: list[RejectedItem[T]] = []
    for accepted in result.accepted_items:
        gid = _key(accepted)
        if gid is not None and gid in failing_groups:
            failing = failing_groups[gid]
            new_rejected.append(
                RejectedItem(
                    item=accepted,
                    reason=(
                        f"Group {gid!r} is an atomic legal act but member "
                        f"{member_label(failing)} did not apply; the whole group "
                        "is rejected (no half-applied compound instruction)."
                    ),
                    reason_code=GROUP_ATOMIC_MEMBER_REJECTED_CODE,
                    blocking=True,
                )
            )
        else:
            kept_accepted.append(accepted)

    # Pending members of a failing group become rejected (the group cannot land);
    # pending members of a NON-failing group stay pending untouched.
    kept_pending: list[PendingItem[T]] = []
    for pending in result.pending_items:
        gid = _key(pending.item)
        if gid is not None and gid in failing_groups:
            failing = failing_groups[gid]
            new_rejected.append(
                RejectedItem(
                    item=pending.item,
                    reason=(
                        f"Group {gid!r} is an atomic legal act but member "
                        f"{member_label(failing)} did not apply; the whole group "
                        "is rejected (no half-applied compound instruction)."
                    ),
                    reason_code=GROUP_ATOMIC_MEMBER_REJECTED_CODE,
                    blocking=True,
                )
            )
        else:
            kept_pending.append(pending)

    return FilterResult(
        accepted_items=tuple(kept_accepted),
        # Original rejected items keep their own specific witness; the flipped
        # members are appended after, so the rejected lane stays a faithful log.
        rejected_items=tuple(result.rejected_items) + tuple(new_rejected),
        pending_items=tuple(kept_pending),
    )
