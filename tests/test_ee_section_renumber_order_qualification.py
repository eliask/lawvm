"""Qualification-only census for EE section-renumber ordering.

The source recognizer emits a short programme that moves occupied section
destinations in reverse order before inserting a new section.  This packet
drives that programme through the real EE apply seam and records the current
ordering gap; it does not change replay or grant a programme-level authority.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    OperationSource,
    StructuralAction,
)
from lawvm.core.semantic_types import IRNodeKind
from lawvm.estonia.fetch import fetch_rt_xml, open_rt_archive
from lawvm.estonia.grafter import apply_ee_ops
from lawvm.estonia.grafter_parse import parse_ee_statute
from lawvm.estonia.replay import replay_ee_to_pit


def _section_address(label: str) -> LegalAddress:
    return LegalAddress(path=(("section", label),))


def _section(label: str, text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label, text=text)


def _renumber(
    op_id: str,
    sequence: int,
    old_label: str,
    new_label: str,
) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=sequence,
        action=StructuralAction.RENUMBER,
        target=_section_address(old_label),
        destination=_section_address(new_label),
        source=OperationSource(statute_id="ee/renumber-order-qualification"),
    )


def _insert(op_id: str, sequence: int, label: str, text: str) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=sequence,
        action=StructuralAction.INSERT,
        target=_section_address(label),
        payload=_section(label, text),
        source=OperationSource(statute_id="ee/renumber-order-qualification"),
    )


def _synthetic_statute() -> IRStatute:
    return IRStatute(
        statute_id="ee/renumber-order-base",
        title="Synthetic section-order witness",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                _section("1", "original section one"),
                _section("1_1", "original section one-one"),
                _section("2", "original section two"),
            ),
        ),
    )


def _synthetic_programme() -> tuple[LegalOperation, ...]:
    return (
        _renumber("renumber-one-one-to-one-two", 2, "1_1", "1_2"),
        _renumber("renumber-one-to-one-one", 3, "1", "1_1"),
        _insert("insert-new-one", 4, "1", "new section one"),
    )


def _section_texts(statute: IRStatute) -> tuple[tuple[str, str], ...]:
    return tuple(
        (node.label, node.text)
        for node in statute.body.children
        if node.kind is IRNodeKind.SECTION and node.label is not None
    )


def test_section_renumber_programme_preserves_reverse_order_and_banks_swap() -> None:
    """The real apply seam accepts a swapped programme and loses a section.

    The source order is the legal witness being qualified here: the occupied
    higher destination must move first.  Swapping only sequence values retains
    op ids, targets, destinations, and source fields, yet the incumbent fold
    overwrites the occupied ``1_1`` destination.  Per-op receipts still mark
    both relabels as explained, so they do not independently close programme
    ordering or occupancy.
    """
    base = _synthetic_statute()
    programme = _synthetic_programme()

    receipts = []
    adjudications = []
    correct = apply_ee_ops(
        base,
        list(programme),
        adjudications_out=adjudications,
        write_receipts_out=receipts,
    )
    assert _section_texts(correct) == (
        ("1", "new section one"),
        ("1_1", "original section one"),
        ("1_2", "original section one-one"),
        ("2", "original section two"),
    )
    assert len(receipts) == 3
    assert not [row for row in adjudications if row.blocking]
    assert all(receipt.divergence_explained for receipt in receipts[:2])

    first, second, insert = programme
    swapped = (
        replace(first, sequence=second.sequence),
        replace(second, sequence=first.sequence),
        insert,
    )
    assert [op.op_id for op in swapped] == [op.op_id for op in programme]
    assert [op.target for op in swapped] == [op.target for op in programme]
    assert [op.destination for op in swapped] == [op.destination for op in programme]
    assert [op.sequence for op in swapped] == [3, 2, 4]

    swapped_receipts = []
    swapped_adjudications = []
    swapped_result = apply_ee_ops(
        base,
        list(swapped),
        adjudications_out=swapped_adjudications,
        write_receipts_out=swapped_receipts,
    )
    assert _section_texts(swapped_result) == (
        ("1", "new section one"),
        ("1_2", "original section one"),
        ("2", "original section two"),
    )
    assert len(swapped_receipts) == 3
    assert not [row for row in swapped_adjudications if row.blocking]
    assert all(receipt.divergence_explained for receipt in swapped_receipts[:2])


@pytest.mark.slow
def test_real_section_renumber_programme_records_current_ordering_gap() -> None:
    """Bank the production witness and its per-op receipt evidence."""
    archive = open_rt_archive(readonly=True)
    try:
        replay = replay_ee_to_pit(
            "126112020002",
            as_of="2023-07-03",
            oracle_id="129062023002",
            archive=archive,
        )
        assert replay.error is None
        assert replay.n_ops == 10
        assert replay.divergences == []

        programme = tuple(
            op
            for op in replay.compiled_ops
            if op.action is StructuralAction.RENUMBER
            or (
                op.action is StructuralAction.INSERT
                and op.target.path == (("section", "1"),)
            )
        )
        assert len(programme) == 3
        assert [op.sequence for op in programme] == [2, 3, 4]
        assert [op.target.path for op in programme] == [
            (("section", "1_1"),),
            (("section", "1"),),
            (("section", "1"),),
        ]
        assert [
            op.destination.path if op.destination is not None else None
            for op in programme
        ] == [(("section", "1_2"),), (("section", "1_1"),), None]
        assert [op.op_id for op in programme] == [
            "ee-renumber-section-1_1-1_2-2-ee/129062023001-2",
            "ee-renumber-section-1-1_1-2-ee/129062023001-3",
            "ee-insert-sect-1-4-ee/129062023001-4",
        ]
        assert all(op.source is not None for op in programme)
        assert {op.source.statute_id for op in programme if op.source is not None} == {
            "ee/129062023001"
        }
        assert {op.source.effective for op in programme if op.source is not None} == {
            "2023-07-03"
        }
        assert programme[0].witness_rule_id == "ee_section_sequence_renumber_before_insert"
        assert programme[1].witness_rule_id == "ee_section_sequence_renumber_before_insert"

        base = parse_ee_statute(
            fetch_rt_xml("126112020002", archive),
            "ee/126112020002",
        )
        base_texts = dict(_section_texts(base))
        receipts = []
        adjudications = []
        applied = apply_ee_ops(
            base,
            list(programme),
            adjudications_out=adjudications,
            write_receipts_out=receipts,
        )
        applied_texts = dict(_section_texts(applied))
        assert applied_texts["1"] != base_texts["1"]
        assert applied_texts["1_1"] == base_texts["1"]
        assert applied_texts["1_2"] == base_texts["1_1"]
        assert len(receipts) == 3
        assert [receipt.op_id for receipt in receipts] == [op.op_id for op in programme]
        assert not [row for row in adjudications if row.blocking]

        first, second, insert = programme
        swapped = (
            replace(first, sequence=second.sequence),
            replace(second, sequence=first.sequence),
            insert,
        )
        swapped_receipts = []
        swapped_adjudications = []
        swapped_applied = apply_ee_ops(
            base,
            list(swapped),
            adjudications_out=swapped_adjudications,
            write_receipts_out=swapped_receipts,
        )
        swapped_texts = dict(_section_texts(swapped_applied))
        assert "1_1" not in swapped_texts
        assert swapped_texts["1_2"] == base_texts["1"]
        assert len(swapped_receipts) == 3
        assert [receipt.op_id for receipt in swapped_receipts] == [
            second.op_id,
            first.op_id,
            insert.op_id,
        ]
        assert not [row for row in swapped_adjudications if row.blocking]
        assert all(receipt.divergence_explained for receipt in swapped_receipts[:2])
    finally:
        archive.close()
