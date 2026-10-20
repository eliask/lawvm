"""Exact source-witnessed statutory aliases for UK table-cell preimages."""

import json
from pathlib import Path

import pytest
from lxml import etree as ET

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation, TextPatchSpec, TextSelector
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effect_source_selection import select_source_for_effect
from lawvm.uk_legislation.effects import UKEffectRecord, load_effects_for_statute_from_archive
from lawvm.uk_legislation.provenance_notes import NOTE_TABLE_CELL_SELECTOR, NOTE_TABLE_ROW_INSERT_SELECTOR
from lawvm.uk_legislation.replay_executor import UKReplayExecutor
from lawvm.uk_legislation.source_context import evict_source_root_caches
from lawvm.uk_legislation.source_adjudication import classify_uk_replay_adjudication_bucket
from lawvm.uk_legislation.table_selectors import (
    UK_TABLE_ENTRY_ROW_THIS_ACT_ALIAS_RULE_ID,
    UK_TABLE_RELATING_ANCHOR_PREIMAGE_RULE_ID,
    UK_TABLE_REGULATIONS_PRINCIPAL_ACT_TARGET_RULE_ID,
    bind_uk_table_cell_selector_source_witness,
    bind_uk_table_row_selector_source_witness,
)
from lawvm.uk_legislation.uk_amendment_replay import UKReplayPipeline

_UK_ARCHIVE = resolve_farchive_path("uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB")[0]
_DB_PATH = _UK_ARCHIVE
_RULE_ID = "uk_replay_table_cell_statutory_alias_preimage_resolved"
_REAL_EFFECT_ID = "key-dd8e4819474c60e480bf0717823e77e6"
_REAL_ROW_EFFECT_ID = "key-403e5abd8f7d6a582e127fe2e4ddb5fc"
_REAL_PREFIX_ROW_EFFECT_ID = "key-d64ddb03f99f201ad4cd9b2d45321f4f"
_REAL_CONTEXT_ROW_EFFECT_ID = "key-dd7ea0430c200b6b1fc20e1b1805d15f"
_REAL_SCHEDULE_ROW_EFFECT_ID = "key-f6118ac2186eb736ab9a3e7afa4c94d8"
_REAL_UNIQUE_CARRIER_ROW_EFFECT_ID = "key-b442d8ce70c8689c0f3455c7d0d8c8f2"
_REAL_REFERENCE_GROUP_EFFECT_ID = "key-9b1fd2b225816b62f8270a1db96e446d"
_REAL_2007_REGULATIONS_REPEAL_EFFECT_ID = "key-c618db08c5cec3641e59b1dc19518a27"
_REAL_2000_SCHEDULE_22_PARAGRAPH_4_EFFECT_ID = (
    "key-09edf022193dec6cc6d622545745461b"
)
_ROW_ALIAS_RULE_ID = "uk_replay_table_entry_row_source_alias_resolved"
_ROW_PREFIX_RULE_ID = "uk_replay_table_entry_row_anchor_prefix_exact_resolved"
_THIS_ACT_ALIAS_RULE_ID = UK_TABLE_ENTRY_ROW_THIS_ACT_ALIAS_RULE_ID
_LEG_NS = "http://www.legislation.gov.uk/namespaces/legislation"

def _base(*cell_texts: str) -> IRStatute:
    table = IRNode(
        kind=IRNodeKind.TABLE,
        children=(
            IRNode(
                kind=IRNodeKind.ROW,
                children=tuple(IRNode(kind=IRNodeKind.CELL, text=text) for text in cell_texts),
            ),
        ),
    )
    subsection = IRNode(kind=IRNodeKind.SUBSECTION, label="1", children=(table,))
    section = IRNode(kind=IRNodeKind.SECTION, label="98", children=(subsection,))
    return IRStatute(
        statute_id="ukpga/1970/9",
        title="Taxes Management Act 1970",
        body=IRNode(kind=IRNodeKind.BODY, children=(section,)),
    )

def _base_with_rows(*row_texts: str) -> IRStatute:
    table = IRNode(
        kind=IRNodeKind.TABLE,
        children=tuple(
            IRNode(
                kind=IRNodeKind.ROW,
                children=(IRNode(kind=IRNodeKind.CELL, text=text),),
            )
            for text in row_texts
        ),
    )
    subsection = IRNode(kind=IRNodeKind.SUBSECTION, label="1", children=(table,))
    section = IRNode(kind=IRNodeKind.SECTION, label="98", children=(subsection,))
    return IRStatute(
        statute_id="ukpga/1970/9",
        title="Taxes Management Act 1970",
        body=IRNode(kind=IRNodeKind.BODY, children=(section,)),
    )

def _row_base(*row_texts: str) -> IRStatute:
    table = IRNode(
        kind=IRNodeKind.TABLE,
        children=tuple(
            IRNode(
                kind=IRNodeKind.ROW,
                children=(IRNode(kind=IRNodeKind.CELL, text=text),),
            )
            for text in row_texts
        ),
    )
    subsection = IRNode(kind=IRNodeKind.SUBSECTION, label="table", children=(table,))
    section = IRNode(kind=IRNodeKind.SECTION, label="98", children=(subsection,))
    return IRStatute(
        statute_id="ukpga/1970/9",
        title="Taxes Management Act 1970",
        body=IRNode(kind=IRNodeKind.BODY, children=(section,)),
    )

def _two_column_row_base(*row_texts: str) -> IRStatute:
    table = IRNode(
        kind=IRNodeKind.TABLE,
        children=(
            IRNode(
                kind=IRNodeKind.ROW,
                children=tuple(IRNode(kind=IRNodeKind.CELL, text=text) for text in row_texts),
            ),
        ),
    )
    subsection = IRNode(kind=IRNodeKind.SUBSECTION, label="table", children=(table,))
    section = IRNode(kind=IRNodeKind.SECTION, label="98", children=(subsection,))
    return IRStatute(
        statute_id="ukpga/1970/9",
        title="Taxes Management Act 1970",
        body=IRNode(kind=IRNodeKind.BODY, children=(section,)),
    )

def _row_effect(*, effect_id: str, affecting_provisions: str) -> UKEffectRecord:
    return UKEffectRecord(
        effect_id=effect_id,
        effect_type="words inserted",
        applied=True,
        requires_applied=True,
        modified="1995-05-01",
        affected_uri="/id/ukpga/1970/9/section/98",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1970",
        affected_number="9",
        affected_title="Taxes Management Act 1970",
        affected_provisions="s. 98 Table",
        affecting_uri="/id/ukpga/1995/4",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="1995",
        affecting_number="4",
        affecting_provisions=affecting_provisions,
        affecting_title="Finance Act 1995",
        in_force_dates=[{"date": "1995-05-01", "prospective": "false"}],
    )

def _op(
    match_text: str,
    *,
    source_parent_mode: str = "grouped_entries_relating_to",
    replacement: str | None = None,
    selector_overrides: dict[str, object] | None = None,
) -> LegalOperation:
    selector: dict[str, object] = {
        "rule_id": "uk_effect_source_parent_table_column_entry_omission_text_patch",
        "selector_mode": "unique_column_text",
        "column_index": 1,
        "match_text": match_text,
        "match_scope": "full_cell",
        "original_target": "section:98/subsection:table",
        "target_ref": "s. 98 Table",
        "source_names_containing_target": True,
        "source_parent_mode": source_parent_mode,
        "table_column_entry_action": "delete_entry_text",
        "allow_unique_descendant_table": True,
    }
    if selector_overrides:
        selector.update(selector_overrides)
    return LegalOperation(
        op_id="uk-table-statutory-alias-test",
        sequence=0,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("section", "98"),)),
        text_patch=TextPatchSpec(
            kind=(
                TextPatchKindEnum.REPLACE
                if replacement is not None
                else TextPatchKindEnum.DELETE
            ),
            selector=TextSelector(match_text=match_text),
            replacement=replacement,
        ),
        provenance_tags=(NOTE_TABLE_CELL_SELECTOR + json.dumps(selector),),
        witness_rule_id="uk_effect_source_parent_table_column_entry_omission_text_patch",
    )

def test_unique_full_title_alias_deletes_only_the_verified_table_cell() -> None:
    assert classify_uk_replay_adjudication_bucket(_RULE_ID) == "nonblocking_observation"
    adjudications: list[CompileAdjudication] = []
    replayed = UKReplayPipeline(Path(".")).apply_ops(
        _base("paragraph 65 of Schedule 14 to the Finance Act 2000", "keep"),
        [_op("paragraph 65 of Schedule 14 to FA 2000")],
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
    )

    table = replayed.body.children[0].children[0].children[0]
    cell = table.children[0].children[0]
    assert cell.text == ""
    assert table.children[0].children[1].text == "keep"
    rows = [row for row in adjudications if row.kind == _RULE_ID]
    assert len(rows) == 1
    assert rows[0].detail["preimage_alias_source_text"].endswith("FA 2000")
    assert rows[0].detail["preimage_alias_live_text"].endswith("the Finance Act 2000")
    assert rows[0].detail["strict_disposition"] == "record"

def test_finance_no_two_alias_is_exactly_expanded() -> None:
    adjudications: list[CompileAdjudication] = []
    replayed = UKReplayPipeline(Path(".")).apply_ops(
        _base("paragraph 3 of Schedule 5 to the Finance (No. 2) Act 2000"),
        [_op("paragraph 3 of Schedule 5 to FA (No. 2) 2000")],
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
    )
    assert replayed.body.children[0].children[0].children[0].children[0].children[0].text == ""
    assert any(row.kind == _RULE_ID for row in adjudications)

def test_source_citation_prefix_alias_resolves_one_qualified_live_cell() -> None:
    adjudications: list[CompileAdjudication] = []
    replayed = UKReplayPipeline(Path(".")).apply_ops(
        _base("section 234(7)(b), (8) and (9);", "keep"),
        [
            _op(
                "section 234 of the Taxes Management Act 1970",
                selector_overrides={
                    "source_table_alias_rule_id": _RULE_ID,
                    "source_table_alias_match_mode": "statutory_citation_prefix",
                    "source_table_alias_match_stem": "section 234",
                },
            )
        ],
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
    )
    table = replayed.body.children[0].children[0].children[0]
    assert table.children[0].children[0].text == ""
    alias_rows = [row for row in adjudications if row.kind == _RULE_ID]
    assert len(alias_rows) == 1
    assert alias_rows[0].detail["preimage_alias_kind"] == (
        "uk_source_statutory_citation_prefix"
    )
    assert alias_rows[0].detail["preimage_alias_live_text"].startswith(
        "section 234(7)"
    )

def test_source_citation_prefix_binding_requires_a_typed_source_witness() -> None:
    selector: dict[str, object] = {
        "selector_mode": "unique_column_text",
        "match_scope": "full_cell",
        "table_column_entry_action": "delete_entry_text",
        "source_names_containing_target": True,
        "match_text": "section 234 of the Taxes Management Act 1970",
    }
    bound = bind_uk_table_cell_selector_source_witness(selector)
    assert bound["source_table_alias_match_mode"] == "statutory_citation_prefix"
    assert bound["source_table_alias_match_stem"] == "section 234"

    paragraph = bind_uk_table_cell_selector_source_witness(
        {**selector, "match_text": "paragraph 13(1) of Schedule 3 to the Act"}
    )
    assert paragraph["source_table_alias_match_context"] == "Schedule 3"

    plural = bind_uk_table_cell_selector_source_witness(
        {**selector, "match_text": "sections 234 and 235 of the Act"}
    )
    assert "source_table_alias_match_stem" not in plural

    unwitnessed = bind_uk_table_cell_selector_source_witness(
        {key: value for key, value in selector.items() if key != "source_names_containing_target"}
    )
    assert "source_table_alias_match_stem" not in unwitnessed

    regulations = bind_uk_table_cell_selector_source_witness(
        {
            **selector,
            "match_text": "regulations under section 42A of ICTA",
        }
    )
    assert regulations["source_table_alias_match_mode"] == (
        "statutory_citation_prefix"
    )
    assert regulations["source_table_alias_match_stem"] == (
        "regulations under section 42A"
    )

    plural_regulations = bind_uk_table_cell_selector_source_witness(
        {
            **selector,
            "match_text": "regulations under sections 42A and 43 of ICTA",
        }
    )
    assert "source_table_alias_match_stem" not in plural_regulations

def test_relating_anchor_exact_patch_preimage_recovers_abbreviated_live_row() -> None:
    selector: dict[str, object] = {
        "rule_id": "uk_effect_table_entry_relating_column_text_patch",
        "selector_mode": "unique_relating_cell",
        "relating_text": "Schedule 9 to the Taxes Act 1988",
        "column_index": 1,
        "match_text": "paragraphs 6 and 25",
        "source_names_containing_target": True,
        "source_parent_mode": "",
        "source_relating_anchor_preimage_rule_id": (
            UK_TABLE_RELATING_ANCHOR_PREIMAGE_RULE_ID
        ),
        "allow_unique_descendant_table": True,
        "table_marker_parent_target": "section:98",
    }
    adjudications: list[CompileAdjudication] = []
    replayed = UKReplayPipeline(Path(".")).apply_ops(
        _two_column_row_base("Schedule 9, paragraphs 6 and 25;", "keep"),
        [
            _op(
                "paragraphs 6 and 25",
                replacement="paragraph 6",
                selector_overrides=selector,
            )
        ],
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
    )
    table = replayed.body.children[0].children[0].children[0]
    assert table.children[0].children[0].text == "Schedule 9, paragraph 6;"
    assert table.children[0].children[1].text == "keep"
    rows = [
        row
        for row in adjudications
        if row.kind == "uk_replay_table_relating_anchor_exact_patch_preimage_resolved"
    ]
    assert len(rows) == 1
    assert rows[0].detail["preimage_alias_relating_text"] == (
        "Schedule 9 to the Taxes Act 1988"
    )
    assert not any(
        row.kind == "uk_replay_table_entry_inline_text_insertion_unresolved"
        for row in adjudications
    )

def test_relating_anchor_exact_patch_preimage_rejects_duplicate_patch_cells() -> None:
    selector: dict[str, object] = {
        "rule_id": "uk_effect_table_entry_relating_column_text_patch",
        "selector_mode": "unique_relating_cell",
        "relating_text": "Schedule 9 to the Taxes Act 1988",
        "column_index": 1,
        "match_text": "paragraphs 6 and 25",
        "source_names_containing_target": True,
        "source_parent_mode": "",
        "source_relating_anchor_preimage_rule_id": (
            UK_TABLE_RELATING_ANCHOR_PREIMAGE_RULE_ID
        ),
        "allow_unique_descendant_table": True,
        "table_marker_parent_target": "section:98",
    }
    duplicate_table = IRNode(
        kind=IRNodeKind.TABLE,
        children=tuple(
            IRNode(
                kind=IRNodeKind.ROW,
                children=(
                    IRNode(kind=IRNodeKind.CELL, text="Schedule 9, paragraphs 6 and 25;"),
                    IRNode(kind=IRNodeKind.CELL, text="keep"),
                ),
            )
            for _ in range(2)
        ),
    )
    duplicate_base = IRStatute(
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
                            label="1",
                            children=(duplicate_table,),
                        ),
                    ),
                ),
            ),
        ),
    )
    adjudications: list[CompileAdjudication] = []
    replayed = UKReplayPipeline(Path(".")).apply_ops(
        duplicate_base,
        [_op("paragraphs 6 and 25", selector_overrides=selector)],
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
    )
    table = replayed.body.children[0].children[0].children[0]
    assert all(row.children[0].text == "Schedule 9, paragraphs 6 and 25;" for row in table.children)
    assert not any(
        row.kind == "uk_replay_table_relating_anchor_exact_patch_preimage_resolved"
        for row in adjudications
    )
    unresolved = [
        row
        for row in adjudications
        if row.kind == "uk_replay_table_entry_inline_text_insertion_unresolved"
    ]
    assert len(unresolved) == 1
    assert unresolved[0].blocking is True

def test_regulations_citation_prefix_alias_replays_one_exact_live_cell() -> None:
    selector = bind_uk_table_cell_selector_source_witness(
        {
            "selector_mode": "unique_column_text",
            "match_scope": "full_cell",
            "table_column_entry_action": "delete_entry_text",
            "source_names_containing_target": True,
            "source_parent_mode": "source_owned_entry_instruction",
            "match_text": "regulations under section 42A of ICTA",
        }
    )
    adjudications: list[CompileAdjudication] = []
    replayed = UKReplayPipeline(Path(".")).apply_ops(
        _base("regulations under section 42A;", "keep"),
        [_op("regulations under section 42A of ICTA", selector_overrides=selector)],
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
    )
    table = replayed.body.children[0].children[0].children[0]
    assert table.children[0].children[0].text == ""
    assert table.children[0].children[1].text == "keep"
    alias_rows = [row for row in adjudications if row.kind == _RULE_ID]
    assert len(alias_rows) == 1
    assert alias_rows[0].detail["preimage_alias_match_stem"] == (
        "regulations under section 42A"
    )

def test_regulations_citation_prefix_alias_rejects_a_near_section_label() -> None:
    selector = bind_uk_table_cell_selector_source_witness(
        {
            "selector_mode": "unique_column_text",
            "match_scope": "full_cell",
            "table_column_entry_action": "delete_entry_text",
            "source_names_containing_target": True,
            "source_parent_mode": "source_owned_entry_instruction",
            "match_text": "regulations under section 42A of ICTA",
        }
    )
    adjudications: list[CompileAdjudication] = []
    replayed = UKReplayPipeline(Path(".")).apply_ops(
        _base("regulations under section 42AA;", "keep"),
        [_op("regulations under section 42A of ICTA", selector_overrides=selector)],
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
    )
    table = replayed.body.children[0].children[0].children[0]
    assert table.children[0].children[0].text == "regulations under section 42AA;"
    assert not any(row.kind == _RULE_ID for row in adjudications)
    assert any(
        row.kind == "uk_replay_table_entry_inline_text_insertion_unresolved"
        and row.blocking
        for row in adjudications
    )

def test_source_citation_prefix_alias_rejects_a_different_label() -> None:
    adjudications: list[CompileAdjudication] = []
    replayed = UKReplayPipeline(Path(".")).apply_ops(
        _base("section 234A(7)(b), (8) and (9);"),
        [
            _op(
                "section 234 of the Taxes Management Act 1970",
                selector_overrides={
                    "source_table_alias_rule_id": _RULE_ID,
                    "source_table_alias_match_mode": "statutory_citation_prefix",
                    "source_table_alias_match_stem": "section 234",
                },
            )
        ],
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
    )
    table = replayed.body.children[0].children[0].children[0]
    assert table.children[0].children[0].text.startswith("section 234A")
    unresolved = [
        row
        for row in adjudications
        if row.kind == "uk_replay_table_entry_inline_text_insertion_unresolved"
    ]
    assert len(unresolved) == 1
    assert unresolved[0].blocking is True
    assert not any(row.kind == _RULE_ID for row in adjudications)

@pytest.mark.parametrize(
    ("field_name", "bad_value", "reason"),
    (
        (
            "source_table_alias_rule_id",
            7,
            "invalid_typed_shape:source_table_alias_rule_id_not_string",
        ),
        (
            "source_table_alias_match_mode",
            False,
            "invalid_typed_shape:source_table_alias_match_mode_not_string",
        ),
        (
            "source_table_alias_match_stem",
            234,
            "invalid_typed_shape:source_table_alias_match_stem_not_string",
        ),
        (
            "source_table_alias_match_context",
            35,
            "invalid_typed_shape:source_table_alias_match_context_not_string",
        ),
        (
            "source_table_alias_kinds",
            42,
            "invalid_typed_shape:source_table_alias_kinds_not_list",
        ),
    ),
)
def test_alias_replay_blocks_coercive_witness_strings(
    field_name: str, bad_value: object, reason: str
) -> None:
    selector_overrides: dict[str, object] = {
        "source_table_alias_rule_id": _RULE_ID,
        "source_table_alias_match_mode": "statutory_citation_prefix",
        "source_table_alias_match_stem": "section 234",
        "source_table_alias_match_context": "Schedule 35",
    }
    selector_overrides[field_name] = bad_value
    adjudications: list[CompileAdjudication] = []

    replayed = UKReplayPipeline(Path(".")).apply_ops(
        _base("section 234(7)(b), (8) and (9);"),
        [
            _op(
                "section 234 of the Taxes Management Act 1970",
                selector_overrides=selector_overrides,
            )
        ],
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
    )

    assert replayed == _base("section 234(7)(b), (8) and (9);")
    assert len(adjudications) == 1
    detail = adjudications[0].detail
    assert adjudications[0].kind == "uk_replay_malformed_provenance_selector"
    assert detail["reason"] == reason
    assert detail["selector_field"] == field_name
    assert detail["strict_disposition"] == "block"

@pytest.mark.parametrize(
    ("field_name", "bad_value"),
    (
        ("source_parent_mode", 1),
        ("source_parent_id", False),
        ("source_deictic_antecedent_kind", 2),
        ("source_deictic_reference", 3),
        ("source_relating_anchor_preimage_rule_id", 4),
    ),
)
def test_table_source_context_blocks_coercive_marker_strings(
    field_name: str, bad_value: object
) -> None:
    selector_overrides: dict[str, object] = {
        "source_table_alias_rule_id": _RULE_ID,
        "source_table_alias_match_mode": "statutory_citation_prefix",
        "source_table_alias_match_stem": "section 234",
    }
    selector_overrides[field_name] = bad_value
    adjudications: list[CompileAdjudication] = []

    replayed = UKReplayPipeline(Path(".")).apply_ops(
        _base("section 234(7)(b), (8) and (9);"),
        [
            _op(
                "section 234 of the Taxes Management Act 1970",
                selector_overrides=selector_overrides,
            )
        ],
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
    )

    assert replayed == _base("section 234(7)(b), (8) and (9);")
    assert len(adjudications) == 1
    detail = adjudications[0].detail
    assert adjudications[0].kind == "uk_replay_malformed_provenance_selector"
    assert detail["reason"] == f"invalid_typed_shape:{field_name}_not_string"
    assert detail["selector_field"] == field_name
    assert detail["strict_disposition"] == "block"

def test_source_citation_prefix_alias_rejects_a_different_schedule() -> None:
    adjudications: list[CompileAdjudication] = []
    replayed = UKReplayPipeline(Path(".")).apply_ops(
        _base("regulations under paragraph 7 of Schedule 14;"),
        [
            _op(
                "paragraph 7 of Schedule 35 to FA 2002",
                selector_overrides={
                    "source_table_alias_rule_id": _RULE_ID,
                    "source_table_alias_match_mode": "statutory_citation_prefix",
                    "source_table_alias_match_stem": "paragraph 7",
                    "source_table_alias_match_context": "Schedule 35",
                },
            )
        ],
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
    )
    table = replayed.body.children[0].children[0].children[0]
    assert table.children[0].children[0].text.startswith("regulations under")
    assert not any(row.kind == _RULE_ID for row in adjudications)

def test_alias_requires_typed_source_parent_and_exact_act_year() -> None:
    no_source_witness: list[CompileAdjudication] = []
    replayed = UKReplayPipeline(Path(".")).apply_ops(
        _base("paragraph 65 of Schedule 14 to the Finance Act 2000"),
        [_op("paragraph 65 of Schedule 14 to FA 2000", source_parent_mode="")],
        allow_oracle_alignment=False,
        adjudications_out=no_source_witness,
    )
    assert replayed.body.children[0].children[0].children[0].children[0].children[0].text.endswith(
        "the Finance Act 2000"
    )
    assert not any(row.kind == _RULE_ID for row in no_source_witness)

    wrong_year: list[CompileAdjudication] = []
    replayed_wrong_year = UKReplayPipeline(Path(".")).apply_ops(
        _base("paragraph 65 of Schedule 14 to the Finance Act 2000"),
        [_op("paragraph 65 of Schedule 14 to FA 2001")],
        allow_oracle_alignment=False,
        adjudications_out=wrong_year,
    )
    assert replayed_wrong_year.body.children[0].children[0].children[0].children[0].children[0].text.endswith(
        "the Finance Act 2000"
    )
    assert any(
        row.kind == "uk_replay_table_entry_inline_text_insertion_unresolved"
        and row.detail.get("blocking") is True
        for row in wrong_year
    )

def test_duplicate_alias_live_cells_remain_unresolved() -> None:
    adjudications: list[CompileAdjudication] = []
    replayed = UKReplayPipeline(Path(".")).apply_ops(
        _base_with_rows(
            "paragraph 65 of Schedule 14 to the Finance Act 2000",
            "paragraph 65 of Schedule 14 to the Finance Act 2000",
        ),
        [_op("paragraph 65 of Schedule 14 to FA 2000")],
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
    )
    assert [
        replayed.body.children[0].children[0].children[0].children[index].children[0].text
        for index in range(2)
    ] == [
        "paragraph 65 of Schedule 14 to the Finance Act 2000",
        "paragraph 65 of Schedule 14 to the Finance Act 2000",
    ]
    assert not any(row.kind == _RULE_ID for row in adjudications)
    unresolved = [
        row
        for row in adjudications
        if row.kind == "uk_replay_table_entry_inline_text_insertion_unresolved"
    ]
    assert len(unresolved) == 1
    assert unresolved[0].detail["preimage_alias_status"] == "not_unique"
    assert unresolved[0].detail["preimage_alias_candidates"] == (
        "paragraph 65 of Schedule 14 to the Finance Act 2000",
    )
    assert any(
        row.kind == "uk_replay_table_entry_inline_text_insertion_unresolved"
        for row in adjudications
    )

def test_source_deictic_inline_alias_uses_exact_act_witness() -> None:
    adjudications: list[CompileAdjudication] = []
    replayed = UKReplayPipeline(Path(".")).apply_ops(
        _base("paragraph 6 of Schedule 9 to the Income and Corporation Taxes Act 1988"),
        [
            _op(
                "paragraph 6 of Schedule 9 to that Act",
                selector_overrides={
                    "source_deictic_antecedent_kind": "act",
                    "source_deictic_reference": (
                        "the Income and Corporation Taxes Act 1988"
                    ),
                    "source_deictic_context": "preceding_source_sibling_named_act",
                },
            )
        ],
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
    )
    cell = replayed.body.children[0].children[0].children[0].children[0].children[0]
    assert cell.text == ""
    alias_rows = [row for row in adjudications if row.kind == _RULE_ID]
    assert len(alias_rows) == 1
    assert alias_rows[0].detail["preimage_alias_kind"] == (
        "uk_source_deictic_statutory_reference"
    )
    assert alias_rows[0].detail["preimage_alias_live_text"].endswith(
        "the Income and Corporation Taxes Act 1988"
    )

def test_source_deictic_inline_alias_stays_blocked_without_witness() -> None:
    adjudications: list[CompileAdjudication] = []
    replayed = UKReplayPipeline(Path(".")).apply_ops(
        _base("paragraph 6 of Schedule 9 to the Income and Corporation Taxes Act 1988"),
        [_op("paragraph 6 of Schedule 9 to that Act")],
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
    )
    cell = replayed.body.children[0].children[0].children[0].children[0].children[0]
    assert cell.text.endswith("the Income and Corporation Taxes Act 1988")
    assert not any(row.kind == _RULE_ID for row in adjudications)
    unresolved = next(
        row
        for row in adjudications
        if row.kind == "uk_replay_table_entry_inline_text_insertion_unresolved"
    )
    assert unresolved.detail.get("preimage_alias_status") is None

def _principal_act_row_source(*, include_target_title: bool = True) -> tuple[ET._Element, ET._Element]:
    target_clause = (
        " of the Taxes Management Act 1970"
        if include_target_title
        else ""
    )
    root = ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}">
          <P1 id="schedule-16-paragraph-10">
            <Pnumber>10</Pnumber><P1para>
              <Text>In the first column of the Table in section 98{target_clause}
              the following entry shall be inserted after the entry relating to
              section 234 of the principal Act—</Text>
              <BlockAmendment><Para><Text>section 246H;</Text></Para></BlockAmendment>
            </P1para>
          </P1>
        </Legislation>
        """
    )
    extracted = root.find(f".//{{{_LEG_NS}}}BlockAmendment")
    assert extracted is not None
    return root, extracted

def test_row_principal_act_alias_is_source_witnessed_and_replayed() -> None:
    root, extracted = _principal_act_row_source()
    records: list[dict[str, object]] = []
    ops = compile_effect_to_ir_ops(
        _row_effect(effect_id="row-principal-act", affecting_provisions="Sch. 16 para. 10"),
        extracted,
        source_root=root,
        lowering_rejections_out=records,
    )
    assert len(ops) == 1
    selector_tag = next(
        tag for tag in ops[0].provenance_tags if tag.startswith(NOTE_TABLE_ROW_INSERT_SELECTOR)
    )
    selector = json.loads(selector_tag.removeprefix(NOTE_TABLE_ROW_INSERT_SELECTOR))
    assert selector["relating_text"] == "section 234 of the Taxes Management Act 1970"
    assert selector["source_relating_text"] == "section 234 of the principal Act"
    assert selector["source_table_alias_kinds"] == [
        "source_parent_principal_act_target_title"
    ]

    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(
        _row_base("section 234 of the Taxes Management Act 1970"),
        adjudications_out=adjudications,
    )
    executor.apply_op(ops[0])
    table = executor.statute.body.children[0].children[0].children[0]
    assert len(table.children) == 2
    assert table.children[1].children[0].text == "section 246H"
    alias_rows = [row for row in adjudications if row.kind == _ROW_ALIAS_RULE_ID]
    assert len(alias_rows) == 1
    assert alias_rows[0].blocking is False
    assert alias_rows[0].detail["source_relating_text"] == (
        "section 234 of the principal Act"
    )
    assert classify_uk_replay_adjudication_bucket(_ROW_ALIAS_RULE_ID) == (
        "nonblocking_observation"
    )

def test_row_principal_act_alias_matches_a_qualified_live_citation() -> None:
    root, extracted = _principal_act_row_source()
    ops = compile_effect_to_ir_ops(
        _row_effect(effect_id="row-principal-act-qualified", affecting_provisions="Sch. 16 para. 10"),
        extracted,
        source_root=root,
    )
    selector_tag = next(
        tag for tag in ops[0].provenance_tags if tag.startswith(NOTE_TABLE_ROW_INSERT_SELECTOR)
    )
    selector = json.loads(selector_tag.removeprefix(NOTE_TABLE_ROW_INSERT_SELECTOR))
    assert selector["source_table_alias_match_mode"] == "statutory_citation_prefix"
    assert selector["source_table_alias_match_stem"] == "section 234"

    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(
        _row_base("section 234(7)(b), (8) and (9);"),
        adjudications_out=adjudications,
    )
    executor.apply_op(ops[0])
    table = executor.statute.body.children[0].children[0].children[0]
    assert len(table.children) == 2
    assert table.children[1].children[0].text == "section 246H"
    alias_rows = [row for row in adjudications if row.kind == _ROW_ALIAS_RULE_ID]
    assert len(alias_rows) == 1
    assert alias_rows[0].detail["selector"]["source_table_alias_match_stem"] == (
        "section 234"
    )

def test_row_principal_act_alias_does_not_match_a_different_section_label() -> None:
    root, extracted = _principal_act_row_source()
    ops = compile_effect_to_ir_ops(
        _row_effect(effect_id="row-principal-act-near-miss", affecting_provisions="Sch. 16 para. 10"),
        extracted,
        source_root=root,
    )
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(
        _row_base("section 234A;"),
        adjudications_out=adjudications,
    )
    executor.apply_op(ops[0])
    table = executor.statute.body.children[0].children[0].children[0]
    assert len(table.children) == 1
    unresolved = [
        row
        for row in adjudications
        if row.kind == "uk_replay_table_entry_row_insert_unresolved"
    ]
    assert len(unresolved) == 1
    assert unresolved[0].blocking is True
    assert unresolved[0].detail["reason_code"] == "entry_not_found"

def test_row_deictic_act_alias_uses_preceding_source_sibling() -> None:
    root = ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}">
          <P1 id="schedule-8-paragraph-50"><Pnumber>50</Pnumber><P1para>
            <Text>In the Table in section 98 of the Taxes Management Act 1970,
            the entry “regulations under section 431E(1) or 441A(3);” shall be
            inserted—</Text>
            <P3 id="schedule-8-paragraph-50-a"><Pnumber>a</Pnumber><P3para>
              <Text>in the first column after the entry relating to regulations
              under section 333 of the Taxes Act 1988, and</Text>
            </P3para></P3>
            <P3 id="schedule-8-paragraph-50-b"><Pnumber>b</Pnumber><P3para>
              <Text>in the second column after the entry relating to section
              375(5) of that Act.</Text>
            </P3para></P3>
          </P1para></P1>
        </Legislation>
        """
    )
    extracted = root.find(f".//{{{_LEG_NS}}}P3[@id='schedule-8-paragraph-50-b']")
    assert extracted is not None
    records: list[dict[str, object]] = []
    ops = compile_effect_to_ir_ops(
        _row_effect(effect_id="row-deictic-act", affecting_provisions="Sch. 8 para. 50(b)"),
        extracted,
        source_root=root,
        lowering_rejections_out=records,
    )
    assert len(ops) == 1
    selector_tag = next(
        tag for tag in ops[0].provenance_tags if tag.startswith(NOTE_TABLE_ROW_INSERT_SELECTOR)
    )
    selector = json.loads(selector_tag.removeprefix(NOTE_TABLE_ROW_INSERT_SELECTOR))
    assert selector["relating_text"] == "section 375(5) of the Taxes Act 1988"
    assert selector["source_relating_text"] == "section 375(5) of that Act"
    assert selector["source_deictic_reference"] == "the Taxes Act 1988"

    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(
        _two_column_row_base("left", "section 375(5) of the Taxes Act 1988"),
        adjudications_out=adjudications,
    )
    executor.apply_op(ops[0])
    table = executor.statute.body.children[0].children[0].children[0]
    assert len(table.children) == 2
    assert any(row.kind == _ROW_ALIAS_RULE_ID for row in adjudications)

def test_row_regulations_citation_prefix_alias_is_source_witnessed() -> None:
    root = ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}">
          <P1 id="schedule-8-paragraph-50"><Pnumber>50</Pnumber><P1para>
            <Text>In the Table in section 98 of the Taxes Management Act 1970,
            the entry “regulations under section 431E(1) or 441A(3);” shall be
            inserted—</Text>
            <P3 id="schedule-8-paragraph-50-a"><Pnumber>a</Pnumber><P3para>
              <Text>in the first column after the entry relating to regulations
              under section 333 of the Taxes Act 1988, and</Text>
            </P3para></P3>
            <P3 id="schedule-8-paragraph-50-b"><Pnumber>b</Pnumber><P3para>
              <Text>in the second column after the entry relating to section 375(5) of that Act.</Text>
            </P3para></P3>
            <BlockAmendment><Para><Text>regulations under section 431E(1) or 441A(3);</Text></Para></BlockAmendment>
          </P1para></P1>
        </Legislation>
        """
    )
    extracted = root.find(f".//{{{_LEG_NS}}}P3[@id='schedule-8-paragraph-50-a']")
    assert extracted is not None
    ops = compile_effect_to_ir_ops(
        _row_effect(effect_id="row-regulations-prefix", affecting_provisions="Sch. 8 para. 50(a)"),
        extracted,
        source_root=root,
    )
    assert len(ops) == 1
    selector_tag = next(
        tag for tag in ops[0].provenance_tags if tag.startswith(NOTE_TABLE_ROW_INSERT_SELECTOR)
    )
    selector = json.loads(selector_tag.removeprefix(NOTE_TABLE_ROW_INSERT_SELECTOR))
    assert selector["source_table_alias_match_mode"] == "statutory_citation_prefix"
    assert selector["source_table_alias_match_stem"] == "regulations under section 333"

    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(
        _row_base("regulations under section 333;"),
        adjudications_out=adjudications,
    )
    executor.apply_op(ops[0])
    table = executor.statute.body.children[0].children[0].children[0]
    assert len(table.children) == 2
    assert table.children[1].children[0].text == (
        "regulations under section 431E(1) or 441A(3)"
    )
    alias_rows = [row for row in adjudications if row.kind == _ROW_ALIAS_RULE_ID]
    assert len(alias_rows) == 1
    assert alias_rows[0].detail["source_table_alias_match_stem"] == (
        "regulations under section 333"
    )

def test_row_regulations_principal_act_alias_uses_typed_affected_title() -> None:
    root = ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}">
          <P2 id="section-203-13"><Pnumber>13</Pnumber><P2para>
            <Text>In the first column of the Table, after the entry relating to
            regulations under section 431E(1) or 441A(3) of the principal Act,
            insert—</Text>
            <BlockAmendment><Para><Text>section 468P(6); regulations under section 468PB(3);</Text></Para></BlockAmendment>
          </P2para></P2>
        </Legislation>
        """
    )
    extracted = root.find(f".//{{{_LEG_NS}}}BlockAmendment")
    assert extracted is not None
    records: list[dict[str, object]] = []
    ops = compile_effect_to_ir_ops(
        _row_effect(
            effect_id="row-regulations-principal-act",
            affecting_provisions="s. 203(13)",
        ),
        extracted,
        source_root=root,
        lowering_rejections_out=records,
    )
    assert len(ops) == 1
    selector_tag = next(
        tag for tag in ops[0].provenance_tags if tag.startswith(NOTE_TABLE_ROW_INSERT_SELECTOR)
    )
    selector = json.loads(selector_tag.removeprefix(NOTE_TABLE_ROW_INSERT_SELECTOR))
    assert selector["source_principal_act_rule_id"] == (
        UK_TABLE_REGULATIONS_PRINCIPAL_ACT_TARGET_RULE_ID
    )
    assert selector["source_target_title_witness"] == (
        "effect_target_title_exact_table_target"
    )
    assert selector["relating_text"] == (
        "regulations under section 431E(1) or 441A(3) of the Taxes Management Act 1970"
    )

    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(
        _row_base("regulations under section 431E(1) or 441A(3)"),
        adjudications_out=adjudications,
    )
    executor.apply_op(ops[0])
    table = executor.statute.body.children[0].children[0].children[0]
    assert len(table.children) == 2
    assert table.children[1].children[0].text == (
        "section 468P(6); regulations under section 468PB(3)"
    )
    alias_rows = [row for row in adjudications if row.kind == _ROW_ALIAS_RULE_ID]
    assert len(alias_rows) == 1
    assert alias_rows[0].detail["selector"]["source_principal_act_rule_id"] == (
        UK_TABLE_REGULATIONS_PRINCIPAL_ACT_TARGET_RULE_ID
    )

def test_row_regulations_citation_prefix_alias_rejects_near_section() -> None:
    root = ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}">
          <P1 id="schedule-8-paragraph-50"><Pnumber>50</Pnumber><P1para>
            <Text>In the Table in section 98 of the Taxes Management Act 1970,
            the entry “regulations under section 431E(1) or 441A(3);” shall be
            inserted—</Text>
            <P3 id="schedule-8-paragraph-50-a"><Pnumber>a</Pnumber><P3para>
              <Text>in the first column after the entry relating to regulations
              under section 333 of the Taxes Act 1988, and</Text>
            </P3para></P3>
            <P3 id="schedule-8-paragraph-50-b"><Pnumber>b</Pnumber><P3para>
              <Text>in the second column after the entry relating to section 375(5) of that Act.</Text>
            </P3para></P3>
            <BlockAmendment><Para><Text>regulations under section 431E(1) or 441A(3);</Text></Para></BlockAmendment>
          </P1para></P1>
        </Legislation>
        """
    )
    extracted = root.find(f".//{{{_LEG_NS}}}P3[@id='schedule-8-paragraph-50-a']")
    assert extracted is not None
    ops = compile_effect_to_ir_ops(
        _row_effect(effect_id="row-regulations-prefix-near", affecting_provisions="Sch. 8 para. 50(a)"),
        extracted,
        source_root=root,
    )
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(
        _row_base("regulations under section 333A;"),
        adjudications_out=adjudications,
    )
    executor.apply_op(ops[0])
    table = executor.statute.body.children[0].children[0].children[0]
    assert len(table.children) == 1
    unresolved = [
        row
        for row in adjudications
        if row.kind == "uk_replay_table_entry_row_insert_unresolved"
    ]
    assert len(unresolved) == 1
    assert unresolved[0].blocking is True
    assert unresolved[0].detail["reason_code"] == "entry_not_found"

def test_row_principal_act_without_source_title_stays_blocked() -> None:
    root, extracted = _principal_act_row_source(include_target_title=False)
    ops = compile_effect_to_ir_ops(
        _row_effect(effect_id="row-principal-act-unwitnessed", affecting_provisions="Sch. 16 para. 10"),
        extracted,
        source_root=root,
    )
    assert len(ops) == 1
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(
        _row_base("section 234 of the Taxes Management Act 1970"),
        adjudications_out=adjudications,
    )
    executor.apply_op(ops[0])
    table = executor.statute.body.children[0].children[0].children[0]
    assert len(table.children) == 1
    unresolved = [
        row
        for row in adjudications
        if row.kind == "uk_replay_table_entry_row_insert_unresolved"
    ]
    assert len(unresolved) == 1
    assert unresolved[0].blocking is True
    assert unresolved[0].detail["reason_code"] == "entry_not_found"

def test_row_alias_never_hides_duplicate_live_rows() -> None:
    root, extracted = _principal_act_row_source()
    ops = compile_effect_to_ir_ops(
        _row_effect(effect_id="row-principal-act-duplicate", affecting_provisions="Sch. 16 para. 10"),
        extracted,
        source_root=root,
    )
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(
        _row_base(
            "section 234 of the Taxes Management Act 1970",
            "section 234 of the Taxes Management Act 1970",
        ),
        adjudications_out=adjudications,
    )
    executor.apply_op(ops[0])
    table = executor.statute.body.children[0].children[0].children[0]
    assert len(table.children) == 2
    unresolved = [
        row
        for row in adjudications
        if row.kind == "uk_replay_table_entry_row_insert_unresolved"
    ]
    assert len(unresolved) == 1
    assert unresolved[0].detail["reason_code"] == "entry_not_unique"

def test_source_owned_column_entry_prefers_bounded_prefix_over_explanatory_cell() -> None:
    selector = {
        "rule_id": "uk_effect_table_entry_row_insert",
        "selector_mode": "column_entry",
        "direction": "after",
        "column_index": 1,
        "entry_index": 1,
        "relating_text": "regulations under section 602",
        "inserted_text": "regulations under section 605(1A)(b) to (d);",
        "source_names_table": True,
        "source_payload_mode": "column_entry_text",
        "allow_unique_descendant_table": True,
    }
    op = LegalOperation(
        op_id="uk-table-prefix-anchor-test",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "98"),)),
        payload=IRNode(
            kind=IRNodeKind.ROW,
            children=(
                IRNode(
                    kind=IRNodeKind.CELL,
                    text="regulations under section 605(1A)(b) to (d);",
                ),
            ),
        ),
        provenance_tags=(NOTE_TABLE_ROW_INSERT_SELECTOR + json.dumps(selector),),
    )
    adjudications: list[CompileAdjudication] = []
    replayed = UKReplayPipeline(Path(".")).apply_ops(
        _row_base(
            "The references in this Table to regulations under section 602 have effect only for the purposes of this sentence.",
            "regulations under section 602;",
        ),
        [op],
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
    )
    table = replayed.body.children[0].children[0].children[0]
    assert [row.children[0].text for row in table.children] == [
        "The references in this Table to regulations under section 602 have effect only for the purposes of this sentence.",
        "regulations under section 602;",
        "regulations under section 605(1A)(b) to (d);",
    ]
    prefix_rows = [row for row in adjudications if row.kind == _ROW_PREFIX_RULE_ID]
    assert len(prefix_rows) == 1
    assert prefix_rows[0].detail["source_anchor_match_mode"] == "source_prefix"
    assert prefix_rows[0].detail["strict_disposition"] == "record"

def test_source_owned_column_entry_duplicate_preferred_prefixes_remain_blocked() -> None:
    selector = {
        "rule_id": "uk_effect_table_entry_row_insert",
        "selector_mode": "column_entry",
        "direction": "after",
        "column_index": 1,
        "entry_index": 1,
        "relating_text": "regulations under section 602",
        "inserted_text": "regulations under section 605;",
        "source_names_table": True,
        "source_payload_mode": "column_entry_text",
        "allow_unique_descendant_table": True,
    }
    op = LegalOperation(
        op_id="uk-table-prefix-anchor-duplicate-test",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "98"),)),
        payload=IRNode(
            kind=IRNodeKind.ROW,
            children=(IRNode(kind=IRNodeKind.CELL, text="regulations under section 605;"),),
        ),
        provenance_tags=(NOTE_TABLE_ROW_INSERT_SELECTOR + json.dumps(selector),),
    )
    adjudications: list[CompileAdjudication] = []
    replayed = UKReplayPipeline(Path(".")).apply_ops(
        _row_base(
            "regulations under section 602;",
            "regulations under section 602; additional text",
        ),
        [op],
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
    )
    table = replayed.body.children[0].children[0].children[0]
    assert len(table.children) == 2
    unresolved = next(
        row
        for row in adjudications
        if row.kind == "uk_replay_table_entry_row_insert_unresolved"
    )
    assert unresolved.detail["reason_code"] == "entry_not_unique"
    assert unresolved.detail["source_anchor_match_mode"] == "source_prefix"
    assert unresolved.blocking is True

def test_source_target_title_alias_normalizes_only_the_named_affected_act() -> None:
    bound = bind_uk_table_row_selector_source_witness(
        {
            "rule_id": "uk_effect_table_entry_row_insert",
            "selector_mode": "column_entry",
            "column_index": 1,
            "entry_index": 1,
            "direction": "after",
            "relating_text": "Part III of the Taxes Management Act 1970",
            "source_names_table": True,
        },
        effect_target_title="Taxes Management Act 1970",
    )
    assert bound["relating_text"] == "Part III of this Act"
    assert bound["source_relating_text"] == (
        "Part III of the Taxes Management Act 1970"
    )
    assert bound["source_table_alias_rule_id"] == _THIS_ACT_ALIAS_RULE_ID
    assert bound["source_table_alias_match_mode"] == (
        "source_target_title_to_this_act"
    )
    not_named = bind_uk_table_row_selector_source_witness(
        {
            "rule_id": "uk_effect_table_entry_row_insert",
            "selector_mode": "column_entry",
            "column_index": 1,
            "entry_index": 1,
            "direction": "after",
            "relating_text": "Part III of the Taxes Management Act 1970",
            "source_names_table": True,
        },
        effect_target_title="Income Tax Act 2007",
    )
    assert "source_table_alias_rule_id" not in not_named

def test_source_target_title_alias_replays_one_exact_table_row() -> None:
    selector = {
        "rule_id": "uk_effect_table_entry_row_insert",
        "selector_mode": "column_entry",
        "direction": "after",
        "column_index": 1,
        "entry_index": 1,
        "relating_text": "Part III of this Act",
        "source_relating_text": "Part III of the Taxes Management Act 1970",
        "source_table_alias_rule_id": _THIS_ACT_ALIAS_RULE_ID,
        "source_table_alias_kinds": ("source_target_title_to_this_act",),
        "source_table_alias_match_mode": "source_target_title_to_this_act",
        "source_table_alias_match_stem": "Part III of this Act",
        "source_table_alias_normalized_text": "Part III of this Act",
        "source_names_table": True,
        "source_payload_mode": "column_entry_text",
        "allow_unique_descendant_table": True,
    }
    op = LegalOperation(
        op_id="uk-table-this-act-alias-test",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "98"),)),
        payload=IRNode(
            kind=IRNodeKind.ROW,
            children=(IRNode(kind=IRNodeKind.CELL, text="regulations under section 59E of this Act"),),
        ),
        provenance_tags=(NOTE_TABLE_ROW_INSERT_SELECTOR + json.dumps(selector),),
    )
    adjudications: list[CompileAdjudication] = []
    replayed = UKReplayPipeline(Path(".")).apply_ops(
        _row_base("Part III of this Act, except sections 16 and 24(2);", "keep"),
        [op],
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
    )
    table = replayed.body.children[0].children[0].children[0]
    assert len(table.children) == 3
    assert table.children[1].children[0].text == (
        "regulations under section 59E of this Act"
    )
    assert any(row.kind == _THIS_ACT_ALIAS_RULE_ID for row in adjudications)

def test_source_schedule_citation_stem_is_delimiter_safe() -> None:
    bound = bind_uk_table_row_selector_source_witness(
        {
            "rule_id": "uk_effect_table_entry_row_insert",
            "selector_mode": "column_entry",
            "column_index": 2,
            "entry_index": 1,
            "direction": "after",
            "relating_text": "Schedule 13 to the Taxes Act 1988",
            "source_names_table": True,
        },
        effect_target_title="Taxes Management Act 1970",
    )
    assert bound["relating_text"] == "Schedule 13 to the Taxes Act 1988"
    assert bound["source_table_alias_rule_id"] == _ROW_ALIAS_RULE_ID
    assert bound["source_table_alias_match_mode"] == "statutory_citation_prefix"
    assert bound["source_table_alias_match_stem"] == "Schedule 13"

    paragraph = bind_uk_table_row_selector_source_witness(
        {
            "rule_id": "uk_effect_table_entry_row_insert",
            "selector_mode": "column_entry",
            "column_index": 1,
            "entry_index": 1,
            "direction": "after",
            "relating_text": "paragraph 4 of Schedule 22 to the Taxes Act 1988",
            "source_names_table": True,
        },
        effect_target_title="Taxes Management Act 1970",
    )
    assert paragraph["source_table_alias_match_stem"] == "paragraph 4"
    assert paragraph["source_table_alias_match_context"] == "Schedule 22"

    not_schedule = bind_uk_table_row_selector_source_witness(
        {
            "rule_id": "uk_effect_table_entry_row_insert",
            "selector_mode": "column_entry",
            "column_index": 2,
            "entry_index": 1,
            "direction": "after",
            "relating_text": "the Schedule to the Taxes Act 1988",
            "source_names_table": True,
        },
        effect_target_title="Taxes Management Act 1970",
    )
    assert "source_table_alias_match_stem" not in not_schedule

def test_source_schedule_citation_stem_replays_one_exact_row() -> None:
    selector = {
        "rule_id": "uk_effect_table_entry_row_insert",
        "selector_mode": "column_entry",
        "direction": "after",
        "column_index": 2,
        "entry_index": 1,
        "relating_text": "Schedule 13 to the Taxes Act 1988",
        "source_relating_text": "Schedule 13 to the Taxes Act 1988",
        "source_table_alias_rule_id": _ROW_ALIAS_RULE_ID,
        "source_table_alias_match_mode": "statutory_citation_prefix",
        "source_table_alias_match_stem": "Schedule 13",
        "source_names_table": True,
        "source_payload_mode": "column_entry_text",
        "allow_unique_descendant_table": True,
    }
    op = LegalOperation(
        op_id="uk-table-schedule-citation-alias-test",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "98"),)),
        payload=IRNode(
            kind=IRNodeKind.ROW,
            children=(IRNode(kind=IRNodeKind.CELL, text="Schedule 13A;"),),
        ),
        provenance_tags=(NOTE_TABLE_ROW_INSERT_SELECTOR + json.dumps(selector),),
    )
    adjudications: list[CompileAdjudication] = []
    replayed = UKReplayPipeline(Path(".")).apply_ops(
        _two_column_row_base("keep", "Schedule 13;"),
        [op],
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
    )
    table = replayed.body.children[0].children[0].children[0]
    assert len(table.children) == 2
    assert table.children[1].children[0].text == "Schedule 13A;"
    alias_rows = [row for row in adjudications if row.kind == _ROW_ALIAS_RULE_ID]
    assert len(alias_rows) == 1
    assert alias_rows[0].detail["source_table_alias_match_stem"] == "Schedule 13"

def test_source_schedule_context_replays_only_the_named_row() -> None:
    selector = {
        "rule_id": "uk_effect_table_entry_row_insert",
        "selector_mode": "column_entry",
        "direction": "after",
        "column_index": 1,
        "entry_index": 1,
        "relating_text": "paragraph 4 of Schedule 22 to the Taxes Act 1988",
        "source_relating_text": "paragraph 4 of Schedule 22 to the Taxes Act 1988",
        "source_table_alias_rule_id": _ROW_ALIAS_RULE_ID,
        "source_table_alias_match_mode": "statutory_citation_prefix",
        "source_table_alias_match_stem": "paragraph 4",
        "source_table_alias_match_context": "Schedule 22",
        "source_names_table": True,
        "source_payload_mode": "column_entry_text",
        "allow_unique_descendant_table": True,
    }
    op = LegalOperation(
        op_id="uk-table-schedule-context-alias-test",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "98"),)),
        payload=IRNode(
            kind=IRNodeKind.ROW,
            children=(IRNode(kind=IRNodeKind.CELL, text="new row"),),
        ),
        provenance_tags=(NOTE_TABLE_ROW_INSERT_SELECTOR + json.dumps(selector),),
    )
    adjudications: list[CompileAdjudication] = []
    replayed = UKReplayPipeline(Path(".")).apply_ops(
        _row_base(
            "Schedule 22, paragraph 4.",
            "Section 67(4) of, and paragraph 4(3) of Schedule 12 to, the Finance Act 1980.",
        ),
        [op],
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
    )
    table = replayed.body.children[0].children[0].children[0]
    assert [row.children[0].text for row in table.children] == [
        "Schedule 22, paragraph 4.",
        "new row",
        "Section 67(4) of, and paragraph 4(3) of Schedule 12 to, the Finance Act 1980.",
    ]
    alias_rows = [row for row in adjudications if row.kind == _ROW_ALIAS_RULE_ID]
    assert len(alias_rows) == 1
    assert alias_rows[0].detail["source_table_alias_match_context"] == "Schedule 22"

def test_source_schedule_context_mismatch_remains_blocking() -> None:
    selector = {
        "rule_id": "uk_effect_table_entry_row_insert",
        "selector_mode": "column_entry",
        "direction": "after",
        "column_index": 1,
        "entry_index": 1,
        "relating_text": "paragraph 4 of Schedule 22 to the Taxes Act 1988",
        "source_relating_text": "paragraph 4 of Schedule 22 to the Taxes Act 1988",
        "source_table_alias_rule_id": _ROW_ALIAS_RULE_ID,
        "source_table_alias_match_mode": "statutory_citation_prefix",
        "source_table_alias_match_stem": "paragraph 4",
        "source_table_alias_match_context": "Schedule 22",
        "source_names_table": True,
        "source_payload_mode": "column_entry_text",
        "allow_unique_descendant_table": True,
    }
    op = LegalOperation(
        op_id="uk-table-schedule-context-mismatch-test",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "98"),)),
        payload=IRNode(
            kind=IRNodeKind.ROW,
            children=(IRNode(kind=IRNodeKind.CELL, text="must not insert"),),
        ),
        provenance_tags=(NOTE_TABLE_ROW_INSERT_SELECTOR + json.dumps(selector),),
    )
    adjudications: list[CompileAdjudication] = []
    replayed = UKReplayPipeline(Path(".")).apply_ops(
        _row_base("paragraph 4 of Schedule 12 to the Finance Act 1980."),
        [op],
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
    )
    table = replayed.body.children[0].children[0].children[0]
    assert len(table.children) == 1
    unresolved = next(
        row
        for row in adjudications
        if row.kind == "uk_replay_table_entry_row_insert_unresolved"
    )
    assert unresolved.blocking is True
    assert unresolved.detail["reason_code"] == "entry_not_found"

@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_ukpga_2000_schedule_22_paragraph_4_alias_replays_named_row() -> None:
    from farchive import Farchive

    with Farchive(_DB_PATH, readonly=True) as archive:
        effect = next(
            row
            for row in load_effects_for_statute_from_archive("ukpga/1970/9", archive)
            if row.effect_id == _REAL_2000_SCHEDULE_22_PARAGRAPH_4_EFFECT_ID
        )
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        try:
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                source_root=selection.source_context.root,
                lowering_rejections_out=[],
            )
        finally:
            evict_source_root_caches(selection.source_context.root)

    assert len(ops) == 1
    selector_tag = next(
        tag
        for tag in ops[0].provenance_tags
        if tag.startswith(NOTE_TABLE_ROW_INSERT_SELECTOR)
    )
    selector = json.loads(selector_tag.removeprefix(NOTE_TABLE_ROW_INSERT_SELECTOR))
    assert selector["source_table_alias_match_stem"] == "paragraph 4"
    assert selector["source_table_alias_match_context"] == "Schedule 22"

    adjudications: list[CompileAdjudication] = []
    replayed = UKReplayPipeline(Path(".")).apply_ops(
        _row_base(
            "Schedule 22, paragraph 4.",
            "Section 67(4) of, and paragraph 4(3) of Schedule 12 to, the Finance Act 1980.",
        ),
        ops,
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
    )
    table = replayed.body.children[0].children[0].children[0]
    assert [row.children[0].text for row in table.children] == [
        "Schedule 22, paragraph 4.",
        "regulations under paragraph 11B(5) of Schedule 28B",
        "Section 67(4) of, and paragraph 4(3) of Schedule 12 to, the Finance Act 1980.",
    ]
    alias_rows = [row for row in adjudications if row.kind == _ROW_ALIAS_RULE_ID]
    assert len(alias_rows) == 1
    assert alias_rows[0].detail["source_table_alias_match_context"] == "Schedule 22"

def test_source_parent_table_witness_admits_only_unique_descendant_carrier() -> None:
    selector = {
        "rule_id": "uk_effect_table_entry_row_insert",
        "selector_mode": "relating_entry",
        "column_index": 1,
        "entry_index": 1,
        "direction": "before",
        "relating_text": "section 647 of ITTOIA 2005",
        "source_names_table": True,
        "source_table_context_rule_id": (
            "uk_effect_table_source_parent_table_context_recovered"
        ),
        "source_table_context_section": "98",
    }
    bound = bind_uk_table_row_selector_source_witness(selector)
    assert bound["allow_unique_descendant_table"] is True

    without_witness = bind_uk_table_row_selector_source_witness(
        {**selector, "source_table_context_rule_id": ""}
    )
    assert "allow_unique_descendant_table" not in without_witness

def test_row_insert_recovers_missing_subsection_parent_only_with_unique_table() -> None:
    selector = {
        "rule_id": "uk_effect_table_entry_row_insert",
        "selector_mode": "column_final_entry",
        "column_index": 2,
        "entry_index": 1,
        "direction": "after",
        "relating_text": "final entry",
        "inserted_text": "Section 130 of FA 2006",
        "source_names_table": True,
        "allow_unique_descendant_table": True,
    }
    op = LegalOperation(
        op_id="uk-table-missing-subsection-parent-recovery",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            path=(("section", "98"), ("subsection", "5")),
        ),
        payload=IRNode(
            kind=IRNodeKind.ROW,
            children=(
                IRNode(kind=IRNodeKind.CELL, text=""),
                IRNode(kind=IRNodeKind.CELL, text="Section 130 of FA 2006"),
            ),
        ),
        provenance_tags=(NOTE_TABLE_ROW_INSERT_SELECTOR + json.dumps(selector),),
    )
    table = IRNode(
        kind=IRNodeKind.TABLE,
        children=(
            IRNode(
                kind=IRNodeKind.ROW,
                children=(
                    IRNode(kind=IRNodeKind.CELL, text=""),
                    IRNode(kind=IRNodeKind.CELL, text="existing final entry"),
                ),
            ),
        ),
    )
    base = IRStatute(
        statute_id="ukpga/1970/9",
        title="Taxes Management Act 1970",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="98",
                    children=(
                        IRNode(kind=IRNodeKind.SUBSECTION, label="3", children=(table,)),
                    ),
                ),
            ),
        ),
    )
    adjudications: list[CompileAdjudication] = []

    replayed = UKReplayPipeline(Path(".")).apply_ops(
        base,
        [op],
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
    )

    rows = replayed.body.children[0].children[0].children[0].children
    assert [tuple(cell.text for cell in row.children) for row in rows] == [
        ("", "existing final entry"),
        ("", "Section 130 of FA 2006"),
    ]
    recovery = [
        row
        for row in adjudications
        if row.kind == "uk_replay_target_resolved_by_recursive_descent"
    ]
    assert len(recovery) == 1
    assert recovery[0].detail["recovery_mode"] == (
        "source_owned_table_descendant_parent_insert"
    )
    assert not any(
        row.kind == "uk_replay_table_entry_row_insert_unresolved"
        for row in adjudications
    )

@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_ukpga_1996_schedule_row_carries_source_alias_stem() -> None:
    from farchive import Farchive

    with Farchive(_DB_PATH, readonly=True) as archive:
        effect = next(
            row
            for row in load_effects_for_statute_from_archive("ukpga/1970/9", archive)
            if row.effect_id == _REAL_SCHEDULE_ROW_EFFECT_ID
        )
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        try:
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                source_root=selection.source_context.root,
                lowering_rejections_out=[],
            )
        finally:
            evict_source_root_caches(selection.source_context.root)

    assert len(ops) == 1
    selector_tag = next(
        tag for tag in ops[0].provenance_tags if tag.startswith(NOTE_TABLE_ROW_INSERT_SELECTOR)
    )
    selector = json.loads(selector_tag.removeprefix(NOTE_TABLE_ROW_INSERT_SELECTOR))
    assert selector["relating_text"] == "Schedule 13 to the Taxes Act 1988"
    assert selector["source_table_alias_match_mode"] == "statutory_citation_prefix"
    assert selector["source_table_alias_match_stem"] == "Schedule 13"

@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_ukpga_2007_regulations_entry_carries_source_alias_and_replays() -> None:
    from farchive import Farchive

    with Farchive(_DB_PATH, readonly=True) as archive:
        effect = next(
            row
            for row in load_effects_for_statute_from_archive("ukpga/1970/9", archive)
            if row.effect_id == _REAL_2007_REGULATIONS_REPEAL_EFFECT_ID
        )
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        try:
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                source_root=selection.source_context.root,
                lowering_rejections_out=[],
            )
        finally:
            evict_source_root_caches(selection.source_context.root)

    assert len(ops) == 1
    selector_tag = next(
        tag for tag in ops[0].provenance_tags if tag.startswith(NOTE_TABLE_CELL_SELECTOR)
    )
    selector = json.loads(selector_tag.removeprefix(NOTE_TABLE_CELL_SELECTOR))
    assert selector["source_table_alias_match_mode"] == "statutory_citation_prefix"
    assert selector["source_table_alias_match_stem"] == (
        "regulations under section 42A"
    )
    adjudications: list[CompileAdjudication] = []
    replayed = UKReplayPipeline(Path(".")).apply_ops(
        _base("regulations under section 42A;", "keep"),
        ops,
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
    )
    table = replayed.body.children[0].children[0].children[0]
    assert table.children[0].children[0].text == ""
    assert table.children[0].children[1].text == "keep"
    assert any(row.kind == _RULE_ID for row in adjudications)
    assert not any(
        row.kind == "uk_replay_table_entry_inline_text_insertion_unresolved"
        for row in adjudications
    )

@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_ukpga_2010_parent_table_witness_replays_unique_descendant() -> None:
    from farchive import Farchive

    with Farchive(_DB_PATH, readonly=True) as archive:
        effect = next(
            row
            for row in load_effects_for_statute_from_archive("ukpga/1970/9", archive)
            if row.effect_id == _REAL_UNIQUE_CARRIER_ROW_EFFECT_ID
        )
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        try:
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                source_root=selection.source_context.root,
                lowering_rejections_out=[],
            )
        finally:
            evict_source_root_caches(selection.source_context.root)

    assert len(ops) == 1
    selector_tag = next(
        tag for tag in ops[0].provenance_tags if tag.startswith(NOTE_TABLE_ROW_INSERT_SELECTOR)
    )
    selector = json.loads(selector_tag.removeprefix(NOTE_TABLE_ROW_INSERT_SELECTOR))
    assert selector["allow_unique_descendant_table"] is True
    adjudications: list[CompileAdjudication] = []
    replayed = UKReplayPipeline(Path(".")).apply_ops(
        _two_column_row_base("section 647 of ITTOIA 2005", "keep"),
        ops,
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
    )
    table = replayed.body.children[0].children[0].children[0]
    assert table.children[0].children[0].text == "Section 302B of ITTOIA 2005"
    assert not any(
        row.kind == "uk_replay_table_entry_row_insert_unresolved"
        for row in adjudications
    )

@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_ukpga_1994_row_anchor_prefers_exact_entry_over_explanatory_cell() -> None:
    from farchive import Farchive

    with Farchive(_DB_PATH, readonly=True) as archive:
        effect = next(
            row
            for row in load_effects_for_statute_from_archive("ukpga/1970/9", archive)
            if row.effect_id == _REAL_PREFIX_ROW_EFFECT_ID
        )
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        try:
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                source_root=selection.source_context.root,
                lowering_rejections_out=[],
            )
        finally:
            evict_source_root_caches(selection.source_context.root)

    assert len(ops) == 1
    selector_tag = next(
        tag for tag in ops[0].provenance_tags if tag.startswith(NOTE_TABLE_ROW_INSERT_SELECTOR)
    )
    selector = json.loads(selector_tag.removeprefix(NOTE_TABLE_ROW_INSERT_SELECTOR))
    assert selector["selector_mode"] == "column_entry"
    assert selector["source_names_table"] is True
    assert selector["source_payload_mode"] == "column_entry_text"
    assert selector["relating_text"] == "regulations under section 602"

    adjudications: list[CompileAdjudication] = []
    replayed = UKReplayPipeline(Path(".")).apply_ops(
        _row_base(
            "The references in this Table to regulations under section 602 have effect only for the purposes of this sentence.",
            "regulations under section 602;",
        ),
        ops,
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
    )
    table = replayed.body.children[0].children[0].children[0]
    assert len(table.children) == 3
    assert table.children[1].children[0].text == "regulations under section 602;"
    assert any(row.kind == _ROW_PREFIX_RULE_ID for row in adjudications)

@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_ukpga_1994_principal_act_row_carries_qualified_stem() -> None:
    from farchive import Farchive

    with Farchive(_DB_PATH, readonly=True) as archive:
        effect = next(
            row
            for row in load_effects_for_statute_from_archive("ukpga/1970/9", archive)
            if row.effect_id == _REAL_ROW_EFFECT_ID
        )
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        try:
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                source_root=selection.source_context.root,
                lowering_rejections_out=[],
            )
        finally:
            evict_source_root_caches(selection.source_context.root)

    assert len(ops) == 1
    selector_tag = next(
        tag for tag in ops[0].provenance_tags if tag.startswith(NOTE_TABLE_ROW_INSERT_SELECTOR)
    )
    selector = json.loads(selector_tag.removeprefix(NOTE_TABLE_ROW_INSERT_SELECTOR))
    assert selector["source_table_alias_match_stem"] == "section 234"
    assert selector["source_relating_text"] == "section 234 of the principal Act"

@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_ukpga_1995_row_inherits_parent_table_carrier() -> None:
    from farchive import Farchive

    lowering_records: list[dict[str, object]] = []
    with Farchive(_DB_PATH, readonly=True) as archive:
        effect = next(
            row
            for row in load_effects_for_statute_from_archive("ukpga/1970/9", archive)
            if row.effect_id == _REAL_CONTEXT_ROW_EFFECT_ID
        )
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        try:
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                source_root=selection.source_context.root,
                lowering_rejections_out=lowering_records,
            )
        finally:
            evict_source_root_caches(selection.source_context.root)

    assert len(ops) == 1
    selector_tag = next(
        tag for tag in ops[0].provenance_tags if tag.startswith(NOTE_TABLE_ROW_INSERT_SELECTOR)
    )
    selector = json.loads(selector_tag.removeprefix(NOTE_TABLE_ROW_INSERT_SELECTOR))
    assert selector["source_names_table"] is True
    assert selector["source_table_context_rule_id"] == (
        "uk_effect_table_source_parent_table_context_recovered"
    )
    assert selector["source_table_context_section"] == "98"
    assert any(
        row.get("rule_id") == "uk_effect_table_source_parent_table_context_recovered"
        and row.get("blocking") is False
        for row in lowering_records
    )

    adjudications: list[CompileAdjudication] = []
    replayed = UKReplayPipeline(Path(".")).apply_ops(
        _row_base("Schedule 15, paragraph 14(5);"),
        ops,
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
    )
    table = replayed.body.children[0].children[0].children[0]
    assert len(table.children) == 2
    assert table.children[1].children[0].text == "Schedule 15B, paragraph 5(2)"

@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_ukpga_2003_1_alias_selector_is_source_owned() -> None:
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
    assert ops[0].text_patch is not None
    assert ops[0].text_patch.selector.match_text == (
        "paragraph 65 of Schedule 14 to FA 2000"
    )
    selector_tag = next(
        tag for tag in ops[0].provenance_tags if tag.startswith(NOTE_TABLE_CELL_SELECTOR)
    )
    selector = json.loads(selector_tag.removeprefix(NOTE_TABLE_CELL_SELECTOR))
    assert selector["source_parent_mode"] == "grouped_entries_relating_to"
    assert selector["source_names_containing_target"] is True
    assert any(
        row.get("rule_id") == "uk_effect_source_parent_table_column_entry_omission_text_patch"
        and row.get("blocking") is False
        for row in diagnostics
    )

    replay_adjudications: list[CompileAdjudication] = []
    replayed = UKReplayPipeline(Path(".")).apply_ops(
        _base("keep", "paragraph 65 of Schedule 14 to the Finance Act 2000"),
        ops,
        allow_oracle_alignment=False,
        adjudications_out=replay_adjudications,
    )
    table = replayed.body.children[0].children[0].children[0]
    assert table.children[0].children[0].text == "keep"
    assert table.children[0].children[1].text == ""
    assert any(row.kind == _RULE_ID for row in replay_adjudications)

@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_ukpga_1995_reference_group_replays_split_table_cells() -> None:
    """The real Sch. 17 para. 23 source names two physical TMA table rows."""
    from farchive import Farchive

    with Farchive(_DB_PATH, readonly=True) as archive:
        effect = next(
            row
            for row in load_effects_for_statute_from_archive("ukpga/1970/9", archive)
            if row.effect_id == _REAL_REFERENCE_GROUP_EFFECT_ID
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
    selector_tag = next(
        tag for tag in ops[0].provenance_tags if tag.startswith(NOTE_TABLE_CELL_SELECTOR)
    )
    selector = json.loads(selector_tag.removeprefix(NOTE_TABLE_CELL_SELECTOR))
    assert selector["rule_id"] == "uk_effect_table_reference_group_cells_text_patch"
    assert selector["relating_texts"] == ["section 669", "section 680"]
    assert selector["source_reference_group_act"] == "the Taxes Act 1988"
    assert any(
        row.get("rule_id") == "uk_effect_table_reference_group_cells_text_patch"
        and row.get("blocking") is False
        for row in diagnostics
    )

    table = IRNode(
        kind=IRNodeKind.TABLE,
        children=tuple(
            IRNode(
                kind=IRNodeKind.ROW,
                children=(
                    IRNode(kind=IRNodeKind.CELL, text=reference),
                    IRNode(kind=IRNodeKind.CELL, text=f"old {reference}"),
                ),
            )
            for reference in ("section 669", "section 680")
        ),
    )
    base = IRStatute(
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
        supplements=(),
    )
    replay_adjudications: list[CompileAdjudication] = []
    replayed = UKReplayPipeline(Path(".")).apply_ops(
        base,
        ops,
        allow_oracle_alignment=False,
        adjudications_out=replay_adjudications,
    )
    rows = replayed.body.children[0].children[0].children[0].children
    assert [row.children[0].text for row in rows] == ["section 660F", "section 660F"]
    assert [row.children[1].text for row in rows] == [
        "old section 669",
        "old section 680",
    ]
    assert any(
        row.kind == "uk_replay_table_entry_relating_cells_text_patch_resolved"
        for row in replay_adjudications
    )
