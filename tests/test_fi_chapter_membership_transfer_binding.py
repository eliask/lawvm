"""Focused source-occupant binding checks for FI chapter transfers."""

import datetime as dt
from dataclasses import dataclass

import pytest
from lxml import etree

from lawvm.core.phase_result import Finding, PhaseResult
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.provenance import MigrationEvent
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.amendment_chapter_precreate import (
    ChapterMembershipSkipReason,
    PrecreateApplyChaptersRequest,
    SourceChapter,
    precreate_apply_chapters,
    withheld_ops_for_unresolved_transfers,
)
from lawvm.finland.ops import AmendmentOp, OpType, ResolvedOp
from lawvm.finland.statute import ReplayState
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
) -> ResolvedOp:
    path = (("part", part),) if part else ()
    path += (("chapter", chapter), ("section", section))
    op = AmendmentOp(
        op_id=op_id,
        op_type=OpType.INSERT,
        **fi_section_target(section, chapter=chapter, part=part),
        source_statute="1994/16",
        source_issue_date=dt.date(1994, 1, 1),
        body_chapter_move_from=move_from,
    )
    return ResolvedOp.from_amendment_op(
        op=op,
        muutos_ir=_section(section, "CREATED"),
        cross_ir=None,
        target_unit_kind="section",
        target_norm=section,
        target_chapter=chapter,
        target_address=LegalAddress(path=path),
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
