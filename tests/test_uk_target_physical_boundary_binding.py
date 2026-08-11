"""Production-path tests for UK physical target-boundary accounting."""

from __future__ import annotations

import json
from dataclasses import replace

from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    OperationSource,
    TextPatchSpec,
    TextSelector,
)
from lawvm.core.semantic_types import (
    FacetKind,
    IRNodeKind,
    StructuralAction,
    TextPatchKindEnum,
)
from lawvm.uk_legislation.uk_amendment_replay import replay_uk_ops
from lawvm.uk_legislation.provenance_notes import (
    NOTE_TABLE_CELL_SELECTOR,
    NOTE_TABLE_ROW_INSERT_SELECTOR,
)


_BOUNDARY_KIND = "uk_replay_mutation_boundary_per_op_violation_observed"
_BINDING_KIND = "uk_replay_target_physical_path_bound"


def _replace_op() -> LegalOperation:
    return LegalOperation(
        op_id="uk-target-physical-boundary",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new wording"),
        source=OperationSource(statute_id="ukpga/2026/1", title="Amending Act"),
    )


def _insert_op() -> LegalOperation:
    return LegalOperation(
        op_id="uk-target-physical-insert-parent",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "2"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="2", text="inserted wording"),
        source=OperationSource(statute_id="ukpga/2026/2", title="Amending Act"),
    )


def _schedule_replace_op() -> LegalOperation:
    return LegalOperation(
        op_id="uk-target-physical-schedule-boundary",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("schedule", "1"), ("paragraph", "1")),
            root="supplements",
        ),
        payload=IRNode(kind=IRNodeKind.PARAGRAPH, label="1", text="new schedule wording"),
        source=OperationSource(statute_id="uksi/2026/1", title="Amending Regulations"),
    )


def _schedule_insert_op() -> LegalOperation:
    return LegalOperation(
        op_id="uk-target-physical-schedule-parent",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            path=(("schedule", "1"), ("section", "6a")),
            root="supplements",
        ),
        payload=IRNode(kind=IRNodeKind.SECTION, label="6a", text="inserted schedule wording"),
        source=OperationSource(statute_id="uksi/2026/2", title="Amending Regulations"),
    )


def _schedule_part_wrapped_statute() -> IRStatute:
    return IRStatute(
        statute_id="uksi/2000/1",
        title="Test Regulations",
        body=IRNode(kind=IRNodeKind.BODY),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.PART,
                        label="PART I",
                        children=(
                            IRNode(
                                kind=IRNodeKind.P1GROUP,
                                children=(
                                    IRNode(
                                        kind=IRNodeKind.PARAGRAPH,
                                        label="1",
                                        text="old schedule wording",
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )


def _schedule_section_part_statute() -> IRStatute:
    def section(label: str) -> IRNode:
        return IRNode(kind=IRNodeKind.SECTION, label=label, text="old")

    return IRStatute(
        statute_id="uksi/2000/2",
        title="Test Regulations",
        body=IRNode(kind=IRNodeKind.BODY),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.PART,
                        label="PART I",
                        children=(section("5"), section("6"), section("7")),
                    ),
                    IRNode(
                        kind=IRNodeKind.PART,
                        label="PART II",
                        children=(section("10"), section("11")),
                    ),
                ),
            ),
        ),
    )


def _schedule_root_statute() -> IRStatute:
    return IRStatute(
        statute_id="uksi/2000/2-root",
        title="Test Regulations",
        body=IRNode(kind=IRNodeKind.BODY),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="SCHEDULE 1",
                children=(IRNode(kind=IRNodeKind.PARAGRAPH, label="5", text="old"),),
            ),
        ),
    )


def _schedule_root_insert_op() -> LegalOperation:
    return LegalOperation(
        op_id="uk-target-physical-schedule-root",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            path=(("schedule", "1"), ("paragraph", "6")),
            root="supplements",
        ),
        payload=IRNode(kind=IRNodeKind.PARAGRAPH, label="6", text="new"),
        source=OperationSource(statute_id="uksi/2000/3-root", title="Amending Regulations"),
    )


def _schedule_direct_child_insert_op() -> LegalOperation:
    return LegalOperation(
        op_id="uk-target-physical-schedule-direct-child",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            path=(
                ("schedule", "1"),
                ("paragraph", "5"),
                ("item", "a"),
            ),
            root="supplements",
        ),
        payload=IRNode(kind=IRNodeKind.ITEM, label="a", text="inserted item"),
        source=OperationSource(statute_id="uksi/2000/3-direct", title="Amending Regulations"),
    )


def _part_wrapped_table_row_statute() -> IRStatute:
    table = IRNode(
        kind=IRNodeKind.TABLE,
        children=(
            IRNode(
                kind=IRNodeKind.ROW,
                children=(IRNode(kind=IRNodeKind.CELL, text="existing"),),
            ),
        ),
    )
    return IRStatute(
        statute_id="ukpga/2000/3",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="PART I",
                    children=(
                        IRNode(
                            kind=IRNodeKind.P1GROUP,
                            children=(
                                IRNode(
                                    kind=IRNodeKind.SECTION,
                                    label="159",
                                    children=(
                                        IRNode(
                                            kind=IRNodeKind.SUBSECTION,
                                            label="5",
                                            children=(table,),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )


def _table_row_insert_op() -> LegalOperation:
    selector = {"selector_mode": "row_number", "direction": "after", "row_number": 1}
    return LegalOperation(
        op_id="uk-target-physical-table-row",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "159"), ("subsection", "5"))),
        payload=IRNode(
            kind=IRNodeKind.ROW,
            children=(IRNode(kind=IRNodeKind.CELL, text="inserted"),),
        ),
        provenance_tags=(NOTE_TABLE_ROW_INSERT_SELECTOR + json.dumps(selector),),
        source=OperationSource(statute_id="ukpga/2000/4", title="Amending Act"),
    )


def _body_heading_statute() -> IRStatute:
    return IRStatute(
        statute_id="ukpga/2000/5",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="PART I",
                    children=(
                        IRNode(
                            kind=IRNodeKind.P1GROUP,
                            text="Old heading",
                            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="body"),),
                        ),
                    ),
                ),
            ),
        ),
    )


def _body_pgroup_heading_statute() -> IRStatute:
    return IRStatute(
        statute_id="ukpga/2000/5-pgroup-heading",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="PART I",
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="CHAPTER I",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.CROSSHEADING,
                                    children=(
                                        IRNode(
                                            kind=IRNodeKind.P1GROUP,
                                            children=(
                                                IRNode(
                                                    kind=IRNodeKind.SECTION,
                                                    label="231",
                                                    children=(
                                                        IRNode(
                                                            kind=IRNodeKind.PGROUP,
                                                            text="Old heading",
                                                            attrs={
                                                                "source_rule_id": (
                                                                    "uk_parse_subordinate_pgroup_heading_carrier"
                                                                )
                                                            },
                                                            children=(
                                                                IRNode(
                                                                    kind=IRNodeKind.SUBSECTION,
                                                                    label="3",
                                                                    text="Subsection body.",
                                                                ),
                                                                IRNode(
                                                                    kind=IRNodeKind.SUBSECTION,
                                                                    label="4",
                                                                    text="Later subsection body.",
                                                                    attrs={
                                                                        "eId": "section-231-4",
                                                                    },
                                                                ),
                                                            ),
                                                        ),
                                                        IRNode(
                                                            kind=IRNodeKind.PGROUP,
                                                            text="Another heading",
                                                            children=(
                                                                IRNode(
                                                                    kind=IRNodeKind.SUBSECTION,
                                                                    label="6",
                                                                    text="Later carrier body.",
                                                                ),
                                                            ),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )


def _body_chapter_p1group_pgroup_insert_op() -> LegalOperation:
    return LegalOperation(
        op_id="uk-body-chapter-pgroup-insert",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            path=(
                ("section", "231"),
                ("subsection", "5"),
            )
        ),
        payload=IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="5",
            text="Inserted subsection body.",
            attrs={
                "rewrite_witness": {
                    "op_id": "uk-body-chapter-pgroup-insert",
                    "sequence": 0,
                    "action": "insert",
                    "target": {
                        "path": [["section", "231"], ["subsection", "5"]],
                        "special": None,
                        "ordinals": [],
                        "root": None,
                    },
                    "source": {
                        "statute_id": "ukpga/2026/23",
                        "title": "Amending Act",
                        "effective": "",
                        "raw_text": "",
                    },
                    "effect_witness": {
                        "effect_id": "uk-body-chapter-pgroup-insert",
                        "affected_provisions_raw": "s. 231(5)",
                        "affecting_provisions_raw": "s. 1",
                        "effect_type_raw": "inserted",
                        "comments_raw": "",
                        "authority_layer": "enacted",
                        "applicability": {
                            "effective_date": None,
                            "in_force_dates": [],
                            "requires_applied": True,
                            "applied": True,
                            "effect_type_raw": "inserted",
                        },
                    },
                    "extraction_witness": {
                        "effect_id": "uk-body-chapter-pgroup-insert",
                        "authority_layer": "enacted",
                        "extracted_tag": "P1",
                        "extracted_text": "after subsection (4) insert subsection (5)",
                        "extracted_source_present": True,
                        "metadata_fallback_used": False,
                        "extraction_failure_kind": None,
                    },
                    "target_expansion_witness": {
                        "original_ref": "s. 231(5)",
                        "expanded_refs": ["s. 231(5)"],
                        "expansion_source": "explicit_source",
                    },
                    "text_rewrite_witness": None,
                    "insertion_anchor_witness": {
                        "preceding_eid": "section-231-4",
                        "following_eid": None,
                        "anchor_source": "synthetic_preceding_sibling",
                    },
                    "structured_tail_witness": None,
                }
            },
        ),
        source=OperationSource(
            statute_id="ukpga/2026/23",
            title="Amending Act",
        ),
    )


def _body_duplicate_section_pgroup_statute() -> IRStatute:
    """Body fixture with an ordinal-selected section and duplicate pgroup carriers."""

    def pgroup(subsection_label: str, eid: str) -> IRNode:
        return IRNode(
            kind=IRNodeKind.PGROUP,
            children=(
                IRNode(
                    kind=IRNodeKind.SUBSECTION,
                    label=subsection_label,
                    text=f"Existing subsection {subsection_label}.",
                    attrs={"eId": eid},
                ),
            ),
        )

    first_section = IRNode(
        kind=IRNodeKind.P1GROUP,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="231",
                children=(pgroup("3", "section-231-3-first"),),
            ),
        ),
    )
    second_section = IRNode(
        kind=IRNodeKind.P1GROUP,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="231",
                children=(
                    pgroup("3", "section-231-3-second"),
                    pgroup("6", "section-231-6-second"),
                ),
            ),
        ),
    )
    return IRStatute(
        statute_id="ukpga/2000/duplicate-section-pgroups",
        title="Duplicate section pgroup fixture",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="PART I",
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="CHAPTER I",
                            children=(first_section, second_section),
                        ),
                    ),
                ),
            ),
        ),
    )


def _schedule_heading_statute() -> IRStatute:
    return IRStatute(
        statute_id="uksi/2000/5",
        title="Test Regulations",
        body=IRNode(kind=IRNodeKind.BODY),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.PART,
                        label="PART I",
                        text="Old heading",
                        children=(IRNode(kind=IRNodeKind.PARAGRAPH, label="1", text="schedule"),),
                    ),
                ),
            ),
        ),
    )


def _schedule_part_p1group_heading_statute() -> IRStatute:
    return IRStatute(
        statute_id="uksi/2000/5-p1group-heading",
        title="Test Regulations",
        body=IRNode(kind=IRNodeKind.BODY),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="6",
                children=(
                    IRNode(
                        kind=IRNodeKind.PART,
                        label="PART 17",
                        children=(
                            IRNode(
                                kind=IRNodeKind.P1GROUP,
                                label=None,
                                text="Old heading",
                                children=(
                                    IRNode(
                                        kind=IRNodeKind.PARAGRAPH,
                                        label="41",
                                        text="41. Paragraph body.",
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )


def _schedule_partition_heading_statute() -> IRStatute:
    return IRStatute(
        statute_id="uksi/2000/5-partition-heading",
        title="Test Regulations",
        body=IRNode(kind=IRNodeKind.BODY),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="SCHEDULE 6",
                children=(
                    IRNode(
                        kind=IRNodeKind.CROSSHEADING,
                        text="Old heading",
                        children=(
                            IRNode(
                                kind=IRNodeKind.PARAGRAPH,
                                label="43A",
                                text="Paragraph body.",
                                children=(
                                    IRNode(
                                        kind=IRNodeKind.SUBPARAGRAPH,
                                        label="2",
                                        text="Existing second subparagraph.",
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )


def _schedule_partition_heading_patch_op() -> LegalOperation:
    return LegalOperation(
        op_id="uk-target-physical-schedule-partition-heading",
        sequence=0,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(
                ("schedule", "6"),
                ("paragraph", "43a"),
            ),
            root="supplements",
            special=FacetKind.HEADING,
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="Old heading"),
            replacement="New heading",
        ),
        provenance_tags=(
            "text_rewrite_rule:uk_effect_crossheading_before_anchor_text_patch",
        ),
        source=OperationSource(statute_id="ukpga/2000/6", title="Amending Act"),
    )


def _schedule_partition_parent_text_patch_op() -> LegalOperation:
    return LegalOperation(
        op_id="uk-target-physical-schedule-partition-parent-text",
        sequence=0,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(
                ("schedule", "6"),
                ("paragraph", "43a"),
                ("subparagraph", "1"),
            ),
            root="supplements",
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="Paragraph body"),
            replacement="Changed paragraph body",
        ),
        source=OperationSource(statute_id="ukpga/2000/7", title="Amending Act"),
    )


def _schedule_part_label_normalized_repeal_op() -> LegalOperation:
    return LegalOperation(
        op_id="uk-target-physical-schedule-part-label-normalized",
        sequence=0,
        action=StructuralAction.REPEAL,
        target=LegalAddress(
            path=(("schedule", "1"), ("part", "1")),
            root="supplements",
        ),
        source=OperationSource(statute_id="uksi/2000/8", title="Amending Regulations"),
    )


def _schedule_direct_text_patch_op() -> LegalOperation:
    return LegalOperation(
        op_id="uk-target-physical-schedule-direct-text",
        sequence=0,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(("schedule", "1"), ("paragraph", "5")),
            root="supplements",
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="old"),
            replacement="new",
        ),
        source=OperationSource(statute_id="uksi/2000/9", title="Amending Regulations"),
    )


def _schedule_partition_repeal_op() -> LegalOperation:
    return LegalOperation(
        op_id="uk-target-physical-schedule-partition-repeal",
        sequence=0,
        action=StructuralAction.REPEAL,
        target=LegalAddress(
            path=(("schedule", "6"), ("paragraph", "43a")),
            root="supplements",
        ),
        source=OperationSource(statute_id="uksi/2000/10", title="Amending Regulations"),
    )


def _schedule_partition_insert_op() -> LegalOperation:
    return LegalOperation(
        op_id="uk-target-physical-schedule-partition-insert",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            path=(
                ("schedule", "6"),
                ("paragraph", "43a"),
                ("subparagraph", "3"),
            ),
            root="supplements",
        ),
        payload=IRNode(
            kind=IRNodeKind.SUBPARAGRAPH,
            label="3",
            text="Inserted third subparagraph.",
        ),
        source=OperationSource(statute_id="uksi/2000/11", title="Amending Regulations"),
    )


def _schedule_part_structured_tail_statute() -> IRStatute:
    return IRStatute(
        statute_id="uksi/2000/5-structured-tail",
        title="Test Regulations",
        body=IRNode(kind=IRNodeKind.BODY),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="SCHEDULE 20",
                children=(
                    IRNode(
                        kind=IRNodeKind.PART,
                        label="PART I",
                        children=(
                            IRNode(
                                kind=IRNodeKind.PARAGRAPH,
                                label="3",
                                text="The conditions are as follows, where",
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )


def _schedule_part_structured_tail_replace_op() -> LegalOperation:
    target = LegalAddress(
        path=(
            ("schedule", "20"),
            ("paragraph", "3"),
            ("item", "a"),
        ),
        root="supplements",
    )
    rewrite_witness = {
        "op_id": "uk-structured-tail-boundary",
        "sequence": 0,
        "action": "replace",
        "target": {
            "path": [[kind, label] for kind, label in target.path],
            "special": None,
            "ordinals": [],
            "root": "supplements",
        },
        "source": {
            "statute_id": "ukpga/2026/20",
            "title": "Amending Act",
            "effective": "",
            "raw_text": "",
        },
        "effect_witness": {
            "effect_id": "uk-structured-tail-boundary",
            "affected_provisions_raw": "Sch. 20 para. 3(a)",
            "affecting_provisions_raw": "Sch. 1 para. 1",
            "effect_type_raw": "words substituted",
            "comments_raw": "",
            "authority_layer": "enacted",
            "applicability": {
                "effective_date": None,
                "in_force_dates": [],
                "requires_applied": True,
                "applied": True,
                "effect_type_raw": "words substituted",
            },
        },
        "extraction_witness": {
            "effect_id": "uk-structured-tail-boundary",
            "authority_layer": "enacted",
            "extracted_tag": "P1",
            "extracted_text": "for the words following “where” substitute — a the condition",
            "extracted_source_present": True,
            "metadata_fallback_used": False,
            "extraction_failure_kind": None,
        },
        "target_expansion_witness": {
            "original_ref": "Sch. 20 para. 3(a)",
            "expanded_refs": ["Sch. 20 para. 3(a)"],
            "expansion_source": "explicit_source",
        },
        "text_rewrite_witness": None,
        "insertion_anchor_witness": None,
        "structured_tail_witness": {
            "trim_selector": "TEXT_AFTER_where_TO_END",
            "source_anchor": "where",
            "trim_mode": "after_quoted_text_to_end",
        },
    }
    return LegalOperation(
        op_id="uk-structured-tail-boundary",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=target,
        payload=IRNode(
            kind=IRNodeKind.ITEM,
            label="a",
            text="the condition",
            attrs={"rewrite_witness": rewrite_witness},
        ),
        witness_rule_id="uk_effect_source_carried_structured_tail_substitution_lowered",
        source=OperationSource(statute_id="ukpga/2026/20", title="Amending Act"),
    )


def _body_chapter_p1group_structured_tail_statute() -> IRStatute:
    return IRStatute(
        statute_id="ukpga/2000/5-body-structured-tail",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="PART II",
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="CHAPTER I",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.P1GROUP,
                                    children=(
                                        IRNode(
                                            kind=IRNodeKind.SECTION,
                                            label="5",
                                            children=(
                                                IRNode(
                                                    kind=IRNodeKind.SUBSECTION,
                                                    label="2",
                                                    text="The conditions are as follows, where",
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )


def _body_chapter_p1group_structured_tail_replace_op() -> LegalOperation:
    target = LegalAddress(
        path=(
            ("section", "5"),
            ("subsection", "2"),
            ("paragraph", "a"),
        ),
    )
    rewrite_witness = {
        "op_id": "uk-body-structured-tail-boundary",
        "sequence": 0,
        "action": "replace",
        "target": {
            "path": [[kind, label] for kind, label in target.path],
            "special": None,
            "ordinals": [],
            "root": None,
        },
        "source": {
            "statute_id": "ukpga/2026/22",
            "title": "Amending Act",
            "effective": "",
            "raw_text": "",
        },
        "effect_witness": {
            "effect_id": "uk-body-structured-tail-boundary",
            "affected_provisions_raw": "s. 5(2)(a)",
            "affecting_provisions_raw": "s. 1(1)",
            "effect_type_raw": "words substituted",
            "comments_raw": "",
            "authority_layer": "enacted",
            "applicability": {
                "effective_date": None,
                "in_force_dates": [],
                "requires_applied": True,
                "applied": True,
                "effect_type_raw": "words substituted",
            },
        },
        "extraction_witness": {
            "effect_id": "uk-body-structured-tail-boundary",
            "authority_layer": "enacted",
            "extracted_tag": "P1",
            "extracted_text": "for the words following “where” substitute — (a) the condition",
            "extracted_source_present": True,
            "metadata_fallback_used": False,
            "extraction_failure_kind": None,
        },
        "target_expansion_witness": {
            "original_ref": "s. 5(2)(a)",
            "expanded_refs": ["s. 5(2)(a)"],
            "expansion_source": "explicit_source",
        },
        "text_rewrite_witness": None,
        "insertion_anchor_witness": None,
        "structured_tail_witness": {
            "trim_selector": "TEXT_AFTER_where_TO_END",
            "source_anchor": "where",
            "trim_mode": "after_quoted_text_to_end",
        },
    }
    return LegalOperation(
        op_id="uk-body-structured-tail-boundary",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=target,
        payload=IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="a",
            text="the condition",
            attrs={"rewrite_witness": rewrite_witness},
        ),
        witness_rule_id="uk_effect_source_carried_structured_tail_substitution_lowered",
        source=OperationSource(statute_id="ukpga/2026/22", title="Amending Act"),
    )


def _schedule_part_empty_descendant_text_patch_op() -> LegalOperation:
    return LegalOperation(
        op_id="uk-empty-descendant-boundary",
        sequence=0,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(
                ("schedule", "20"),
                ("paragraph", "3"),
                ("item", "a"),
            ),
            root="supplements",
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="where"),
            replacement="where and after",
        ),
        source=OperationSource(statute_id="ukpga/2026/21", title="Amending Act"),
    )


def _schedule_root_heading_statute() -> IRStatute:
    return IRStatute(
        statute_id="uksi/2000/6-root-heading",
        title="Test Regulations",
        body=IRNode(kind=IRNodeKind.BODY),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="SCHEDULE 1",
                text="Old heading",
            ),
        ),
    )


def _heading_patch_op(target: LegalAddress) -> LegalOperation:
    return LegalOperation(
        op_id="uk-target-physical-heading",
        sequence=0,
        action=StructuralAction.TEXT_PATCH,
        target=target,
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="Old heading"),
            replacement="New heading",
        ),
        source=OperationSource(statute_id="ukpga/2000/6", title="Amending Act"),
    )


def _table_alias_op() -> LegalOperation:
    selector = {
        "rule_id": "uk_effect_source_parent_table_column_entry_omission_text_patch",
        "selector_mode": "unique_column_text",
        "column_index": 1,
        "match_text": "section 234 of the Taxes Management Act 1970",
        "match_scope": "full_cell",
        "original_target": "section:98/subsection:table",
        "target_ref": "s. 98 Table",
        "source_names_containing_target": True,
        "source_parent_mode": "grouped_entries_relating_to",
        "table_column_entry_action": "delete_entry_text",
        "allow_unique_descendant_table": True,
        "source_table_alias_rule_id": "uk_replay_table_cell_statutory_alias_preimage_resolved",
        "source_table_alias_match_mode": "statutory_citation_prefix",
        "source_table_alias_match_stem": "section 234",
    }
    return LegalOperation(
        op_id="uk-target-physical-table-cell",
        sequence=0,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("section", "98"),)),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.DELETE,
            selector=TextSelector(
                match_text="section 234 of the Taxes Management Act 1970",
            ),
        ),
        provenance_tags=(NOTE_TABLE_CELL_SELECTOR + json.dumps(selector),),
        witness_rule_id="uk_effect_source_parent_table_column_entry_omission_text_patch",
    )


def _table_heading_selector_op() -> LegalOperation:
    base = _table_alias_op()
    return replace(
        base,
        op_id="uk-target-physical-table-heading-cell",
        target=LegalAddress(
            path=(("section", "98"),),
            special=FacetKind.HEADING,
        ),
    )


def _part_wrapped_table_heading_statute() -> IRStatute:
    base = _part_wrapped_table_statute(stable_ids=True)
    part = base.body.children[0]
    p1group = part.children[1]
    headed_p1group = replace(p1group, text="Old heading")
    headed_part = replace(
        part,
        children=(part.children[0], headed_p1group),
    )
    return replace(
        base,
        body=replace(base.body, children=(headed_part,)),
    )


def _part_wrapped_table_statute(*, stable_ids: bool) -> IRStatute:
    def section(label: str, cell_text: str) -> IRNode:
        table = IRNode(
            kind=IRNodeKind.TABLE,
            children=(
                IRNode(
                    kind=IRNodeKind.ROW,
                    children=(
                        IRNode(kind=IRNodeKind.CELL, text=cell_text),
                        IRNode(kind=IRNodeKind.CELL, text="keep"),
                    ),
                ),
            ),
        )
        subsection = IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="table",
            children=(table,),
        )
        attrs = {"id": f"section-{label}"} if stable_ids else {}
        return IRNode(
            kind=IRNodeKind.SECTION,
            label=label,
            attrs=attrs,
            children=(subsection,),
        )

    part = IRNode(
        kind=IRNodeKind.PART,
        label="PART X",
        children=(
            IRNode(
                kind=IRNodeKind.P1GROUP,
                children=(section("97", "same"),),
            ),
            IRNode(
                kind=IRNodeKind.P1GROUP,
                children=(
                    section("98", "section 234(7)(b), (8) and (9);"),
                ),
            ),
        ),
    )
    return IRStatute(
        statute_id="ukpga/1970/9",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, children=(part,)),
    )


def test_explicit_target_under_part_binds_physical_path_before_boundary_audit(
    monkeypatch,
) -> None:
    """The real UK replay fold accounts for a transparent Part wrapper exactly."""
    monkeypatch.setenv("LAWVM_UK_MUTATION_BOUNDARY_PER_OP", "1")
    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="PART I",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
                ),
            ),
        ),
    )
    adjudications = []

    result = replay_uk_ops(statute, [_replace_op()], adjudications_out=adjudications)

    assert result.body.children[0].children[0].text == "new wording"
    binding = [row for row in adjudications if row.kind == _BINDING_KIND]
    assert len(binding) == 1
    assert binding[0].detail["physical_target_path"] == "part:PART I/section:1"
    assert binding[0].detail["declared_boundary_path"] == "part:PART I/section:1"
    assert not [row for row in adjudications if row.kind == _BOUNDARY_KIND]


def test_direct_body_target_does_not_emit_physical_binding(monkeypatch) -> None:
    """A clean direct target remains on the ordinary boundary path."""
    monkeypatch.setenv("LAWVM_UK_MUTATION_BOUNDARY_PER_OP", "1")
    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    adjudications = []

    result = replay_uk_ops(statute, [_replace_op()], adjudications_out=adjudications)

    assert result.body.children[0].text == "new wording"
    assert not [row for row in adjudications if row.kind == _BINDING_KIND]
    assert not [row for row in adjudications if row.kind == _BOUNDARY_KIND]


def test_insert_under_part_binds_the_resolved_physical_parent(monkeypatch) -> None:
    monkeypatch.setenv("LAWVM_UK_MUTATION_BOUNDARY_PER_OP", "1")
    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="PART I",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
                ),
            ),
        ),
    )
    adjudications = []

    result = replay_uk_ops(statute, [_insert_op()], adjudications_out=adjudications)

    assert [child.label for child in result.body.children[0].children] == ["1", "2"]
    binding = [row for row in adjudications if row.kind == _BINDING_KIND]
    assert len(binding) == 1
    assert binding[0].detail["physical_target_path"] == "part:PART I"
    assert not [row for row in adjudications if row.kind == _BOUNDARY_KIND]


def test_explicit_schedule_target_under_part_binds_physical_path_before_boundary_audit(
    monkeypatch,
) -> None:
    """A rooted schedule target keeps its transparent Part wrapper in evidence."""
    monkeypatch.setenv("LAWVM_UK_MUTATION_BOUNDARY_PER_OP", "1")
    adjudications = []

    result = replay_uk_ops(
        _schedule_part_wrapped_statute(),
        [_schedule_replace_op()],
        adjudications_out=adjudications,
    )

    paragraph = result.supplements[0].children[0].children[0].children[0]
    assert paragraph.text == "new schedule wording"
    binding = [row for row in adjudications if row.kind == _BINDING_KIND]
    assert len(binding) == 1
    assert binding[0].detail["physical_target_path"] == (
        "schedule:1/part:PART I/p1group:/paragraph:1"
    )
    assert not [row for row in adjudications if row.kind == _BOUNDARY_KIND]


def test_schedule_insert_under_part_binds_the_resolved_physical_parent(
    monkeypatch,
) -> None:
    monkeypatch.setenv("LAWVM_UK_MUTATION_BOUNDARY_PER_OP", "1")
    adjudications = []

    result = replay_uk_ops(
        _schedule_section_part_statute(),
        [_schedule_insert_op()],
        adjudications_out=adjudications,
    )

    section_labels = [
        child.label
        for child in result.supplements[0].children[0].children
    ]
    assert section_labels == ["5", "6", "6a", "7"]
    binding = [row for row in adjudications if row.kind == _BINDING_KIND]
    assert len(binding) == 1
    assert binding[0].detail["physical_target_path"] == (
        "schedule:1/part:PART I"
    )
    assert not [row for row in adjudications if row.kind == _BOUNDARY_KIND]


def test_schedule_root_insert_binds_exact_physical_schedule_parent(monkeypatch) -> None:
    monkeypatch.setenv("LAWVM_UK_MUTATION_BOUNDARY_PER_OP", "1")
    adjudications = []

    result = replay_uk_ops(
        _schedule_root_statute(),
        [_schedule_root_insert_op()],
        adjudications_out=adjudications,
    )

    assert [child.label for child in result.supplements[0].children] == ["5", "6"]
    binding = [row for row in adjudications if row.kind == _BINDING_KIND]
    assert len(binding) == 1
    assert binding[0].detail["physical_target_path"] == "schedule:SCHEDULE 1"
    assert binding[0].detail["declared_boundary_path"] == "schedule:SCHEDULE 1"
    assert not [row for row in adjudications if row.kind == _BOUNDARY_KIND]


def test_schedule_direct_child_insert_normalizes_only_root_label(monkeypatch) -> None:
    monkeypatch.setenv("LAWVM_UK_MUTATION_BOUNDARY_PER_OP", "1")
    adjudications = []

    result = replay_uk_ops(
        _schedule_root_statute(),
        [_schedule_direct_child_insert_op()],
        adjudications_out=adjudications,
    )

    paragraph = result.supplements[0].children[0]
    assert [(child.label, child.text) for child in paragraph.children] == [
        ("a", "inserted item")
    ]
    binding = [row for row in adjudications if row.kind == _BINDING_KIND]
    assert len(binding) == 1
    assert binding[0].detail["source_shape"] == (
        "explicit_insert_parent_schedule_label_normalized"
    )
    assert binding[0].detail["physical_target_path"] == (
        "schedule:SCHEDULE 1/paragraph:5"
    )
    assert not [row for row in adjudications if row.kind == _BOUNDARY_KIND]


def test_schedule_part_repeal_normalizes_presentation_label_in_typed_binding(
    monkeypatch,
) -> None:
    monkeypatch.setenv("LAWVM_UK_MUTATION_BOUNDARY_PER_OP", "1")
    adjudications = []

    result = replay_uk_ops(
        _schedule_part_wrapped_statute(),
        [_schedule_part_label_normalized_repeal_op()],
        adjudications_out=adjudications,
    )

    assert result.supplements[0].children == ()
    binding = [row for row in adjudications if row.kind == _BINDING_KIND]
    assert len(binding) == 1
    assert binding[0].detail["source_shape"] == (
        "explicit_target_schedule_part_label_normalized"
    )
    assert binding[0].detail["physical_target_path"] == (
        "schedule:1/part:PART I"
    )
    assert not [row for row in adjudications if row.kind == _BOUNDARY_KIND]


def test_direct_schedule_text_patch_binds_root_label_normalization(monkeypatch) -> None:
    monkeypatch.setenv("LAWVM_UK_MUTATION_BOUNDARY_PER_OP", "1")
    adjudications = []

    result = replay_uk_ops(
        _schedule_root_statute(),
        [_schedule_direct_text_patch_op()],
        adjudications_out=adjudications,
    )

    assert result.supplements[0].children[0].text == "new"
    binding = [row for row in adjudications if row.kind == _BINDING_KIND]
    assert len(binding) == 1
    assert binding[0].detail["source_shape"] == (
        "explicit_target_schedule_label_normalized_text_path"
    )
    assert binding[0].detail["physical_target_path"] == (
        "schedule:SCHEDULE 1/paragraph:5"
    )
    assert not [row for row in adjudications if row.kind == _BOUNDARY_KIND]


def test_schedule_direct_path_helper_does_not_widen_descendants() -> None:
    from lawvm.uk_legislation.replay_target_lookup import (
        uk_schedule_direct_path_matches_target,
    )

    target = LegalAddress(
        path=(
            ("schedule", "26"),
            ("paragraph", "12"),
            ("subparagraph", "1"),
            ("item", "da"),
        ),
        root="supplements",
    )
    assert uk_schedule_direct_path_matches_target(
        (
            ("schedule", "SCHEDULE 26"),
            ("paragraph", "12"),
            ("subparagraph", "1"),
        ),
        target,
        parent=True,
    )
    assert uk_schedule_direct_path_matches_target(
        (
            ("schedule", "SCHEDULE 26"),
            ("paragraph", "12"),
            ("subparagraph", "1"),
            ("item", "da"),
        ),
        target,
        parent=False,
    )
    assert not uk_schedule_direct_path_matches_target(
        (
            ("schedule", "SCHEDULE 26"),
            ("paragraph", "12"),
            ("subparagraph", "2"),
        ),
        target,
        parent=True,
    )
    assert not uk_schedule_direct_path_matches_target(
        (
            ("schedule", "SCHEDULE 26"),
            ("part", "PART I"),
            ("paragraph", "12"),
            ("subparagraph", "1"),
        ),
        target,
        parent=True,
    )


def test_table_row_insert_declares_its_physical_table_boundary(monkeypatch) -> None:
    """A typed row selector owns the CoW table path below transparent wrappers."""
    monkeypatch.setenv("LAWVM_UK_MUTATION_BOUNDARY_PER_OP", "1")
    adjudications = []

    result = replay_uk_ops(
        _part_wrapped_table_row_statute(),
        [_table_row_insert_op()],
        adjudications_out=adjudications,
    )

    table = result.body.children[0].children[0].children[0].children[0].children[0]
    assert [row.children[0].text for row in table.children] == [
        "existing",
        "inserted",
    ]
    assert [row.kind for row in adjudications] == [
        "uk_effect_table_entry_row_insert",
    ]
    assert not [row for row in adjudications if row.kind == _BOUNDARY_KIND]


def test_body_heading_facet_declares_its_physical_carrier_boundary(monkeypatch) -> None:
    monkeypatch.setenv("LAWVM_UK_MUTATION_BOUNDARY_PER_OP", "1")
    adjudications = []

    result = replay_uk_ops(
        _body_heading_statute(),
        [
            _heading_patch_op(
                LegalAddress(
                    path=(("section", "1"),),
                    special=FacetKind.HEADING,
                )
            )
        ],
        adjudications_out=adjudications,
    )

    assert result.body.children[0].children[0].text == "New heading"
    binding = [row for row in adjudications if row.kind == _BINDING_KIND]
    assert len(binding) == 1
    assert binding[0].detail["physical_target_path"] == "part:PART I/p1group:"
    assert not [row for row in adjudications if row.kind == _BOUNDARY_KIND]


def test_body_pgroup_heading_facet_declares_section_storage_parent(monkeypatch) -> None:
    monkeypatch.setenv("LAWVM_UK_MUTATION_BOUNDARY_PER_OP", "1")
    adjudications = []

    result = replay_uk_ops(
        _body_pgroup_heading_statute(),
        [
            _heading_patch_op(
                LegalAddress(
                    path=(
                        ("section", "231"),
                        ("subsection", "3"),
                    ),
                    special=FacetKind.HEADING,
                )
            )
        ],
        adjudications_out=adjudications,
    )

    pgroup = (
        result.body.children[0]
        .children[0]
        .children[0]
        .children[0]
        .children[0]
        .children[0]
    )
    assert pgroup.text == "New heading"
    binding = [row for row in adjudications if row.kind == _BINDING_KIND]
    assert len(binding) == 1
    assert binding[0].detail["source_shape"] == (
        "explicit_heading_facet_body_pgroup_storage_parent"
    )
    assert binding[0].detail["physical_target_path"] == (
        "part:PART I/chapter:CHAPTER I/crossheading:/p1group:/section:231/pgroup:"
    )
    assert binding[0].detail["declared_boundary_path"] == (
        "part:PART I/chapter:CHAPTER I/crossheading:/p1group:/section:231"
    )
    assert not [row for row in adjudications if row.kind == _BOUNDARY_KIND]


def test_body_pgroup_heading_helper_rejects_unrelated_shape() -> None:
    from lawvm.uk_legislation.replay_target_lookup import (
        uk_body_pgroup_heading_path_matches_target,
    )

    target = LegalAddress(
        path=(("section", "231"), ("subsection", "3")),
        special=FacetKind.HEADING,
    )
    assert uk_body_pgroup_heading_path_matches_target(
        (
            ("part", "PART I"),
            ("chapter", "CHAPTER I"),
            ("crossheading", ""),
            ("p1group", ""),
            ("section", "231"),
            ("pgroup", ""),
        ),
        target,
    )
    assert not uk_body_pgroup_heading_path_matches_target(
        (
            ("part", "PART I"),
            ("chapter", "CHAPTER I"),
            ("crossheading", ""),
            ("p1group", ""),
            ("section", "232"),
            ("pgroup", ""),
        ),
        target,
    )
    assert not uk_body_pgroup_heading_path_matches_target(
        (
            ("part", "PART I"),
            ("chapter", "CHAPTER I"),
            ("crossheading", ""),
            ("p1group", ""),
            ("section", "231"),
            ("pgroup", "named"),
        ),
        target,
    )


def test_body_chapter_p1group_pgroup_insert_declares_chapter_storage_parent(
    monkeypatch,
) -> None:
    monkeypatch.setenv("LAWVM_UK_MUTATION_BOUNDARY_PER_OP", "1")
    adjudications = []

    result = replay_uk_ops(
        _body_pgroup_heading_statute(),
        [_body_chapter_p1group_pgroup_insert_op()],
        adjudications_out=adjudications,
    )

    pgroup = (
        result.body.children[0]
        .children[0]
        .children[0]
        .children[0]
        .children[0]
        .children[0]
    )
    assert [child.label for child in pgroup.children] == ["3", "4", "5"]
    binding = [row for row in adjudications if row.kind == _BINDING_KIND]
    assert len(binding) == 1
    assert binding[0].detail["source_shape"] == (
        "explicit_insert_parent_body_chapter_p1group_pgroup_storage_parent"
    )
    assert binding[0].detail["physical_target_path"] == (
        "part:PART I/chapter:CHAPTER I/crossheading:/p1group:/"
        "section:231/pgroup:"
    )
    assert binding[0].detail["declared_boundary_path"] == (
        "part:PART I/chapter:CHAPTER I"
    )
    assert not [row for row in adjudications if row.kind == _BOUNDARY_KIND]


def test_ordinal_selected_duplicate_section_pgroup_insert_declares_chapter_storage_parent(
    monkeypatch,
) -> None:
    """Preserve the logical section occurrence when proving a physical carrier."""

    monkeypatch.setenv("LAWVM_UK_MUTATION_BOUNDARY_PER_OP", "1")
    base_op = _body_chapter_p1group_pgroup_insert_op()
    assert base_op.payload is not None
    base_payload = base_op.payload
    target = LegalAddress(
        path=(("section", "231"), ("subsection", "5")),
        ordinals=((0, 2),),
        root="body",
    )
    rewrite_witness = dict(base_payload.attrs["rewrite_witness"])
    rewrite_witness["target"] = {
        "path": [["section", "231"], ["subsection", "5"]],
        "special": None,
        "ordinals": [[0, 2]],
        "root": "body",
    }
    rewrite_witness["insertion_anchor_witness"] = {
        "preceding_eid": "section-231-3-second",
        "following_eid": None,
        "anchor_source": "synthetic_preceding_sibling",
    }
    op = replace(
        base_op,
        target=target,
        payload=replace(
            base_payload,
            attrs={
                **dict(base_payload.attrs),
                "rewrite_witness": rewrite_witness,
            },
        ),
    )
    adjudications = []

    result = replay_uk_ops(
        _body_duplicate_section_pgroup_statute(),
        [op],
        adjudications_out=adjudications,
        allow_oracle_alignment=False,
    )

    chapter = result.body.children[0].children[0]
    first_section, second_section = (
        chapter.children[0].children[0],
        chapter.children[1].children[0],
    )
    assert [child.label for child in first_section.children[0].children] == ["3"]
    assert [child.label for child in second_section.children[0].children] == ["3", "5"]
    binding = [row for row in adjudications if row.kind == _BINDING_KIND]
    assert len(binding) == 1
    assert binding[0].detail["source_shape"] == (
        "explicit_insert_parent_body_chapter_p1group_pgroup_storage_parent"
    )
    assert binding[0].detail["physical_target_path"] == (
        "part:PART I/chapter:CHAPTER I/p1group:/section:231/pgroup:"
    )
    assert binding[0].detail["declared_boundary_path"] == (
        "part:PART I/chapter:CHAPTER I"
    )
    assert not [row for row in adjudications if row.kind == _BOUNDARY_KIND]


def test_body_chapter_p1group_pgroup_helper_rejects_unrelated_shape() -> None:
    from lawvm.uk_legislation.replay_target_lookup import (
        uk_body_chapter_p1group_pgroup_path_matches_target,
    )

    target = LegalAddress(
        path=(("section", "231"),),
    )
    assert uk_body_chapter_p1group_pgroup_path_matches_target(
        (
            ("part", "PART I"),
            ("chapter", "CHAPTER I"),
            ("crossheading", ""),
            ("p1group", ""),
            ("section", "231"),
            ("pgroup", ""),
        ),
        target,
    )
    assert not uk_body_chapter_p1group_pgroup_path_matches_target(
        (
            ("part", "PART I"),
            ("chapter", "CHAPTER II"),
            ("crossheading", ""),
            ("p1group", ""),
            ("section", "232"),
            ("pgroup", ""),
        ),
        target,
    )
    assert not uk_body_chapter_p1group_pgroup_path_matches_target(
        (
            ("part", "PART I"),
            ("chapter", "CHAPTER I"),
            ("crossheading", ""),
            ("p1group", ""),
            ("section", "231"),
            ("pgroup", "named"),
        ),
        target,
    )


def test_schedule_part_heading_facet_declares_rooted_carrier_boundary(monkeypatch) -> None:
    monkeypatch.setenv("LAWVM_UK_MUTATION_BOUNDARY_PER_OP", "1")
    adjudications = []

    result = replay_uk_ops(
        _schedule_heading_statute(),
        [
            _heading_patch_op(
                LegalAddress(
                    path=(("schedule", "1"), ("part", "1")),
                    root="supplements",
                    special=FacetKind.HEADING,
                )
            )
        ],
        adjudications_out=adjudications,
    )

    assert result.supplements[0].children[0].text == "New heading"
    binding = [row for row in adjudications if row.kind == _BINDING_KIND]
    assert len(binding) == 1
    assert binding[0].detail["physical_target_path"] == "schedule:1/part:PART I"
    assert not [row for row in adjudications if row.kind == _BOUNDARY_KIND]


def test_schedule_part_p1group_heading_facet_declares_storage_parent_boundary(
    monkeypatch,
) -> None:
    monkeypatch.setenv("LAWVM_UK_MUTATION_BOUNDARY_PER_OP", "1")
    adjudications = []

    result = replay_uk_ops(
        _schedule_part_p1group_heading_statute(),
        [
            _heading_patch_op(
                LegalAddress(
                    path=(
                        ("schedule", "6"),
                        ("paragraph", "41"),
                    ),
                    root="supplements",
                    special=FacetKind.HEADING,
                )
            )
        ],
        adjudications_out=adjudications,
    )

    p1group = result.supplements[0].children[0].children[0]
    assert p1group.text == "New heading"
    binding = [row for row in adjudications if row.kind == _BINDING_KIND]
    assert len(binding) == 1
    assert binding[0].detail["source_shape"] == (
        "explicit_heading_facet_schedule_part_p1group_storage_parent"
    )
    assert binding[0].detail["physical_target_path"] == (
        "schedule:6/part:PART 17/p1group:"
    )
    assert binding[0].detail["declared_boundary_path"] == (
        "schedule:6/part:PART 17"
    )
    assert not [row for row in adjudications if row.kind == _BOUNDARY_KIND]


def test_schedule_part_p1group_heading_helper_rejects_wrong_shape() -> None:
    from lawvm.uk_legislation.replay_target_lookup import (
        uk_schedule_part_p1group_heading_path_matches_target,
    )

    target = LegalAddress(
        path=(("schedule", "6"), ("paragraph", "41")),
        root="supplements",
        special=FacetKind.HEADING,
    )
    assert uk_schedule_part_p1group_heading_path_matches_target(
        (
            ("schedule", "SCHEDULE 6"),
            ("part", "PART 17"),
            ("p1group", ""),
        ),
        target,
    )
    assert not uk_schedule_part_p1group_heading_path_matches_target(
        (
            ("schedule", "SCHEDULE 6"),
            ("part", "PART 17"),
            ("p1group", "named"),
        ),
        target,
    )
    assert not uk_schedule_part_p1group_heading_path_matches_target(
        (
            ("schedule", "SCHEDULE 6"),
            ("part", "PART 17"),
            ("p1group", ""),
        ),
        LegalAddress(
            path=(("schedule", "6"), ("paragraph", "41")),
            root="body",
            special=FacetKind.HEADING,
        ),
    )
    assert not uk_schedule_part_p1group_heading_path_matches_target(
        (
            ("schedule", "SCHEDULE 6"),
            ("part", "PART 17"),
            ("p1group", ""),
        ),
        LegalAddress(
            path=(("schedule", "6"), ("paragraph", "41")),
            root="supplements",
        ),
    )


def test_schedule_partition_heading_facet_declares_schedule_storage_parent(
    monkeypatch,
) -> None:
    monkeypatch.setenv("LAWVM_UK_MUTATION_BOUNDARY_PER_OP", "1")
    adjudications = []

    result = replay_uk_ops(
        _schedule_partition_heading_statute(),
        [_schedule_partition_heading_patch_op()],
        adjudications_out=adjudications,
    )

    crossheading = result.supplements[0].children[0]
    assert crossheading.text == "New heading"
    binding = [row for row in adjudications if row.kind == _BINDING_KIND]
    assert len(binding) == 1
    assert binding[0].detail["source_shape"] == (
        "explicit_heading_facet_schedule_partition_storage_parent"
    )
    assert binding[0].detail["physical_target_path"] == (
        "schedule:SCHEDULE 6/crossheading:"
    )
    assert binding[0].detail["declared_boundary_path"] == "schedule:SCHEDULE 6"
    assert not [row for row in adjudications if row.kind == _BOUNDARY_KIND]


def test_schedule_partition_parent_text_recovery_declares_paragraph_boundary(
    monkeypatch,
) -> None:
    monkeypatch.setenv("LAWVM_UK_MUTATION_BOUNDARY_PER_OP", "1")
    adjudications = []

    result = replay_uk_ops(
        _schedule_partition_heading_statute(),
        [_schedule_partition_parent_text_patch_op()],
        adjudications_out=adjudications,
    )

    paragraph = result.supplements[0].children[0].children[0]
    assert paragraph.text == "Changed paragraph body."
    binding = [row for row in adjudications if row.kind == _BINDING_KIND]
    assert len(binding) == 1
    assert binding[0].detail["source_shape"] == (
        "explicit_implicit_first_subparagraph_schedule_partition_parent"
    )
    assert binding[0].detail["physical_target_path"] == (
        "schedule:SCHEDULE 6/crossheading:/paragraph:43A"
    )
    assert binding[0].detail["declared_boundary_path"] == (
        "schedule:SCHEDULE 6/crossheading:/paragraph:43A"
    )
    assert not [row for row in adjudications if row.kind == _BOUNDARY_KIND]


def test_schedule_partition_repeal_binds_selected_paragraph_storage_parent(
    monkeypatch,
) -> None:
    monkeypatch.setenv("LAWVM_UK_MUTATION_BOUNDARY_PER_OP", "1")
    adjudications = []

    result = replay_uk_ops(
        _schedule_partition_heading_statute(),
        [_schedule_partition_repeal_op()],
        adjudications_out=adjudications,
    )

    assert result.supplements[0].children[0].children == ()
    binding = [row for row in adjudications if row.kind == _BINDING_KIND]
    assert len(binding) == 1
    assert binding[0].detail["source_shape"] == (
        "explicit_target_schedule_partition_paragraph_storage_parent"
    )
    assert binding[0].detail["physical_target_path"] == (
        "schedule:SCHEDULE 6/crossheading:/paragraph:43A"
    )
    assert binding[0].detail["declared_boundary_path"] == (
        "schedule:SCHEDULE 6/crossheading:"
    )
    assert not [row for row in adjudications if row.kind == _BOUNDARY_KIND]


def test_schedule_partition_insert_binds_selected_paragraph_parent(
    monkeypatch,
) -> None:
    monkeypatch.setenv("LAWVM_UK_MUTATION_BOUNDARY_PER_OP", "1")
    adjudications = []

    result = replay_uk_ops(
        _schedule_partition_heading_statute(),
        [_schedule_partition_insert_op()],
        adjudications_out=adjudications,
    )

    paragraph = result.supplements[0].children[0].children[0]
    assert [child.label for child in paragraph.children] == ["2", "3"]
    binding = [row for row in adjudications if row.kind == _BINDING_KIND]
    assert len(binding) == 1
    assert binding[0].detail["source_shape"] == (
        "explicit_insert_parent_schedule_partition_paragraph_storage_parent"
    )
    assert binding[0].detail["physical_target_path"] == (
        "schedule:SCHEDULE 6/crossheading:/paragraph:43A"
    )
    assert not [row for row in adjudications if row.kind == _BOUNDARY_KIND]


def test_schedule_partition_path_helpers_reject_unrelated_shapes() -> None:
    from lawvm.uk_legislation.replay_target_lookup import (
        uk_schedule_partition_heading_path_matches_target,
        uk_schedule_partition_paragraph_path_matches_target,
    )

    heading_target = LegalAddress(
        path=(("schedule", "6"), ("paragraph", "43a")),
        root="supplements",
        special=FacetKind.HEADING,
    )
    parent_target = LegalAddress(
        path=(
            ("schedule", "6"),
            ("paragraph", "43a"),
            ("subparagraph", "1"),
        ),
        root="supplements",
    )
    heading_path = (("schedule", "SCHEDULE 6"), ("crossheading", ""))
    paragraph_path = (
        ("schedule", "SCHEDULE 6"),
        ("crossheading", ""),
        ("paragraph", "43A"),
    )
    assert uk_schedule_partition_heading_path_matches_target(
        heading_path,
        heading_target,
    )
    assert uk_schedule_partition_paragraph_path_matches_target(
        paragraph_path,
        parent_target,
    )
    assert not uk_schedule_partition_heading_path_matches_target(
        (("schedule", "SCHEDULE 7"), ("crossheading", "")),
        heading_target,
    )
    assert not uk_schedule_partition_paragraph_path_matches_target(
        (
            ("schedule", "SCHEDULE 6"),
            ("crossheading", ""),
            ("paragraph", "44"),
        ),
        parent_target,
    )


def test_schedule_part_structured_tail_recovery_declares_exact_storage_parent(
    monkeypatch,
) -> None:
    monkeypatch.setenv("LAWVM_UK_MUTATION_BOUNDARY_PER_OP", "1")
    adjudications = []

    result = replay_uk_ops(
        _schedule_part_structured_tail_statute(),
        [_schedule_part_structured_tail_replace_op()],
        adjudications_out=adjudications,
    )

    paragraph = result.supplements[0].children[0].children[0]
    assert paragraph.text == "The conditions are as follows, where"
    assert [(child.kind, child.label, child.text) for child in paragraph.children] == [
        (IRNodeKind.ITEM, "a", "the condition")
    ]
    binding = [row for row in adjudications if row.kind == _BINDING_KIND]
    assert len(binding) == 1
    assert binding[0].detail["source_shape"] == (
        "explicit_structured_tail_schedule_part_storage_parent"
    )
    assert binding[0].detail["physical_target_path"] == (
        "schedule:SCHEDULE 20/part:PART I/paragraph:3"
    )
    assert binding[0].detail["declared_boundary_path"] == (
        "schedule:SCHEDULE 20/part:PART I/paragraph:3"
    )
    assert not [row for row in adjudications if row.kind == _BOUNDARY_KIND]


def test_schedule_part_structured_tail_parent_helper_rejects_unrelated_shape() -> None:
    from lawvm.uk_legislation.replay_target_lookup import (
        uk_schedule_part_structured_tail_parent_path_matches_target,
    )

    target = LegalAddress(
        path=(
            ("schedule", "20"),
            ("paragraph", "3"),
            ("item", "a"),
        ),
        root="supplements",
    )
    assert uk_schedule_part_structured_tail_parent_path_matches_target(
        (
            ("schedule", "SCHEDULE 20"),
            ("part", "PART I"),
            ("paragraph", "3"),
        ),
        target,
    )
    assert not uk_schedule_part_structured_tail_parent_path_matches_target(
        (
            ("schedule", "SCHEDULE 20"),
            ("part", "PART I"),
            ("paragraph", "4"),
        ),
        target,
    )
    assert not uk_schedule_part_structured_tail_parent_path_matches_target(
        (
            ("schedule", "SCHEDULE 20"),
            ("p1group", ""),
            ("paragraph", "3"),
        ),
        target,
    )


def test_body_chapter_p1group_structured_tail_recovery_declares_chapter_storage_parent(
    monkeypatch,
) -> None:
    monkeypatch.setenv("LAWVM_UK_MUTATION_BOUNDARY_PER_OP", "1")
    adjudications = []

    result = replay_uk_ops(
        _body_chapter_p1group_structured_tail_statute(),
        [_body_chapter_p1group_structured_tail_replace_op()],
        adjudications_out=adjudications,
    )

    subsection = result.body.children[0].children[0].children[0].children[0].children[0]
    assert subsection.text == "The conditions are as follows, where"
    assert [(child.kind, child.label, child.text) for child in subsection.children] == [
        (IRNodeKind.PARAGRAPH, "a", "the condition")
    ]
    binding = [row for row in adjudications if row.kind == _BINDING_KIND]
    assert len(binding) == 1
    assert binding[0].detail["source_shape"] == (
        "explicit_structured_tail_body_chapter_p1group_storage_parent"
    )
    assert binding[0].detail["physical_target_path"] == (
        "part:PART II/chapter:CHAPTER I/p1group:/section:5/subsection:2"
    )
    assert binding[0].detail["declared_boundary_path"] == (
        "part:PART II/chapter:CHAPTER I"
    )
    assert not [row for row in adjudications if row.kind == _BOUNDARY_KIND]


def test_body_chapter_p1group_structured_tail_helper_rejects_unrelated_shape() -> None:
    from lawvm.uk_legislation.replay_target_lookup import (
        uk_body_chapter_p1group_path_matches_target,
    )

    parent_target = LegalAddress(
        path=(("section", "5"), ("subsection", "2")),
    )
    assert uk_body_chapter_p1group_path_matches_target(
        (
            ("part", "PART II"),
            ("chapter", "CHAPTER I"),
            ("p1group", ""),
            ("section", "5"),
            ("subsection", "2"),
        ),
        parent_target,
    )
    assert not uk_body_chapter_p1group_path_matches_target(
        (
            ("part", "PART II"),
            ("chapter", "CHAPTER I"),
            ("p1group", "named"),
            ("section", "5"),
            ("subsection", "2"),
        ),
        parent_target,
    )
    assert not uk_body_chapter_p1group_path_matches_target(
        (
            ("part", "PART II"),
            ("chapter", "CHAPTER I"),
            ("p1group", ""),
            ("section", "6"),
            ("subsection", "2"),
        ),
        parent_target,
    )


def test_schedule_part_empty_descendant_text_recovery_declares_storage_parent(
    monkeypatch,
) -> None:
    monkeypatch.setenv("LAWVM_UK_MUTATION_BOUNDARY_PER_OP", "1")
    adjudications = []

    result = replay_uk_ops(
        _schedule_part_structured_tail_statute(),
        [_schedule_part_empty_descendant_text_patch_op()],
        adjudications_out=adjudications,
    )

    paragraph = result.supplements[0].children[0].children[0]
    assert paragraph.text == "The conditions are as follows, where and after"
    binding = [row for row in adjudications if row.kind == _BINDING_KIND]
    assert len(binding) == 1
    assert binding[0].detail["source_shape"] == (
        "explicit_empty_descendant_schedule_part_storage_parent"
    )
    assert binding[0].detail["physical_target_path"] == (
        "schedule:SCHEDULE 20/part:PART I/paragraph:3"
    )
    assert not [row for row in adjudications if row.kind == _BOUNDARY_KIND]


def test_schedule_root_heading_facet_declares_exact_schedule_carrier_boundary(
    monkeypatch,
) -> None:
    monkeypatch.setenv("LAWVM_UK_MUTATION_BOUNDARY_PER_OP", "1")
    adjudications = []

    result = replay_uk_ops(
        _schedule_root_heading_statute(),
        [
            _heading_patch_op(
                LegalAddress(
                    path=(("schedule", "1"),),
                    root="supplements",
                    special=FacetKind.HEADING,
                )
            )
        ],
        adjudications_out=adjudications,
    )

    assert result.supplements[0].text == "New heading"
    binding = [row for row in adjudications if row.kind == _BINDING_KIND]
    assert len(binding) == 1
    assert binding[0].detail["physical_target_path"] == "schedule:SCHEDULE 1"
    assert binding[0].detail["source_shape"] == (
        "explicit_heading_facet_physical_schedule_root"
    )
    assert not [row for row in adjudications if row.kind == _BOUNDARY_KIND]


def test_table_cell_mutation_descends_through_id_bound_anonymous_part_wrappers(
    monkeypatch,
) -> None:
    """A real table-cell replay stays inside the bound section, not its Part.

    The source selector owns the exact cell; ``id`` on each enacted section is
    only pairing evidence for the core changed-path accounting walk.
    """
    monkeypatch.setenv("LAWVM_UK_MUTATION_BOUNDARY_PER_OP", "1")
    adjudications = []

    result = replay_uk_ops(
        _part_wrapped_table_statute(stable_ids=True),
        [_table_alias_op()],
        adjudications_out=adjudications,
    )

    part = result.body.children[0]
    wrapped_section = part.children[1].children[0]
    cell = wrapped_section.children[0].children[0].children[0].children[0]
    assert cell.text == ""
    binding = [row for row in adjudications if row.kind == _BINDING_KIND]
    assert len(binding) == 1
    assert binding[0].detail["physical_target_path"] == (
        "part:PART X/p1group:/section:98"
    )
    assert not [row for row in adjudications if row.kind == _BOUNDARY_KIND]


def test_table_heading_selector_binds_table_storage_and_not_heading_wrapper(
    monkeypatch,
) -> None:
    monkeypatch.setenv("LAWVM_UK_MUTATION_BOUNDARY_PER_OP", "1")
    adjudications = []

    result = replay_uk_ops(
        _part_wrapped_table_heading_statute(),
        [_table_heading_selector_op()],
        adjudications_out=adjudications,
    )

    cell = (
        result.body.children[0]
        .children[1]
        .children[0]
        .children[0]
        .children[0]
        .children[0]
    )
    assert cell.text == ""
    binding = [row for row in adjudications if row.kind == _BINDING_KIND]
    assert len(binding) == 1
    assert binding[0].detail["source_shape"] == (
        "explicit_table_selector_storage_table"
    )
    assert binding[0].detail["physical_target_path"] == (
        "part:PART X/p1group:/section:98/subsection:table/table:"
    )
    assert not [row for row in adjudications if row.kind == _BOUNDARY_KIND]


def test_table_cell_mutation_without_wrapper_ids_keeps_conservative_boundary_finding(
    monkeypatch,
) -> None:
    """Missing identity evidence must not silently narrow an ambiguous path."""
    monkeypatch.setenv("LAWVM_UK_MUTATION_BOUNDARY_PER_OP", "1")
    adjudications = []

    replay_uk_ops(
        _part_wrapped_table_statute(stable_ids=False),
        [_table_alias_op()],
        adjudications_out=adjudications,
    )

    findings = [row for row in adjudications if row.kind == _BOUNDARY_KIND]
    assert len(findings) == 1
    assert "lawvm_root:body/part:PART X" in findings[0].detail["out_of_boundary_paths"]
