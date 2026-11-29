"""A quoted anchor or position is not an omission operand.

``omit the words following “X”``, ``omit from “A” to “B”``, and ``the words
after “X”`` do not delete the quoted anchor. ``there is omitted “and”``
deletes only that word.
"""

from typing import Any

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.ir import StructuralAction
from lawvm.core.semantic_types import TextPatchKindEnum
from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effect_source_selection import select_source_for_effect
from lawvm.uk_legislation.effects import load_effects_for_statute_from_archive
from lawvm.uk_legislation.source_context import evict_source_root_caches

_UK_ARCHIVE = resolve_farchive_path(
    "uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB"
)[0]


def _compile_real(statute_id: str, effect_id: str) -> tuple[list[Any], list[dict[str, Any]]]:
    from farchive import Farchive

    with Farchive(str(_UK_ARCHIVE), readonly=True) as archive:
        effects = {
            effect.effect_id: effect
            for effect in load_effects_for_statute_from_archive(statute_id, archive)
        }
        effect = effects[effect_id]
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        try:
            records: list[dict[str, Any]] = []
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                payload_extracted_el=selection.payload_element,
                source_root=selection.source_context.root,
                source_authority_layer=selection.source_context.authority_layer,
                lowering_rejections_out=records,
            )
        finally:
            evict_source_root_caches(selection.source_context.root)
    return ops, records


def _deleted(ops: list[Any]) -> list[str]:
    return [
        op.text_patch.selector.match_text
        for op in ops
        if op.action is StructuralAction.TEXT_PATCH
        and op.text_patch is not None
        and op.text_patch.kind is TextPatchKindEnum.DELETE
    ]


@pytest.mark.skipif(not _UK_ARCHIVE.exists(), reason="UK farchive is not available")
@pytest.mark.parametrize(
    ("statute_id", "effect_id", "anchor"),
    (
        # ukpga/2010/27 s. 17(2): 'In subsection (1) omit the words following
        # “transmission systems”.'
        ("ukpga/1989/29", "key-d98a2829d4e6f1897d0cc8d20bc089c9", "transmission systems"),
        # uksi/2004/1823 art. 18: 'omit from “or” where it first occurs to
        # “Scotland” where it first occurs and substitute ...'
        ("ukpga/1994/40", "key-d3fb071c7c95d72dd6ff88811af2c9c5", "Scotland"),
        # ukpga/2009/10 Sch. 25: 'in section 551(2), the words after “of it”'
        ("ukpga/2005/5", "key-d0582cc0ba2fc06862464ed1d9295ea4", "of it"),
    ),
)
def test_real_quoted_anchor_is_not_an_omission_operand(
    statute_id: str, effect_id: str, anchor: str
) -> None:
    ops, records = _compile_real(statute_id, effect_id)

    assert anchor not in _deleted(ops)
    assert ops == []
    assert any(record.get("blocking") is True for record in records)


@pytest.mark.skipif(not _UK_ARCHIVE.exists(), reason="UK farchive is not available")
def test_real_there_is_omitted_keeps_only_the_omitted_word() -> None:
    # uksi/2003/1660 Sch. 5 para. 2: 'after “Disability Discrimination Act
    # 1995” there is omitted “and”' (and a later insert). Only “and” is deleted.
    ops, records = _compile_real("ukpga/1996/18", "key-515736f9164e7d2c1655abae84c361f6")

    assert _deleted(ops) == ["and"]
    assert len(ops) == 1
    assert not [record for record in records if record.get("blocking")]
