"""Regression coverage for chapter-level Finnish temporary provisions."""

from __future__ import annotations

import datetime as dt

from lxml import etree

from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource
from lawvm.core.parse_witness import ParseWitness
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.finland.frontend_compile import (
    FI_LIVE_CHAPTER_OWNER_PART_SCOPE_RULE_ID,
    _extract_temporary_targets_from_johtolause,
)
from lawvm.finland.metadata import _temporary_provision_expiry_overrides
from lawvm.finland.ops import AmendmentOp, OpType, ResolvedOp
from lawvm.finland.payload_normalize import (
    SubsectionSlotAssignmentResult,
    SubsectionSlotMap,
)
from lawvm.finland.timeline_export_plan import (
    partition_exact_descendant_and_renumber_members,
)
from tests.corpus_pin_helpers import replay_xml_for_test


def _entry_into_force_tree(text: str) -> etree._Element:
    return parse_corpus_xml(
        (
            '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
            "<act><body><hcontainer name=\"entryIntoForce\"><content><p>"
            + text
            + "</p></content></hcontainer></body></act></akomaNtoso>"
        ).encode()
    )


def test_temporary_scope_carries_chapter_level_without_section_hijack() -> None:
    result = _extract_temporary_targets_from_johtolause(
        "muutetaan väliaikaisesti 1 §:n 2 momentti ja lisätään "
        "väliaikaisesti lakiin uusi 2 a luku seuraavasti:"
    )

    assert result is not None
    assert result.sections == frozenset({"1"})
    assert result.chapters == frozenset({"2a"})
    # Compatibility projection remains section-only for existing callers.
    assert result == frozenset({"1"})


def test_temporary_expiry_parser_emits_typed_chapter_override() -> None:
    tree = _entry_into_force_tree(
        "Lain 18 §:n 2 momentti, 2 a luku ja 22 §:n 1 momentti "
        "ovat voimassa 31 päivään joulukuuta 2005."
    )

    overrides = _temporary_provision_expiry_overrides(tree, "2004/983")
    chapter = next(override for override in overrides if override.chapter == "2a")

    assert chapter.section == ""
    assert chapter.subsection is None
    assert chapter.expiry == dt.date(2005, 12, 31)
    assert chapter.rule_id == "fi_temporary_exact_chapter_expiry"
    assert not any(
        override.section in {"18", "22"} and override.chapter is not None
        for override in overrides
    )


def test_timeline_partition_keeps_exact_descendant_and_renumber_families_distinct() -> None:
    source = OperationSource(
        statute_id="2099/17",
        effective="2099-01-01",
        raw_text="lisätään 19 §:ään uusi 2 momentti; 2 momentti siirtyy 3 momentiksi",
    )
    subsection_path = (
        ("chapter", "3"),
        ("section", "19"),
        ("subsection", "2"),
    )
    inserted = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="2",
        children=(
            IRNode(
                kind=IRNodeKind.CONTENT,
                text="source-owned inserted moment",
            ),
        ),
    )
    insert_op = AmendmentOp(
        op_id="insert-moment-2",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="19",
        target_chapter="3",
        target_paragraph=2,
        source_statute=source.statute_id,
    )
    insert_op.lo = LegalOperation(
        op_id=insert_op.op_id,
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=subsection_path),
        source=source,
        parse_witness=ParseWitness(rule_id="fi.insertion_sub_target"),
        witness_rule_id="fi.insertion_sub_target",
    )
    slots = SubsectionSlotMap()
    slots.assign(insert_op, inserted)
    insert_rop = ResolvedOp.from_amendment_op(
        insert_op,
        muutos_ir=IRNode(
            kind=IRNodeKind.SECTION,
            label="19",
            children=(
                IRNode(kind=IRNodeKind.OMISSION, attrs={"name": "omission"}),
                inserted,
            ),
        ),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="19",
        target_chapter="3",
        target_address=LegalAddress(path=subsection_path),
        slot_assignment=SubsectionSlotAssignmentResult(
            subsec_map=slots,
            sparse_slot_bindings=(),
            used_subs=(0,),
            unassigned_payload_slots=(),
        ),
        op_source=source,
    )

    renumber_op = AmendmentOp(
        op_id="renumber-moment-2",
        op_type=OpType.RENUMBER,
        target_unit_kind="section",
        target_section="19",
        target_chapter="3",
        target_paragraph=2,
        source_statute=source.statute_id,
    )
    renumber_op.lo = LegalOperation(
        op_id=renumber_op.op_id,
        sequence=2,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=subsection_path),
        destination=LegalAddress(
            path=(("chapter", "3"), ("section", "19"), ("subsection", "3"))
        ),
        source=source,
        parse_witness=ParseWitness(rule_id="fi.jolloin_renumber"),
        witness_rule_id="fi.jolloin_renumber",
    )
    renumber_rop = ResolvedOp.from_amendment_op(
        renumber_op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="19",
        target_chapter="3",
        target_address=LegalAddress(path=subsection_path),
        destination_address=renumber_op.lo.destination,
        op_source=source,
    )

    partition = partition_exact_descendant_and_renumber_members(
        (insert_rop, renumber_rop)
    )
    assert partition.exact_descendant == (insert_rop,)
    assert partition.renumber == (renumber_rop,)
    assert partition.other == ()
    assert partition.is_mixed_exact_renumber


def test_real_2004_983_chapter_expires_before_1996_1094_pit_cutoff() -> None:
    """The motivating temporary ``2 a luku`` must not survive 2006."""

    temporal_events = []
    result = replay_xml_for_test(
        "1996/1094",
        mode="official_consolidation",
        as_of="2011-12-31",
        quiet=True,
        temporal_events_out=temporal_events,
    )
    chapter_address = LegalAddress(path=(("chapter", "2a"),))
    timeline = result.timelines[chapter_address]

    assert timeline.versions[0].variant_kind == "temporary"
    assert timeline.versions[0].expires == "2006-01-01"
    assert result.products.materialized_state.find_chapter("2a") is None
    assert any(
        event.kind == "expire"
        and event.expires == "2006-01-01"
        and event.source is not None
        and event.source.statute_id == "2004/983"
        and event.scope.exact_addresses == (chapter_address,)
        for event in temporal_events
    )


def test_real_2013_588_move_uses_typed_destination_chapter() -> None:
    """The same-labelled section follows the 2019/108 move destination."""

    migration_events = []
    timeline_rows = []
    result = replay_xml_for_test(
        "2013/588",
        mode="official_consolidation",
        as_of="2026-08-10",
        quiet=True,
        migration_ledger=migration_events,
        lo_ops_out=timeline_rows,
    )

    destination = result.products.materialized_state.find_node(
        "section", "76", "chapter", "11a"
    )
    assert destination is not None
    assert result.products.materialized_state.find_node(
        "section", "76", "chapter", "11"
    ) is None

    assert any(
        event.kind == "move"
        and event.source_statute == "2019/108"
        and event.from_address.path
        == (("part", "4"), ("chapter", "11"), ("section", "76"))
        and event.to_address.path
        == (("part", "4"), ("chapter", "11a"), ("section", "76"))
        and event.witness is not None
        and event.witness.get("rule_id")
        == "fi.chapter_membership_migration_from_source_starts"
        for event in migration_events
    )
    assert any(
        row.source is not None
        and row.source.statute_id == "2019/108"
        and row.target.path
        == (("part", "4"), ("chapter", "11a"), ("section", "76"))
        for row in timeline_rows
    )


def test_real_2002_1295_chapter_qualified_section_expiry_removes_5a() -> None:
    """2004/1050 expires only the chapter-7 ``5 a §`` insertion."""
    temporal_events = []
    timeline_rows = []
    result = replay_xml_for_test(
        "2002/1295",
        mode="official_consolidation",
        as_of="2026-08-10",
        quiet=True,
        temporal_events_out=temporal_events,
        lo_ops_out=timeline_rows,
    )

    assert result.products.materialized_state.find_section_path("5a", "7", "2") is None
    assert any(
        row.source is not None
        and row.source.statute_id == "2004/1050"
        and row.target.path
        == (("part", "2"), ("chapter", "7"), ("section", "5a"))
        and row.source.expires == "2007-01-01"
        for row in timeline_rows
    )
    assert any(
        event.kind == "expire"
        and event.source is not None
        and event.source.statute_id == "2004/1050"
        and event.expires == "2007-01-01"
        and any(
            address.path
            == (("part", "2"), ("chapter", "7"), ("section", "5a"))
            for address in event.scope.exact_addresses
        )
        for event in temporal_events
    )


def test_real_2002_1295_new_11_7_follows_live_chapter_part() -> None:
    """2010/312's section 11/7 payload lands under the live part-IV chapter."""
    compiled_ops = []
    timeline_rows = []
    result = replay_xml_for_test(
        "2002/1295",
        mode="official_consolidation",
        as_of="2026-08-10",
        quiet=True,
        compiled_ops_out=compiled_ops,
        lo_ops_out=timeline_rows,
    )

    assert result.products.materialized_state.find_section_path("7", "11", "4") is not None
    assert result.products.materialized_state.find_section_path("7", "11", "2") is None
    assert any(
        op.get("source_statute") == "2010/312"
        and op.get("target_norm") == "7"
        and op.get("target_chapter") == "11"
        and op.get("target_part") == "4"
        and op.get("witness_rule_id")
        == FI_LIVE_CHAPTER_OWNER_PART_SCOPE_RULE_ID
        for op in compiled_ops
    )
    assert any(
        row.source is not None
        and row.source.statute_id == "2010/312"
        and row.target.path
        == (("part", "4"), ("chapter", "11"), ("section", "7"))
        for row in timeline_rows
    )


def test_real_1997_1286_mixed_subsection_group_keeps_inserted_moment() -> None:
    """An explicit RENUMBER peer must not demote exact subsection export.

    The amendment inserts moment 2 and separately states that the former
    moment 2 becomes moment 3.  The insertion's typed ``subsection_insert_renumber``
    receipt owns the parent write; the explicit RENUMBER is a failed/no-op
    residual.  Both must remain accounted for while the inserted text survives.
    """

    source_pathologies = []
    timeline_rows = []
    failed_ops = []
    result = replay_xml_for_test(
        "1996/1094",
        mode="official_consolidation",
        as_of="2011-12-31",
        quiet=True,
        source_pathologies_out=source_pathologies,
        lo_ops_out=timeline_rows,
        failed_ops_out=failed_ops,
    )

    section = result.products.materialized_state.find_section("19", "3")
    assert section is not None
    subsection_labels = {
        child.label
        for child in section.children
        if child.kind.value == "subsection"
    }
    assert {"1", "2", "3"} <= subsection_labels

    section_rows = [
        row
        for row in timeline_rows
        if row.source is not None
        and row.source.statute_id == "1997/1286"
        and any(
            label == "19"
            for kind, label in row.target.path
            if kind == "section"
        )
    ]
    assert any(
        row.op_id == "exact_recovery_ancestor_timeline_op_15"
        and row.target.path == (("chapter", "3"), ("section", "19"))
        for row in section_rows
    )
    assert any(
        row.op_id == "exact_descendant_timeline_op_5"
        and row.target.path
        == (("chapter", "3"), ("section", "19"), ("subsection", "3"))
        for row in section_rows
    )
    assert not any(
        item.detail.get("op_id") == "op_15"
        and item.detail.get("reason_code")
        == "landed_recovery_rule_not_projectable"
        for item in source_pathologies
    )
    assert any(
        item.amendment_id == "1997/1286"
        and item.reason_code == "required_renumber_no_write"
        for item in failed_ops
    )
