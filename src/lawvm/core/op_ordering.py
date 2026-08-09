"""Unified op-ordering kernel (Wave 0 of the pipeline-unification plan).

Design reference: ``notes/CORE_PIPELINE_UNIFICATION_DESIGN.md`` §3.2 (ordering
kernel interface) and §4 Wave 0. This module is the single composition point for
the per-op ordering algebra that today lives — divergently — across the
frontends (matrix divergences #1 same-moment detector, #2 temporal key, #11
renumber vacate-ordering).

``order_ops`` is an **orchestrator, not a reimplementation**: the same-moment
cross-act conflict step DELEGATES verbatim to
``lawvm.core.cross_act_same_moment.detect_cross_act_same_moment_conflicts`` (the
existing shared detector EE/NO/SE already consume). This module composes that
detector with a configurable temporal key and a small set of tiebreaks, and
exposes optional hooks (``prospective_gate`` / ``renumber_vacate``) that are
no-ops today and will be implemented in later waves (UK PIT gating / NO
topological vacate) without breaking the SE contract.

v1 algebra composition (fixed precedence):

  1. **temporal** — stable sort by ``profile.temporal_key(op)`` then by
     ``op.sequence`` (the universal stable secondary). ``default_temporal_key``
     is a *sequence-identity* key, so a frontend with no temporal dating (SE)
     is byte-unaffected: the ops come back in their input order.
  2. **prospective/commencement partitioning** — optional conserved
     ``FilterResult`` hook (``profile.prospective_gate``); ``None`` = no-op.
  3. **same-moment cross-act conflict** — DELEGATES to
     ``detect_cross_act_same_moment_conflicts`` passing the profile's
     ``finder_kind_prefix`` / ``incompatible_payload_predicate`` /
     ``precedence_claims`` / ``unproven_resolution_label``. An unresolved
     collision with no validated claim yields a blocking ``CompileAdjudication``
     in ``findings`` and a deterministic ``sequence_order_unproven`` order
     (apply order is unchanged — preserving today's byte output, mirroring the
     detector's ADDITIVE contract).
  4. **lex posterior** — affecting-act lexical tiebreak, applied ONLY when
     ``profile.lex_posterior`` is set (UK; off for SE/EE/NO today).
  5. **structural vacate ordering** — optional hook
     (``profile.renumber_vacate``); ``False`` = no-op. (NO/UK, later waves.)
  6. **stable sequence** — the final tiebreak is always ``op.sequence`` (already
     folded into step 1's stable sort; re-stated here as the invariant).

The kernel is grounding-neutral by construction for SE: with the default
temporal key, ``lex_posterior=False`` and both optional hooks unset, step 1 is a
stable sort whose key is constant across ops (so order == input order) and step 3
delegates to the very detector SE calls today with identical arguments. The
parallel-run equality gate (old direct-detector path vs ``order_ops``) is the
proof; see ``tests/test_se_order_ops_parallel_run.py``.
"""
from __future__ import annotations

from collections.abc import Sequence as AbcSequence
from dataclasses import dataclass
from typing import Any, Callable, Literal, Optional, Sequence

from lawvm.core.cross_act_same_moment import (
    DEFAULT_UNPROVEN_RESOLUTION_LABEL,
    SameMomentPrecedenceClaim,
    detect_cross_act_same_moment_conflicts,
)
from lawvm.core.filter_result import (
    FilterConservationReport,
    FilterResult,
    assert_filter_conservation_report_matches_result,
    assert_filter_result_conservation,
)
from lawvm.core.ir import LegalOperation
from lawvm.core.semantic_types import StructuralAction
from lawvm.replay_adjudication import CompileAdjudication

__all__ = [
    "PayloadPredicate",
    "ProspectiveGate",
    "TemporalKey",
    "default_temporal_key",
    "OrderingProfile",
    "OrderingDecision",
    "OrderingInvariantAccount",
    "OrderedOps",
    "order_ops",
]


# A frontend-supplied ``(op, op) -> bool`` incompatible-payload comparator. When
# ``None`` the shared detector's default conservative predicate is used.
PayloadPredicate = Callable[[LegalOperation, LegalOperation], bool]

# The opaque key the temporal sort orders by. It must be a stable, comparable
# value (any tuple of comparables). The kernel never interprets its internals.
TemporalKey = Any
ProspectiveGate = Callable[
    [tuple[LegalOperation, ...], str], FilterResult[LegalOperation]
]


def default_temporal_key(op: LegalOperation) -> TemporalKey:
    """Sequence-identity temporal key (the no-temporal-dating default).

    A frontend with no commencement/effective dating in its ordering contract
    (SE today) gets a key that is just the op's ``sequence``. Because the
    temporal sort is *stable* and uses ``op.sequence`` as its secondary, a
    constant-per-op-relative key reduces the whole sort to "input order" — so
    such a frontend's ops come back byte-identical. Frontends that DO date their
    ordering (UK/NO, later waves) supply a key fn returning, e.g.,
    ``(effective_date, enacted_date, ...)``.
    """
    return op.sequence


@dataclass(frozen=True, slots=True)
class OrderingProfile:
    """Per-jurisdiction ordering policy fed to :func:`order_ops`.

    The required ``finder_kind_prefix`` is threaded verbatim into the shared
    same-moment detector (so each frontend's finding ``kind`` and claim
    validation/rejection ``rule_id``s stay frontend-distinct). All other fields
    default to the SE/EE/NO shape:

    - ``incompatible_payload_predicate``: ``None`` -> detector's default
      conservative predicate (EE supplies its own; SE/NO use the default).
    - ``precedence_claims``: validated same-moment precedence claims (UK today;
      empty for the rest).
    - ``temporal_key``: :func:`default_temporal_key` (sequence-identity).
    - ``lex_posterior``: ``False`` -> no affecting-act lexical tiebreak (SE/EE/
      NO). UK sets ``True`` in a later wave.
    - ``unproven_resolution_label``: the detector's ``resolution`` label for the
      no-claim case; default ``"sequence_order_unproven"`` (UK overrides).
    - ``prospective_gate`` / ``renumber_vacate``: optional hooks for PIT-in-force
      partitioning / topological vacate ordering. Prospective partitioning must
      return a conserved ``FilterResult``; both are no-ops when unset.
    """

    finder_kind_prefix: str
    incompatible_payload_predicate: Optional[PayloadPredicate] = None
    precedence_claims: Sequence[SameMomentPrecedenceClaim] = ()
    temporal_key: Callable[[LegalOperation], TemporalKey] = default_temporal_key
    lex_posterior: bool = False
    unproven_resolution_label: str = DEFAULT_UNPROVEN_RESOLUTION_LABEL
    fragment_action_allowlist: Optional[frozenset[StructuralAction]] = None
    # Same-moment bucketing accessor override fed to the shared detector. ``None``
    # (SE/EE/NO/EU/UK) keeps the canonical ``OperationSource.effective`` key, so
    # those frontends are byte-identical. A frontend whose APPLY-time "same
    # moment" is a different source-side date supplies its own accessor (US:
    # ``effective or enacted`` — most US amendments are undated-effective and
    # apply AT ENACTMENT, the date the US dry-run's ``(enacted_date, statute_id)``
    # application order already buckets by). Only consulted by stage 3; it never
    # affects the temporal sort (stage 1 uses ``temporal_key``).
    same_moment_effective_date_of: Optional[Callable[[LegalOperation], str]] = None
    # ── Later-wave hooks (no-ops today; design §3.2 steps 2 and 5). ──────────
    # PIT/in-force commencement partition.  A configured gate consumes the
    # complete ordered tuple and MUST return a conserved ``FilterResult``;
    # rejected/pending operations remain first-class.  The former per-op bool
    # hook silently discarded false items and is forbidden by §1.8.
    prospective_gate: Optional[ProspectiveGate] = None
    prospective_context: str = ""
    # NO topological renumber vacate-ordering / UK text-patch chain ordering.
    # False today = no structural reordering. ``True`` enables the §3.2 step 5
    # structural-vacate stage (REPEAL-first, then topological RENUMBER so a
    # destination is vacated before it is occupied). NO opts in (Wave 0); SE/EE
    # leave it off (byte-unaffected). UK reuses it in a later wave.
    renumber_vacate: bool = False
    # The structural-vacate stage operates *within groups*: ops are partitioned
    # by ``renumber_group_key(op)`` (preserving the temporal order between
    # groups — the group key is the temporal key minus its sequence tail), then
    # each group is REPEAL-first / topological-RENUMBER / rest-by-sequence
    # ordered. ``None`` => one group (all ops). NO supplies
    # ``(effective, enacted, source_id)``. Only consulted when
    # ``renumber_vacate`` is set.
    renumber_group_key: Optional[Callable[[LegalOperation], Any]] = None
    # Initial (tiebreak) sort key for *independent* RENUMBER ops inside the
    # topological vacate sort — it only orders renumbers with no vacate
    # dependency between them; the topological DFS enforces vacate-before-occupy
    # regardless. ``None`` => ``op.sequence``. NO supplies its label-aware key.
    # Only consulted when ``renumber_vacate`` is set.
    renumber_tiebreak_key: Optional[Callable[[LegalOperation], Any]] = None


@dataclass(frozen=True, slots=True)
class OrderingDecision:
    """Why a single op landed at its position in the ordered output.

    A minimal, deterministic justification carrier so the ordering is auditable
    (design §3.2: ``justification`` records why each op is ordered). v1 records
    the op id, its final 0-based position, and the stage that placed it
    (``temporal_sequence_stable`` for the SE/default lane).
    """

    op_id: str
    position: int
    stage: str


ProspectiveGateStatus = Literal["not_configured", "conserved"]
OperationIdentityStatus = Literal[
    "not_applicable", "unique_nonempty_op_ids", "missing_or_duplicate_op_ids"
]
StableInputTiebreakStatus = Literal["not_present", "present"]
SameMomentConflictStatus = Literal[
    "not_present", "resolved_by_validated_claim", "unresolved_blocking"
]
ConflictAdmissionStatus = Literal["not_applicable", "not_evaluated"]


@dataclass(frozen=True, slots=True)
class OrderingInvariantAccount:
    """Total invariant account for one canonical ordering pass.

    Conservation is an exact-instance transport proof, not a legal-identity
    claim.  ``stable_input_tiebreak_status='present'`` makes Python stable-sort
    dependence explicit; it never asserts that such a tie is legally resolved.
    Likewise, an unresolved same-moment conflict records phase-local admission
    as ``not_evaluated`` rather than allowing the existence of a blocking
    finding to masquerade as enforcement.
    """

    conservation_report: FilterConservationReport
    prospective_gate_status: ProspectiveGateStatus
    operation_identity_status: OperationIdentityStatus
    stable_input_tiebreak_status: StableInputTiebreakStatus
    input_order_tie_op_ids: tuple[tuple[str, ...], ...]
    same_moment_conflict_status: SameMomentConflictStatus
    conflict_admission_status: ConflictAdmissionStatus

    def __post_init__(self) -> None:
        if not self.conservation_report.is_conserved:
            raise ValueError("OrderingInvariantAccount requires conserved dispositions")
        has_ties = bool(self.input_order_tie_op_ids)
        expected_tie_status = "present" if has_ties else "not_present"
        if self.stable_input_tiebreak_status != expected_tie_status:
            raise ValueError(
                "stable_input_tiebreak_status contradicts input_order_tie_op_ids"
            )
        expected_admission = (
            "not_evaluated"
            if self.same_moment_conflict_status == "unresolved_blocking"
            else "not_applicable"
        )
        if self.conflict_admission_status != expected_admission:
            raise ValueError(
                "conflict_admission_status contradicts same-moment conflict status"
            )


@dataclass(frozen=True, slots=True)
class OrderedOps:
    """Ordered accepted ops plus total dispositions and invariant account."""

    ops: tuple[LegalOperation, ...]
    invariant_account: OrderingInvariantAccount
    justification: tuple[OrderingDecision, ...] = ()
    findings: tuple[CompileAdjudication, ...] = ()
    dispositions: FilterResult[LegalOperation] = FilterResult()

    def __post_init__(self) -> None:
        if self.ops != self.dispositions.accepted_items:
            raise ValueError("OrderedOps.ops must equal dispositions.accepted_items")
        assert_filter_conservation_report_matches_result(
            self.dispositions,
            self.invariant_account.conservation_report,
        )


def order_ops(
    ops: AbcSequence[LegalOperation],
    profile: OrderingProfile,
) -> OrderedOps:
    """Compose the v1 ordering algebra for ``ops`` under ``profile``.

    Returns an :class:`OrderedOps` with the ordered op tuple, a per-op
    :class:`OrderingDecision` justification, and the same-moment conflict
    ``findings`` (blocking ``CompileAdjudication``s for unresolved collisions).

    Empty input -> empty result (no findings, no justification). The order is
    deterministic for any fixed input. See the module docstring for the fixed
    precedence of the composed stages.
    """
    ops_list = list(ops)

    # ── Stage 1: temporal sort (stable; secondary key is op.sequence). ───────
    # ``sorted`` is stable, so equal (temporal_key, sequence) pairs keep their
    # input order. With ``default_temporal_key`` the key collapses to
    # ``(sequence, sequence)`` and the result is input order (SE byte-identity).
    temporal_key = profile.temporal_key
    ordered = sorted(ops_list, key=lambda op: (temporal_key(op), op.sequence))

    # ── Stage 2: prospective/commencement partition (optional). ─────────────
    # False/not-yet-in-force is never a list-comprehension drop: the hook must
    # classify every op into the accepted/rejected/pending FilterResult lanes,
    # and exact-instance conservation is checked before ordering continues.
    gate = profile.prospective_gate
    prospective_gate_status: ProspectiveGateStatus = "not_configured"
    dispositions = FilterResult[LegalOperation](accepted_items=tuple(ordered))
    if gate is not None:
        gated = gate(tuple(ordered), profile.prospective_context)
        if type(gated) is not FilterResult:
            raise TypeError(
                "OrderingProfile.prospective_gate must return exact FilterResult"
            )
        assert_filter_result_conservation(tuple(ordered), gated)
        dispositions = gated
        ordered = list(gated.accepted_items)
        prospective_gate_status = "conserved"

    # ── Stage 3: same-moment cross-act conflict — DELEGATE verbatim. ─────────
    # This is the orchestration boundary: ``order_ops`` does NOT reimplement the
    # precedence rule. The detector is ADDITIVE — it never reorders or drops an
    # op; it emits findings. So apply order stays the deterministic temporal +
    # sequence order ("sequence_order_unproven" for an unresolved collision),
    # preserving today's byte output while surfacing the ambiguity.
    #
    # The detector runs on the *input* op order (``ops_list``), not the
    # temporally sorted ``ordered``: the SE/NO frontends ran the detector as a
    # pre-pass over their raw ``ops`` before any ordering, and the finding *list*
    # order follows the detector's input order (its conflict-group dict is keyed
    # in first-seen order). Passing ``ops_list`` reproduces that byte-for-byte.
    # For SE (identity temporal key) ``ops_list == ordered``, so this is
    # SE-neutral; for NO (which reorders) it matches the old direct pre-pass.
    adjudications_out: list[CompileAdjudication] = []
    detect_cross_act_same_moment_conflicts(
        ops_list,
        finder_kind_prefix=profile.finder_kind_prefix,
        precedence_claims=profile.precedence_claims,
        incompatible_payload_predicate=profile.incompatible_payload_predicate,
        fragment_action_allowlist=profile.fragment_action_allowlist,
        unproven_resolution_label=profile.unproven_resolution_label,
        adjudications_out=adjudications_out,
        effective_date_of=profile.same_moment_effective_date_of,
    )

    # ── Stage 4: lex-posterior tiebreak (only when the profile opts in). ─────
    # Affecting-act lexical order as a STABLE tiebreak on top of the temporal
    # order: a same-(temporal_key, sequence) tie is broken by affecting act id.
    # Off for SE/EE/NO (so byte output is unchanged); UK sets it in a later
    # wave. Applied as a stable sort keyed on the affecting act id so it only
    # reorders genuine ties.
    if profile.lex_posterior:  # pragma: no cover — exercised by UK + synthetic test
        ordered = sorted(
            ordered,
            key=lambda op: (
                temporal_key(op),
                _affecting_act_id(op),
                op.sequence,
            ),
        )

    ordering_key = (
        (lambda op: (temporal_key(op), _affecting_act_id(op), op.sequence))
        if profile.lex_posterior
        else (lambda op: (temporal_key(op), op.sequence))
    )
    input_order_tie_op_ids = _adjacent_equal_key_op_id_groups(
        ordered, key=ordering_key
    )

    # ── Stage 5: structural vacate ordering (optional hook). ─────────────────
    # NO topological renumber vacate / UK text-patch chain ordering. False =>
    # no reordering (SE/EE byte-unaffected). When set, partition into groups by
    # ``renumber_group_key`` (preserving inter-group temporal order) and within
    # each group emit REPEAL-first, then topological RENUMBER (a destination is
    # vacated before it is occupied), then the rest by sequence — the shared
    # lift of NO's ``_ordered_renumber_group`` group fold (design §3.2 step 5).
    if profile.renumber_vacate:
        ordered = _structural_vacate_order(
            ordered,
            group_key=profile.renumber_group_key,
            tiebreak_key=profile.renumber_tiebreak_key,
        )

    # ── Stage 6: stable sequence final tiebreak — already an invariant of the
    # stable sorts above (every sort carries ``op.sequence`` as its last key).

    justification = tuple(
        OrderingDecision(
            op_id=op.op_id,
            position=position,
            stage="temporal_sequence_stable",
        )
        for position, op in enumerate(ordered)
    )
    dispositions = FilterResult(
        accepted_items=tuple(ordered),
        rejected_items=dispositions.rejected_items,
        pending_items=dispositions.pending_items,
    )
    conservation_report = assert_filter_result_conservation(ops_list, dispositions)
    op_ids = tuple(op.op_id.strip() for op in ops_list)
    operation_identity_status: OperationIdentityStatus = (
        "not_applicable"
        if not op_ids
        else "unique_nonempty_op_ids"
        if all(op_ids) and len(set(op_ids)) == len(op_ids)
        else "missing_or_duplicate_op_ids"
    )
    same_moment_conflict_status: SameMomentConflictStatus = (
        "not_present"
        if not adjudications_out
        else "unresolved_blocking"
        if any(finding.blocking for finding in adjudications_out)
        else "resolved_by_validated_claim"
    )
    invariant_account = OrderingInvariantAccount(
        conservation_report=conservation_report,
        prospective_gate_status=prospective_gate_status,
        operation_identity_status=operation_identity_status,
        stable_input_tiebreak_status=(
            "present" if input_order_tie_op_ids else "not_present"
        ),
        input_order_tie_op_ids=input_order_tie_op_ids,
        same_moment_conflict_status=same_moment_conflict_status,
        conflict_admission_status=(
            "not_evaluated"
            if same_moment_conflict_status == "unresolved_blocking"
            else "not_applicable"
        ),
    )
    return OrderedOps(
        ops=tuple(ordered),
        invariant_account=invariant_account,
        justification=justification,
        findings=tuple(adjudications_out),
        dispositions=dispositions,
    )


def _affecting_act_id(op: LegalOperation) -> str:
    """Affecting act id (``OperationSource.statute_id``) for the lex tiebreak.

    Mirrors ``cross_act_same_moment._op_affecting_act_id`` (kept private there);
    re-expressed locally so the kernel does not reach into the detector's
    internals. ``""`` when the op carries no source.
    """
    if op.source is None:
        return ""
    return str(getattr(op.source, "statute_id", "") or "")


def _adjacent_equal_key_op_id_groups(
    ordered: Sequence[LegalOperation],
    *,
    key: Callable[[LegalOperation], Any],
) -> tuple[tuple[str, ...], ...]:
    """Witness stable-sort ties without inventing a legal tiebreak.

    ``ordered`` is already sorted by ``key`` at this point, so equal-key items
    are adjacent and this scan is linear.  The witness carries existing op ids
    (including blanks); it never creates positional identities.
    """
    groups: list[tuple[str, ...]] = []
    index = 0
    while index < len(ordered):
        current_key = key(ordered[index])
        end = index + 1
        while end < len(ordered) and key(ordered[end]) == current_key:
            end += 1
        if end - index > 1:
            groups.append(tuple(op.op_id for op in ordered[index:end]))
        index = end
    return tuple(groups)


# ── Stage 5 helpers: structural vacate ordering (shared lift of NO's group
# fold; reusable by UK). ─────────────────────────────────────────────────────


def _ordered_renumber_group(
    group: Sequence[LegalOperation],
    tiebreak_key: Callable[[LegalOperation], Any],
) -> list[LegalOperation]:
    """Order renumber chains so occupied destinations are vacated first.

    Verbatim lift of NO's ``_ordered_renumber_group``: a topological sort over
    the RENUMBER ops in ``group`` where an op depends on the op (if any) whose
    target is this op's destination — so the destination is vacated before it
    is occupied. ``tiebreak_key`` is the initial (``reverse=True``) sort that
    orders genuinely independent renumbers; the DFS preserves the vacate
    dependency regardless of it. General, not NO-specific (the only NO input is
    the supplied ``tiebreak_key``); kept here so UK can reuse it.
    """
    renumbers = [
        op
        for op in group
        if op.action is StructuralAction.RENUMBER and op.destination is not None
    ]
    by_target = {op.target.path: op for op in renumbers}
    ordered: list[LegalOperation] = []
    visiting: set[tuple[tuple[str, str], ...]] = set()
    visited: set[tuple[tuple[str, str], ...]] = set()

    def _visit(op: LegalOperation) -> None:
        key = op.target.path
        if key in visited:
            return
        if key in visiting:
            return
        visiting.add(key)
        dep = by_target.get(op.destination.path if op.destination is not None else ())
        if dep is not None:
            _visit(dep)
        visiting.remove(key)
        visited.add(key)
        ordered.append(op)

    for op in sorted(renumbers, key=tiebreak_key, reverse=True):
        _visit(op)
    return ordered


def _structural_vacate_order(
    ops: Sequence[LegalOperation],
    group_key: Optional[Callable[[LegalOperation], Any]],
    tiebreak_key: Optional[Callable[[LegalOperation], Any]],
) -> list[LegalOperation]:
    """Group-wise REPEAL-first / topological-RENUMBER / rest-by-sequence order.

    Shared lift of NO's ``apply_no_ops`` group fold (design §3.2 step 5). ``ops``
    arrive already temporally sorted (stage 1), so partitioning by ``group_key``
    yields contiguous groups in their temporal order (the group key is the
    temporal key minus its ``sequence`` tail). Within each group the order is:

      1. REPEAL ops, by ``op.sequence``;
      2. RENUMBER ops, topologically (destinations vacated before occupied) via
         :func:`_ordered_renumber_group`;
      3. every other op, by ``op.sequence``.

    ``group_key=None`` => a single group (all ops). ``tiebreak_key=None`` =>
    ``op.sequence`` for the independent-renumber tiebreak.
    """
    effective_tiebreak: Callable[[LegalOperation], Any] = (
        tiebreak_key if tiebreak_key is not None else (lambda op: op.sequence)
    )
    # Partition into contiguous groups preserving the (already temporal) input
    # order between groups. ``itertools.groupby`` would require a pre-sort that
    # could perturb inter-group order, so accumulate run-length groups by hand
    # keyed on the *first-seen* group key value.
    if group_key is None:
        groups: list[list[LegalOperation]] = [list(ops)] if ops else []
    else:
        groups = []
        order_of_key: dict[Any, int] = {}
        for op in ops:
            k = group_key(op)
            idx = order_of_key.get(k)
            if idx is None:
                order_of_key[k] = len(groups)
                groups.append([op])
            else:
                groups[idx].append(op)

    out: list[LegalOperation] = []
    for group in groups:
        out.extend(
            sorted(
                (op for op in group if op.action is StructuralAction.REPEAL),
                key=lambda op: op.sequence,
            )
        )
        out.extend(_ordered_renumber_group(group, effective_tiebreak))
        out.extend(
            sorted(
                (
                    op
                    for op in group
                    if op.action
                    not in {StructuralAction.REPEAL, StructuralAction.RENUMBER}
                ),
                key=lambda op: op.sequence,
            )
        )
    return out
