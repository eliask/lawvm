import datetime as dt

from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource
from lawvm.core.semantic_types import FacetKind, StructuralAction
from lawvm.finland.temporal_rewrites import (
    _rewrite_compiled_op_activation_rule_effective_for_chapters,
    _rewrite_lo_op_source_effective_for_chapters,
    _rewrite_lo_op_source_effective_for_address_suffixes,
    _rewrite_lo_op_source_expiry,
    _stamp_shared_operation_source_expires,
)

def _op(*, target: LegalAddress) -> LegalOperation:
    return LegalOperation(
        op_id=f"op-{target}",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=target,
        source=OperationSource(statute_id="2025/212", effective="2025-07-01"),
        group_id="finland-johto:2025/212",
    )


def test_commencement_address_suffix_rewrite_matches_heading_and_sparse_items() -> None:
    ops = [
        _op(target=LegalAddress(path=(("section", "4"), ("subsection", "1"), ("item", "2")))),
        _op(target=LegalAddress(path=(("section", "5"),), special=FacetKind.HEADING)),
        _op(target=LegalAddress(path=(("section", "5"), ("subsection", "1")))),
        _op(target=LegalAddress(path=(("section", "6"),))),
        _op(target=LegalAddress(path=(("section", "9"), ("subsection", "1")))),
    ]

    touched = _rewrite_lo_op_source_effective_for_address_suffixes(
        ops,
        "2025/212",
        dt.date(2026, 1, 1),
        address_suffixes=(
            LegalAddress(path=(("section", "4"), ("item", "2"))),
            LegalAddress(path=(("section", "5"),), special=FacetKind.HEADING),
            LegalAddress(path=(("section", "5"), ("subsection", "1"))),
            LegalAddress(path=(("section", "6"),)),
        ),
        new_group_id="finland-johto:2025/212:subsection_commencement",
    )

    assert touched == (
        LegalAddress(path=(("section", "4"), ("subsection", "1"), ("item", "2"))),
        LegalAddress(path=(("section", "5"),), special=FacetKind.HEADING),
        LegalAddress(path=(("section", "5"), ("subsection", "1"))),
        LegalAddress(path=(("section", "6"),)),
    )
    assert [op.source.effective if op.source else "" for op in ops] == [
        "2026-01-01",
        "2026-01-01",
        "2026-01-01",
        "2026-01-01",
        "2025-07-01",
    ]


def test_chapter_commencement_rewrite_matches_only_named_chapters() -> None:
    ops = [
        _op(target=LegalAddress(path=(("chapter", "7"), ("section", "2")))),
        _op(target=LegalAddress(path=(("chapter", "7a"), ("section", "9")))),
        _op(target=LegalAddress(path=(("chapter", "6a"), ("section", "1")))),
        _op(target=LegalAddress(path=(("chapter", "17"), ("section", "2")))),
    ]

    touched = _rewrite_lo_op_source_effective_for_chapters(
        ops,
        "2025/212",
        dt.date(2026, 11, 20),
        chapter_labels=frozenset({"7", "7a"}),
        new_group_id="finland-johto:2025/212:chapter_commencement",
    )

    assert touched == (
        LegalAddress(path=(("chapter", "7"), ("section", "2"))),
        LegalAddress(path=(("chapter", "7a"), ("section", "9"))),
    )
    assert [op.source.effective if op.source else "" for op in ops] == [
        "2026-11-20",
        "2026-11-20",
        "2025-07-01",
        "2025-07-01",
    ]
    assert [op.group_id for op in ops] == [
        "finland-johto:2025/212:chapter_commencement",
        "finland-johto:2025/212:chapter_commencement",
        "finland-johto:2025/212",
        "finland-johto:2025/212",
    ]


def test_chapter_commencement_rewrite_updates_compiled_activation_rules() -> None:
    compiled_ops: list[dict[str, object]] = [
        {"source_statute": "2025/212", "target_chapter": "7", "target_norm": "2"},
        {"source_statute": "2025/212", "target_chapter": "7a", "target_norm": "9"},
        {"source_statute": "2025/212", "target_chapter": "6a", "target_norm": "1"},
    ]

    updated = _rewrite_compiled_op_activation_rule_effective_for_chapters(
        compiled_ops,
        "2025/212",
        dt.date(2026, 11, 20),
        chapter_labels=frozenset({"7", "7a"}),
    )

    assert updated is True
    assert compiled_ops[0]["activation_rule"] == {
        "kind": "fixed_date",
        "effective_date": "2026-11-20",
        "condition_ref": "",
    }
    assert compiled_ops[1]["activation_rule"] == {
        "kind": "fixed_date",
        "effective_date": "2026-11-20",
        "condition_ref": "",
    }
    assert "activation_rule" not in compiled_ops[2]


def test_lo_op_source_expiry_rewrite_keeps_sealed_process_evidence_identity() -> None:
    """Later voimaantulo expiry must not fork Outside emitted_operations joins.

    Process evidence freezes references into the history bag. Replacing the
    LegalOperation/OperationSource on rewrite left sealed views at the emission
    expires (2029) while lo_ops_out advanced (2033). Stamping the shared source
    keeps both populations identical.
    """

    landed = LegalOperation(
        op_id="landed_recovery_timeline_op_0",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "1"),)),
        source=OperationSource(
            statute_id="2022/1145",
            effective="2023-01-01",
            expires="2029-01-01",
        ),
        group_id="finland-johto:2022/1145",
    )
    replay_history_ops = [landed]
    sealed_process_emitted_operations = (landed,)

    touched: list[LegalAddress] = []
    rewritten = _rewrite_lo_op_source_expiry(
        replay_history_ops,
        "2022/1145",
        None,
        dt.date(2032, 12, 31),
        parent_statute_id="2011/587",
        replay_mode="legal_pit",
        expiry_convention="inclusive_prose",
        touched_addresses_out=touched,
    )

    assert rewritten is True
    assert touched == [LegalAddress(path=(("section", "1"),))]
    assert replay_history_ops[0] is sealed_process_emitted_operations[0]
    assert (
        sealed_process_emitted_operations[0].source is not None
        and sealed_process_emitted_operations[0].source.expires == "2033-01-01"
    )
    assert sealed_process_emitted_operations[0].source.expires_original == "2029-01-01"
    assert replay_history_ops == list(sealed_process_emitted_operations)


def test_stamp_shared_operation_source_expires_records_original_once() -> None:
    source = OperationSource(
        statute_id="2022/1145",
        effective="2023-01-01",
        expires="2029-01-01",
    )

    assert _stamp_shared_operation_source_expires(source, "2033-01-01") is True
    assert source.expires == "2033-01-01"
    assert source.expires_original == "2029-01-01"
    assert _stamp_shared_operation_source_expires(source, "2033-01-01") is False
    assert source.expires_original == "2029-01-01"
