"""Synthetic coverage for the unified ordering kernel ``core/op_ordering.py``.

Wave 0 (``notes/CORE_PIPELINE_UNIFICATION_DESIGN.md`` §3.2). Exercises the v1
algebra composition in isolation (no frontend): temporal+sequence ordering, the
delegated same-moment detection (blocking finding + ``sequence_order_unproven``
order on an unresolved collision), validated-claim resolution, the lex-posterior
tiebreak when enabled, and the empty -> empty identity. The same-moment step is
asserted to DELEGATE to the shared detector (it is not reimplemented here).
"""
from __future__ import annotations

from dataclasses import replace

import pytest

from lawvm.core.cross_act_same_moment import (
    BASIS_LATER_ENACTMENT,
    SAME_MOMENT_PRECEDENCE_CLAIM_KIND,
    SameMomentPrecedenceClaim,
)
from lawvm.core.filter_result import (
    FilterConservationError,
    FilterResult,
    PendingItem,
    RejectedItem,
)
from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    LegalOperation,
    OperationSource,
    StructuralAction,
)

from lawvm.core.op_ordering import (
    OrderingProfile,
    default_temporal_key,
    order_ops,
)
from lawvm.core.semantic_types import IRNodeKind

SAME_MOMENT_KIND = "se_same_moment_cross_act_incompatible_payload_ambiguous"


def _replace_op(
    *,
    op_id: str,
    sequence: int,
    section_label: str,
    source_id: str,
    effective: str,
    replacement_text: str = "ny lydelse",
) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=sequence,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", section_label),)),
        payload=IRNode(
            kind=IRNodeKind.SECTION, label=section_label, text=replacement_text
        ),
        source=OperationSource(statute_id=source_id, effective=effective),
    )


def _repeal_op(
    *, op_id: str, sequence: int, section_label: str, source_id: str, effective: str
) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=sequence,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("section", section_label),)),
        source=OperationSource(statute_id=source_id, effective=effective),
    )


def _se_profile(**overrides: object) -> OrderingProfile:
    base = OrderingProfile(finder_kind_prefix="se")
    if not overrides:
        return base
    return replace(base, **overrides)  # type: ignore[arg-type]


# ── empty -> empty ───────────────────────────────────────────────────────────


def test_empty_ops_returns_empty_result() -> None:
    result = order_ops([], _se_profile())
    assert result.ops == ()
    assert result.justification == ()
    assert result.findings == ()
    assert result.dispositions == FilterResult()
    assert result.invariant_account is not None
    assert result.invariant_account.conservation_report.is_conserved
    assert result.invariant_account.operation_identity_status == "not_applicable"


# ── default temporal key preserves input order; justification is total ───────


def test_default_temporal_key_is_input_order_and_justification_total() -> None:
    """default_temporal_key (sequence-identity) -> the ops come back in input
    order, and the justification has one decision per op at its position."""
    ops = [
        _replace_op(
            op_id="a", sequence=3, section_label="5", source_id="act-a", effective=""
        ),
        _replace_op(
            op_id="b", sequence=1, section_label="6", source_id="act-b", effective=""
        ),
        _replace_op(
            op_id="c", sequence=2, section_label="7", source_id="act-c", effective=""
        ),
    ]
    result = order_ops(ops, _se_profile())
    # Sorted by (sequence, sequence): b(1), c(2), a(3).
    assert [op.op_id for op in result.ops] == ["b", "c", "a"]
    assert [d.op_id for d in result.justification] == ["b", "c", "a"]
    assert [d.position for d in result.justification] == [0, 1, 2]
    assert all(d.stage == "temporal_sequence_stable" for d in result.justification)
    assert result.findings == ()


def test_default_temporal_key_value_is_sequence() -> None:
    op = _replace_op(
        op_id="x", sequence=7, section_label="1", source_id="act", effective=""
    )
    assert default_temporal_key(op) == 7


# ── custom temporal key drives the order ─────────────────────────────────────


def test_custom_temporal_key_orders_by_effective_date_then_sequence() -> None:
    """A frontend supplying an effective-date temporal key orders by date first,
    sequence as the stable secondary tiebreak."""
    ops = [
        _replace_op(
            op_id="late",
            sequence=1,
            section_label="1",
            source_id="act-a",
            effective="2027-01-01",
        ),
        _replace_op(
            op_id="early-2",
            sequence=5,
            section_label="2",
            source_id="act-b",
            effective="2026-01-01",
        ),
        _replace_op(
            op_id="early-1",
            sequence=9,
            section_label="3",
            source_id="act-c",
            effective="2026-01-01",
        ),
    ]
    profile = _se_profile(
        temporal_key=lambda op: (op.source.effective if op.source else "",)
    )
    result = order_ops(ops, profile)
    # 2026-01-01 group first, ordered by sequence (5 < 9), then 2027.
    assert [op.op_id for op in result.ops] == ["early-2", "early-1", "late"]


# ── same-moment detection delegates -> blocking finding + unproven order ──────


def test_same_moment_incompatible_pair_is_withheld_with_conserved_receipts() -> None:
    """Two same-moment incompatible REPLACE ops from distinct acts -> one
    blocking group finding plus one rejection receipt per op. Neither operation
    may reach replay while precedence is unresolved."""
    ops = [
        _replace_op(
            op_id="A",
            sequence=1,
            section_label="5",
            source_id="act-a/2025",
            effective="2026-01-01",
        ),
        _replace_op(
            op_id="B",
            sequence=2,
            section_label="5",
            source_id="act-b/2025",
            effective="2026-01-01",
        ),
    ]
    result = order_ops(ops, _se_profile())
    assert result.ops == ()
    assert result.dispositions.rejected_payloads == tuple(ops)
    assert {
        rejected.reason_code for rejected in result.dispositions.rejected_items
    } == {"se_same_moment_cross_act_incompatible_payload_withheld"}
    assert all(rejected.blocking for rejected in result.dispositions.rejected_items)
    group_findings = [finding for finding in result.findings if not finding.op_id]
    per_op_findings = [finding for finding in result.findings if finding.op_id]
    assert len(group_findings) == 1
    assert {finding.op_id for finding in per_op_findings} == {"A", "B"}
    finding = group_findings[0]
    assert finding.kind == SAME_MOMENT_KIND
    assert finding.blocking is True
    assert finding.op_id == ""
    assert finding.detail["resolution"] == "sequence_order_unproven"
    assert set(finding.detail["conflicting_affecting_acts"]) == {
        "act-a/2025",
        "act-b/2025",
    }
    account = result.invariant_account
    assert account is not None
    assert account.same_moment_conflict_status == "unresolved_blocking"
    assert account.conflict_admission_status == "withheld_unresolved"
    assert account.detected_conflict_count == 1
    assert account.withheld_conflict_count == 1
    assert account.resolved_conflict_count == 0


def test_two_repeals_same_target_not_incompatible_no_finding() -> None:
    """Two REPEALs of the same target are redundant (same outcome), not
    order-determining -> the delegated detector emits no finding."""
    ops = [
        _repeal_op(
            op_id="A",
            sequence=1,
            section_label="5",
            source_id="act-a",
            effective="2026-01-01",
        ),
        _repeal_op(
            op_id="B",
            sequence=2,
            section_label="5",
            source_id="act-b",
            effective="2026-01-01",
        ),
    ]
    result = order_ops(ops, _se_profile())
    assert result.findings == ()


def test_different_effective_dates_no_same_moment_finding() -> None:
    ops = [
        _replace_op(
            op_id="A",
            sequence=1,
            section_label="5",
            source_id="act-a",
            effective="2026-01-01",
        ),
        _replace_op(
            op_id="B",
            sequence=2,
            section_label="5",
            source_id="act-b",
            effective="2027-01-01",
        ),
    ]
    result = order_ops(ops, _se_profile())
    assert result.findings == ()


# ── validated precedence claim resolves the collision ────────────────────────


def test_validated_precedence_claim_resolves_collision() -> None:
    """A validated same-moment precedence claim turns the finding non-blocking
    (resolution=resolved_by_claim) — proving the profile's precedence_claims are
    threaded into the delegated detector."""
    ops = [
        _replace_op(
            op_id="A",
            sequence=1,
            section_label="5",
            source_id="act-a/2025",
            effective="2026-01-01",
        ),
        _replace_op(
            op_id="B",
            sequence=2,
            section_label="5",
            source_id="act-b/2025",
            effective="2026-01-01",
        ),
    ]
    target = str((("section", "5"),))
    claim = SameMomentPrecedenceClaim(
        claim_id="claim-1",
        claim_kind=SAME_MOMENT_PRECEDENCE_CLAIM_KIND,
        effective_date="2026-01-01",
        affected_target=target,
        conflicting_affecting_acts=("act-a/2025", "act-b/2025"),
        winner_affecting_act_id="act-b/2025",
        basis=BASIS_LATER_ENACTMENT,
    )
    result = order_ops(ops, _se_profile(precedence_claims=(claim,)))
    assert len(result.findings) == 1
    finding = result.findings[0]
    assert finding.blocking is False
    assert finding.detail["resolution"] == "resolved_by_claim"
    assert (
        finding.detail["resolved_by_claim_winner_affecting_act_id"] == "act-b/2025"
    )
    account = result.invariant_account
    assert account is not None
    assert account.same_moment_conflict_status == "resolved_by_validated_claim"
    assert account.conflict_admission_status == "ordered_by_validated_claim"
    assert account.detected_conflict_count == 1
    assert account.withheld_conflict_count == 0
    assert account.resolved_conflict_count == 1


def test_validated_precedence_claim_places_winner_after_losing_payload() -> None:
    ops = [
        _replace_op(
            op_id="A",
            sequence=1,
            section_label="5",
            source_id="act-a/2025",
            effective="2026-01-01",
        ),
        _replace_op(
            op_id="B",
            sequence=2,
            section_label="5",
            source_id="act-b/2025",
            effective="2026-01-01",
        ),
    ]
    claim = SameMomentPrecedenceClaim(
        claim_id="claim-winner-a",
        claim_kind=SAME_MOMENT_PRECEDENCE_CLAIM_KIND,
        effective_date="2026-01-01",
        affected_target=str((("section", "5"),)),
        conflicting_affecting_acts=("act-a/2025", "act-b/2025"),
        winner_affecting_act_id="act-a/2025",
        basis=BASIS_LATER_ENACTMENT,
    )

    result = order_ops(ops, _se_profile(precedence_claims=(claim,)))

    assert [op.op_id for op in result.ops] == ["B", "A"]
    assert result.dispositions.rejected_items == ()
    assert [decision.stage for decision in result.justification] == [
        "validated_same_moment_precedence",
        "validated_same_moment_precedence",
    ]


def test_disagreeing_validated_claims_preserve_ambiguity_and_withhold() -> None:
    ops = [
        _replace_op(
            op_id="A",
            sequence=1,
            section_label="5",
            source_id="act-a/2025",
            effective="2026-01-01",
        ),
        _replace_op(
            op_id="B",
            sequence=2,
            section_label="5",
            source_id="act-b/2025",
            effective="2026-01-01",
        ),
    ]
    claims = tuple(
        SameMomentPrecedenceClaim(
            claim_id=f"claim-{winner}",
            claim_kind=SAME_MOMENT_PRECEDENCE_CLAIM_KIND,
            effective_date="2026-01-01",
            affected_target=str((("section", "5"),)),
            conflicting_affecting_acts=("act-a/2025", "act-b/2025"),
            winner_affecting_act_id=winner,
            basis=BASIS_LATER_ENACTMENT,
        )
        for winner in ("act-a/2025", "act-b/2025")
    )

    result = order_ops(ops, _se_profile(precedence_claims=claims))

    assert result.ops == ()
    assert result.dispositions.rejected_payloads == tuple(ops)
    assert result.invariant_account.same_moment_conflict_status == "unresolved_blocking"


def test_prospective_rejection_cannot_manufacture_live_same_moment_conflict() -> None:
    live = _replace_op(
        op_id="live",
        sequence=1,
        section_label="5",
        source_id="act-a/2025",
        effective="2026-01-01",
    )
    excluded = _replace_op(
        op_id="excluded",
        sequence=2,
        section_label="5",
        source_id="act-b/2025",
        effective="2026-01-01",
    )

    def _gate(
        _ordered: tuple[LegalOperation, ...], _context: str
    ) -> FilterResult[LegalOperation]:
        return FilterResult(
            accepted_items=(live,),
            rejected_items=(
                RejectedItem(
                    item=excluded,
                    reason="not in selected temporal branch",
                    reason_code="synthetic_temporal_exclusion",
                ),
            ),
        )

    result = order_ops(
        (live, excluded),
        _se_profile(prospective_gate=_gate),
    )

    assert result.ops == (live,)
    assert result.findings == ()
    assert result.dispositions.rejected_payloads == (excluded,)
    assert result.invariant_account.same_moment_conflict_status == "not_present"


def test_exact_sort_key_tie_is_reported_as_input_order_dependent() -> None:
    ops = [
        _replace_op(
            op_id="first",
            sequence=1,
            section_label="1",
            source_id="act-a",
            effective="2026-01-01",
        ),
        _replace_op(
            op_id="second",
            sequence=1,
            section_label="2",
            source_id="act-b",
            effective="2026-01-01",
        ),
    ]

    result = order_ops(ops, _se_profile())
    account = result.invariant_account

    assert account is not None
    assert account.stable_input_tiebreak_status == "present"
    assert account.input_order_tie_op_ids == (("first", "second"),)
    assert account.operation_identity_status == "unique_nonempty_op_ids"


def test_missing_or_duplicate_operation_ids_are_not_called_addressable() -> None:
    ops = [
        _replace_op(
            op_id="",
            sequence=1,
            section_label="1",
            source_id="act-a",
            effective="",
        ),
        _replace_op(
            op_id="",
            sequence=2,
            section_label="2",
            source_id="act-a",
            effective="",
        ),
    ]

    result = order_ops(ops, _se_profile())

    assert result.invariant_account is not None
    assert (
        result.invariant_account.operation_identity_status
        == "missing_or_duplicate_op_ids"
    )


def test_prospective_gate_must_return_conserved_typed_partition() -> None:
    apply_now = _replace_op(
        op_id="now",
        sequence=1,
        section_label="1",
        source_id="act-a",
        effective="2026-01-01",
    )
    reject = _replace_op(
        op_id="reject",
        sequence=2,
        section_label="2",
        source_id="act-a",
        effective="2027-01-01",
    )
    pending = _replace_op(
        op_id="pending",
        sequence=3,
        section_label="3",
        source_id="act-a",
        effective="2028-01-01",
    )

    def _gate(
        ordered: tuple[LegalOperation, ...], context: str
    ) -> FilterResult[LegalOperation]:
        assert ordered == (apply_now, reject, pending)
        assert context == "as-of:2026-06-01"
        return FilterResult(
            accepted_items=(apply_now,),
            rejected_items=(
                RejectedItem(
                    item=reject,
                    reason="not applicable in selected branch",
                    reason_code="synthetic_branch_rejection",
                ),
            ),
            pending_items=(
                PendingItem(
                    item=pending,
                    reason="awaiting external commencement event",
                    reason_code="synthetic_pending_commencement",
                    condition="external_event",
                ),
            ),
        )

    result = order_ops(
        (apply_now, reject, pending),
        _se_profile(
            prospective_gate=_gate,
            prospective_context="as-of:2026-06-01",
        ),
    )

    assert result.ops == (apply_now,)
    assert result.dispositions.rejected_payloads == (reject,)
    assert result.dispositions.pending_payloads == (pending,)
    assert result.invariant_account is not None
    assert result.invariant_account.prospective_gate_status == "conserved"
    assert result.invariant_account.conservation_report.is_conserved


def test_prospective_gate_cannot_silently_drop_an_operation() -> None:
    first = _replace_op(
        op_id="first",
        sequence=1,
        section_label="1",
        source_id="act-a",
        effective="",
    )
    dropped = _replace_op(
        op_id="dropped",
        sequence=2,
        section_label="2",
        source_id="act-a",
        effective="",
    )

    with pytest.raises(FilterConservationError, match="missing=1"):
        order_ops(
            (first, dropped),
            _se_profile(
                prospective_gate=lambda _ops, _context: FilterResult(
                    accepted_items=(first,)
                )
            ),
        )


# ── lex-posterior tiebreak only when enabled ─────────────────────────────────


def test_lex_posterior_off_keeps_sequence_order() -> None:
    """With lex_posterior off (SE default) ties keep sequence order regardless of
    affecting act id."""
    ops = [
        _replace_op(
            op_id="z-first",
            sequence=1,
            section_label="1",
            source_id="zzz-act",
            effective="2026-01-01",
        ),
        _replace_op(
            op_id="a-second",
            sequence=2,
            section_label="2",
            source_id="aaa-act",
            effective="2026-01-01",
        ),
    ]
    # Same temporal key (effective date) for both -> genuine tie.
    profile = _se_profile(
        temporal_key=lambda op: (op.source.effective if op.source else "",),
        lex_posterior=False,
    )
    result = order_ops(ops, profile)
    assert [op.op_id for op in result.ops] == ["z-first", "a-second"]


def test_lex_posterior_on_breaks_ties_by_affecting_act() -> None:
    """With lex_posterior on, a same-temporal-key tie is broken by affecting act
    id lexical order (aaa-act before zzz-act), overriding sequence."""
    ops = [
        _replace_op(
            op_id="z-first",
            sequence=1,
            section_label="1",
            source_id="zzz-act",
            effective="2026-01-01",
        ),
        _replace_op(
            op_id="a-second",
            sequence=2,
            section_label="2",
            source_id="aaa-act",
            effective="2026-01-01",
        ),
    ]
    profile = _se_profile(
        temporal_key=lambda op: (op.source.effective if op.source else "",),
        lex_posterior=True,
    )
    result = order_ops(ops, profile)
    # aaa-act < zzz-act -> a-second moves ahead of z-first.
    assert [op.op_id for op in result.ops] == ["a-second", "z-first"]


# ── structural vacate ordering (renumber_vacate=True; NO/UK-shared stage) ─────


def _renumber_op(
    *, op_id: str, sequence: int, frm: str, to: str, source_id: str, effective: str
) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=sequence,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("section", frm),)),
        destination=LegalAddress(path=(("section", to),)),
        source=OperationSource(statute_id=source_id, effective=effective),
    )


def test_renumber_vacate_orders_destination_vacated_before_occupied() -> None:
    """``renumber_vacate=True`` reorders a renumber chain so a destination is
    vacated before it is occupied: 5->6 needs §6 free, so 6->7 must come first.

    This proves the structural-vacate stage is a SHARED, frontend-neutral kernel
    capability (no NO import) — UK can reuse it by setting the same flag.
    """
    ops = [
        _renumber_op(op_id="r1", sequence=1, frm="5", to="6", source_id="act-a", effective="2026-01-01"),
        _renumber_op(op_id="r2", sequence=2, frm="6", to="7", source_id="act-a", effective="2026-01-01"),
    ]
    profile = _se_profile(renumber_vacate=True)
    result = order_ops(ops, profile)
    assert [op.op_id for op in result.ops] == ["r2", "r1"]


def test_renumber_vacate_repeal_first_then_renumber_then_rest() -> None:
    """The within-group order is REPEAL-first, then topological RENUMBER, then
    the rest by sequence — independent of input order."""
    ops = [
        _replace_op(op_id="rep", sequence=4, section_label="9", source_id="act-a", effective="2026-01-01"),
        _renumber_op(op_id="rn1", sequence=2, frm="5", to="6", source_id="act-a", effective="2026-01-01"),
        _repeal_op(op_id="rpl", sequence=1, section_label="1", source_id="act-a", effective="2026-01-01"),
        _renumber_op(op_id="rn2", sequence=3, frm="6", to="7", source_id="act-a", effective="2026-01-01"),
    ]
    profile = _se_profile(renumber_vacate=True)
    result = order_ops(ops, profile)
    # REPEAL (rpl), then topological renumbers (rn2 vacates §6 before rn1 takes
    # it), then the replace.
    assert [op.op_id for op in result.ops] == ["rpl", "rn2", "rn1", "rep"]


def test_renumber_vacate_groups_by_renumber_group_key() -> None:
    """With a group key, the structural-vacate stage operates per group while
    preserving the temporal order between groups."""
    ops = [
        _renumber_op(op_id="a1", sequence=1, frm="5", to="6", source_id="act-a", effective="2026-01-01"),
        _renumber_op(op_id="a2", sequence=2, frm="6", to="7", source_id="act-a", effective="2026-01-01"),
        _renumber_op(op_id="b1", sequence=3, frm="2", to="3", source_id="act-b", effective="2027-01-01"),
        _renumber_op(op_id="b2", sequence=4, frm="3", to="4", source_id="act-b", effective="2027-01-01"),
    ]
    profile = _se_profile(
        temporal_key=lambda op: (
            op.source.effective if op.source else "",
            op.source.statute_id if op.source else "",
            op.sequence,
        ),
        renumber_vacate=True,
        renumber_group_key=lambda op: (
            op.source.effective if op.source else "",
            op.source.statute_id if op.source else "",
        ),
    )
    result = order_ops(ops, profile)
    # Each act-group is independently topologically ordered (vacate-first), and
    # the 2026 group precedes the 2027 group.
    assert [op.op_id for op in result.ops] == ["a2", "a1", "b2", "b1"]


def test_duplicate_renumber_source_target_is_withheld_with_conserved_receipts() -> None:
    """A duplicate source address must not be selected by dict order.

    Before the typed ambiguity lane, the dependency map overwrote one op and
    ``order_ops`` failed its conservation check after silently losing it.  The
    production ordering path now withholds both candidates, emits one blocking
    finding per op, and preserves exact-instance conservation.
    """
    ops = [
        _renumber_op(
            op_id="first",
            sequence=1,
            frm="5",
            to="6",
            source_id="act-a",
            effective="2026-01-01",
        ),
        _renumber_op(
            op_id="second",
            sequence=2,
            frm="5",
            to="7",
            source_id="act-a",
            effective="2026-01-01",
        ),
    ]

    result = order_ops(ops, _se_profile(renumber_vacate=True))

    assert result.ops == ()
    assert {op.op_id for op in result.dispositions.rejected_payloads} == {
        "first",
        "second",
    }
    assert [finding.kind for finding in result.findings] == [
        "se_duplicate_renumber_target_ambiguous",
        "se_duplicate_renumber_target_ambiguous",
    ]
    assert all(finding.blocking for finding in result.findings)
    assert result.invariant_account.conservation_report.is_conserved


def test_renumber_vacate_keeps_duplicate_labels_distinct_when_ordinals_prove_targets() -> None:
    """Full typed addresses, not label-only paths, prove renumber dependencies."""
    first = LegalOperation(
        op_id="ordinal-first",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("section", "5"),), ordinals=((0, 1),)),
        destination=LegalAddress(path=(("section", "6"),), ordinals=((0, 1),)),
        source=OperationSource(statute_id="act-a", effective="2026-01-01"),
    )
    vacate = LegalOperation(
        op_id="ordinal-vacate",
        sequence=2,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("section", "6"),), ordinals=((0, 1),)),
        destination=LegalAddress(path=(("section", "7"),), ordinals=((0, 1),)),
        source=OperationSource(statute_id="act-a", effective="2026-01-01"),
    )
    sibling = LegalOperation(
        op_id="ordinal-sibling",
        sequence=3,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("section", "6"),), ordinals=((0, 2),)),
        destination=LegalAddress(path=(("section", "8"),), ordinals=((0, 2),)),
        source=OperationSource(statute_id="act-a", effective="2026-01-01"),
    )

    result = order_ops((first, vacate, sibling), _se_profile(renumber_vacate=True))

    assert {op.op_id for op in result.ops} == {
        "ordinal-first",
        "ordinal-vacate",
        "ordinal-sibling",
    }
    assert [op.op_id for op in result.ops].index("ordinal-vacate") < [
        op.op_id for op in result.ops
    ].index("ordinal-first")
    assert result.dispositions.rejected_items == ()
    assert result.findings == ()
