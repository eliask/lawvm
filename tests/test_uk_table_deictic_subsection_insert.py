"""Source-witnessed UK ``this subsection`` table-reference insertion."""

import json
from pathlib import Path
from typing import Any

from lxml import etree as ET
import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effect_source_selection import select_source_for_effect
from lawvm.uk_legislation.effects import UKEffectRecord, load_effects_for_statute_from_archive
from lawvm.uk_legislation.provenance_notes import NOTE_TABLE_ROW_INSERT_SELECTOR
from lawvm.uk_legislation.source_context import evict_source_root_caches
from lawvm.uk_legislation.uk_amendment_replay import UKReplayPipeline

_LEG_NS = "http://www.legislation.gov.uk/namespaces/legislation"
_UK_ARCHIVE = resolve_farchive_path("uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB")[0]
_DB_PATH = _UK_ARCHIVE
_RULE_ID = "uk_effect_table_deictic_this_subsection_insert_lowered"
_REAL_EFFECT_ID = "key-5b9f6dda077c7a5694238efa4d9c3930"

def _effect(*, affecting_provisions: str = "s. 86(12)") -> UKEffectRecord:
    return UKEffectRecord(
        effect_id="uk-table-deictic-subsection-test",
        effect_type="words inserted",
        applied=True,
        requires_applied=True,
        modified="1995-05-01",
        affected_uri="/id/ukpga/1970/9",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1970",
        affected_number="9",
        affected_provisions="s. 98 Table",
        affecting_uri="/id/ukpga/1995/4",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="1995",
        affecting_number="4",
        affecting_provisions=affecting_provisions,
        affecting_title="Finance Act 1995",
        in_force_dates=[{"date": "1995-05-01", "prospective": "false"}],
    )

def _source(*, source_id: str = "section-86-12") -> ET._Element:
    return ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}">
          <P2 id="{source_id}">
            <Pnumber>12</Pnumber>
            <P2para>
              <Text>12 Section 98 of the Management Act shall have effect
              with a reference to this subsection inserted at the end of the
              first column of the Table.</Text>
            </P2para>
          </P2>
        </Legislation>
        """
    )

def _selector(op: Any) -> dict[str, Any]:
    tag = next(
        tag for tag in op.provenance_tags if tag.startswith(NOTE_TABLE_ROW_INSERT_SELECTOR)
    )
    return json.loads(tag.removeprefix(NOTE_TABLE_ROW_INSERT_SELECTOR))

def _table_base() -> IRStatute:
    table = IRNode(
        kind=IRNodeKind.TABLE,
        children=(
            IRNode(
                kind=IRNodeKind.ROW,
                children=(
                    IRNode(kind=IRNodeKind.CELL, text="existing first"),
                    IRNode(kind=IRNodeKind.CELL, text="existing second"),
                ),
            ),
            IRNode(
                kind=IRNodeKind.ROW,
                children=(
                    IRNode(kind=IRNodeKind.CELL, text="second first"),
                    IRNode(kind=IRNodeKind.CELL, text="second second"),
                ),
            ),
        ),
    )
    return IRStatute(
        statute_id="ukpga/1970/9",
        title="Taxes Management Act 1970",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="98",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="3",
                            children=(table,),
                        ),
                    ),
                ),
            ),
        ),
    )

def test_source_witnessed_this_subsection_lowers_to_typed_final_column_row() -> None:
    source = _source()
    extracted_el = source.find(f".//{{{_LEG_NS}}}P2")
    assert extracted_el is not None
    diagnostics: list[dict[str, object]] = []

    ops = compile_effect_to_ir_ops(
        _effect(),
        extracted_el,
        source_root=source,
        lowering_rejections_out=diagnostics,
    )

    assert len(ops) == 1
    op = ops[0]
    assert op.action is StructuralAction.INSERT
    assert op.witness_rule_id == _RULE_ID
    assert op.payload is not None
    assert [cell.text for cell in op.payload.children] == [
        "section 86(12) of the Finance Act 1995"
    ]
    selector = _selector(op)
    assert selector["selector_mode"] == "column_final_entry"
    assert selector["column_index"] == 1
    assert selector["source_deictic_reference"] == "this subsection"
    assert selector["source_deictic_source_id"] == "section-86-12"
    assert selector["source_deictic_source_id_witness"] == ["section-86-12"]
    assert any(
        row.get("rule_id") == _RULE_ID
        and row.get("reason_code")
        == "source_deictic_affecting_subsection_reference_column_final_entry"
        and row.get("blocking") is False
        for row in diagnostics
    )

def test_missing_source_identity_keeps_deictic_insert_blocked() -> None:
    source = _source(source_id="section-86-13")
    extracted_el = source.find(f".//{{{_LEG_NS}}}P2")
    assert extracted_el is not None
    diagnostics: list[dict[str, object]] = []

    ops = compile_effect_to_ir_ops(
        _effect(),
        extracted_el,
        source_root=source,
        lowering_rejections_out=diagnostics,
    )

    assert ops == []
    assert any(
        row.get("rule_id") == "uk_effect_table_deictic_this_subsection_insert_rejected"
        and row.get("reason_code") == "table_deictic_this_subsection_insert_requires_source_context"
        and row.get("blocking") is True
        for row in diagnostics
    )

def test_source_witnessed_this_subsection_replays_only_at_unique_descendant_table() -> None:
    source = _source()
    extracted_el = source.find(f".//{{{_LEG_NS}}}P2")
    assert extracted_el is not None
    ops = compile_effect_to_ir_ops(
        _effect(), extracted_el, source_root=source, lowering_rejections_out=[]
    )
    assert len(ops) == 1

    adjudications: list[Any] = []
    replayed = UKReplayPipeline(Path(".")).apply_ops(
        _table_base(),
        ops,
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
    )
    table = replayed.body.children[0].children[0].children[0]
    assert [row.children[0].text for row in table.children] == [
        "existing first",
        "second first",
        "section 86(12) of the Finance Act 1995",
    ]
    assert [row.children[1].text for row in table.children[:2]] == [
        "existing second",
        "second second",
    ]
    assert len(table.children[2].children) == 1
    assert any(
        row.kind == "uk_effect_table_entry_row_insert"
        and row.blocking is False
        and row.detail.get("selector", {}).get("rule_id") == _RULE_ID
        for row in adjudications
    )
    assert not any(row.kind == "uk_replay_target_not_found" for row in adjudications)

@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_ukpga_1995_4_this_subsection_insert_is_source_owned() -> None:
    from farchive import Farchive

    with Farchive(_DB_PATH, readonly=True) as archive:
        effect = next(
            row
            for row in load_effects_for_statute_from_archive("ukpga/1970/9", archive)
            if row.effect_id == _REAL_EFFECT_ID
        )
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        diagnostics: list[dict[str, object]] = []
        try:
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                source_root=selection.source_context.root,
                lowering_rejections_out=diagnostics,
            )
        finally:
            evict_source_root_caches(selection.source_context.root)

    assert len(ops) == 1
    assert ops[0].witness_rule_id == _RULE_ID
    assert _selector(ops[0])["source_deictic_source_id"] == "section-86-12"
    assert _selector(ops[0])["inserted_text"] == (
        "section 86(12) of the Finance Act 1995"
    )
    assert any(row.get("rule_id") == _RULE_ID and not row.get("blocking") for row in diagnostics)
