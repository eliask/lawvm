"""Canonical-operation and target-resolution gates for the Polish frontend."""

from dataclasses import replace

import pytest

from lawvm.core.ir import IRNode, LegalAddress, LegalOperation
from lawvm.core.semantic_types import FacetKind, IRNodeKind, StructuralAction
from lawvm.poland.amendatory import (
    PLLoweringContext,
    PLLoweringDisposition,
    lower_poland_instruction,
    lower_poland_program,
)
from lawvm.poland.amendment_ast import (
    PLSourceClause,
    PLTextPayload,
    PLTargetKind,
    PLTargetRef,
)
from lawvm.poland.amendment_parser import parse_poland_amendment_clause, parse_poland_amendment_program
from lawvm.poland.dry_run import dry_run_poland_operations
from lawvm.poland.replay import replay_poland_operations
from lawvm.poland.target_resolution import (
    PLTargetBindingDisposition,
    PLTargetDisposition,
    bind_poland_operation_targets,
    poland_target_address,
    resolve_poland_target,
)

def _replace_result():
    return parse_poland_amendment_clause(
        "Art. 5 otrzymuje brzmienie: Art. 5. Nowa treść.",
        source_work_id="DU/2025/10",
        target_work_id="DU/2000/2",
    )


def test_lowering_mints_typed_legal_operation_with_source_witness() -> None:
    parsed = _replace_result()
    assert parsed.instruction is not None
    context = PLLoweringContext(
        source_work_id="DU/2025/10",
        target_work_id="DU/2000/2",
        effective_date="2025-04-01",
        source_artifact_id="DU/2025/10/original",
        source_bytes=parsed.source_text.encode("utf-8"),
    )
    lowered = lower_poland_instruction(parsed.instruction, context, sequence=0)
    assert lowered.disposition is PLLoweringDisposition.LOWERED
    assert isinstance(lowered.operation, LegalOperation)
    assert lowered.operation.action is StructuralAction.REPLACE
    assert lowered.operation.target.path == (("section", "5"),)
    assert lowered.operation.payload is not None
    assert lowered.operation.payload.text == "Art. 5. Nowa treść."
    assert lowered.operation.source is not None
    assert lowered.operation.source.source_anchor is not None
    assert lowered.operation.scope_confidence is not None


def test_semicolon_quoted_replacement_lowers_as_full_unit_replace() -> None:
    parsed = parse_poland_amendment_clause(
        "1) art. 18 ust. 1 otrzymuje brzmienie; „ 1. Paszporty zwyczajne "
        "podlegają opłacie skarbowej. ” ,",
        source_work_id="DU/1958/1",
        target_work_id="DU/1951/454",
    )
    assert parsed.instruction is not None
    lowered = lower_poland_instruction(
        parsed.instruction,
        PLLoweringContext(
            source_work_id="DU/1958/1",
            target_work_id="DU/1951/454",
        ),
        sequence=0,
    )

    assert lowered.disposition is PLLoweringDisposition.LOWERED
    assert lowered.operation is not None
    assert lowered.operation.action is StructuralAction.REPLACE
    assert lowered.operation.target.path == (
        ("section", "18"),
        ("subsection", "1"),
    )
    assert lowered.operation.payload is not None
    assert lowered.operation.payload.text == " 1. Paszporty zwyczajne podlegają opłacie skarbowej. "


def test_lowering_reports_publication_citation_boundary_without_blocking() -> None:
    parsed = parse_poland_amendment_clause(
        "Art. 1. Art. 9 ustawy z dnia 13 lipca 1920 r. "
        "(Dz. Ust. Rz. P. № 72, poz. 494) otrzymuje brzmienie: "
        "„Nowa treść”.",
        source_work_id="DU/1921/447",
        target_work_id="DU/1920/494",
        source_article="1",
        source_heading=PLTargetRef(
            kind=PLTargetKind.ARTICLE,
            label="1",
            source_text="Art. 1",
        ),
    )
    assert parsed.instruction is not None
    lowered = lower_poland_instruction(
        parsed.instruction,
        PLLoweringContext(
            source_work_id="DU/1921/447",
            target_work_id="DU/1920/494",
        ),
        sequence=0,
    )
    assert lowered.disposition is PLLoweringDisposition.LOWERED
    assert lowered.operation is not None
    assert lowered.operation.target.path == (("section", "9"),)
    assert any(
        finding.rule_id == "POLAND.AST.TARGET_CITATION_BOUNDARY"
        and not finding.blocking
        for finding in lowered.findings
    )


def test_text_delete_lowers_to_typed_text_patch() -> None:
    parsed = parse_poland_amendment_clause(
        'w art. 5 skreśla się wyrazy „stary”.',
        source_work_id="DU/2025/11",
        target_work_id="DU/2000/2",
    )
    assert parsed.instruction is not None
    lowered = lower_poland_instruction(
        parsed.instruction,
        PLLoweringContext(source_work_id="DU/2025/11", target_work_id="DU/2000/2"),
        sequence=0,
    )
    assert lowered.operation is not None
    assert lowered.operation.action is StructuralAction.TEXT_PATCH
    assert lowered.operation.text_patch is not None
    assert lowered.operation.text_patch.selector.match_text == "stary"


def test_source_attested_sentence_delete_lowers_to_exact_text_patch() -> None:
    parsed = parse_poland_amendment_clause(
        'w art. 847 skreśla się zdanie: „Od postanowienia sądu drugiej '
        'instancji nie ma środka odwoławczego.”',
        source_work_id="DU/1950/349",
        target_work_id="DU/1980/1",
    )
    assert parsed.instruction is not None
    lowered = lower_poland_instruction(
        parsed.instruction,
        PLLoweringContext(source_work_id="DU/1950/349", target_work_id="DU/1980/1"),
        sequence=0,
    )

    assert lowered.disposition is PLLoweringDisposition.LOWERED
    assert lowered.operation is not None
    assert lowered.operation.action is StructuralAction.TEXT_PATCH
    assert lowered.operation.text_patch is not None
    assert lowered.operation.text_patch.selector.match_text == (
        "Od postanowienia sądu drugiej instancji nie ma środka odwoławczego."
    )


def test_uchyla_sie_word_delete_uses_the_same_typed_text_patch_seam() -> None:
    parsed = parse_poland_amendment_clause(
        'w art. 5 uchyla się wyrazy „stary”.',
        source_work_id="DU/2012/1389-uchyla",
        target_work_id="DU/2000/2",
    )
    assert parsed.instruction is not None
    lowered = lower_poland_instruction(
        parsed.instruction,
        PLLoweringContext(
            source_work_id="DU/2012/1389-uchyla",
            target_work_id="DU/2000/2",
        ),
        sequence=0,
    )
    assert lowered.disposition is PLLoweringDisposition.LOWERED
    assert lowered.operation is not None
    assert lowered.operation.action is StructuralAction.TEXT_PATCH
    assert lowered.operation.text_patch is not None
    assert lowered.operation.text_patch.selector.match_text == "stary"


def test_punctuation_replacement_lowers_to_exact_text_patch() -> None:
    parsed = parse_poland_amendment_clause(
        "w art. 5 w ust. 2 kropkę zastępuje się średnikiem;",
        source_work_id="DU/1998/1-punctuation",
        target_work_id="DU/2000/2",
    )
    assert parsed.instruction is not None
    lowered = lower_poland_instruction(
        parsed.instruction,
        PLLoweringContext(source_work_id="DU/1998/1-punctuation", target_work_id="DU/2000/2"),
        sequence=0,
    )
    assert lowered.disposition is PLLoweringDisposition.LOWERED
    assert lowered.operation is not None
    assert lowered.operation.text_patch is not None
    assert lowered.operation.text_patch.selector.match_text == "."
    assert lowered.operation.text_patch.replacement == ";"


def test_punctuation_insert_sequence_lowers_in_source_order() -> None:
    parsed = parse_poland_amendment_clause(
        'w art. 5 w pkt 2 kropkę zastępuje się średnikiem i dodaje się pkt 3 '
        'w brzmieniu: „3) nowy”.',
        source_work_id="DU/2013/1451-sequence",
        target_work_id="DU/2012/1474",
    )
    assert parsed.instruction is not None
    lowered = lower_poland_instruction(
        parsed.instruction,
        PLLoweringContext(
            source_work_id="DU/2013/1451-sequence",
            target_work_id="DU/2012/1474",
        ),
        sequence=4,
    )
    assert lowered.disposition is PLLoweringDisposition.LOWERED
    assert [operation.action for operation in lowered.operations] == [
        StructuralAction.TEXT_PATCH,
        StructuralAction.INSERT,
    ]
    assert [operation.sequence for operation in lowered.operations] == [4, 5]
    assert {operation.group_id for operation in lowered.operations} == {
        parsed.instruction.instruction_id
    }


def test_punctuation_text_insert_sequence_lowers_as_replace_then_append() -> None:
    parsed = parse_poland_amendment_clause(
        'w art. 83 pkt 2 kropkę zastępuje się przecinkiem i dodaje się słowa '
        '„jeśli byli zatrudnieni.” ;',
        source_work_id="DU/1960/70-punctuation-text-lower",
        target_work_id="DU/1939/476",
    )
    assert parsed.instruction is not None
    lowered = lower_poland_instruction(
        parsed.instruction,
        PLLoweringContext(
            source_work_id="DU/1960/70-punctuation-text-lower",
            target_work_id="DU/1939/476",
        ),
        sequence=4,
    )

    assert lowered.disposition is PLLoweringDisposition.LOWERED
    assert [operation.action for operation in lowered.operations] == [
        StructuralAction.TEXT_PATCH,
        StructuralAction.TEXT_PATCH,
    ]
    assert lowered.operations[0].text_patch is not None
    assert lowered.operations[0].text_patch.replacement == ","
    assert lowered.operations[1].text_patch is not None
    assert lowered.operations[1].text_patch.kind.value == "append"
    assert lowered.operations[1].text_patch.selector.match_text == "TEXT_END"
    assert lowered.operations[1].text_patch.replacement == " jeśli byli zatrudnieni."


def test_full_form_paragraph_insert_lowers_to_nested_target() -> None:
    parsed = parse_poland_amendment_clause(
        'a) dodaje się ustęp 1: „Nowa treść.” ;',
        source_work_id="DU/1927/298-full-form-insert",
        target_work_id="DU/1920/1",
        scope=PLTargetRef(
            kind=PLTargetKind.SECTION,
            label="1",
            source_text="§ 1",
        ),
    )
    assert parsed.instruction is not None
    lowered = lower_poland_instruction(
        parsed.instruction,
        PLLoweringContext(
            source_work_id="DU/1927/298-full-form-insert",
            target_work_id="DU/1920/1",
        ),
        sequence=0,
    )

    assert lowered.disposition is PLLoweringDisposition.LOWERED
    assert lowered.operation is not None
    assert lowered.operation.action is StructuralAction.INSERT
    assert lowered.operation.target.path == (
        ("section", "1"),
        ("subsection", "1"),
    )
    assert lowered.operation.payload is not None
    assert lowered.operation.payload.text == "Nowa treść."


def test_parenthesized_paragraph_insert_lowers_to_nested_target() -> None:
    parsed = parse_poland_amendment_clause(
        'w art. 255 dodaje się ust. (2) o brzmieniu: '
        '„(2) Władza nadzorcza.” ;',
        source_work_id="DU/1939/476-parenthesized-insert",
        target_work_id="DU/1938/1",
    )
    assert parsed.instruction is not None
    lowered = lower_poland_instruction(
        parsed.instruction,
        PLLoweringContext(
            source_work_id="DU/1939/476-parenthesized-insert",
            target_work_id="DU/1938/1",
        ),
        sequence=0,
    )

    assert lowered.disposition is PLLoweringDisposition.LOWERED
    assert lowered.operation is not None
    assert lowered.operation.target.path == (
        ("section", "255"),
        ("subsection", "2"),
    )


def test_compound_text_replacements_lower_in_source_order() -> None:
    parsed = parse_poland_amendment_clause(
        'w art. 39 wyraz „urzędników” zastępuje się wyrazem „pracowników”, '
        'a wyrazy „niższych funkcjonariuszów” wyrazami „innych pracowników”.',
        source_work_id="DU/1960/70-compound-lowering",
        target_work_id="DU/1939/476",
    )
    assert parsed.instruction is not None
    lowered = lower_poland_instruction(
        parsed.instruction,
        PLLoweringContext(
            source_work_id="DU/1960/70-compound-lowering",
            target_work_id="DU/1939/476",
        ),
        sequence=5,
    )

    assert lowered.disposition is PLLoweringDisposition.LOWERED
    assert [operation.sequence for operation in lowered.operations] == [5, 6]
    assert [
        operation.text_patch.selector.match_text
        for operation in lowered.operations
        if operation.text_patch is not None
    ] == ["urzędników", "niższych funkcjonariuszów"]
    assert {operation.group_id for operation in lowered.operations} == {
        parsed.instruction.instruction_id
    }


def test_exact_word_insertion_after_anchor_lowers_to_text_patch() -> None:
    parsed = parse_poland_amendment_clause(
        'w ust. 2 dodaje się po wyrazach „kwalifikacje sędziowskie” '
        'wyrazy „lub prokuratorskie” ,',
        source_work_id="DU/1967/55-insert-lowering",
        target_work_id="DU/1963/309",
    )
    assert parsed.instruction is not None
    lowered = lower_poland_instruction(
        parsed.instruction,
        PLLoweringContext(
            source_work_id="DU/1967/55-insert-lowering",
            target_work_id="DU/1963/309",
        ),
        sequence=0,
    )

    assert lowered.disposition is PLLoweringDisposition.LOWERED
    assert lowered.operation is not None
    assert lowered.operation.action is StructuralAction.TEXT_PATCH
    assert lowered.operation.text_patch is not None
    assert lowered.operation.text_patch.selector.match_text == "kwalifikacje sędziowskie"
    assert lowered.operation.text_patch.replacement == (
        "kwalifikacje sędziowskie lub prokuratorskie"
    )


def test_terminal_exact_word_insertion_lowers_to_typed_append() -> None:
    parsed = parse_poland_amendment_clause(
        'w art. 5 w ust. 2 na końcu dodaje się wyrazy „i dalej” ;',
        source_work_id="DU/1985/167-terminal-lowering",
        target_work_id="DU/1982/113",
    )
    assert parsed.instruction is not None
    lowered = lower_poland_instruction(
        parsed.instruction,
        PLLoweringContext(
            source_work_id="DU/1985/167-terminal-lowering",
            target_work_id="DU/1982/113",
        ),
        sequence=0,
    )

    assert lowered.disposition is PLLoweringDisposition.LOWERED
    assert lowered.operation is not None
    assert lowered.operation.text_patch is not None
    assert lowered.operation.text_patch.kind.value == "append"
    assert lowered.operation.text_patch.selector.match_text == "TEXT_END"
    assert lowered.operation.text_patch.replacement == " i dalej"


def test_unquoted_citation_replacement_lowers_to_exact_text_patch() -> None:
    parsed = parse_poland_amendment_clause(
        "w ust. 5 powołanie art. 57 ust. 2 pkt 2 zastępuje się "
        "powołaniem art. 57 ust. 1 pkt 2;",
        source_work_id="DU/1985/167-citation-lowering",
        target_work_id="DU/1982/113",
    )
    assert parsed.instruction is not None
    lowered = lower_poland_instruction(
        parsed.instruction,
        PLLoweringContext(
            source_work_id="DU/1985/167-citation-lowering",
            target_work_id="DU/1982/113",
        ),
        sequence=0,
    )

    assert lowered.disposition is PLLoweringDisposition.LOWERED
    assert lowered.operation is not None
    assert lowered.operation.text_patch is not None
    assert lowered.operation.text_patch.selector.match_text == (
        "art. 57 ust. 2 pkt 2"
    )
    assert lowered.operation.text_patch.replacement == "art. 57 ust. 1 pkt 2"


def test_quoted_citation_list_replacement_lowers_to_exact_text_patch() -> None:
    parsed = parse_poland_amendment_clause(
        'w ust. 7 powołanie „ust. 1, 2 i 4” zastępuje się '
        'powołaniem „ust. 1-4”;',
        source_work_id="DU/1985/167-quoted-citation-lowering",
        target_work_id="DU/1982/113",
    )
    assert parsed.instruction is not None
    lowered = lower_poland_instruction(
        parsed.instruction,
        PLLoweringContext(
            source_work_id="DU/1985/167-quoted-citation-lowering",
            target_work_id="DU/1982/113",
        ),
        sequence=0,
    )

    assert lowered.disposition is PLLoweringDisposition.LOWERED
    assert lowered.operation is not None
    assert lowered.operation.text_patch is not None
    assert lowered.operation.text_patch.selector.match_text == "ust. 1, 2 i 4"
    assert lowered.operation.text_patch.replacement == "ust. 1-4"


def test_same_level_target_list_replacement_lowers_each_target_in_order() -> None:
    parsed = parse_poland_amendment_clause(
        'w art. 36 i art. 53 wyrazy „Rada Ministrów” zastępuje się '
        'wyrazami „Minister Finansów”;',
        source_work_id="DU/1989/192-same-level-list-lowering",
        target_work_id="DU/1980/1",
    )
    assert parsed.instruction is not None
    lowered = lower_poland_instruction(
        parsed.instruction,
        PLLoweringContext(
            source_work_id="DU/1989/192-same-level-list-lowering",
            target_work_id="DU/1980/1",
        ),
        sequence=4,
    )

    assert lowered.disposition is PLLoweringDisposition.LOWERED
    assert len(lowered.operations) == 2
    assert [operation.sequence for operation in lowered.operations] == [4, 5]
    assert [operation.target.path for operation in lowered.operations] == [
        (("section", "36"),),
        (("section", "53"),),
    ]
    assert [
        operation.text_patch.replacement
        for operation in lowered.operations
        if operation.text_patch is not None
    ] == ["Minister Finansów", "Minister Finansów"]


def test_compound_exact_word_insertions_lower_in_source_order() -> None:
    parsed = parse_poland_amendment_clause(
        'a) w ust. 1 dodaje się po wyrazach „aplikacji sądowej” wyrazy '
        '„lub prokuratorskiej” , a po wyrazach „egzaminu sędziowskiego” '
        'wyrazy „lub prokuratorskiego” ,',
        source_work_id="DU/1967/55-compound-insert-lowering",
        target_work_id="DU/1963/309",
    )
    assert parsed.instruction is not None
    lowered = lower_poland_instruction(
        parsed.instruction,
        PLLoweringContext(
            source_work_id="DU/1967/55-compound-insert-lowering",
            target_work_id="DU/1963/309",
        ),
        sequence=3,
    )

    assert lowered.disposition is PLLoweringDisposition.LOWERED
    assert [operation.sequence for operation in lowered.operations] == [3, 4]
    assert [
        operation.text_patch.replacement
        for operation in lowered.operations
        if operation.text_patch is not None
    ] == [
        "aplikacji sądowej lub prokuratorskiej",
        "egzaminu sędziowskiego lub prokuratorskiego",
    ]


def test_content_wrap_sequence_lowers_nested_renumber_and_insert() -> None:
    parsed = parse_poland_amendment_clause(
        'w § 8 dotychczasową treść oznacza się jako ust. 1 i dodaje się ust. 2 '
        'w brzmieniu: „2. Nowy obowiązek.”',
        source_work_id="DU/2012/673-wrap",
        target_work_id="DU/2011/1",
    )
    assert parsed.instruction is not None
    lowered = lower_poland_instruction(
        parsed.instruction,
        PLLoweringContext(
            source_work_id="DU/2012/673-wrap",
            target_work_id="DU/2011/1",
        ),
        sequence=2,
    )

    assert lowered.disposition is PLLoweringDisposition.LOWERED
    assert [operation.action for operation in lowered.operations] == [
        StructuralAction.RENUMBER,
        StructuralAction.INSERT,
    ]
    assert lowered.operations[0].witness_rule_id == "POLAND.AST.RENUMBER_CONTENT_TO_CHILD"
    assert lowered.operations[0].destination is not None
    assert lowered.operations[0].destination.path == (
        ("section", "8"),
        ("subsection", "1"),
    )
    assert lowered.operations[1].target.path == (
        ("section", "8"),
        ("subsection", "2"),
    )
    assert lowered.operations[1].anchor is None


def test_section_content_wrap_sequence_lowers_nested_section_children() -> None:
    parsed = parse_poland_amendment_clause(
        'w art. 7 dotychczasową treść oznacza się jako § 1 i dodaje się § 2 '
        'w brzmieniu: „§ 2. Nowa treść.”',
        source_work_id="DU/1960/70-section-wrap-lower",
        target_work_id="DU/1939/476",
    )
    assert parsed.instruction is not None
    lowered = lower_poland_instruction(
        parsed.instruction,
        PLLoweringContext(
            source_work_id="DU/1960/70-section-wrap-lower",
            target_work_id="DU/1939/476",
        ),
        sequence=2,
    )

    assert lowered.disposition is PLLoweringDisposition.LOWERED
    assert [operation.action for operation in lowered.operations] == [
        StructuralAction.RENUMBER,
        StructuralAction.INSERT,
    ]
    assert lowered.operations[0].destination is not None
    assert lowered.operations[0].destination.path == (
        ("section", "7"),
        ("section", "1"),
    )
    assert lowered.operations[1].target.path == (
        ("section", "7"),
        ("section", "2"),
    )


def test_existing_unit_renumber_lowers_nested_parent_path() -> None:
    parsed = parse_poland_amendment_clause(
        "w art. 5 dotychczasowy ust. 2 oznacza się jako ust. 3",
        source_work_id="DU/2013/1326-lower",
        target_work_id="DU/2012/123",
    )
    assert parsed.instruction is not None
    lowered = lower_poland_instruction(
        parsed.instruction,
        PLLoweringContext(
            source_work_id="DU/2013/1326-lower",
            target_work_id="DU/2012/123",
        ),
        sequence=0,
    )

    assert lowered.disposition is PLLoweringDisposition.LOWERED
    assert lowered.operation is not None
    assert lowered.operation.target.path == (("section", "5"), ("subsection", "2"))
    assert lowered.operation.destination is not None
    assert lowered.operation.destination.path == (("section", "5"), ("subsection", "3"))


def test_text_delete_list_lowers_to_grouped_typed_patches() -> None:
    parsed = parse_poland_amendment_clause(
        'w art. 5 skreśla się wyrazy „stary” oraz „drugi”.',
        source_work_id="DU/1998/1-delete-list",
        target_work_id="DU/2000/2",
    )
    assert parsed.instruction is not None
    lowered = lower_poland_instruction(
        parsed.instruction,
        PLLoweringContext(source_work_id="DU/1998/1-delete-list", target_work_id="DU/2000/2"),
        sequence=3,
    )
    assert lowered.disposition is PLLoweringDisposition.LOWERED
    assert lowered.operation is None
    assert len(lowered.operations) == 2
    assert [operation.sequence for operation in lowered.operations] == [3, 4]
    assert [operation.text_patch.selector.match_text for operation in lowered.operations if operation.text_patch] == [
        "stary",
        "drugi",
    ]
    assert {operation.group_id for operation in lowered.operations} == {
        parsed.instruction.instruction_id
    }


def test_repeal_list_lowers_each_source_target_in_order() -> None:
    parsed = parse_poland_amendment_clause(
        "5) uchyla się art. 136 i art. 137;",
        source_work_id="DU/2015/1928-repeal-list",
        target_work_id="DU/2015/1064",
    )
    assert parsed.instruction is not None
    lowered = lower_poland_instruction(
        parsed.instruction,
        PLLoweringContext(
            source_work_id="DU/2015/1928-repeal-list",
            target_work_id="DU/2015/1064",
        ),
        sequence=7,
    )
    assert lowered.disposition is PLLoweringDisposition.LOWERED
    assert len(lowered.operations) == 2
    assert [operation.action for operation in lowered.operations] == [
        StructuralAction.REPEAL,
        StructuralAction.REPEAL,
    ]
    assert [operation.sequence for operation in lowered.operations] == [7, 8]
    assert [operation.target.path for operation in lowered.operations] == [
        (("section", "136"),),
        (("section", "137"),),
    ]
    assert {operation.group_id for operation in lowered.operations} == {
        parsed.instruction.instruction_id
    }


def test_pre_marker_repeal_list_lowers_each_source_target_in_order() -> None:
    parsed = parse_poland_amendment_clause(
        "art. 219 i art. 225 skreśla się;",
        source_work_id="DU/1985/167-pre-marker-repeal-lowering",
        target_work_id="DU/1982/113",
    )
    assert parsed.instruction is not None
    lowered = lower_poland_instruction(
        parsed.instruction,
        PLLoweringContext(
            source_work_id="DU/1985/167-pre-marker-repeal-lowering",
            target_work_id="DU/1982/113",
        ),
        sequence=2,
    )
    assert lowered.disposition is PLLoweringDisposition.LOWERED
    assert len(lowered.operations) == 2
    assert [operation.action for operation in lowered.operations] == [
        StructuralAction.REPEAL,
        StructuralAction.REPEAL,
    ]
    assert [operation.sequence for operation in lowered.operations] == [2, 3]
    assert [operation.target.path for operation in lowered.operations] == [
        (("section", "219"),),
        (("section", "225"),),
    ]


def test_plural_section_repeal_list_lowers_nested_targets_in_order() -> None:
    parsed = parse_poland_amendment_clause(
        "w art. 13 §§ 2, 3 i 4 skreśla się;",
        source_work_id="DU/1950/46-plural-section-repeal-lowering",
        target_work_id="DU/1948/90",
    )
    assert parsed.instruction is not None
    lowered = lower_poland_instruction(
        parsed.instruction,
        PLLoweringContext(
            source_work_id="DU/1950/46-plural-section-repeal-lowering",
            target_work_id="DU/1948/90",
        ),
        sequence=1,
    )
    assert lowered.disposition is PLLoweringDisposition.LOWERED
    assert len(lowered.operations) == 3
    assert [operation.sequence for operation in lowered.operations] == [1, 2, 3]
    assert [operation.target.path for operation in lowered.operations] == [
        (("section", "13"), ("section", "2")),
        (("section", "13"), ("section", "3")),
        (("section", "13"), ("section", "4")),
    ]


def test_missing_payload_cannot_be_lowered() -> None:
    instruction = parse_poland_amendment_clause(
        "Art. 5 otrzymuje brzmienie:",
        source_work_id="DU/2025/12",
        target_work_id="DU/2000/2",
    )
    assert instruction.instruction is None
    assert instruction.residual is not None


def test_exact_target_resolution_does_not_broaden_scope() -> None:
    target = PLTargetRef(kind=PLTargetKind.ARTICLE, label="5")
    address = poland_target_address(target)
    assert address.path == (("section", "5"),)
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="4", text="four"),),
    )
    result = resolve_poland_target(body, target)
    assert result.disposition is PLTargetDisposition.ABSENT
    assert result.node is None
    assert result.replay_authorized is False


def test_unique_live_context_binds_an_explicit_target_without_raw_fallback() -> None:
    state = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="I",
                children=(
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="44",
                        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="old"),),
                    ),
                ),
            ),
        ),
    )
    operation = LegalOperation(
        op_id="DU/2011/676:target",
        sequence=0,
        action=StructuralAction.REPEAL,
        target=poland_target_address(
            PLTargetRef(
                kind=PLTargetKind.PARAGRAPH,
                label="1",
                parent=PLTargetRef(kind=PLTargetKind.SECTION, label="44"),
            )
        ),
    )

    result = bind_poland_operation_targets(state, (operation,))

    assert result.operations[0].target.path == (
        ("chapter", "I"),
        ("section", "44"),
        ("subsection", "1"),
    )
    recovered = [
        finding
        for finding in result.findings
        if finding.component.value == "target"
        and finding.disposition is PLTargetBindingDisposition.RECOVERED
    ]
    assert len(recovered) == 1
    assert recovered[0].rule_id == "POLAND.TARGET.LIVE_UNIQUE_CONTEXT"
    assert recovered[0].replay_authorized is False


def test_position_binds_only_its_exact_appendix_and_preserves_the_body() -> None:
    body_position = IRNode(kind=IRNodeKind.SUBSECTION, label="13", text="13. In the body")
    annex = IRNode(
        kind=IRNodeKind.APPENDIX,
        label="załącznik",
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="13", text="13. In the appendix"),),
    )
    state = IRNode(
        kind=IRNodeKind.BODY,
        children=(body_position, annex),
    )
    operation = LegalOperation(
        op_id="DU/2013/590:position-part",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("subsection", "13a"),)),
        anchor=LegalAddress(path=(("appendix", "załącznik"), ("subsection", "13"))),
        payload=IRNode(kind=IRNodeKind.SUBSECTION, label="13a", text="13a. new"),
        witness_rule_id="POLAND.AST.INSERT_POSITION",
    )

    result = bind_poland_operation_targets(state, (operation,))

    assert not result.residuals
    assert result.operations[0].anchor is not None
    assert result.operations[0].anchor == operation.anchor
    assert any(
        finding.rule_id == "POLAND.TARGET.EXACT_RESOLUTION"
        and finding.component.value == "anchor"
        for finding in result.findings
    )
    assert dry_run_poland_operations(state, result.operations).would_apply_count == 1
    replay = replay_poland_operations(state, result.operations, strict=True)
    assert not replay.residuals
    assert replay.state.children[0] is body_position
    assert [node.label for node in replay.state.children[1].children] == ["13", "13a"]

    later = replace(
        operation, op_id="DU/2013/590:later-instance",
        anchor=LegalAddress(path=(("appendix", "załącznik"), ("subsection", "13a"))),
        target=LegalAddress(path=(("subsection", "13b"),)),
        payload=IRNode(kind=IRNodeKind.SUBSECTION, label="13b", text="13b. later"),
    )
    later_binding = bind_poland_operation_targets(replay.state, (later,))
    later_replay = replay_poland_operations(replay.state, later_binding.operations, strict=True)
    assert not later_binding.residuals and not later_replay.residuals
    assert later_replay.state.children[1].children[-1].label == "13b"

    for appendices in (
        (replace(annex, children=annex.children * 2),),
        (replace(annex, children=()), annex),
    ):
        colliding = replace(state, children=(body_position, *appendices))
        refused = bind_poland_operation_targets(colliding, (operation,))
        assert any(finding.disposition is PLTargetBindingDisposition.AMBIGUOUS for finding in refused.residuals)
        assert dry_run_poland_operations(colliding, refused.operations).would_apply_count == 0
        unchanged = replay_poland_operations(colliding, refused.operations, strict=True)
        assert unchanged.state is colliding and not unchanged.steps[0].result.applied
        assert unchanged.residuals[0].rule_id == "POLAND.TARGET.APPENDIX_PATH_AMBIGUOUS"


def test_position_part_context_requires_typed_position_witness() -> None:
    state = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(kind=IRNodeKind.SECTION, label="1", text="§ 1."),
            IRNode(kind=IRNodeKind.APPENDIX, label="załącznik", children=(
                IRNode(kind=IRNodeKind.SUBSECTION, label="13", text="13. old"),
            )),
        ),
    )
    operation = LegalOperation(
        op_id="DU/2013/590:position-part-negative",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("subsection", "13a"),)),
        anchor=LegalAddress(path=(("appendix", "załącznik"), ("subsection", "13"))),
        payload=IRNode(kind=IRNodeKind.SUBSECTION, label="13a", text="13a. new"),
        witness_rule_id="POLAND.AST.INSERT_UNIT",
    )

    result = bind_poland_operation_targets(state, (operation,))

    assert result.residuals
    assert result.residuals[0].rule_id == "POLAND.TARGET.ADDRESS_SCOPE_UNSERVED"
    assert replay_poland_operations(state, result.operations, strict=True).state is state


@pytest.mark.parametrize("component", ["target", "anchor", "destination"])
@pytest.mark.parametrize("discriminator", [{"root": "supplements"}, {"ordinals": ((0, 2),)}, {"special": FacetKind.HEADING}])
def test_body_only_binding_and_strict_replay_reject_unserved_address_components(component, discriminator) -> None:
    state = IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="preserve"),))
    source = LegalAddress(path=(("section", "1"),))
    destination = LegalAddress(path=(("section", "2"),))
    operation = LegalOperation(
        op_id="DU/2013/590:unserved-frame", sequence=0,
        action=StructuralAction.INSERT if component == "anchor" else StructuralAction.RENUMBER,
        target=destination if component == "anchor" else source,
        anchor=source if component == "anchor" else None,
        destination=None if component == "anchor" else destination,
        payload=IRNode(kind=IRNodeKind.SECTION, label="2", text="inserted") if component == "anchor" else None,
    )
    address = replace(getattr(operation, component), **discriminator)
    operation = replace(operation, **{component: address})

    binding = bind_poland_operation_targets(state, (operation,))
    residual, = binding.residuals
    assert residual.original == address and residual.component.value == component and residual.selected is None
    assert dry_run_poland_operations(state, binding.operations).would_apply_count == 0
    replay = replay_poland_operations(state, binding.operations, strict=True)
    assert replay.state is state
    assert not replay.steps[0].result.applied
    assert replay.residuals[0].rule_id == "POLAND.TARGET.ADDRESS_SCOPE_UNSERVED"


def test_named_root_frame_with_absent_descendant_prevents_suffix_rebinding() -> None:
    state = IRNode(kind=IRNodeKind.BODY, children=(
        IRNode(kind=IRNodeKind.SECTION, label="1", text="declared body frame"),
        IRNode(kind=IRNodeKind.CHAPTER, label="II", children=(
            IRNode(kind=IRNodeKind.SECTION, label="1", children=(
                IRNode(kind=IRNodeKind.SUBSECTION, label="13", text="keep here"),
            )),
        )),
    ))
    operation = LegalOperation(
        op_id="DU/2013/590:section-frame", sequence=0, action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("section", "1"), ("subsection", "13"))),
    )

    result = bind_poland_operation_targets(state, (operation,))
    assert result.residuals[0].rule_id == "POLAND.TARGET.EXACT_ABSENT"
    replay = replay_poland_operations(state, result.operations, strict=True)
    assert replay.state is state and not replay.steps[0].result.applied


def test_ambiguous_live_context_remains_a_typed_binding_residual() -> None:
    state = IRNode(
        kind=IRNodeKind.BODY,
        children=tuple(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label=chapter,
                children=(
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="44",
                        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1"),),
                    ),
                ),
            )
            for chapter in ("I", "II")
        ),
    )
    operation = LegalOperation(
        op_id="DU/2011/676:ambiguous",
        sequence=0,
        action=StructuralAction.REPEAL,
        target=poland_target_address(
            PLTargetRef(
                kind=PLTargetKind.PARAGRAPH,
                label="1",
                parent=PLTargetRef(kind=PLTargetKind.SECTION, label="44"),
            )
        ),
    )

    result = bind_poland_operation_targets(state, (operation,))

    assert result.operations[0].target == operation.target
    assert len(result.residuals) == 1
    assert result.residuals[0].rule_id == "POLAND.TARGET.LIVE_CONTEXT_AMBIGUOUS"
    assert len(result.residuals[0].candidates) == 2


def test_program_lowering_conserves_parser_residual() -> None:
    program = parse_poland_amendment_program(
        (
            PLSourceClause(
                source_work_id="DU/2025/13",
                target_work_id="DU/2000/2",
                text="Art. 1 otrzymuje brzmienie: Art. 1. A.",
            ),
            PLSourceClause(
                source_work_id="DU/2025/13",
                target_work_id="DU/2000/2",
                text="zmienia się zależnie od komunikatu.",
            ),
        ),
        source_work_id="DU/2025/13",
        target_work_id="DU/2000/2",
    )
    lowered = lower_poland_program(
        program,
        PLLoweringContext(source_work_id="DU/2025/13", target_work_id="DU/2000/2"),
    )
    assert len(lowered.operations) == 1
    assert len(lowered.residuals) == 1
    assert lowered.operations[0].action is StructuralAction.REPLACE


def test_enumerated_range_lowers_to_ordered_grouped_operations() -> None:
    parsed = parse_poland_amendment_clause(
        "w art. 5 pkt 1–3 otrzymują brzmienie: 1) A; 2) B; 3) C.",
        source_work_id="DU/2025/14-range",
        target_work_id="DU/2000/2",
    )
    assert parsed.instruction is not None
    context = PLLoweringContext(
        source_work_id="DU/2025/14-range",
        target_work_id="DU/2000/2",
        source_artifact_id="DU/2025/14-range/original",
        source_bytes=parsed.source_text.encode("utf-8"),
    )
    lowered = lower_poland_instruction(parsed.instruction, context, sequence=4)

    assert lowered.disposition is PLLoweringDisposition.LOWERED
    assert lowered.operation is None
    assert len(lowered.operations) == 3
    assert [operation.sequence for operation in lowered.operations] == [4, 5, 6]
    assert [operation.target.path for operation in lowered.operations] == [
        (("section", "5"), ("item", "1")),
        (("section", "5"), ("item", "2")),
        (("section", "5"), ("item", "3")),
    ]
    assert {operation.group_id for operation in lowered.operations} == {
        parsed.instruction.instruction_id
    }
    assert [operation.payload.text for operation in lowered.operations if operation.payload is not None] == [
        "1) A;",
        "2) B;",
        "3) C.",
    ]


def test_numeric_repeal_range_lowers_to_exact_repeal_members() -> None:
    parsed = parse_poland_amendment_clause(
        "art. 73-76 skreśla się;",
        source_work_id="DU/1960/70-repeal-range-lowering",
        target_work_id="DU/1939/476",
    )
    assert parsed.instruction is not None
    lowered = lower_poland_instruction(
        parsed.instruction,
        PLLoweringContext(
            source_work_id="DU/1960/70-repeal-range-lowering",
            target_work_id="DU/1939/476",
        ),
        sequence=2,
    )

    assert lowered.disposition is PLLoweringDisposition.LOWERED
    assert [operation.sequence for operation in lowered.operations] == [2, 3, 4, 5]
    assert [operation.target.path for operation in lowered.operations] == [
        (("section", "73"),),
        (("section", "74"),),
        (("section", "75"),),
        (("section", "76"),),
    ]


def test_compound_lowering_preserves_partial_member_residuals() -> None:
    parsed = parse_poland_amendment_clause(
        "pkt 1–2 otrzymują brzmienie: 1) A; 2) B.",
        source_work_id="DU/2025/15-range-partial",
        target_work_id="DU/2000/2",
    )
    assert parsed.instruction is not None
    malformed_member = replace(
        parsed.instruction.members[1],
        payload=PLTextPayload(text=""),
        source_text="2)",
    )
    malformed = replace(
        parsed.instruction,
        members=(parsed.instruction.members[0], malformed_member),
    )

    lowered = lower_poland_instruction(
        malformed,
        PLLoweringContext(
            source_work_id="DU/2025/15-range-partial",
            target_work_id="DU/2000/2",
        ),
        sequence=0,
    )

    assert lowered.disposition is PLLoweringDisposition.PARTIAL
    assert len(lowered.operations) == 1
    assert len(lowered.residuals) == 1
    assert lowered.residuals[0].rule_id == "POLAND.LOWER.PAYLOAD_RESIDUAL"
