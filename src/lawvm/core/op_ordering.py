"""Unified op-ordering kernel.

Design reference: ``notes/CORE_PIPELINE_UNIFICATION_DESIGN.md`` §3.2 (ordering
kernel interface). This module is the single composition point for the per-op
ordering algebra that today lives — divergently — across the frontends (same-
moment detection, temporal keys, and renumber vacate-ordering).

``order_ops`` is an **orchestrator, not a reimplementation**: the same-moment
cross-act conflict step DELEGATES verbatim to
``lawvm.core.cross_act_same_moment.detect_cross_act_same_moment_conflicts`` (the
existing shared detector EE/NO/SE already consume). This module composes that
detector with a configurable temporal key and a small set of tiebreaks, and
exposes optional hooks (``prospective_gate`` / ``renumber_vacate``) that are
no-ops today and can be enabled for UK PIT gating / NO topological vacate
without breaking the SE contract.

v1 algebra composition (fixed precedence):

  1. **temporal** — stable sort by ``profile.temporal_key(op)`` then by
     ``op.sequence`` (the universal stable secondary). ``default_temporal_key``
     is a *sequence-identity* key, so a frontend with no temporal dating (SE)
     is byte-unaffected: the ops come back in their input order.
  2. **prospective/commencement partitioning** — optional conserved
     ``FilterResult`` hook (``profile.prospective_gate``); ``None`` = no-op.
  3. **same-moment cross-act conflict** — DELEGATES detection to
     ``detect_cross_act_same_moment_conflicts`` passing the profile's
     ``finder_kind_prefix`` / ``incompatible_payload_predicate`` /
     ``precedence_claims`` / ``unproven_resolution_label``. An unresolved
     collision with no validated claim yields a blocking ``CompileAdjudication``
     and a conserved rejection for every participating operation. A validated
     claim produces a typed phase-local resolution; its winner is ordered last
     among the conflicting operations so the claim, never Python order, decides
     the materialized value.
  4. **lex posterior** — affecting-act lexical tiebreak, applied ONLY when
     ``profile.lex_posterior`` is set (UK; off for SE/EE/NO today).
  5. **structural vacate ordering** — optional hook
     (``profile.renumber_vacate``); ``False`` = no-op. (NO/UK integration.)
  6. **same-moment admission** — unresolved participants are withheld; validated
     precedence is imposed after generic ordering so no later tiebreak can undo it.

Operation identity is checked on the input population before any op-id-keyed
step.  Every occurrence whose ``op_id`` is blank or shared is withheld with an
``APPLY.OPERATION_IDENTITY_AMBIGUOUS`` receipt, and so is every participant of
a same-moment conflict that contains such an occurrence: no precedence claim
binds that conflict, and withholding only the ambiguous side would let the
other side win by omission.  The other stages order instances, not ids, so
the remaining operations keep their order.

The kernel is grounding-neutral by construction for SE: with the default
temporal key, ``lex_posterior=False`` and both optional hooks unset, step 1 is a
stable sort whose key is constant across ops (so order == input order) and step 3
delegates to the very detector SE calls today with identical arguments. The
parallel-run equality gate (old direct-detector path vs ``order_ops``) is the
proof; see ``tests/test_se_order_ops_parallel_run.py``.
"""
from collections import Counter
from collections.abc import Sequence as AbcSequence
from dataclasses import dataclass
from typing import Literal, NamedTuple, TypeVar
from collections.abc import Callable, Sequence

from lawvm.core.cross_act_same_moment import (
    DEFAULT_UNPROVEN_RESOLUTION_LABEL,
    SAME_MOMENT_CONFLICT_REASON_CODE,
    DetectedSameMomentConflict,
    SameMomentPrecedenceClaim,
    ValidatedSameMomentPrecedenceResolution,
    detect_cross_act_same_moment_conflicts,
    detected_same_moment_conflicts_from_ops,
    validated_same_moment_precedence_resolutions,
)
from lawvm.core.diagnostic_records import diagnostic_detail
from lawvm.core.filter_result import (
    FilterConservationReport,
    FilterResult,
    RejectedItem,
    assert_filter_conservation_report_matches_result,
    assert_filter_result_conservation,
)
from lawvm.core.ir import LegalAddress, LegalOperation
from lawvm.core.population_admission import require_unique_element
from lawvm.core.semantic_types import StructuralAction
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.substrate.canonical_json import JsonValue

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

# A structural-vacate group cannot safely choose between two RENUMBER
# operations naming the same fully-qualified source address.  Keep this code
# stable across frontend prefixes so receipts and strict-mode inventories can
# classify the ambiguity without relying on prose.
DUPLICATE_RENUMBER_TARGET_REASON_CODE = "duplicate_renumber_target_ambiguous"

# An op population whose ``op_id`` values are missing or shared cannot key
# receipts, joins, or precedence binding.  Registered in
# ``observation_registry.FINDING_REGISTRY``; frontend-neutral because the
# defect is in the population handed to the kernel, not in a frontend idiom.
OPERATION_IDENTITY_AMBIGUOUS_RULE_ID = "APPLY.OPERATION_IDENTITY_AMBIGUOUS"

# The opaque key the temporal sort orders by. It must be a stable, comparable
# value (any tuple of comparables). The kernel never interprets its internals.
TemporalKey = str | int | tuple[str | int, ...]
OrderingTieKey = tuple[TemporalKey, str, int] | tuple[TemporalKey, int]
_TieKeyT = TypeVar("_TieKeyT")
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
    ordering (UK/NO integration) supply a key fn returning, e.g.,
    ``(effective_date, enacted_date, ...)``.
    """
    return op.sequence


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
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
      NO). UK can set ``True`` when its structural ordering contract is enabled.
    - ``unproven_resolution_label``: the detector's ``resolution`` label for the
      no-claim case; default ``"sequence_order_unproven"`` (UK overrides).
    - ``prospective_gate`` / ``renumber_vacate``: optional hooks for PIT-in-force
      partitioning / topological vacate ordering. Prospective partitioning must
      return a conserved ``FilterResult``; both are no-ops when unset.
    """

    finder_kind_prefix: str
    incompatible_payload_predicate: PayloadPredicate | None = None
    precedence_claims: Sequence[SameMomentPrecedenceClaim] = ()
    temporal_key: Callable[[LegalOperation], TemporalKey] = default_temporal_key
    lex_posterior: bool = False
    unproven_resolution_label: str = DEFAULT_UNPROVEN_RESOLUTION_LABEL
    fragment_action_allowlist: frozenset[StructuralAction] | None = None
    # Same-moment bucketing accessor override fed to the shared detector. ``None``
    # (SE/EE/NO/EU/UK) keeps the canonical ``OperationSource.effective`` key, so
    # those frontends are byte-identical. A frontend whose APPLY-time "same
    # moment" is a different source-side date supplies its own accessor (US:
    # ``effective or enacted`` — most US amendments are undated-effective and
    # apply AT ENACTMENT, the date the US dry-run's ``(enacted_date, statute_id)``
    # application order already buckets by). Only consulted by stage 3; it never
    # affects the temporal sort (stage 1 uses ``temporal_key``).
    same_moment_effective_date_of: Callable[[LegalOperation], str] | None = None
    # ── Optional future hooks (no-ops today; design §3.2 steps 2 and 5). ─────
    # PIT/in-force commencement partition.  A configured gate consumes the
    # complete ordered tuple and MUST return a conserved ``FilterResult``;
    # rejected/pending operations remain first-class.  The former per-op bool
    # hook silently discarded false items and is forbidden by §1.8.
    prospective_gate: ProspectiveGate | None = None
    prospective_context: str = ""
    # NO topological renumber vacate-ordering / UK text-patch chain ordering.
    # False today = no structural reordering. ``True`` enables the §3.2 step 5
    # structural-vacate stage (REPEAL-first, then topological RENUMBER so a
    # destination is vacated before it is occupied). NO opts in; SE/EE leave it
    # off (byte-unaffected). UK can reuse it when its contract enables it.
    renumber_vacate: bool = False
    # The structural-vacate stage operates *within groups*: ops are partitioned
    # by ``renumber_group_key(op)`` (preserving the temporal order between
    # groups — the group key is the temporal key minus its sequence tail), then
    # each group is REPEAL-first / topological-RENUMBER / rest-by-sequence
    # ordered. ``None`` => one group (all ops). NO supplies
    # ``(effective, enacted, source_id)``. Only consulted when
    # ``renumber_vacate`` is set.
    renumber_group_key: Callable[[LegalOperation], TemporalKey] | None = None
    # Initial (tiebreak) sort key for *independent* RENUMBER ops inside the
    # topological vacate sort — it only orders renumbers with no vacate
    # dependency between them; the topological DFS enforces vacate-before-occupy
    # regardless. ``None`` => ``op.sequence``. NO supplies its label-aware key.
    # Only consulted when ``renumber_vacate`` is set.
    renumber_tiebreak_key: Callable[[LegalOperation], TemporalKey] | None = None


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OrderingDecision:
    """Why a single op landed at its position in the ordered output.

    A minimal, deterministic justification carrier so the ordering is auditable
    (design §3.2: ``justification`` records why each op is ordered). v1 records
    the op id, its final 0-based position, and the stage that placed it
    (``temporal_sequence_stable`` for the SE/default lane or
    ``validated_same_moment_precedence`` when a phase-local claim proof owns
    the participant's relative order).
    """

    op_id: str
    position: int
    stage: OrderingStage


ProspectiveGateStatus = Literal["not_configured", "conserved"]
OrderingStage = Literal[
    "temporal_sequence_stable", "validated_same_moment_precedence"
]
OperationIdentityStatus = Literal[
    "not_applicable", "unique_nonempty_op_ids", "missing_or_duplicate_op_ids"
]
StableInputTiebreakStatus = Literal["not_present", "present"]
SameMomentConflictStatus = Literal[
    "not_present",
    "resolved_by_validated_claim",
    "unresolved_blocking",
    "mixed_resolved_and_unresolved",
]
ConflictAdmissionStatus = Literal[
    "not_applicable",
    "withheld_unresolved",
    "ordered_by_validated_claim",
    "withheld_and_ordered",
]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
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
    detected_conflict_count: int
    withheld_conflict_count: int
    resolved_conflict_count: int

    def __post_init__(self) -> None:
        if not self.conservation_report.is_conserved():
            raise ValueError("OrderingInvariantAccount requires conserved dispositions")
        has_ties = bool(self.input_order_tie_op_ids)
        expected_tie_status = "present" if has_ties else "not_present"
        if self.stable_input_tiebreak_status != expected_tie_status:
            raise ValueError(
                "stable_input_tiebreak_status contradicts input_order_tie_op_ids"
            )
        counts = (
            self.detected_conflict_count,
            self.withheld_conflict_count,
            self.resolved_conflict_count,
        )
        if any(type(count) is not int or count < 0 for count in counts):
            raise ValueError("same-moment conflict counts must be non-negative ints")
        if self.detected_conflict_count != (
            self.withheld_conflict_count + self.resolved_conflict_count
        ):
            raise ValueError("same-moment conflict counts do not partition detections")
        expected = {
            (False, False): ("not_present", "not_applicable"),
            (False, True): (
                "resolved_by_validated_claim",
                "ordered_by_validated_claim",
            ),
            (True, False): ("unresolved_blocking", "withheld_unresolved"),
            (True, True): (
                "mixed_resolved_and_unresolved",
                "withheld_and_ordered",
            ),
        }[(self.withheld_conflict_count > 0, self.resolved_conflict_count > 0)]
        if (
            self.same_moment_conflict_status,
            self.conflict_admission_status,
        ) != expected:
            raise ValueError(
                "same-moment statuses contradict the conflict disposition counts"
            )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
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
    # Identity is a property of the declared input population, established
    # before the prospective filter or any op-id-keyed step.
    identity_defects = _operation_identity_defects(ops_list)
    identity_ambiguous_instances = frozenset(
        id(defect.operation) for defect in identity_defects
    )
    operation_identity_status: OperationIdentityStatus = (
        "not_applicable"
        if not ops_list
        else "missing_or_duplicate_op_ids"
        if identity_defects
        else "unique_nonempty_op_ids"
    )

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

    # ── Stage 3: same-moment detection + typed precedence validation. ────────
    # Only the prospective gate's ACCEPTED lane can participate in replay-time
    # conflict admission. A rejected/future op cannot block a live op merely
    # because it appeared in the pre-gate input stream.
    conflict_input = tuple(ordered)
    adjudications_out: list[CompileAdjudication] = []
    detected_conflicts = detected_same_moment_conflicts_from_ops(
        conflict_input,
        incompatible_payload_predicate=profile.incompatible_payload_predicate,
        fragment_action_allowlist=profile.fragment_action_allowlist,
        effective_date_of=profile.same_moment_effective_date_of,
    )
    # A conflict with an identity-ambiguous participant cannot be resolved by
    # any claim: the claim's binding and the winner order key on op ids.  Its
    # claims are not admitted, so the detector reports it as unresolved and
    # the identity stage below withholds every participant.
    identity_tainted_conflicts = tuple(
        conflict
        for conflict in detected_conflicts
        if any(id(op) in identity_ambiguous_instances for op in conflict.conflicting_ops)
    )
    untainted_conflicts = tuple(
        conflict
        for conflict in detected_conflicts
        if not any(conflict is tainted for tainted in identity_tainted_conflicts)
    )
    tainted_conflict_keys = frozenset(
        (conflict.effective_date, conflict.affected_target.strip())
        for conflict in identity_tainted_conflicts
    )
    admitted_claims = tuple(
        claim
        for claim in profile.precedence_claims
        if (claim.effective_date, claim.affected_target.strip())
        not in tainted_conflict_keys
    )
    detect_cross_act_same_moment_conflicts(
        conflict_input,
        finder_kind_prefix=profile.finder_kind_prefix,
        precedence_claims=admitted_claims,
        incompatible_payload_predicate=profile.incompatible_payload_predicate,
        fragment_action_allowlist=profile.fragment_action_allowlist,
        unproven_resolution_label=profile.unproven_resolution_label,
        adjudications_out=adjudications_out,
        effective_date_of=profile.same_moment_effective_date_of,
    )
    validated_resolutions = validated_same_moment_precedence_resolutions(
        detected_conflicts,
        admitted_claims,
        finder_kind_prefix=profile.finder_kind_prefix,
    )

    # ── Stage 4: lex-posterior tiebreak (only when the profile opts in). ─────
    # Affecting-act lexical order as a STABLE tiebreak on top of the temporal
    # order: a same-(temporal_key, sequence) tie is broken by affecting act id.
    # Off for SE/EE/NO (so byte output is unchanged); UK can opt in. Applied as
    # a stable sort keyed on the affecting act id so it only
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

    ordering_key: Callable[[LegalOperation], OrderingTieKey]

    def lex_ordering_key(op: LegalOperation) -> OrderingTieKey:
        return (
            temporal_key(op),
            _affecting_act_id(op),
            op.sequence,
        )

    def sequence_ordering_key(op: LegalOperation) -> OrderingTieKey:
        return (temporal_key(op), op.sequence)

    if profile.lex_posterior:
        ordering_key = lex_ordering_key
    else:
        ordering_key = sequence_ordering_key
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

    # A duplicate RENUMBER source address is not a legal ordering tie: applying
    # either operation first changes which provision the other operation can
    # reach.  Do not let the topological helper (or a dict overwrite) select a
    # winner.  Hold the complete duplicate set in a conserved rejection lane
    # after conflict admission below, so any independent same-moment finding
    # remains visible and no operation is rejected twice.
    ambiguous_renumber_targets = (
        _ambiguous_renumber_targets(ordered, profile.renumber_group_key)
        if profile.renumber_vacate
        else ()
    )

    # ── Stage 6: conflict admission is final. ────────────────────────────────
    # Generic sorts happen first; then the validated claim ordering is imposed
    # and unresolved participants are withheld. No later Python tiebreak may
    # override the legal precedence proof.  Identity refusal comes first: an
    # operation withheld for identity is never also a conflict receipt.
    identity_rejections, identity_findings = _operation_identity_receipts(
        identity_defects,
        tainted_conflicts=identity_tainted_conflicts,
        unadmitted_claims=tuple(
            claim
            for claim in profile.precedence_claims
            if (claim.effective_date, claim.affected_target.strip())
            in tainted_conflict_keys
        ),
        admitted_instances=frozenset(id(op) for op in ordered),
        finder_kind_prefix=profile.finder_kind_prefix,
    )
    adjudications_out.extend(identity_findings)
    identity_rejected_instances = frozenset(
        id(rejected.item) for rejected in identity_rejections
    )
    (
        ordered,
        conflict_rejections,
        conflict_findings,
        precedence_ordered_instances,
    ) = _admit_same_moment_conflicts(
        [op for op in ordered if id(op) not in identity_rejected_instances],
        detected_conflicts=untainted_conflicts,
        validated_resolutions=validated_resolutions,
        finder_kind_prefix=profile.finder_kind_prefix,
    )
    adjudications_out.extend(conflict_findings)

    conflict_rejected_instances = frozenset(
        id(rejected.item) for rejected in conflict_rejections
    )
    structural_rejections, structural_findings = _renumber_ambiguity_receipts(
        ambiguous_renumber_targets,
        finder_kind_prefix=profile.finder_kind_prefix,
        already_rejected_instances=conflict_rejected_instances
        | identity_rejected_instances,
    )
    if ambiguous_renumber_targets:
        ambiguous_instances = frozenset(
            id(op)
            for witness in ambiguous_renumber_targets
            for op in witness.operations
        )
        ordered = [op for op in ordered if id(op) not in ambiguous_instances]
    adjudications_out.extend(structural_findings)

    justification = tuple(
        OrderingDecision(
            op_id=op.op_id,
            position=position,
            stage=(
                "validated_same_moment_precedence"
                if id(op) in precedence_ordered_instances
                else "temporal_sequence_stable"
            ),
        )
        for position, op in enumerate(ordered)
    )
    dispositions = FilterResult(
        accepted_items=tuple(ordered),
        rejected_items=(
            *dispositions.rejected_items,
            *identity_rejections,
            *conflict_rejections,
            *structural_rejections,
        ),
        pending_items=dispositions.pending_items,
    )
    conservation_report = assert_filter_result_conservation(ops_list, dispositions)
    resolved_conflict_count = len(validated_resolutions)
    withheld_conflict_count = len(detected_conflicts) - resolved_conflict_count
    same_moment_conflict_status: SameMomentConflictStatus
    conflict_admission_status: ConflictAdmissionStatus
    if withheld_conflict_count and resolved_conflict_count:
        same_moment_conflict_status = "mixed_resolved_and_unresolved"
        conflict_admission_status = "withheld_and_ordered"
    elif withheld_conflict_count:
        same_moment_conflict_status = "unresolved_blocking"
        conflict_admission_status = "withheld_unresolved"
    elif resolved_conflict_count:
        same_moment_conflict_status = "resolved_by_validated_claim"
        conflict_admission_status = "ordered_by_validated_claim"
    else:
        same_moment_conflict_status = "not_present"
        conflict_admission_status = "not_applicable"
    invariant_account = OrderingInvariantAccount(
        conservation_report=conservation_report,
        prospective_gate_status=prospective_gate_status,
        operation_identity_status=operation_identity_status,
        stable_input_tiebreak_status=(
            "present" if input_order_tie_op_ids else "not_present"
        ),
        input_order_tie_op_ids=input_order_tie_op_ids,
        same_moment_conflict_status=same_moment_conflict_status,
        conflict_admission_status=conflict_admission_status,
        detected_conflict_count=len(detected_conflicts),
        withheld_conflict_count=withheld_conflict_count,
        resolved_conflict_count=resolved_conflict_count,
    )
    return OrderedOps(
        ops=tuple(ordered),
        invariant_account=invariant_account,
        justification=justification,
        findings=tuple(adjudications_out),
        dispositions=dispositions,
    )


class _SameMomentAdmitResult(NamedTuple):
    accepted: list[LegalOperation]
    rejected: tuple[RejectedItem[LegalOperation], ...]
    findings: tuple[CompileAdjudication, ...]
    precedence_ordered_instances: frozenset[int]


def _admit_same_moment_conflicts(
    ordered: Sequence[LegalOperation],
    *,
    detected_conflicts: Sequence[DetectedSameMomentConflict],
    validated_resolutions: Sequence[ValidatedSameMomentPrecedenceResolution],
    finder_kind_prefix: str,
) -> _SameMomentAdmitResult:
    """Withhold unresolved participants and impose validated winner ordering."""
    resolution_by_key = {
        (resolution.effective_date, resolution.affected_target): resolution
        for resolution in validated_resolutions
    }
    unresolved_instances: set[int] = set()
    precedence_ordered_instances: set[int] = set()
    for conflict in detected_conflicts:
        key = (conflict.effective_date, conflict.affected_target)
        if key not in resolution_by_key:
            unresolved_instances.update(id(op) for op in conflict.conflicting_ops)

    accepted = [op for op in ordered if id(op) not in unresolved_instances]
    rejection_reason = (
        "Same effective date and target carry incompatible whole-target payloads "
        "from distinct affecting acts; replay is withheld until a validated "
        "precedence claim proves the prevailing act."
    )
    rejection_rule_id = (
        f"{finder_kind_prefix}_{SAME_MOMENT_CONFLICT_REASON_CODE}_withheld"
    )
    rejected = tuple(
        RejectedItem(
            item=op,
            reason=rejection_reason,
            reason_code=rejection_rule_id,
            blocking=True,
        )
        for op in ordered
        if id(op) in unresolved_instances
    )
    findings = tuple(
        CompileAdjudication(
            kind=rejection_rule_id,
            message=rejection_reason,
            source_statute="",
            op_id=op.op_id,
            blocking=True,
            phase="apply",
            detail=diagnostic_detail(
                rule_id=rejection_rule_id,
                family="temporal_recovery",
                phase="apply",
                reason=rejection_reason,
                blocking=True,
                detail={
                    "op_id": op.op_id,
                    "affected_target": str(op.target),
                    "reason_code": SAME_MOMENT_CONFLICT_REASON_CODE,
                    "resolution": "withheld_pending_precedence_claim",
                    "replay_authorized": False,
                    "safe_default": "over_retain_until_precedence_claim_is_validated",
                },
            ),
        )
        for op in ordered
        if id(op) in unresolved_instances
    )

    # Reorder only exact conflict participants within their existing slots. This
    # preserves unrelated operation order and makes the validated winner the
    # final incompatible write. A specific winner_op_id, when supplied, is last
    # even among other operations from the winning act.
    for conflict in detected_conflicts:
        resolution = resolution_by_key.get(
            (conflict.effective_date, conflict.affected_target)
        )
        if resolution is None:
            continue
        participant_instances = {id(op) for op in conflict.conflicting_ops}
        precedence_ordered_instances.update(participant_instances)
        positions = [
            index for index, op in enumerate(accepted) if id(op) in participant_instances
        ]
        participants = [accepted[index] for index in positions]
        losers = [
            op
            for op in participants
            if _affecting_act_id(op) != resolution.winner_affecting_act_id
        ]
        winners = [
            op
            for op in participants
            if _affecting_act_id(op) == resolution.winner_affecting_act_id
        ]
        if resolution.winner_op_id:
            winners = [op for op in winners if op.op_id != resolution.winner_op_id] + [
                op for op in winners if op.op_id == resolution.winner_op_id
            ]
        for position, op in zip(positions, (*losers, *winners), strict=True):
            accepted[position] = op
    return _SameMomentAdmitResult(
        accepted,
        rejected,
        findings,
        frozenset(precedence_ordered_instances),
    )


OperationIdentityDefect = Literal["missing_op_id", "duplicate_op_id"]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _OperationIdentityDefect:
    """One input occurrence whose ``op_id`` cannot key a receipt.

    ``input_occurrence_index`` is a witness that tells occurrences sharing one
    ``op_id`` apart in the evidence; it is never used as an operation identity.
    ``occurrence_count`` is how many input occurrences carry the same
    stripped ``op_id`` (the blank id included).
    """

    operation: LegalOperation
    input_occurrence_index: int
    defect: OperationIdentityDefect
    occurrence_count: int


def _operation_identity_defects(
    ops: Sequence[LegalOperation],
) -> tuple[_OperationIdentityDefect, ...]:
    """Return every occurrence with a blank or shared stripped ``op_id``."""
    counts = Counter(op.op_id.strip() for op in ops)
    return tuple(
        _OperationIdentityDefect(
            operation=op,
            input_occurrence_index=index,
            defect="missing_op_id" if not op.op_id.strip() else "duplicate_op_id",
            occurrence_count=counts[op.op_id.strip()],
        )
        for index, op in enumerate(ops)
        if not op.op_id.strip() or counts[op.op_id.strip()] > 1
    )


def _operation_identity_receipts(
    defects: Sequence[_OperationIdentityDefect],
    *,
    tainted_conflicts: Sequence[DetectedSameMomentConflict],
    unadmitted_claims: Sequence[SameMomentPrecedenceClaim],
    admitted_instances: frozenset[int],
    finder_kind_prefix: str,
) -> tuple[tuple[RejectedItem[LegalOperation], ...], tuple[CompileAdjudication, ...]]:
    """Withhold identity-ambiguous occurrences and their conflict partners.

    Every defective occurrence gets a finding, including one the prospective
    gate already kept out of replay.  Each one still in ``admitted_instances``
    also gets a blocking rejection.  A participant of a same-moment conflict
    that contains a defective occurrence is withheld under the same rule: no
    claim may bind that conflict, and replaying the partner alone would make
    it the winner by omission.  Findings for defective occurrences carry an
    empty ``op_id`` so no consumer can join on the ambiguous key; the raw id
    and the occurrence witness are in the detail.
    """
    if not defects:
        return (), ()
    rule_id = OPERATION_IDENTITY_AMBIGUOUS_RULE_ID
    reason = (
        "The operation population carries a missing or duplicated op_id; "
        "receipts, joins and precedence binding cannot tell these operations "
        "apart, so replay is withheld before ordering."
    )
    partner_reason = (
        "A same-moment conflict participant carries a missing or duplicated "
        "op_id; no precedence claim can bind the conflict, so every participant "
        "is withheld rather than letting the other side win by omission."
    )
    defect_by_instance = {id(defect.operation): defect for defect in defects}
    conflict_by_instance = {
        id(op): conflict
        for conflict in tainted_conflicts
        for op in conflict.conflicting_ops
    }

    def _claim_ids(conflict: DetectedSameMomentConflict | None) -> tuple[str, ...]:
        if conflict is None:
            return ()
        key = (conflict.effective_date, conflict.affected_target.strip())
        return tuple(
            claim.claim_id
            for claim in unadmitted_claims
            if (claim.effective_date, claim.affected_target.strip()) == key
        )

    def _detail(op: LegalOperation, role: str) -> dict[str, JsonValue]:
        conflict = conflict_by_instance.get(id(op))
        source = op.source
        detail: dict[str, JsonValue] = {
            "raw_op_id": op.op_id,
            "role": role,
            "finder_kind_prefix": finder_kind_prefix,
            "sequence": op.sequence,
            "action": op.action.value,
            "target": str(op.target),
            "affecting_act_id": _affecting_act_id(op),
            "effective": source.effective if source is not None else "",
            "same_moment_conflict_target": (
                conflict.affected_target if conflict is not None else ""
            ),
            "unadmitted_precedence_claim_ids": _claim_ids(conflict),
            "replay_authorized": False,
            "safe_default": "over_retain_until_operation_identity_is_unique",
        }
        defect = defect_by_instance.get(id(op))
        if defect is not None:
            detail["identity_defect"] = defect.defect
            detail["input_occurrence_index"] = defect.input_occurrence_index
            detail["occurrence_count"] = defect.occurrence_count
        if conflict is not None:
            detail["ambiguous_partner_input_occurrence_indexes"] = tuple(
                defect_by_instance[id(partner)].input_occurrence_index
                for partner in conflict.conflicting_ops
                if id(partner) in defect_by_instance and partner is not op
            )
        return detail

    def _finding(op: LegalOperation, *, partner: bool, admitted: bool) -> CompileAdjudication:
        role = (
            "same_moment_conflict_partner"
            if partner
            else "ambiguous_identity"
            if admitted
            else "ambiguous_identity_not_admitted_by_prospective_gate"
        )
        message = partner_reason if partner else reason
        return CompileAdjudication(
            kind=rule_id,
            message=message,
            source_statute=_affecting_act_id(op),
            op_id=op.op_id if partner else "",
            blocking=True,
            phase="apply",
            detail=diagnostic_detail(
                rule_id=rule_id,
                family="operation_identity",
                phase="apply",
                reason=message,
                blocking=True,
                detail=_detail(op, role),
            ),
        )

    rejected: list[RejectedItem[LegalOperation]] = []
    findings: list[CompileAdjudication] = []
    for defect in defects:
        op = defect.operation
        admitted = id(op) in admitted_instances
        findings.append(_finding(op, partner=False, admitted=admitted))
        if admitted:
            rejected.append(
                RejectedItem(item=op, reason=reason, reason_code=rule_id, blocking=True)
            )
    seen_partners: set[int] = set()
    for conflict in tainted_conflicts:
        for op in conflict.conflicting_ops:
            if id(op) in defect_by_instance or id(op) in seen_partners:
                continue
            seen_partners.add(id(op))
            findings.append(_finding(op, partner=True, admitted=True))
            rejected.append(
                RejectedItem(
                    item=op, reason=partner_reason, reason_code=rule_id, blocking=True
                )
            )
    return tuple(rejected), tuple(findings)


def _affecting_act_id(op: LegalOperation) -> str:
    """Affecting act id (``OperationSource.statute_id``) for the lex tiebreak.

    Mirrors ``cross_act_same_moment._op_affecting_act_id`` (kept private there);
    re-expressed locally so the kernel does not reach into the detector's
    internals. ``""`` when the op carries no source.
    """
    if op.source is None:
        return ""
    return str(op.source.statute_id or "")


def _adjacent_equal_key_op_id_groups(
    ordered: Sequence[LegalOperation],
    *,
    key: Callable[[LegalOperation], _TieKeyT],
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
    tiebreak_key: Callable[[LegalOperation], TemporalKey],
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
    target_candidates: dict[LegalAddress, list[LegalOperation]] = {}
    for op in renumbers:
        target_candidates.setdefault(op.target, []).append(op)
    by_target: dict[LegalAddress, tuple[LegalOperation, ...]] = {
        target: tuple(candidates)
        for target, candidates in target_candidates.items()
    }
    ordered: list[LegalOperation] = []
    # Object ids are transient traversal tokens only.  They keep two typed
    # operations with equal-looking labels distinct; they never cross a phase
    # boundary or become provision identity.
    visiting: set[int] = set()
    visited: set[int] = set()

    def _visit(op: LegalOperation) -> None:
        key = id(op)
        if key in visited:
            return
        if key in visiting:
            return
        visiting.add(key)
        dep_candidates = (
            (by_target[op.destination] if op.destination in by_target else ())
            if op.destination is not None
            else ()
        )
        # A unique full-address candidate proves the vacate dependency.  A
        # duplicate destination is itself ambiguous and is deliberately left
        # for the typed rejection lane in ``order_ops``.
        if len(dep_candidates) == 1:
            _visit(
                require_unique_element(
                    dep_candidates,
                    subject="renumber_vacate.destination_dependency",
                )
            )
        visiting.remove(key)
        visited.add(key)
        ordered.append(op)

    for op in sorted(renumbers, key=tiebreak_key, reverse=True):
        _visit(op)
    return ordered


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _AmbiguousRenumberTarget:
    """Evidence witness for one duplicate RENUMBER source address."""

    target: LegalAddress
    operations: tuple[LegalOperation, ...]


def _partition_structural_vacate_groups(
    ops: Sequence[LegalOperation],
    group_key: Callable[[LegalOperation], TemporalKey] | None,
) -> list[list[LegalOperation]]:
    """Partition already-temporal ops without changing first-seen group order."""

    if group_key is None:
        return [list(ops)] if ops else []
    groups: list[list[LegalOperation]] = []
    order_of_key: dict[TemporalKey, int] = {}
    for op in ops:
        k = group_key(op)
        idx = order_of_key.get(k)
        if idx is None:
            order_of_key[k] = len(groups)
            groups.append([op])
        else:
            groups[idx].append(op)
    return groups


def _ambiguous_renumber_targets(
    ops: Sequence[LegalOperation],
    group_key: Callable[[LegalOperation], TemporalKey] | None,
) -> tuple[_AmbiguousRenumberTarget, ...]:
    """Find duplicate RENUMBER source addresses within each vacate group."""

    witnesses: list[_AmbiguousRenumberTarget] = []
    for group in _partition_structural_vacate_groups(ops, group_key):
        by_target: dict[LegalAddress, list[LegalOperation]] = {}
        for op in group:
            if op.action is StructuralAction.RENUMBER and op.destination is not None:
                by_target.setdefault(op.target, []).append(op)
        witnesses.extend(
            _AmbiguousRenumberTarget(target=target, operations=tuple(candidates))
            for target, candidates in by_target.items()
            if len(candidates) > 1
        )
    return tuple(witnesses)


def _renumber_ambiguity_receipts(
    witnesses: Sequence[_AmbiguousRenumberTarget],
    *,
    finder_kind_prefix: str,
    already_rejected_instances: frozenset[int],
) -> tuple[tuple[RejectedItem[LegalOperation], ...], tuple[CompileAdjudication, ...]]:
    """Build conserved blocking receipts for ambiguous RENUMBER targets."""

    if not witnesses:
        return (), ()
    rule_id = f"{finder_kind_prefix}_{DUPLICATE_RENUMBER_TARGET_REASON_CODE}"
    rejected: list[RejectedItem[LegalOperation]] = []
    findings: list[CompileAdjudication] = []
    for witness in witnesses:
        op_ids = tuple(op.op_id for op in witness.operations)
        reason = (
            "Multiple RENUMBER operations in one structural-vacate group name "
            "the same fully-qualified source address; replay is withheld rather "
            "than choosing an order-dependent source."
        )
        for op in witness.operations:
            if id(op) in already_rejected_instances:
                continue
            rejected.append(
                RejectedItem(
                    item=op,
                    reason=reason,
                    reason_code=rule_id,
                    blocking=True,
                )
            )
            findings.append(
                CompileAdjudication(
                    kind=rule_id,
                    message=reason,
                    source_statute=op.source.statute_id if op.source else "",
                    op_id=op.op_id,
                    blocking=True,
                    phase="apply",
                    detail=diagnostic_detail(
                        rule_id=rule_id,
                        family="target_resolution_recovery",
                        phase="apply",
                        reason=reason,
                        blocking=True,
                        detail={
                            "target": str(witness.target),
                            "ambiguous_op_ids": op_ids,
                            "resolution": "withheld_duplicate_renumber_target",
                            "replay_authorized": False,
                            "safe_default": "over_retain_until_source_target_is_unique",
                        },
                    ),
                )
            )
    return tuple(rejected), tuple(findings)


def _structural_vacate_order(
    ops: Sequence[LegalOperation],
    group_key: Callable[[LegalOperation], TemporalKey] | None,
    tiebreak_key: Callable[[LegalOperation], TemporalKey] | None,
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
    effective_tiebreak: Callable[[LegalOperation], TemporalKey] = (
        tiebreak_key if tiebreak_key is not None else (lambda op: op.sequence)
    )
    # Partition into contiguous groups preserving the (already temporal) input
    # order between groups. ``itertools.groupby`` would require a pre-sort that
    # could perturb inter-group order, so accumulate first-seen groups once.
    groups = _partition_structural_vacate_groups(ops, group_key)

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
