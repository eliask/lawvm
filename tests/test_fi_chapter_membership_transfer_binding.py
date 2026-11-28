"""Focused source-occupant binding checks for FI chapter transfers."""

import datetime as dt
from dataclasses import dataclass

import pytest
from lxml import etree

from lawvm.core.compile_result import SourcePathology
from lawvm.core.phase_result import Finding, PhaseResult
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation
from lawvm.core.provenance import MigrationEvent
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.finland.apply_events import ApplyMutationEvent
from lawvm.finland.apply_ops_boundary import ApplyOpsRequest, ApplyOpsSinks
from lawvm.finland.apply_ops_executor import _apply_ops_to_tree_typed
from lawvm.finland.apply_resolved_op import (
    ApplyResolvedOpRequest,
    ApplyResolvedOpSinks,
    apply_resolved_op_with_audit,
)
from lawvm.finland.apply_structure_ops import _apply_whole_section_op
from lawvm.finland.amendment_chapter_precreate import (
    ChapterMembershipSkipReason,
    PrecreateApplyChaptersRequest,
    SourceChapter,
    SourcePseudoChapter,
    precreate_apply_chapters,
    withheld_ops_for_unresolved_transfers,
)
from lawvm.finland.migration_ledger import MigrationLedger
from lawvm.finland.ops import (
    AmendmentOp,
    FailedOp,
    OpType,
    ResolvedOp,
    get_replay_profile,
)
from lawvm.finland.source_model import AmendmentSourceModel
from lawvm.finland.statute import ReplayState
from lawvm.finland.statute import StatuteContext
from lawvm.finland.strict_profile import default_finland_strict_profile
from lawvm.finland.target_selector_facades import fi_section_target


def _section(label: str, text: str = "") -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label, text=text)


def _chapter(label: str, *children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.CHAPTER, label=label, children=children)


def _part(label: str, *children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.PART, label=label, children=children)


def _state(*children: IRNode) -> ReplayState:
    return ReplayState(ir=IRNode(kind=IRNodeKind.BODY, children=children))


def _resolved(
    op_id: str,
    section: str,
    chapter: str,
    *,
    part: str | None = None,
    move_from: str | None = None,
    source_chapter: str = "7",
    destination_part: str | None = None,
    action: StructuralAction = StructuralAction.INSERT,
    op_type: OpType = OpType.INSERT,
) -> ResolvedOp:
    move_destination: LegalAddress | None = None
    if move_from is not None:
        path = ([("part", part)] if part else []) + [
            ("chapter", chapter),
            ("section", section),
        ]
        op = AmendmentOp(
            op_id=op_id,
            op_type=op_type,
            **fi_section_target(section, chapter=chapter, part=part),
            source_statute="1994/16",
            source_issue_date=dt.date(1994, 1, 1),
            body_chapter_move_from=move_from,
        )
        target_address = LegalAddress(path=tuple(path))
        target_chapter = chapter
    else:
        path = ([("part", part)] if part else []) + [
            ("chapter", source_chapter),
            ("section", section),
        ]
        target_address = LegalAddress(path=tuple(path))
        move_destination_path = (
            ([('part', destination_part)] if destination_part else [])
            + [("chapter", chapter)]
        )
        move_destination = LegalAddress(path=tuple(move_destination_path))
        lo = LegalOperation(
            op_id=op_id,
            sequence=0,
            action=action,
            target=target_address,
            payload=_section(section, "CREATED"),
            move_destination=move_destination,
        )
        op = AmendmentOp(
            op_id=op_id,
            op_type=op_type,
            move_clause_target_unit_kind="chapter",
            source_statute="1994/16",
            source_issue_date=dt.date(1994, 1, 1),
            lo=lo,
        )
        target_chapter = source_chapter
    return ResolvedOp.from_amendment_op(
        op=op,
        muutos_ir=_section(section, "CREATED"),
        cross_ir=None,
        target_unit_kind="section",
        target_norm=section,
        target_chapter=target_chapter,
        target_address=target_address,
        destination_address=(move_destination if destination_part else None),
    )


def _request(
    state: ReplayState,
    resolved: list[ResolvedOp],
    source_chapters: tuple[SourceChapter, ...],
    johto: str,
):
    return PrecreateApplyChaptersRequest(
        state=state,
        resolved=resolved,
        amendment_id="1994/16",
        vts_ops_enrich_done=False,
        johto=johto,
        source_chapters=source_chapters,
    )


def test_named_source_chapter_with_absent_occupant_is_residual_and_owned() -> None:
    rop = _resolved("transfer_7_16", "16", "9")
    result = precreate_apply_chapters(
        _request(
            _state(_chapter("7", _section("1"))),
            [rop],
            (SourceChapter("", "9", ("16",)),),
            "muutetaan 7 luvun 16 §, joka samalla siirretään 9 lukuun seuraavasti:",
        )
    )

    assert result.membership_migrations == ()
    residual = next(
        item
        for item in result.membership_residuals
        if item.section_label == "16" and item.required_transfer
    )
    assert residual.reason is ChapterMembershipSkipReason.MOVE_SOURCE_UNAVAILABLE
    assert residual.owning_op_ids == ("transfer_7_16",)
    assert withheld_ops_for_unresolved_transfers([rop], result.membership_residuals) == (
        rop,
    )


def test_withholding_uses_bound_operation_identity_before_target_fallback() -> None:
    owner = _resolved("transfer_7_16", "16", "9")
    unrelated = _resolved("other_9_16", "16", "9")
    result = precreate_apply_chapters(
        _request(
            _state(_chapter("7", _section("1"))),
            [owner],
            (SourceChapter("", "9", ("16",)),),
            "muutetaan 7 luvun 16 §, joka samalla siirretään 9 lukuun seuraavasti:",
        )
    )

    assert withheld_ops_for_unresolved_transfers(
        [owner, unrelated], result.membership_residuals
    ) == (owner,)


def test_named_source_chapter_beats_flat_homonym() -> None:
    result = precreate_apply_chapters(
        _request(
            _state(_chapter("7", _section("16", "NAMED")), _section("16", "FLAT")),
            [_resolved("transfer_7_16", "16", "9")],
            (SourceChapter("", "9", ("16",)),),
            "muutetaan 7 luvun 16 §, joka samalla siirretään 9 lukuun seuraavasti:",
        )
    )

    migration = next(
        item for item in result.membership_migrations if item.section_label == "16"
    )
    assert migration.from_legal_path == (("chapter", "7"), ("section", "16"))
    assert migration.relation == "source_transfer_clause"
    assert any(
        child.kind is IRNodeKind.SECTION
        and child.label == "16"
        and child.text == "FLAT"
        for child in result.state.ir.children
    )


def test_raw_chapter_destination_inherits_typed_part_without_losing_source_scope() -> None:
    rop = _resolved("part_transfer_7_16", "16", "9", part="4")
    result = precreate_apply_chapters(
        _request(
            _state(_part("4", _chapter("7", _section("16", "NAMED")))),
            [rop],
            (SourceChapter("4", "9", ("16",)),),
            "muutetaan 7 luvun 16 §, joka samalla siirretään 9 lukuun seuraavasti:",
        )
    )

    migration = next(
        item for item in result.membership_migrations if item.section_label == "16"
    )
    assert migration.from_legal_path == (
        ("part", "4"),
        ("chapter", "7"),
        ("section", "16"),
    )
    assert migration.to_legal_path == (
        ("part", "4"),
        ("chapter", "9"),
        ("section", "16"),
    )


def test_named_source_part_and_duplicate_parent_withhold_the_move() -> None:
    rop = _resolved("transfer_1_7_16", "16", "9", part="1")
    result = precreate_apply_chapters(
        _request(
            _state(
                _part(
                    "1",
                    _chapter("7", _section("16", "FIRST")),
                    _chapter("7", _section("16", "SECOND")),
                )
            ),
            [rop],
            (SourceChapter("1", "9", ("16",)),),
            "muutetaan 1 osan 7 luvun 16 §, joka samalla siirretään 9 lukuun seuraavasti:",
        )
    )

    assert result.membership_migrations == ()
    residual = next(
        item
        for item in result.membership_residuals
        if item.section_label == "16" and item.required_transfer
    )
    assert residual.reason is ChapterMembershipSkipReason.MOVE_SOURCE_UNAVAILABLE
    assert residual.owning_op_ids == ("transfer_1_7_16",)


def test_explicit_source_part_does_not_use_unique_chapter_from_other_part() -> None:
    rop = _resolved(
        "scoped_insert",
        "16",
        "9",
        part="1",
        move_from="7",
    )
    state = _state(_part("2", _chapter("9", _section("1", "OTHERPART"))))

    result = precreate_apply_chapters(
        _request(
            state,
            [rop],
            (SourceChapter("1", "9", ("16",)),),
            "muutetaan I osan 7 luvun 16 § seuraavasti:",
        )
    )

    assert result.state.ir == state.ir
    assert result.real_chapter_refs == ()
    assert result.membership_migrations == ()


def test_explicit_source_part_with_missing_parent_stays_uncreated() -> None:
    rop = _resolved(
        "missing_part",
        "16",
        "9",
        part="1",
        move_from="7",
    )
    state = _state(_part("2", _chapter("8")))

    result = precreate_apply_chapters(
        _request(
            state,
            [rop],
            (SourceChapter("1", "9", ("16",)),),
            "muutetaan I osan 7 luvun 16 § seuraavasti:",
        )
    )

    assert result.state.ir == state.ir
    assert result.real_chapter_refs == ()


def test_unscoped_duplicate_chapter_does_not_select_first_part() -> None:
    rop = _resolved("ambiguous_unscoped", "16", "9", move_from="7")
    state = _state(
        _part("1", _chapter("9", _section("1", "FIRST"))),
        _part("2", _chapter("9", _section("1", "SECOND"))),
    )

    result = precreate_apply_chapters(
        _request(
            state,
            [rop],
            (SourceChapter("", "9", ("16",)),),
            "muutetaan 7 luvun 16 § seuraavasti:",
        )
    )

    assert result.state.ir == state.ir
    assert result.real_chapter_refs == ()
    assert result.membership_migrations == ()


def test_typed_source_chapter_is_not_recovered_from_a_different_occupant() -> None:
    rop = _resolved("typed_transfer_7_16", "16", "9", move_from="7")
    result = precreate_apply_chapters(
        _request(
            _state(_chapter("6", _section("16", "SIX")), _chapter("7", _section("1"))),
            [rop],
            (SourceChapter("", "9", ("16",)),),
            "lisätään lakiin uusi 9 luku seuraavasti:",
        )
    )

    assert result.membership_migrations == ()
    residual = next(
        item
        for item in result.membership_residuals
        if item.section_label == "16" and item.required_transfer
    )
    assert residual.reason is ChapterMembershipSkipReason.MOVE_SOURCE_UNAVAILABLE
    assert residual.owning_op_ids == ("typed_transfer_7_16",)
    assert withheld_ops_for_unresolved_transfers([rop], result.membership_residuals) == (
        rop,
    )


def test_competing_transfer_destinations_withhold_all_owners() -> None:
    first = _resolved("transfer_to_9", "16", "9")
    second = _resolved("transfer_to_10", "16", "10")
    result = precreate_apply_chapters(
        _request(
            _state(_chapter("7", _section("16", "SOURCE"))),
            [first, second],
            (
                SourceChapter("", "9", ("16",)),
                SourceChapter("", "10", ("16",)),
            ),
            (
                "muutetaan 7 luvun 16 §, joka samalla siirretään 9 lukuun sekä "
                "7 luvun 16 §, joka samalla siirretään 10 lukuun seuraavasti:"
            ),
        )
    )

    assert result.membership_migrations == ()
    residual = next(
        item
        for item in result.membership_residuals
        if item.section_label == "16" and item.required_transfer
    )
    assert residual.reason is ChapterMembershipSkipReason.AMBIGUOUS_MOVE_DESTINATION
    assert set(residual.owning_op_ids) == {"transfer_to_9", "transfer_to_10"}
    assert withheld_ops_for_unresolved_transfers(
        [first, second], result.membership_residuals
    ) == (first, second)


def test_competing_source_claims_withhold_the_shared_destination() -> None:
    first = _resolved("source_6", "16", "9", move_from="6")
    second = _resolved("source_7", "16", "9", move_from="7")
    result = precreate_apply_chapters(
        _request(
            _state(_chapter("6", _section("16", "SIX")), _chapter("7", _section("16", "SEVEN"))),
            [first, second],
            (SourceChapter("", "9", ("16",)),),
            "lisätään lakiin uusi 9 luku seuraavasti:",
        )
    )

    assert result.membership_migrations == ()
    residual = next(
        item
        for item in result.membership_residuals
        if item.section_label == "16" and item.required_transfer
    )
    assert residual.reason is ChapterMembershipSkipReason.AMBIGUOUS_MOVE_DESTINATION
    assert set(residual.owning_op_ids) == {"source_6", "source_7"}
    assert withheld_ops_for_unresolved_transfers(
        [first, second], result.membership_residuals
    ) == (first, second)


def test_apply_withholds_the_owning_transfer_operations_before_insert() -> None:
    from lawvm.finland.apply_ops_boundary import ApplyOpsRequest, ApplyOpsSinks
    from lawvm.finland.apply_ops_executor import _apply_ops_to_tree_typed
    from lawvm.finland.source_model import AmendmentSourceModel
    from lawvm.finland.statute import StatuteContext

    state = _state(_chapter("6", _section("16", "SIX")), _chapter("7", _section("1")))
    transfer = _resolved("transfer_7_16", "16", "9")
    source_xml = etree.fromstring(
        '<body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        "<chapter><num>9 luku</num><section><num>16 §</num>"
        "<content><p>CREATED</p></content></section></chapter></body>"
    )
    failures = []
    request = ApplyOpsRequest(
        state=state,
        ctx=StatuteContext(
            id="1978/38",
            title="Synthetic parent",
            base_ir=state.ir,
            base_xml_bytes=b"<body/>",
        ),
        resolved=[transfer],
        ops=[transfer.op],
        source_model=AmendmentSourceModel.from_tree(source_xml),
        johto=(
            "muutetaan 7 luvun 16 §, joka samalla siirretään 9 lukuun "
            "seuraavasti:"
        ),
        amendment_id="1994/16",
        source_title="Synthetic amendment",
        amendment_issue_date=dt.date(1994, 1, 1),
        amendment_effective_date=dt.date(1994, 1, 1),
        amendment_expiry_date=None,
        replay_mode="legal_pit",
        strict_profile=None,
        vts_ops_enrich_done=False,
    )
    applied = _apply_ops_to_tree_typed(
        request,
        ApplyOpsSinks(failed_ops_out=failures, findings_out=[]),
    )

    assert [failure.reason_code for failure in failures] == [
        "required_chapter_transfer_unresolved"
    ]
    assert applied.find_section_path("16", "6") is not None
    assert applied.find_section_path("16", "9") is None

    applied_without_failure_sink = _apply_ops_to_tree_typed(
        request,
        ApplyOpsSinks(failed_ops_out=None, findings_out=[]),
    )
    assert applied_without_failure_sink.find_section_path("16", "6") is not None
    assert applied_without_failure_sink.find_section_path("16", "9") is None


def test_strict_apply_keeps_an_unresolved_transfer_out_of_the_destination() -> None:
    from lawvm.finland.strict_profile import default_finland_strict_profile

    from lawvm.finland.apply_ops_boundary import ApplyOpsRequest, ApplyOpsSinks
    from lawvm.finland.apply_ops_executor import _apply_ops_to_tree_typed
    from lawvm.finland.source_model import AmendmentSourceModel
    from lawvm.finland.statute import StatuteContext

    state = _state(_chapter("6", _section("16", "SIX")), _chapter("7", _section("1")))
    transfer = _resolved("strict_transfer_7_16", "16", "9")
    source_xml = etree.fromstring(
        '<body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        "<chapter><num>9 luku</num><section><num>16 §</num>"
        "<content><p>CREATED</p></content></section></chapter></body>"
    )
    failures = []
    applied = _apply_ops_to_tree_typed(
        ApplyOpsRequest(
            state=state,
            ctx=StatuteContext(
                id="1978/38",
                title="Synthetic parent",
                base_ir=state.ir,
                base_xml_bytes=b"<body/>",
            ),
            resolved=[transfer],
            ops=[transfer.op],
            source_model=AmendmentSourceModel.from_tree(source_xml),
            johto=(
                "muutetaan 7 luvun 16 §, joka samalla siirretään 9 lukuun "
                "seuraavasti:"
            ),
            amendment_id="1994/16",
            source_title="Synthetic amendment",
            amendment_issue_date=dt.date(1994, 1, 1),
            amendment_effective_date=dt.date(1994, 1, 1),
            amendment_expiry_date=None,
            replay_mode="legal_pit",
            strict_profile=default_finland_strict_profile(),
            vts_ops_enrich_done=False,
        ),
        ApplyOpsSinks(failed_ops_out=failures, findings_out=[]),
    )

    assert [failure.reason_code for failure in failures] == [
        "required_chapter_transfer_unresolved"
    ]
    assert applied.find_section_path("16", "6") is not None
    assert applied.find_section_path("16", "9") is None


_ROMAN_TRANSFER_JOHTO = (
    "muutetaan II osan 7 luvun 16 §, joka samalla siirretään "
    "9 lukuun seuraavasti:"
)


@dataclass(frozen=True, slots=True)
class _RomanTransferApply:
    state: ReplayState
    migration_events: tuple[MigrationEvent, ...]
    findings: tuple[Finding, ...]
    failures: tuple[FailedOp, ...]


def _roman_transfer_operations() -> tuple[AmendmentOp, ResolvedOp]:
    from lawvm.finland.johtolause import extract_legal_ops

    lo = extract_legal_ops(_ROMAN_TRANSFER_JOHTO)[0]
    op = AmendmentOp.from_lo(lo, 0)[0]
    resolved = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_section("16", "CREATED"),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="16",
        target_chapter="7",
        target_address=lo.target,
    )
    return op, resolved


def _apply_roman_transfer(
    state: ReplayState,
    *,
    strict: bool,
    failed_ops_out: list[FailedOp] | None,
    operation_pair: tuple[AmendmentOp, ResolvedOp] | None = None,
    source_xml_text: str | None = None,
    johto: str | None = None,
) -> _RomanTransferApply:
    from lawvm.finland.strict_profile import default_finland_strict_profile

    op, resolved = operation_pair or _roman_transfer_operations()
    source_xml = etree.fromstring(
        source_xml_text
        or (
            '<body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
            "<chapter><num>9 luku</num><section><num>16 §</num>"
            "<content><p>CREATED</p></content></section></chapter></body>"
        )
    )
    source_model = AmendmentSourceModel.from_tree(
        source_xml,
        source_ref="roman/16",
    )
    migration_ledger = MigrationLedger()
    findings: list[Finding] = []
    applied = _apply_ops_to_tree_typed(
        ApplyOpsRequest(
            state=state,
            ctx=StatuteContext(
                id="1978/38",
                title="Synthetic parent",
                base_ir=state.ir,
                base_xml_bytes=b"<body/>",
            ),
            resolved=[resolved],
            ops=[op],
            source_model=source_model,
            johto=johto or _ROMAN_TRANSFER_JOHTO,
            amendment_id="roman/16",
            source_title="Synthetic amendment",
            amendment_issue_date=dt.date(2026, 1, 1),
            amendment_effective_date=dt.date(2026, 1, 1),
            amendment_expiry_date=None,
            replay_mode="legal_pit",
            strict_profile=(default_finland_strict_profile() if strict else None),
            vts_ops_enrich_done=False,
        ),
        ApplyOpsSinks(
            failed_ops_out=failed_ops_out,
            findings_out=findings,
            migration_ledger=migration_ledger,
        ),
    )
    return _RomanTransferApply(
        state=applied,
        migration_events=migration_ledger.events,
        findings=tuple(findings),
        failures=tuple(failed_ops_out or ()),
    )


def test_roman_source_part_survives_full_apply_and_moves_exact_occupant() -> None:
    op, resolved = _roman_transfer_operations()

    assert op.lo is not None
    assert op.lo.target.path == (
        ("part", "II"),
        ("chapter", "7"),
        ("section", "16"),
    )
    assert op.lo.move_destination is not None
    assert op.lo.move_destination.path == (("chapter", "9"),)
    assert resolved.resolved_target_address is not None
    assert resolved.resolved_target_address.path == (
        ("part", "2"),
        ("chapter", "7"),
        ("section", "16"),
    )
    assert resolved.move_clause_target_chapter == "9"

    applied = _apply_roman_transfer(
        _state(_part("2", _chapter("7", _section("16", "RIGHTSOURCE")))),
        strict=False,
        failed_ops_out=[],
    )

    assert applied.failures == ()
    assert applied.state.find_section_path("16", "7", "2") is None
    assert applied.state.find_section_path("16", "9", "2") is not None
    moves = [event for event in applied.migration_events if event.kind == "move"]
    assert [(event.from_address.path, event.to_address.path) for event in moves] == [
        (
            (("part", "2"), ("chapter", "7"), ("section", "16")),
            (("part", "2"), ("chapter", "9"), ("section", "16")),
        )
    ]
    assert moves[0].source_statute == "roman/16"
    assert moves[0].witness is not None
    assert moves[0].witness.get("relation") == "source_transfer_clause"


@pytest.mark.parametrize("strict", [False, True], ids=["compat", "strict"])
def test_roman_transfer_does_not_choose_an_unrelated_first_part(strict: bool) -> None:
    failures: list[FailedOp] = []
    applied = _apply_roman_transfer(
        _state(
            _part("1", _chapter("7", _section("16", "OTHERPART"))),
            _part("2", _chapter("7", _section("16", "RIGHTSOURCE"))),
        ),
        strict=strict,
        failed_ops_out=failures,
    )

    assert failures == []
    other_part = applied.state.find_section("16", "7", "1")
    assert other_part is not None and other_part.text == "OTHERPART"
    assert applied.state.find_section("16", "7", "2") is None
    assert applied.state.find_section("16", "9", "1") is None
    destination = applied.state.find_section("16", "9", "2")
    assert destination is not None and destination.text == "CREATED"
    moves = [event for event in applied.migration_events if event.kind == "move"]
    assert [(event.from_address.path, event.to_address.path) for event in moves] == [
        (
            (("part", "2"), ("chapter", "7"), ("section", "16")),
            (("part", "2"), ("chapter", "9"), ("section", "16")),
        )
    ]
    assert not any(
        finding.kind == "APPLY.FI_OCCUPANCY_POLICY_UNRESOLVED"
        for finding in applied.findings
    )


@pytest.mark.parametrize("strict", [False, True], ids=["compat", "strict"])
@pytest.mark.parametrize(
    "with_failure_sink", [False, True], ids=["no_sink", "sink"]
)
def test_source_relative_transfer_does_not_cross_repeated_physical_part(
    strict: bool,
    with_failure_sink: bool,
) -> None:
    """A chapter-only move stays under the physical source part occurrence."""
    state = _state(
        _part("2", _chapter("7", _section("16", "SOURCE"))),
        _part("2", _chapter("9", _section("8", "OTHER DESTINATION"))),
    )
    failures: list[FailedOp] | None = [] if with_failure_sink else None
    applied = _apply_roman_transfer(
        state,
        strict=strict,
        failed_ops_out=failures,
    )

    assert applied.state.ir == state.ir
    assert applied.migration_events == ()
    if with_failure_sink:
        assert [failure.reason_code for failure in failures or ()] == [
            "required_chapter_transfer_unresolved"
        ]
    else:
        assert applied.failures == ()
    assert any(
        finding.kind == "APPLY.CHAPTER_MEMBERSHIP_RESIDUAL"
        and finding.detail.get("reason_code")
        == ChapterMembershipSkipReason.MOVE_DESTINATION_UNAVAILABLE
        for finding in applied.findings
    )


@pytest.mark.parametrize("strict", [False, True], ids=["compat", "strict"])
@pytest.mark.parametrize(
    "with_failure_sink", [False, True], ids=["no_sink", "sink"]
)
def test_explicit_full_destination_can_bind_other_repeated_part(
    strict: bool,
    with_failure_sink: bool,
) -> None:
    """A typed full part/chapter destination is not source-relative."""
    transfer = _resolved(
        "explicit_other_repeated_part",
        "16",
        "9",
        part="2",
        destination_part="2",
        action=StructuralAction.REPLACE,
        op_type=OpType.REPLACE,
    )
    source_xml = (
        '<body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        "<part><num>II osa</num><chapter><num>9 luku</num>"
        "<section><num>16 §</num><content><p>CREATED</p></content>"
        "</section></chapter></part></body>"
    )
    state = _state(
        _part("2", _chapter("7", _section("16", "SOURCE"))),
        _part("2", _chapter("9", _section("8", "OTHER DESTINATION"))),
    )
    failures: list[FailedOp] | None = [] if with_failure_sink else None
    applied = _apply_roman_transfer(
        state,
        strict=strict,
        failed_ops_out=failures,
        operation_pair=(transfer.op, transfer),
        source_xml_text=source_xml,
    )

    assert applied.failures == ()
    if with_failure_sink:
        assert failures == []
    assert applied.state.find_section_path("16", "7", "2") is None
    destination = applied.state.find_section_path("16", "9", "2")
    assert destination is not None
    destination_node = applied.state.resolve(destination)
    assert destination_node is not None and destination_node.text == "CREATED"
    moves = [event for event in applied.migration_events if event.kind == "move"]
    assert [(event.from_address.path, event.to_address.path) for event in moves] == [
        (
            (("part", "2"), ("chapter", "7"), ("section", "16")),
            (("part", "2"), ("chapter", "9"), ("section", "16")),
        )
    ]


@pytest.mark.parametrize("explicit_full", [False, True], ids=["source_relative", "full_destination"])
def test_late_section_move_keeps_typed_destination_scope(
    explicit_full: bool,
) -> None:
    """The late section owner consumes the same physical destination binding."""
    destination_path = (
        (("part", "2"), ("chapter", "9"))
        if explicit_full
        else (("chapter", "9"),)
    )
    destination = LegalAddress(path=destination_path)
    target = LegalAddress(path=(("part", "2"), ("chapter", "9"), ("section", "16")))
    operation = AmendmentOp(
        op_id="late_typed_destination",
        op_type=OpType.REPLACE,
        **fi_section_target("16", chapter="9", part="2"),
        source_statute="1994/16",
        source_issue_date=dt.date(1994, 1, 1),
        lo=LegalOperation(
            op_id="late_typed_destination",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=target,
            payload=_section("16", "CREATED"),
            move_destination=destination,
        ),
    )
    state = _state(
        _part("2", _section("16", "SOURCE")),
        _part("2", _chapter("9", _section("8", "OTHER DESTINATION"))),
    )
    findings: list[SourcePathology] = []
    result = _apply_whole_section_op(
        state,
        operation,
        None,
        _section("16", "CREATED"),
        None,
        get_replay_profile("legal_pit"),
        "late_typed_destination",
        source_pathologies_out=findings,
    )
    assert result is not None
    if not explicit_full:
        assert result.ir == state.ir
        return
    first_part, second_part = result.ir.children
    assert first_part.children == ()
    destination_chapter = second_part.children[0]
    assert destination_chapter.children[-1].label == "16"
    assert destination_chapter.children[-1].text == "CREATED"


@pytest.mark.parametrize("strict", [False, True], ids=["compat", "strict"])
@pytest.mark.parametrize("source_chapter", [None, "7"], ids=["root", "chapter"])
@pytest.mark.parametrize(
    ("destination", "parents", "expected_parents"),
    [
        pytest.param(
            LegalAddress(path=(("chapter", "9"),)),
            (_chapter("9", _section("8", "NEIGHBOR")),),
            (_chapter("9", _section("8", "NEIGHBOR"), _section("16", "CREATED")),),
            id="unique",
        ),
        pytest.param(
            LegalAddress(path=(("chapter", "9"),)),
            (_chapter("9"), _chapter("9", _section("8", "NEIGHBOR"))),
            None,
            id="ambiguous",
        ),
        pytest.param(
            LegalAddress(path=(("part", "2"), ("chapter", "9"))),
            (_part("1", _chapter("9")), _part("2", _chapter("9"))),
            (_part("1", _chapter("9")), _part("2", _chapter("9", _section("16", "CREATED")))),
            id="explicit_part",
        ),
        pytest.param(
            LegalAddress(path=(("part", "2"), ("chapter", "9"))),
            (_part("1", _chapter("9")),),
            None,
            id="wrong_part",
        ),
        pytest.param(
            LegalAddress(path=(("chapter", "10"),)),
            (_chapter("9"),),
            None,
            id="contradictory_chapter",
        ),
        pytest.param(
            LegalAddress(path=(("chapter", "9"),), ordinals=((0, 2),)),
            (_chapter("9"),),
            None,
            id="missing_ordinal",
        ),
    ],
)
def test_late_section_move_from_partless_source(
    strict: bool,
    source_chapter: str | None,
    destination: LegalAddress,
    parents: tuple[IRNode, ...],
    expected_parents: tuple[IRNode, ...] | None,
) -> None:
    source = _section("16", "SOURCE")
    payload = _section("16", "CREATED")
    source_parent = (_chapter(source_chapter),) if source_chapter else ()
    source_branch = _chapter(source_chapter, source) if source_chapter else source
    state = _state(source_branch, *parents)
    op = AmendmentOp(
        op_id="late_partless_destination",
        op_type=OpType.REPLACE,
        **fi_section_target("16", chapter="9"),
        source_statute="1994/16",
        source_issue_date=dt.date(1994, 1, 1),
        lo=LegalOperation(
            op_id="late_partless_destination",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("chapter", "9"), ("section", "16"))),
            payload=payload,
            move_destination=destination,
        ),
    )

    rop = ResolvedOp.from_amendment_op(
        op=op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="16",
        target_chapter="9",
    )
    mutation_events: list[ApplyMutationEvent] = []
    pathologies: list[SourcePathology] = []
    sinks = ApplyResolvedOpSinks(
        mutation_events_out=mutation_events,
        source_pathologies_out=pathologies,
        findings_out=[],
    )
    result = apply_resolved_op_with_audit(
        ApplyResolvedOpRequest(
            state=state,
            ctx=StatuteContext(
                id="1978/38", title="Synthetic parent", base_ir=state.ir, base_xml_bytes=b"<body/>"
            ),
            rop=rop,
            amendment_id="1994/16",
            replay_mode="legal_pit",
            strict_profile=default_finland_strict_profile() if strict else None,
        ),
        sinks,
    )

    expected = state if expected_parents is None else _state(*source_parent, *expected_parents)
    assert result.state.ir == expected.ir
    (event,) = mutation_events
    assert event.helper == "_apply_whole_section_op"
    if expected_parents is None:
        assert sinks.write_receipts_out == []
        return
    assert result.landed_evidence is not None
    assert result.landed_evidence.audit.audit_status == "clean"
    assert [pathology.detail["recovery_kind"] for pathology in pathologies] == [
        "section_move_replace_destination_rebind",
    ]
    assert event.outcome == "applied"
    source_path = (("chapter", source_chapter),) if source_chapter else ()
    assert event.created_paths == (destination.path + (("section", "16"),),)
    assert event.removed_paths == (source_path + (("section", "16"),),)


@pytest.mark.parametrize("wrong_part", ["1", "3"], ids=["first_part", "last_part"])
@pytest.mark.parametrize("wrong_destination_text", [None, "WRONG"], ids=["empty", "occupied"])
@pytest.mark.parametrize("explicit_destination", [False, True], ids=["inherited_part", "typed_part"])
@pytest.mark.parametrize("strict", [False, True], ids=["compat", "strict"])
@pytest.mark.parametrize("with_failure_sink", [False, True], ids=["no_sink", "sink"])
def test_part_scoped_transfer_never_widens_to_wrong_part_chapter(
    wrong_part: str,
    wrong_destination_text: str | None,
    explicit_destination: bool,
    strict: bool,
    with_failure_sink: bool,
) -> None:
    operation_pair: tuple[AmendmentOp, ResolvedOp] | None = None
    if explicit_destination:
        transfer = _resolved(
            "explicit_destination_part",
            "16",
            "9",
            part="2",
            destination_part="2",
            action=StructuralAction.REPLACE,
            op_type=OpType.REPLACE,
        )
        operation_pair = (transfer.op, transfer)
    wrong_chapter = _chapter("9")
    if wrong_destination_text is not None:
        wrong_chapter = _chapter("9", _section("16", wrong_destination_text))
    failures: list[FailedOp] | None = [] if with_failure_sink else None
    applied = _apply_roman_transfer(
        _state(
            _part(wrong_part, wrong_chapter),
            _part("2", _chapter("7", _section("16", "SOURCE"))),
        ),
        strict=strict,
        failed_ops_out=failures,
        operation_pair=operation_pair,
    )

    assert applied.failures == ()
    assert applied.state.find_section_path("16", "7", "2") is None
    unrelated = applied.state.find_section_path("16", "9", wrong_part)
    if wrong_destination_text is None:
        assert unrelated is None
    else:
        assert unrelated is not None
        unrelated_node = applied.state.resolve(unrelated)
        assert unrelated_node is not None
        assert unrelated_node.text == wrong_destination_text
    destination = applied.state.find_section_path("16", "9", "2")
    assert destination is not None
    destination_node = applied.state.resolve(destination)
    assert destination_node is not None
    assert destination_node.text == "CREATED"
    moves = [event for event in applied.migration_events if event.kind == "move"]
    assert [(event.from_address.path, event.to_address.path) for event in moves] == [
        (
            (("part", "2"), ("chapter", "7"), ("section", "16")),
            (("part", "2"), ("chapter", "9"), ("section", "16")),
        )
    ]
    if with_failure_sink:
        assert failures == []


@pytest.mark.parametrize("strict", [False, True], ids=["compat", "strict"])
@pytest.mark.parametrize("with_failure_sink", [False, True], ids=["no_sink", "sink"])
def test_typed_transfer_with_missing_destination_part_withholds_without_widening(
    strict: bool,
    with_failure_sink: bool,
) -> None:
    transfer = _resolved(
        "missing_destination_part",
        "16",
        "9",
        part="2",
        destination_part="3",
        action=StructuralAction.REPLACE,
        op_type=OpType.REPLACE,
    )
    source_xml = (
        '<body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        "<part><num>III osa</num><chapter><num>9 luku</num>"
        "<section><num>16 §</num><content><p>CREATED</p></content>"
        "</section></chapter></part></body>"
    )
    state = _state(_part("2", _chapter("7", _section("16", "SOURCE"))))
    failures: list[FailedOp] | None = [] if with_failure_sink else None
    applied = _apply_roman_transfer(
        state,
        strict=strict,
        failed_ops_out=failures,
        operation_pair=(transfer.op, transfer),
        source_xml_text=source_xml,
    )

    assert applied.state.ir == state.ir
    assert not [event for event in applied.migration_events if event.kind == "move"]
    if with_failure_sink:
        assert [failure.reason_code for failure in failures or ()] == [
            "required_chapter_transfer_unresolved"
        ]
    else:
        assert applied.failures == ()


def test_explicit_typed_destination_part_survives_full_apply() -> None:
    transfer = _resolved(
        "explicit_destination_part",
        "16",
        "9",
        part="2",
        destination_part="2",
        action=StructuralAction.REPLACE,
        op_type=OpType.REPLACE,
    )
    failures: list[FailedOp] = []
    applied = _apply_roman_transfer(
        _state(_part("2", _chapter("7", _section("16", "RIGHTSOURCE")))),
        strict=False,
        failed_ops_out=failures,
        operation_pair=(transfer.op, transfer),
    )

    assert failures == []
    assert applied.state.find_section("16", "7", "2") is None
    destination = applied.state.find_section("16", "9", "2")
    assert destination is not None and destination.text == "CREATED"
    moves = [event for event in applied.migration_events if event.kind == "move"]
    assert len(moves) == 1
    assert moves[0].to_address.path == (
        ("part", "2"),
        ("chapter", "9"),
        ("section", "16"),
    )


@pytest.mark.parametrize("strict", [False, True], ids=["compat", "strict"])
@pytest.mark.parametrize(
    "with_failure_sink", [False, True], ids=["no_sink", "sink"]
)
def test_typed_destination_binds_matching_source_part_over_other_part(
    strict: bool,
    with_failure_sink: bool,
) -> None:
    transfer = _resolved(
        "typed_destination_with_other_part",
        "16",
        "9",
        part="2",
        destination_part="2",
        action=StructuralAction.REPLACE,
        op_type=OpType.REPLACE,
    )
    source_xml = """
      <body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
        <part>
          <num>I osa</num>
          <chapter><num>9 luku</num>
            <section><num>16 §</num><content><p>OTHER</p></content></section>
          </chapter>
        </part>
        <part>
          <num>II osa</num>
          <chapter><num>9 luku</num>
            <section><num>16 §</num><content><p>CREATED</p></content></section>
          </chapter>
        </part>
      </body>
    """
    failures: list[FailedOp] | None = [] if with_failure_sink else None
    applied = _apply_roman_transfer(
        _state(
            _part(
                "1",
                _chapter("7", _section("16", "OTHER SOURCE")),
                _chapter("9", _section("16", "OTHER DESTINATION")),
            ),
            _part("2", _chapter("7", _section("16", "RIGHT SOURCE"))),
        ),
        strict=strict,
        failed_ops_out=failures,
        operation_pair=(transfer.op, transfer),
        source_xml_text=source_xml,
    )

    assert applied.failures == ()
    assert failures == [] if with_failure_sink else failures is None
    assert applied.state.find_section("16", "7", "2") is None
    destination = applied.state.find_section("16", "9", "2")
    assert destination is not None and destination.text == "CREATED"
    other_source = applied.state.find_section("16", "7", "1")
    assert other_source is not None and other_source.text == "OTHER SOURCE"
    other_destination = applied.state.find_section("16", "9", "1")
    assert other_destination is not None and other_destination.text == "OTHER DESTINATION"
    moves = [event for event in applied.migration_events if event.kind == "move"]
    assert [(event.from_address.path, event.to_address.path) for event in moves] == [
        (
            (("part", "2"), ("chapter", "7"), ("section", "16")),
            (("part", "2"), ("chapter", "9"), ("section", "16")),
        )
    ]
    bound = [
        finding
        for finding in applied.findings
        if finding.kind == "APPLY.CHAPTER_MEMBERSHIP_RESIDUAL"
        and finding.detail.get("reason_code")
        == ChapterMembershipSkipReason.TARGET_BOUND_CHAPTER_DECLARATION
    ]
    assert len(bound) == 1
    assert bound[0].detail["part_label"] == "2"
    assert "competing owners=1/9,2/9" in bound[0].detail["detail"]


@pytest.mark.parametrize("strict", [False, True], ids=["compat", "strict"])
@pytest.mark.parametrize(
    "with_failure_sink", [False, True], ids=["no_sink", "sink"]
)
def test_same_part_duplicate_destination_remains_withheld(
    strict: bool,
    with_failure_sink: bool,
) -> None:
    transfer = _resolved(
        "same_part_duplicate_destination",
        "16",
        "9",
        part="2",
        destination_part="2",
        action=StructuralAction.REPLACE,
        op_type=OpType.REPLACE,
    )
    source_xml = """
      <body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
        <part>
          <num>II osa</num>
          <chapter><num>9 luku</num>
            <section><num>16 §</num><content><p>FIRST</p></content></section>
          </chapter>
        </part>
        <part>
          <num>II osa</num>
          <chapter><num>9 luku</num>
            <section><num>16 §</num><content><p>SECOND</p></content></section>
          </chapter>
        </part>
      </body>
    """
    state = _state(_part("2", _chapter("7", _section("16", "SOURCE"))))
    failures: list[FailedOp] | None = [] if with_failure_sink else None
    applied = _apply_roman_transfer(
        state,
        strict=strict,
        failed_ops_out=failures,
        operation_pair=(transfer.op, transfer),
        source_xml_text=source_xml,
    )

    assert applied.state.ir == state.ir
    assert not [event for event in applied.migration_events if event.kind == "move"]
    if with_failure_sink:
        assert [failure.reason_code for failure in failures or ()] == [
            "required_chapter_transfer_unresolved"
        ]
    else:
        assert applied.failures == ()
    residual = next(
        finding
        for finding in applied.findings
        if finding.kind == "APPLY.CHAPTER_MEMBERSHIP_RESIDUAL"
        and finding.detail.get("required_transfer")
    )
    assert residual.detail["reason_code"] == "move_destination_not_bound"


@pytest.mark.parametrize("strict", [False, True], ids=["compat", "strict"])
@pytest.mark.parametrize(
    "with_failure_sink", [False, True], ids=["no_sink", "sink"]
)
def test_single_wrong_source_part_remains_withheld(
    strict: bool,
    with_failure_sink: bool,
) -> None:
    transfer = _resolved(
        "wrong_source_part",
        "16",
        "9",
        part="2",
        destination_part="2",
        action=StructuralAction.REPLACE,
        op_type=OpType.REPLACE,
    )
    source_xml = """
      <body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
        <part>
          <num>I osa</num>
          <chapter><num>9 luku</num>
            <section><num>16 §</num><content><p>WRONG PART</p></content></section>
          </chapter>
        </part>
      </body>
    """
    state = _state(_part("2", _chapter("7", _section("16", "SOURCE"))))
    failures: list[FailedOp] | None = [] if with_failure_sink else None
    applied = _apply_roman_transfer(
        state,
        strict=strict,
        failed_ops_out=failures,
        operation_pair=(transfer.op, transfer),
        source_xml_text=source_xml,
    )

    assert applied.state.ir == state.ir
    assert not [event for event in applied.migration_events if event.kind == "move"]
    if with_failure_sink:
        assert [failure.reason_code for failure in failures or ()] == [
            "required_chapter_transfer_unresolved"
        ]
    else:
        assert applied.failures == ()
    assert any(
        finding.kind == "APPLY.CHAPTER_MEMBERSHIP_RESIDUAL"
        and finding.detail.get("reason_code") == "move_destination_not_bound"
        and finding.detail.get("required_transfer")
        for finding in applied.findings
    )


@pytest.mark.parametrize("strict", [False, True], ids=["compat", "strict"])
@pytest.mark.parametrize(
    "with_failure_sink", [False, True], ids=["no_sink", "sink"]
)
@pytest.mark.parametrize(
    "duplicate_scope", ["parts", "chapters", "unscoped_chapters"]
)
def test_source_insert_with_ambiguous_physical_parent_is_no_write(
    strict: bool,
    with_failure_sink: bool,
    duplicate_scope: str,
) -> None:
    """FI-APPLY-TARGET-PARENT-02A: source fold never picks first parent."""
    from lawvm.finland.compile_amendment import compile_amendment_ops
    from lawvm.finland.frontend_compile import normalize_and_compile_ops
    from lawvm.finland.strict_profile import default_finland_strict_profile

    if duplicate_scope == "unscoped_chapters":
        johto = "lisätään 9 lukuun uusi 16 § seuraavasti:"
        source_xml = etree.fromstring(
            b'<body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
            b"<chapter><num>9 luku</num>"
            b"<section><num>16 &#167;</num><content><p>SOURCE-PAYLOAD</p>"
            b"</content></section></chapter></body>"
        )
    else:
        johto = "lisätään II osan 9 lukuun uusi 16 § seuraavasti:"
        source_xml = etree.fromstring(
            b'<body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
            b"<part><num>II osa</num><chapter><num>9 luku</num>"
            b"<section><num>16 &#167;</num><content><p>SOURCE-PAYLOAD</p>"
            b"</content></section></chapter></part></body>"
        )
    source_model = AmendmentSourceModel.from_tree(
        source_xml,
        source_ref="synthetic-parent/insert",
        source_bytes=etree.tostring(source_xml),
    )
    if duplicate_scope == "parts":
        base = _state(
            _part("1", _chapter("9", _section("1", "OTHER-PART"))),
            _part("2", _chapter("9", _section("1", "FIRST-PART2"))),
            _part("2", _chapter("9", _section("1", "SECOND-PART2"))),
        )
    elif duplicate_scope == "unscoped_chapters":
        base = _state(
            _part("1", _chapter("9", _section("1", "OTHER-PART"))),
            _part(
                "2",
                _chapter("9", _section("1", "FIRST-CHAPTER")),
                _chapter("9", _section("1", "SECOND-CHAPTER")),
            ),
        )
    else:
        base = _state(
            _part("1", _chapter("9", _section("1", "OTHER-PART"))),
            _part(
                "2",
                _chapter("9", _section("1", "FIRST-CHAPTER")),
                _chapter("9", _section("1", "SECOND-CHAPTER")),
            ),
        )

    phase = normalize_and_compile_ops(
        johto,
        source_xml,
        base,
        amendment_id="synthetic-parent/insert",
        source_title="Synthetic parent binding",
        used_preamble_body_fallback=False,
        parent_id="synthetic-parent",
        source_model=source_model,
    )
    compiled = compile_amendment_ops(
        base,
        phase.output,
        source_model,
        johto,
        "legal_pit",
        strict_profile=None,
        source_ref="synthetic-parent/insert",
        source_title="Synthetic parent binding",
        target_statute="synthetic-parent",
    )
    assert len(phase.output) == 1
    assert len(compiled.output) == 1

    failures = [] if with_failure_sink else None
    receipts = []
    audits = []
    findings = []
    mutation_events = []
    source_pathologies = []
    applied = _apply_ops_to_tree_typed(
        ApplyOpsRequest(
            state=base,
            ctx=StatuteContext(
                id="synthetic-parent",
                title="Synthetic parent",
                base_ir=base.ir,
                base_xml_bytes=b"<body/>",
            ),
            resolved=list(compiled.output),
            ops=list(phase.output),
            source_model=source_model,
            johto=johto,
            amendment_id="synthetic-parent/insert",
            source_title="Synthetic parent binding",
            amendment_issue_date=None,
            amendment_effective_date=None,
            amendment_expiry_date=None,
            replay_mode="legal_pit",
            strict_profile=(default_finland_strict_profile() if strict else None),
            vts_ops_enrich_done=False,
        ),
        ApplyOpsSinks(
            failed_ops_out=failures,
            findings_out=findings,
            write_receipts_out=receipts,
            write_audits_out=audits,
            mutation_events_out=mutation_events,
            migration_ledger=MigrationLedger(),
            source_pathologies_out=source_pathologies,
        ),
    )

    assert applied.ir == base.ir
    assert receipts == []
    assert audits == []
    assert not [event for event in mutation_events if event.outcome == "applied"]


def test_source_insert_with_one_physical_parent_lands_in_typed_part() -> None:
    """The same source construction still writes with one physical parent."""
    from lawvm.finland.compile_amendment import compile_amendment_ops
    from lawvm.finland.frontend_compile import normalize_and_compile_ops

    johto = "lisätään II osan 9 lukuun uusi 16 § seuraavasti:"
    source_xml = etree.fromstring(
        b'<body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        b"<part><num>II osa</num><chapter><num>9 luku</num>"
        b"<section><num>16 &#167;</num><content><p>SOURCE-PAYLOAD</p>"
        b"</content></section></chapter></part></body>"
    )
    source_model = AmendmentSourceModel.from_tree(
        source_xml,
        source_ref="synthetic-parent/insert-positive",
        source_bytes=etree.tostring(source_xml),
    )
    base = _state(
        _part("1", _chapter("9", _section("1", "WRONG-PART"))),
        _part("2", _chapter("9", _section("1", "RIGHT-PART"))),
    )
    phase = normalize_and_compile_ops(
        johto,
        source_xml,
        base,
        amendment_id="synthetic-parent/insert-positive",
        source_title="Synthetic parent binding",
        used_preamble_body_fallback=False,
        parent_id="synthetic-parent",
        source_model=source_model,
    )
    compiled = compile_amendment_ops(
        base,
        phase.output,
        source_model,
        johto,
        "legal_pit",
        strict_profile=None,
        source_ref="synthetic-parent/insert-positive",
        source_title="Synthetic parent binding",
        target_statute="synthetic-parent",
    )
    receipts = []
    mutation_events = []
    applied = _apply_ops_to_tree_typed(
        ApplyOpsRequest(
            state=base,
            ctx=StatuteContext(
                id="synthetic-parent",
                title="Synthetic parent",
                base_ir=base.ir,
                base_xml_bytes=b"<body/>",
            ),
            resolved=list(compiled.output),
            ops=list(phase.output),
            source_model=source_model,
            johto=johto,
            amendment_id="synthetic-parent/insert-positive",
            source_title="Synthetic parent binding",
            amendment_issue_date=None,
            amendment_effective_date=None,
            amendment_expiry_date=None,
            replay_mode="legal_pit",
            strict_profile=None,
            vts_ops_enrich_done=False,
        ),
        ApplyOpsSinks(
            failed_ops_out=[],
            findings_out=[],
            write_receipts_out=receipts,
            mutation_events_out=mutation_events,
            migration_ledger=MigrationLedger(),
        ),
    )

    destination = applied.find_section_path("16", "9", "2")
    assert destination is not None
    assert applied.find_section_path("16", "9", "1") is None
    assert len(receipts) == 1
    assert any(event.outcome == "applied" for event in mutation_events)


def test_typed_pseudo_destination_binds_matching_part_over_other_part() -> None:
    transfer = _resolved(
        "typed_pseudo_destination_with_other_part",
        "16",
        "9",
        part="2",
        destination_part="2",
        action=StructuralAction.REPLACE,
        op_type=OpType.REPLACE,
    )
    result = precreate_apply_chapters(
        PrecreateApplyChaptersRequest(
            state=_state(_part("2", _chapter("7", _section("16", "SOURCE")))),
            resolved=[transfer],
            amendment_id="1994/16",
            vts_ops_enrich_done=False,
            source_pseudo_chapters=(
                SourcePseudoChapter("1", "9", "9 luku"),
                SourcePseudoChapter("2", "9", "9 luku"),
            ),
        )
    )

    assert [(ref.part_label, ref.chapter_label) for ref in result.pseudo_chapter_refs] == [
        ("2", "9")
    ]
    assert result.state.find_chapter("9") is not None
    assert not [
        residual
        for residual in result.membership_residuals
        if residual.required_transfer
    ]
    target_bound = [
        residual
        for residual in result.membership_residuals
        if residual.reason is ChapterMembershipSkipReason.TARGET_BOUND_CHAPTER_DECLARATION
    ]
    assert len(target_bound) == 1
    assert target_bound[0].part_label == "2"
    assert any(
        residual.reason is ChapterMembershipSkipReason.AMBIGUOUS_CHAPTER_SCOPE
        and residual.part_label == "1"
        for residual in result.membership_residuals
    )


@pytest.mark.parametrize("strict", [False, True], ids=["compat", "strict"])
@pytest.mark.parametrize(
    "with_failure_sink", [False, True], ids=["no_sink", "sink"]
)
def test_competing_pseudo_part_does_not_change_full_apply_destination(
    strict: bool,
    with_failure_sink: bool,
) -> None:
    transfer = _resolved(
        "typed_destination_with_pseudo_other_part",
        "16",
        "9",
        part="2",
        destination_part="2",
        action=StructuralAction.REPLACE,
        op_type=OpType.REPLACE,
    )
    source_xml = """
      <body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
        <part>
          <num>I osa</num>
          <chapter><num>8 luku</num>
            <section><num>9 luku</num><content><p>OTHER PSEUDO</p></content></section>
          </chapter>
        </part>
        <part>
          <num>II osa</num>
          <chapter><num>9 luku</num>
            <section><num>16 §</num><content><p>CREATED</p></content></section>
          </chapter>
        </part>
      </body>
    """
    state = _state(
        _part("1", _chapter("8")),
        _part("2", _chapter("7", _section("16", "SOURCE"))),
    )
    failures: list[FailedOp] | None = [] if with_failure_sink else None
    applied = _apply_roman_transfer(
        state,
        strict=strict,
        failed_ops_out=failures,
        operation_pair=(transfer.op, transfer),
        source_xml_text=source_xml,
    )

    assert applied.failures == ()
    assert failures == [] if with_failure_sink else failures is None
    assert applied.state.find_section("16", "7", "2") is None
    destination = applied.state.find_section("16", "9", "2")
    assert destination is not None and destination.text == "CREATED"
    assert applied.state.find_section("16", "9", "1") is None
    moves = [event for event in applied.migration_events if event.kind == "move"]
    assert [(event.from_address.path, event.to_address.path) for event in moves] == [
        (
            (("part", "2"), ("chapter", "7"), ("section", "16")),
            (("part", "2"), ("chapter", "9"), ("section", "16")),
        )
    ]
    assert any(
        finding.kind == "APPLY.CHAPTER_MEMBERSHIP_RESIDUAL"
        and finding.detail.get("reason_code")
        == ChapterMembershipSkipReason.AMBIGUOUS_CHAPTER_SCOPE
        and "pseudo-marker shell withheld" in finding.detail.get("detail", "")
        for finding in applied.findings
    )


@pytest.mark.parametrize("destination_text", ["DESTINATION", "SOURCE"])
@pytest.mark.parametrize("strict", [False, True], ids=["compat", "strict"])
def test_occupied_transfer_destination_withholds_move_and_replacement(
    destination_text: str,
    strict: bool,
) -> None:
    failures: list[FailedOp] = []
    applied = _apply_roman_transfer(
        _state(
            _part(
                "2",
                _chapter("7", _section("16", "SOURCE")),
                _chapter("9", _section("16", destination_text)),
            )
        ),
        strict=strict,
        failed_ops_out=failures,
    )

    assert [failure.reason_code for failure in failures] == [
        "required_chapter_transfer_unresolved"
    ]
    source = applied.state.find_section("16", "7", "2")
    destination = applied.state.find_section("16", "9", "2")
    assert source is not None and source.text == "SOURCE"
    assert destination is not None and destination.text == destination_text
    assert not [event for event in applied.migration_events if event.kind == "move"]
    assert any(
        finding.kind == "APPLY.CHAPTER_MEMBERSHIP_RESIDUAL"
        and finding.blocking
        for finding in applied.findings
    )
    assert not any(
        finding.kind == "APPLY.FI_OCCUPANCY_POLICY_UNRESOLVED"
        for finding in applied.findings
    )


@pytest.mark.parametrize("strict", [False, True], ids=["compat", "strict"])
def test_occupied_transfer_does_not_leak_when_failure_sink_is_omitted(
    strict: bool,
) -> None:
    applied = _apply_roman_transfer(
        _state(
            _part(
                "2",
                _chapter("7", _section("16", "SOURCE")),
                _chapter("9", _section("16", "DESTINATION")),
            )
        ),
        strict=strict,
        failed_ops_out=None,
    )

    assert applied.failures == ()
    source = applied.state.find_section("16", "7", "2")
    destination = applied.state.find_section("16", "9", "2")
    assert source is not None and source.text == "SOURCE"
    assert destination is not None and destination.text == "DESTINATION"
    assert not [event for event in applied.migration_events if event.kind == "move"]


@pytest.mark.parametrize("strict", [False, True], ids=["compat", "strict"])
def test_ambiguous_destination_declaration_withholds_full_apply(strict: bool) -> None:
    transfer = _resolved(
        "ambiguous_destination",
        "16",
        "9",
        source_chapter="7",
    )
    source_xml = (
        '<body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        "<part><num>I osa</num><chapter><num>9 luku</num>"
        "<section><num>16 §</num><content><p>CREATED</p></content>"
        "</section></chapter></part>"
        "<part><num>II osa</num><chapter><num>9 luku</num>"
        "<section><num>16 §</num><content><p>CREATED</p></content>"
        "</section></chapter></part></body>"
    )
    failures: list[FailedOp] = []
    applied = _apply_roman_transfer(
        _state(_chapter("7", _section("16", "SOURCE"))),
        strict=strict,
        failed_ops_out=failures,
        operation_pair=(transfer.op, transfer),
        source_xml_text=source_xml,
        johto=(
            "muutetaan 7 luvun 16 §, joka samalla siirretään 9 lukuun "
            "seuraavasti:"
        ),
    )

    assert [failure.reason_code for failure in failures] == [
        "required_chapter_transfer_unresolved"
    ]
    source = applied.state.find_section("16", "7")
    assert source is not None and source.text == "SOURCE"
    assert applied.state.find_section("16", "9", "1") is None
    assert applied.state.find_section("16", "9", "2") is None
    assert not [event for event in applied.migration_events if event.kind == "move"]


@pytest.mark.parametrize("strict", [False, True], ids=["compat", "strict"])
def test_missing_destination_declaration_withholds_full_apply(strict: bool) -> None:
    transfer = _resolved(
        "missing_destination",
        "16",
        "9",
        part="2",
    )
    source_xml = (
        '<body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        "<chapter><num>8 luku</num><section><num>1 §</num>"
        "<content><p>OTHER</p></content></section></chapter></body>"
    )
    failures: list[FailedOp] = []
    applied = _apply_roman_transfer(
        _state(_part("2", _chapter("7", _section("16", "SOURCE")))),
        strict=strict,
        failed_ops_out=failures,
        operation_pair=(transfer.op, transfer),
        source_xml_text=source_xml,
        johto=(
            "muutetaan II osan 7 luvun 16 §, joka samalla siirretään "
            "9 lukuun seuraavasti:"
        ),
    )

    assert [failure.reason_code for failure in failures] == [
        "required_chapter_transfer_unresolved"
    ]
    source = applied.state.find_section("16", "7", "2")
    assert source is not None and source.text == "SOURCE"
    assert applied.state.find_section("16", "9", "2") is None
    assert not [event for event in applied.migration_events if event.kind == "move"]


@pytest.mark.parametrize("strict", [False, True], ids=["compat", "strict"])
def test_roman_missing_source_part_withholds_move_in_both_profiles(strict: bool) -> None:
    failures: list[FailedOp] = []
    applied = _apply_roman_transfer(
        _state(_part("1", _chapter("7", _section("16", "WRONGSOURCE")))),
        strict=strict,
        failed_ops_out=failures,
    )

    assert [failure.reason_code for failure in failures] == [
        "required_chapter_transfer_unresolved"
    ]
    assert failures[0].target_part == "2"
    assert failures[0].target_chapter == "7"
    assert applied.state.find_section_path("16", "7", "1") is not None
    assert applied.state.find_section_path("16", "9", "2") is None
    assert not [event for event in applied.migration_events if event.kind == "move"]
    assert any(
        finding.kind == "APPLY.CHAPTER_MEMBERSHIP_RESIDUAL"
        and finding.blocking
        for finding in applied.findings
    )


def test_roman_missing_source_does_not_leak_when_failure_sink_is_omitted() -> None:
    applied = _apply_roman_transfer(
        _state(_part("1", _chapter("7", _section("16", "WRONGSOURCE")))),
        strict=False,
        failed_ops_out=None,
    )

    assert applied.failures == ()
    assert applied.state.find_section_path("16", "7", "1") is not None
    assert applied.state.find_section_path("16", "9", "2") is None
    assert not [event for event in applied.migration_events if event.kind == "move"]


def _transfer_matrix_source_xml(destination_kind: str) -> str:
    if destination_kind == "missing":
        return (
            '<body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
            "<chapter><num>8 luku</num><section><num>1 §</num>"
            "<content><p>OTHER</p></content></section></chapter></body>"
        )
    if destination_kind == "ambiguous":
        return (
            '<body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
            "<part><num>I osa</num><chapter><num>9 luku</num>"
            "<section><num>16 §</num><content><p>CREATED</p></content>"
            "</section></chapter></part>"
            "<part><num>II osa</num><chapter><num>9 luku</num>"
            "<section><num>16 §</num><content><p>CREATED</p></content>"
            "</section></chapter></part></body>"
        )
    return (
        '<body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        "<chapter><num>9 luku</num><section><num>16 §</num>"
        "<content><p>CREATED</p></content></section></chapter></body>"
    )


def _transfer_matrix_state(source_kind: str, destination_kind: str) -> ReplayState:
    if source_kind == "missing":
        source_nodes = (_chapter("7", _section("1", "UNCHANGED")),)
    else:
        source_nodes = (
            _part(
                "2",
                _chapter("7", _section("16", "FIRST")),
                _chapter("7", _section("16", "SECOND")),
            ),
        )
    if destination_kind == "occupied":
        source_nodes = (
            *source_nodes,
            _part("2", _chapter("9", _section("16", "DESTINATION"))),
        )
    return _state(*source_nodes)


@pytest.mark.parametrize("source_kind", ["missing", "ambiguous"])
@pytest.mark.parametrize(
    "destination_kind",
    ["missing", "ambiguous", "occupied", "unique"],
)
@pytest.mark.parametrize("strict", [False, True], ids=["compat", "strict"])
@pytest.mark.parametrize("with_failure_sink", [False, True], ids=["no_sink", "sink"])
def test_unavailable_source_never_leaks_across_destination_bindings(
    source_kind: str,
    destination_kind: str,
    strict: bool,
    with_failure_sink: bool,
) -> None:
    state = _transfer_matrix_state(source_kind, destination_kind)
    failures: list[FailedOp] | None = [] if with_failure_sink else None
    applied = _apply_roman_transfer(
        state,
        strict=strict,
        failed_ops_out=failures,
        source_xml_text=_transfer_matrix_source_xml(destination_kind),
    )

    assert applied.state.ir == state.ir
    assert not [event for event in applied.migration_events if event.kind == "move"]
    if with_failure_sink:
        assert [failure.reason_code for failure in failures or ()] == [
            "required_chapter_transfer_unresolved"
        ]
    else:
        assert applied.failures == ()


@pytest.mark.parametrize("strict", [False, True], ids=["compat", "strict"])
@pytest.mark.parametrize("with_failure_sink", [False, True], ids=["no_sink", "sink"])
def test_no_source_chapter_population_still_withholds_unbound_transfer(
    strict: bool,
    with_failure_sink: bool,
) -> None:
    state = _transfer_matrix_state("missing", "missing")
    failures: list[FailedOp] | None = [] if with_failure_sink else None
    applied = _apply_roman_transfer(
        state,
        strict=strict,
        failed_ops_out=failures,
        source_xml_text=(
            '<body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
            "</body>"
        ),
    )

    assert applied.state.ir == state.ir
    assert not [event for event in applied.migration_events if event.kind == "move"]
    if with_failure_sink:
        assert [failure.reason_code for failure in failures or ()] == [
            "required_chapter_transfer_unresolved"
        ]
    else:
        assert applied.failures == ()


@dataclass(frozen=True, slots=True)
class _AppliedWave:
    state: ReplayState
    migration_events: tuple[MigrationEvent, ...]
    findings: tuple[Finding, ...]


class _StopAfterAmendment(BaseException):
    pass


def _apply_archived_amendment_wave(
    monkeypatch: pytest.MonkeyPatch,
    parent_id: str,
    amendment_id: str,
) -> _AppliedWave:
    """Run one archived amendment through the native process/apply consumer."""
    import lawvm.finland.process_pipeline as process_pipeline
    from tests.corpus_pin_helpers import replay_xml_for_test

    production_process = process_pipeline.process_muutoslaki
    applied: list[ReplayState] = []

    def observed_process(request, sinks=None) -> PhaseResult[ReplayState]:
        if applied:
            raise _StopAfterAmendment(amendment_id)
        result = production_process(request, sinks)
        if request.amendment_id == amendment_id:
            applied.append(result.output)
        return result

    monkeypatch.setattr(process_pipeline, "process_muutoslaki", observed_process)
    migration_events: list[MigrationEvent] = []
    findings: list[Finding] = []
    with pytest.raises(_StopAfterAmendment):
        replay_xml_for_test(
            parent_id,
            mode="legal_pit",
            quiet=True,
            migration_ledger=migration_events,
            checkpoint_findings_out=findings,
        )
    assert len(applied) == 1
    return _AppliedWave(
        state=applied[0],
        migration_events=tuple(migration_events),
        findings=tuple(findings),
    )


def test_real_archive_transfer_reaches_native_apply_with_source_provenance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wave = _apply_archived_amendment_wave(monkeypatch, "2013/588", "2019/108")

    moves = [
        event
        for event in wave.migration_events
        if event.source_statute == "2019/108"
        and event.kind == "move"
        and event.witness is not None
        and event.witness.get("rule_id")
        == "fi.chapter_membership_migration_from_source_starts"
    ]
    assert [(event.from_address.path, event.to_address.path) for event in moves] == [
        (
            (("part", "4"), ("chapter", "11"), ("section", "76")),
            (("part", "4"), ("chapter", "11a"), ("section", "76")),
        )
    ]
    assert moves[0].witness is not None
    assert moves[0].witness.get("relation") == "source_transfer_clause"
    assert wave.state.find_section_path("76", "11a") is not None
    assert wave.state.find_section_path("76", "11") is None


@pytest.mark.parametrize("strict", [False, True])
@pytest.mark.parametrize("with_failure_sink", [False, True])
@pytest.mark.parametrize("case", [
    "complete_leaf", "family_ambiguous", "base_live_unique", "base_live_ambiguous",
    "second_complete_parent", "exact_part_wins", "normalized_complete_parent",
    "normalized_chapter", "absent_parent", "unscoped_family_ambiguous",
])
def test_source_section_write_keeps_complete_physical_binding(
    case: str, strict: bool, with_failure_sink: bool,
) -> None:
    """02B–F: parsing through the full fold preserves binding and refusal facts."""
    from lawvm.core.ir_helpers import irnode_to_text
    from lawvm.finland.compile_amendment import compile_amendment_ops
    from lawvm.finland.frontend_compile import normalize_and_compile_ops
    from lawvm.finland.strict_profile import default_finland_strict_profile

    label = "4a" if "family_ambiguous" in case else "33"
    action = "muutetaan" if case.startswith("base_live") else "lisätään"
    new = "" if action == "muutetaan" else "uusi "
    johto = f"{action} II osan 9 lukuun {new}{label} § seuraavasti:"
    if action == "muutetaan":
        johto = f"muutetaan II osan 9 luvun {label} § seuraavasti:"
    if case == "unscoped_family_ambiguous":
        johto = "lisätään uusi 4 a § seuraavasti:"
    source_xml = etree.fromstring((
        '<body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        '<part><num>II osa</num><chapter><num>9 luku</num>'
        f'<section><num>{label} §</num><content><p>SOURCE-PAYLOAD</p>'
        '</content></section></chapter></part></body>'
    ).encode())
    if case in {"normalized_chapter", "absent_parent", "unscoped_family_ambiguous"}:
        # The clause names the parent; the payload does not create a container.
        source_xml = etree.fromstring((
            '<body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
            f'<section><num>{label} §</num><content><p>SOURCE-PAYLOAD</p>'
            '</content></section></body>'
        ).encode())
    source_model = AmendmentSourceModel.from_tree(
        source_xml, source_ref="synthetic-parent/binding",
        source_bytes=etree.tostring(source_xml),
    )
    if case == "complete_leaf":
        base = _state(_part("2", _chapter("9", _section("10", "FIRST"))),
                      _part("2", _chapter("9", _section("33", "OLD"))))
    elif case == "unscoped_family_ambiguous":
        base = _state(_part("2", _chapter("9", _section("4", "FIRST"))),
                      _part("3", _chapter("8", _section("4", "SECOND"))))
    elif case == "family_ambiguous":
        base = _state(_part("2", _chapter("9", _section("4", "FIRST"))),
                      _part("2", _chapter("9", _section("4", "SECOND"))))
    elif case == "base_live_ambiguous":
        base = _state(_part("2", _chapter("9", _section("10", "FIRST"))),
                      _part("2", _chapter("9", _section("33", "OLD"))))
    elif case == "base_live_unique":
        base = _state(_part("2", _chapter("5", _section("10", "FIRST"))),
                      _part("2", _chapter("9", _section("33", "OLD"))))
    elif case == "second_complete_parent":
        base = _state(_part("2", _chapter("5", _section("10", "FIRST"))),
                      _part("2", _chapter("9", _section("11", "SECOND"))))
    elif case == "exact_part_wins":
        base = _state(_part("II", _chapter("9", _section("10", "FIRST"))),
                      _part("2", _chapter("9", _section("11", "SECOND"))))
    elif case == "normalized_complete_parent":
        base = _state(_part("2", _chapter("5", _section("10", "FIRST"))),
                      _part("II", _chapter("9", _section("11", "SECOND"))))
    elif case == "normalized_chapter":
        base = _state(_part("2", _chapter("9luku", _section("10", "FIRST"))))
    else:
        base = _state(_part("2", _chapter("5", _section("10", "FIRST"))))
    live = base
    if case.startswith("base_live"):
        second = base.ir.children[1]
        live = _state(base.ir.children[0], _part(
            "2", _chapter(second.children[0].label or "", _section("11", "SECOND")),
        ))
    phase = normalize_and_compile_ops(
        johto, source_xml, base, amendment_id="synthetic-parent/binding",
        source_title="Synthetic binding", used_preamble_body_fallback=False,
        parent_id="synthetic-parent", source_model=source_model,
    )
    compiled = compile_amendment_ops(
        base, phase.output, source_model, johto, "legal_pit", strict_profile=None,
        source_ref="synthetic-parent/binding", source_title="Synthetic binding",
        target_statute="synthetic-parent",
    )
    assert len(phase.output) == len(compiled.output) == 1
    receipts = []
    pathologies = []
    failures = [] if with_failure_sink else None
    applied = _apply_ops_to_tree_typed(
        ApplyOpsRequest(
            state=live,
            ctx=StatuteContext(id="synthetic-parent", title="Synthetic", base_ir=base.ir,
                              base_xml_bytes=b"<body/>"),
            resolved=list(compiled.output), ops=list(phase.output), source_model=source_model,
            johto=johto, amendment_id="synthetic-parent/binding", source_title="Synthetic binding",
            amendment_issue_date=None, amendment_effective_date=None, amendment_expiry_date=None,
            replay_mode="legal_pit", vts_ops_enrich_done=False,
            strict_profile=default_finland_strict_profile() if strict else None,
        ),
        ApplyOpsSinks(
            failed_ops_out=failures, write_receipts_out=receipts,
            source_pathologies_out=pathologies, findings_out=[],
            mutation_events_out=[], migration_ledger=MigrationLedger(),
        ),
    )
    if case in {"family_ambiguous", "base_live_ambiguous", "absent_parent", "unscoped_family_ambiguous"}:
        assert applied.ir == live.ir
        assert receipts == []
        if case not in {"base_live_ambiguous", "unscoped_family_ambiguous"}:
            code = ("SECTION_INSERT_SCOPED_PARENT_ABSENT" if case == "absent_parent"
                    else "SECTION_INSERT_SCOPED_PARENT_AMBIGUOUS")
            assert any(p.code == code for p in pathologies)
            p = next(p for p in pathologies if p.code == code)
            assert p.detail["candidate_count"] == (0 if case == "absent_parent" else 2)
            from lawvm.finland.source_pathology_proof_registry import source_pathology_proof_rule
            rule = source_pathology_proof_rule(code)
            assert rule.strict_disposition == "block"
            from lawvm.finland.pathology_failed_op_projector import (
                source_pathology_execution_authorization, source_pathology_frontier_work_item,
            )
            authorization = source_pathology_execution_authorization(p)
            frontier = source_pathology_frontier_work_item(p, statute_id="synthetic-parent")
            assert authorization.required_proofs == rule.required_proofs
            assert not frontier.executable
            assert not frontier.effect_execution_authorization
            assert ("container_absence_proof" in rule.required_proofs) == (case == "absent_parent")
            if case == "family_ambiguous":
                assert "unique_physical_parent_binding_proof" in rule.required_proofs
        return
    ordinal = 0 if case == "normalized_chapter" else 1
    if ordinal:
        assert applied.ir.children[0] == live.ir.children[0]
    assert "SOURCE-PAYLOAD" in irnode_to_text(applied.ir.children[ordinal])
    assert len(receipts) == 1
    raw_part = "II" if case == "normalized_complete_parent" else "2"
    raw_chapter = "9luku" if case == "normalized_chapter" else "9"
    assert receipts[0].bound_target_path == (
        ("part", raw_part), ("chapter", raw_chapter), ("section", label),
    )
    assert receipts[0].divergence_explained()
