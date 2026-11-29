"""Synthetic and source-shaped gates for the Polish amendment AST parser."""

import pytest

from lawvm.poland.amendment_ast import (
    PLInstructionKind,
    PLParserDisposition,
    PLSourceClause,
    PLTargetRef,
    PLTargetKind,
)
from lawvm.poland.amendment_parser import (
    PLDeclaredScopeParseError,
    parse_poland_amendment_clause,
    parse_poland_declared_scope,
    parse_poland_amendment_program,
)

def test_replace_article_is_typed_and_payload_owned() -> None:
    result = parse_poland_amendment_clause(
        "Art. 5 otrzymuje brzmienie: Art. 5. Nowa treść.",
        source_work_id="DU/2025/1",
        target_work_id="DU/2000/2",
    )
    assert result.disposition is PLParserDisposition.PARSED
    assert result.instruction is not None
    assert result.instruction.kind is PLInstructionKind.REPLACE_UNIT
    assert result.instruction.target is not None
    assert result.instruction.target.kind is PLTargetKind.ARTICLE
    assert result.instruction.target.label == "5"
    assert result.instruction.payload is not None
    assert result.instruction.payload.text == "Art. 5. Nowa treść."


def test_replace_unit_accepts_witnessed_semicolon_quoted_payload() -> None:
    result = parse_poland_amendment_clause(
        "1) art. 18 ust. 1 otrzymuje brzmienie; „ 1. Paszporty zwyczajne "
        "podlegają opłacie skarbowej. ” ,",
        source_work_id="DU/1958/1",
        target_work_id="DU/1951/454",
    )

    assert result.disposition is PLParserDisposition.PARSED
    assert result.instruction is not None
    assert result.instruction.kind is PLInstructionKind.REPLACE_UNIT
    assert result.instruction.target is not None
    assert [component.label for component in result.instruction.target.chain()] == [
        "18",
        "1",
    ]
    assert result.instruction.payload is not None
    assert result.instruction.payload.text == " 1. Paszporty zwyczajne podlegają opłacie skarbowej. "


def test_replace_unit_semicolon_without_quoted_payload_stays_residual() -> None:
    result = parse_poland_amendment_clause(
        "Art. 5 otrzymuje brzmienie; nowa treść.",
        source_work_id="DU/2025/replace-semicolon-residual",
        target_work_id="DU/2000/2",
    )

    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.REPLACE_UNIT_INCOMPLETE"


def test_target_scanner_drops_terminal_punctuation_from_label() -> None:
    result = parse_poland_amendment_clause(
        "Art. 5. otrzymuje brzmienie: Art. 5. Nowa treść.",
        source_work_id="DU/2025/1a",
        target_work_id="DU/2000/2",
    )
    assert result.instruction is not None
    assert result.instruction.target is not None
    assert result.instruction.target.label == "5"


def test_nested_insert_preserves_parent_and_inserted_target() -> None:
    result = parse_poland_amendment_clause(
        "po art. 5 dodaje się art. 5a w brzmieniu: Art. 5a. Przepis.",
        source_work_id="DU/2025/2",
        target_work_id="DU/2000/2",
    )
    assert result.instruction is not None
    instruction = result.instruction
    assert instruction.kind is PLInstructionKind.INSERT_UNIT
    assert instruction.anchor is not None
    assert instruction.anchor.kind is PLTargetKind.ARTICLE
    assert instruction.anchor.label == "5"
    assert instruction.target is not None
    assert instruction.target.kind is PLTargetKind.ARTICLE
    assert instruction.target.label == "5a"
    # ``po art. 5`` is a preceding-sibling anchor, not a containing parent.
    assert instruction.target.parent is None


def test_repeal_and_exact_text_operations_are_distinct_families() -> None:
    repeal = parse_poland_amendment_clause(
        "uchyla się art. 5.",
        source_work_id="DU/2025/3",
        target_work_id="DU/2000/2",
    )
    assert repeal.instruction is not None
    assert repeal.instruction.kind is PLInstructionKind.REPEAL_UNIT

    replacement = parse_poland_amendment_clause(
        'w art. 5 wyrazy „stary” zastępuje się wyrazami „nowy”.',
        source_work_id="DU/2025/3",
        target_work_id="DU/2000/2",
    )
    assert replacement.instruction is not None
    assert replacement.instruction.kind is PLInstructionKind.REPLACE_TEXT
    assert replacement.instruction.old_text is not None
    assert replacement.instruction.old_text.text == "stary"
    assert replacement.instruction.new_text is not None
    assert replacement.instruction.new_text.text == "nowy"


def test_chapter_word_is_a_typed_target_marker() -> None:
    result = parse_poland_amendment_clause(
        "uchyla się rozdział 10;",
        source_work_id="DU/2015/2217",
        target_work_id="DU/2015/1064",
    )
    assert result.instruction is not None
    assert result.instruction.target is not None
    assert result.instruction.target.kind is PLTargetKind.CHAPTER
    assert result.instruction.target.label == "10"


def test_exact_word_replacement_accepts_instrumental_singular_witness() -> None:
    result = parse_poland_amendment_clause(
        '1) w art. 3 wyrazy „Poseł, senator i osoba” zastępuje się wyrazem „Osoba” ;',
        source_work_id="DU/1996/350",
        target_work_id="DU/1980/1",
    )

    assert result.disposition is PLParserDisposition.PARSED
    assert result.instruction is not None
    assert result.instruction.rule_id == "POLAND.AST.TEXT_REPLACE_EXACT_WORDS"
    assert result.instruction.target is not None
    assert result.instruction.target.label == "3"
    assert result.instruction.old_text is not None
    assert result.instruction.old_text.text == "Poseł, senator i osoba"
    assert result.instruction.new_text is not None
    assert result.instruction.new_text.text == "Osoba"


def test_exact_word_delete_list_is_typed_and_cardinality_preserving() -> None:
    result = parse_poland_amendment_clause(
        'a) w § 1 skreśla się wyrazy „leczniczych” oraz „lecznicze”,',
        source_work_id="DU/1998/1-delete-list",
        target_work_id="DU/1980/1",
    )

    assert result.disposition is PLParserDisposition.PARSED
    assert result.instruction is not None
    instruction = result.instruction
    assert instruction.kind is PLInstructionKind.DELETE_TEXT
    assert instruction.rule_id == "POLAND.AST.TEXT_DELETE_EXACT_WORDS_LIST"
    assert [edit.old_text.text for edit in instruction.text_edits] == [
        "leczniczych",
        "lecznicze",
    ]
    assert instruction.old_text is None
    assert instruction.new_text is None
    assert instruction.to_jsonable()["replay_authorized"] is False


def test_real_du_1997_152_delete_list_witness_parses() -> None:
    """The archived DU/1997/152 clause is a complete two-word deletion list."""

    result = parse_poland_amendment_clause(
        'w § 1 skreśla się wyrazy „leczniczych” oraz „lecznicze”,',
        source_work_id="DU/1997/152",
        target_work_id="DU/1996/350",
    )
    assert result.instruction is not None
    assert result.instruction.rule_id == "POLAND.AST.TEXT_DELETE_EXACT_WORDS_LIST"
    assert [edit.old_text.text for edit in result.instruction.text_edits] == [
        "leczniczych",
        "lecznicze",
    ]


def test_exact_word_delete_accepts_uchyla_sie_lexical_variant() -> None:
    result = parse_poland_amendment_clause(
        'w art. 5 uchyla się wyrazy „stary”.',
        source_work_id="DU/2012/1389-uchyla",
        target_work_id="DU/2000/1",
    )

    assert result.disposition is PLParserDisposition.PARSED
    assert result.instruction is not None
    assert result.instruction.kind is PLInstructionKind.DELETE_TEXT
    assert result.instruction.rule_id == "POLAND.AST.TEXT_DELETE_EXACT_WORDS"
    assert result.instruction.target is not None
    assert result.instruction.target.label == "5"
    assert result.instruction.old_text is not None
    assert result.instruction.old_text.text == "stary"


def test_exact_word_delete_accepts_source_attested_koncowe_variant() -> None:
    result = parse_poland_amendment_clause(
        'w art. 3 ust. 3 skreśla się końcowe wyrazy: „stary”.',
        source_work_id="DU/1962/158",
        target_work_id="DU/1959/167",
    )

    assert result.disposition is PLParserDisposition.PARSED
    assert result.instruction is not None
    assert result.instruction.rule_id == "POLAND.AST.TEXT_DELETE_EXACT_WORDS"
    assert result.instruction.target is not None
    assert result.instruction.target.label == "3"
    assert result.instruction.old_text is not None
    assert result.instruction.old_text.text == "stary"


def test_exact_word_delete_accepts_operand_before_marker() -> None:
    result = parse_poland_amendment_clause(
        'w art. 5 w ust. 1 wyrazy: „stary” skreśla się.',
        source_work_id="DU/1982/113-prefix",
        target_work_id="DU/1965/102",
    )

    assert result.disposition is PLParserDisposition.PARSED
    assert result.instruction is not None
    instruction = result.instruction
    assert instruction.kind is PLInstructionKind.DELETE_TEXT
    assert instruction.rule_id == "POLAND.AST.TEXT_DELETE_EXACT_WORDS_PREFIX"
    assert instruction.target is not None
    assert [component.label for component in instruction.target.chain()] == ["5", "1"]
    assert instruction.old_text is not None
    assert instruction.old_text.text == "stary"


def test_real_du_1982_113_delete_prefix_witness_skips_source_heading() -> None:
    result = parse_poland_amendment_clause(
        'Art. 215. W ustawie w art. 54 w ust. 1 wyrazy: '
        '„oraz przepisy wykonawcze” skreśla się.',
        source_work_id="DU/1982/113",
        target_work_id="DU/1965/102",
        source_article="215",
    )

    assert result.instruction is not None
    instruction = result.instruction
    assert instruction.rule_id == "POLAND.AST.TEXT_DELETE_EXACT_WORDS_PREFIX"
    assert instruction.target is not None
    assert [component.label for component in instruction.target.chain()] == ["54", "1"]
    assert instruction.old_text is not None
    assert instruction.old_text.text == "oraz przepisy wykonawcze"


def test_operand_before_marker_compound_is_conserved_as_residual() -> None:
    result = parse_poland_amendment_clause(
        'w art. 5 wyrazy: „stary” oraz „drugi” skreśla się.',
        source_work_id="DU/1982/113-prefix-compound",
        target_work_id="DU/1965/102",
    )

    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.TEXT_DELETE_PREFIX_COMPOUND_UNADMITTED"
    assert "stary" in result.residual.source_text


@pytest.mark.parametrize(
    ("clause", "source_work_id", "target_chain", "old_text"),
    (
        (
            'w art. 847 skreśla się zdanie: „Od postanowienia sądu drugiej '
            'instancji nie ma środka odwoławczego.”',
            "DU/1950/349",
            ("847",),
            "Od postanowienia sądu drugiej instancji nie ma środka odwoławczego.",
        ),
        (
            'w § 2 pkt 2 skreśla się słowa „alimenty lub” ,',
            "DU/1975/91",
            ("2", "2"),
            "alimenty lub",
        ),
        (
            'w art. 6 ust. 1 skreśla się cyfrę „1” ,',
            "DU/1956/199",
            ("6", "1"),
            "1",
        ),
    ),
)
def test_source_attested_text_delete_nouns_are_typed(
    clause: str,
    source_work_id: str,
    target_chain: tuple[str, ...],
    old_text: str,
) -> None:
    """Exact quoted sentence/word/digit deletion stays a text edit."""

    result = parse_poland_amendment_clause(
        clause,
        source_work_id=source_work_id,
        target_work_id="DU/1980/1",
    )

    assert result.disposition is PLParserDisposition.PARSED
    assert result.instruction is not None
    instruction = result.instruction
    assert instruction.kind is PLInstructionKind.DELETE_TEXT
    assert instruction.rule_id == "POLAND.AST.TEXT_DELETE_EXACT_WORDS"
    assert instruction.target is not None
    assert [component.label for component in instruction.target.chain()] == list(
        target_chain
    )
    assert instruction.old_text is not None
    assert instruction.old_text.text == old_text


def test_sentence_delete_does_not_steal_a_later_replacement_payload() -> None:
    result = parse_poland_amendment_clause(
        '4) w art. 47: a) w ust. 14 uchyla się zdanie czwarte, '
        'b) ust. 15 otrzymuje brzmienie: „15. Nowa treść.” ;',
        source_work_id="DU/2012/95",
        target_work_id="DU/2000/1",
    )

    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.TEXT_DELETE_PAYLOAD_NOT_ADJACENT"
    assert "zdanie czwarte" in result.residual.source_text


def test_unquoted_sentence_delete_does_not_fall_back_to_structural_repeal() -> None:
    result = parse_poland_amendment_clause(
        "w art. 9 ust. 2 skreśla się zdanie drugie",
        source_work_id="DU/1950/349-unquoted-sentence",
        target_work_id="DU/1980/1",
    )

    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.TEXT_DELETE_PAYLOAD_MISSING"


def test_operand_before_marker_same_level_target_list_is_not_collapsed() -> None:
    result = parse_poland_amendment_clause(
        'w art. 43 w ust. 1 i ust. 2 wyrazy „x” skreśla się.',
        source_work_id="DU/1982/113-prefix-target-list",
        target_work_id="DU/1965/102",
    )

    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.TEXT_DELETE_PREFIX_TARGET_AMBIGUOUS"


def test_koncowe_sentence_is_not_admitted_as_word_deletion() -> None:
    result = parse_poland_amendment_clause(
        'w art. 3 ust. 3 skreśla się końcowe zdanie: „stary”.',
        source_work_id="DU/1962/158-negative",
        target_work_id="DU/1959/167",
    )

    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.FAMILY_NOT_ADMITTED"


def test_real_du_2012_1389_uchyla_words_witness_preserves_missing_scope() -> None:
    """The archived table row has an exact delete payload but no target chapeau."""

    result = parse_poland_amendment_clause(
        '1) w części dotyczącej powiatu wałbrzyskiego gmin miejskich '
        'uchyla się wyrazy „Wałbrzych 022109 1”;',
        source_work_id="DU/2012/1389",
        target_work_id="DU/2000/1",
    )

    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.TEXT_DELETE_TARGET_MISSING"
    assert "Wałbrzych 022109 1" in result.residual.source_text


def test_exact_punctuation_replacement_is_typed() -> None:
    result = parse_poland_amendment_clause(
        "w art. 5 w ust. 2 kropkę zastępuje się średnikiem;",
        source_work_id="DU/1998/1-punctuation",
        target_work_id="DU/1980/1",
    )

    assert result.disposition is PLParserDisposition.PARSED
    assert result.instruction is not None
    instruction = result.instruction
    assert instruction.kind is PLInstructionKind.REPLACE_TEXT
    assert instruction.rule_id == "POLAND.AST.TEXT_REPLACE_PUNCTUATION"
    assert instruction.target is not None
    assert [part.label for part in instruction.target.chain()] == ["5", "2"]
    assert instruction.old_text is not None
    assert instruction.old_text.text == "."
    assert instruction.new_text is not None
    assert instruction.new_text.text == ";"


def test_real_du_2012_1546_punctuation_witness_parses() -> None:
    result = parse_poland_amendment_clause(
        "1) w pkt 2 średnik zastępuje się kropką;",
        source_work_id="DU/2012/1546",
        target_work_id="DU/2011/1",
    )

    assert result.instruction is not None
    assert result.instruction.rule_id == "POLAND.AST.TEXT_REPLACE_PUNCTUATION"
    assert result.instruction.old_text is not None
    assert result.instruction.old_text.text == ";"
    assert result.instruction.new_text is not None
    assert result.instruction.new_text.text == "."


def test_punctuation_replacement_with_following_insert_is_typed_sequence() -> None:
    result = parse_poland_amendment_clause(
        'w art. 5 w pkt 2 kropkę zastępuje się średnikiem i dodaje się pkt 3 '
        'w brzmieniu: „3) nowy”.',
        source_work_id="DU/1998/1-punctuation-negative",
        target_work_id="DU/1980/1",
    )

    assert result.instruction is not None
    instruction = result.instruction
    assert instruction.kind is PLInstructionKind.COMPOUND_SEQUENCE
    assert instruction.rule_id == "POLAND.AST.COMPOUND_PUNCTUATION_INSERT"
    assert len(instruction.compound_operations) == 2
    punctuation, insertion = instruction.compound_operations
    assert punctuation.kind is PLInstructionKind.REPLACE_TEXT
    assert punctuation.old_text is not None
    assert punctuation.old_text.text == "."
    assert punctuation.new_text is not None
    assert punctuation.new_text.text == ";"
    assert insertion.kind is PLInstructionKind.INSERT_UNIT
    assert insertion.target.label == "3"
    assert insertion.anchor is not None
    assert insertion.anchor.label == "2"
    assert instruction.to_jsonable()["replay_authorized"] is False


def test_punctuation_insert_real_du_2013_1451_witness_is_source_ordered() -> None:
    result = parse_poland_amendment_clause(
        '1) w § 1 w pkt 7 kropkę zastępuje się średnikiem i dodaje się pkt 8 '
        'w brzmieniu: „ 8) Gdynia-Kosakowo. ” ;',
        source_work_id="DU/2013/1451",
        target_work_id="DU/2012/1474",
    )

    assert result.instruction is not None
    steps = result.instruction.compound_operations
    assert [step.kind for step in steps] == [
        PLInstructionKind.REPLACE_TEXT,
        PLInstructionKind.INSERT_UNIT,
    ]
    assert [step.target.label for step in steps] == ["7", "8"]


def test_punctuation_replacement_then_same_target_words_is_typed_sequence() -> None:
    result = parse_poland_amendment_clause(
        'w art. 83 pkt 2 kropkę zastępuje się przecinkiem i dodaje się słowa '
        '„jeśli byli zatrudnieni po zawieszeniu tej wypłaty.” ;',
        source_work_id="DU/1960/70-punctuation-text",
        target_work_id="DU/1939/476",
    )

    assert result.disposition is PLParserDisposition.PARSED
    assert result.instruction is not None
    instruction = result.instruction
    assert instruction.rule_id == "POLAND.AST.COMPOUND_PUNCTUATION_TEXT_INSERT"
    punctuation, insertion = instruction.compound_operations
    assert punctuation.rule_id == "POLAND.AST.TEXT_REPLACE_PUNCTUATION"
    assert insertion.rule_id == "POLAND.AST.TEXT_INSERT_AFTER_PUNCTUATION"
    assert insertion.target == punctuation.target
    assert insertion.old_text is None
    assert insertion.new_text is not None
    assert insertion.new_text.text == "jeśli byli zatrudnieni po zawieszeniu tej wypłaty."


def test_punctuation_text_insert_mixed_tail_stays_residual() -> None:
    result = parse_poland_amendment_clause(
        'w art. 83 pkt 2 kropkę zastępuje się przecinkiem i dodaje się słowa '
        '„nowe”; 3) kolejna zmiana',
        source_work_id="DU/1960/70-punctuation-text-mixed",
        target_work_id="DU/1939/476",
    )

    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.COMPOUND_PUNCTUATION_INSERT_INVALID"


def test_punctuation_insert_real_du_2012_1020_inflected_comma_witness_is_typed() -> None:
    result = parse_poland_amendment_clause(
        'b) w pkt 3 kropkę zastępuje się przecinkiem i dodaje się pkt 4 '
        'w brzmieniu: „ 4) użytkownik - funkcjonariusza uprawnionego do '
        'posłużenia się dokumentem. ” ;',
        source_work_id="DU/2012/1020",
        target_work_id="DU/2011/1",
    )

    assert result.instruction is not None
    instruction = result.instruction
    assert instruction.kind is PLInstructionKind.COMPOUND_SEQUENCE
    punctuation, insertion = instruction.compound_operations
    assert punctuation.old_text is not None
    assert punctuation.old_text.text == "."
    assert punctuation.new_text is not None
    assert punctuation.new_text.text == ","
    assert insertion.target.label == "4"


def test_compound_exact_word_replacements_are_source_ordered() -> None:
    result = parse_poland_amendment_clause(
        'w art. 39 wyraz „urzędników” zastępuje się wyrazem „pracowników”, '
        'a wyrazy „niższych funkcjonariuszów” wyrazami „innych pracowników”.',
        source_work_id="DU/1960/70-compound-replace",
        target_work_id="DU/1939/476",
    )

    assert result.instruction is not None
    instruction = result.instruction
    assert instruction.kind is PLInstructionKind.COMPOUND_SEQUENCE
    assert instruction.rule_id == "POLAND.AST.TEXT_REPLACE_EXACT_WORDS_COMPOUND"
    assert [
        (step.old_text.text, step.new_text.text)
        for step in instruction.compound_operations
        if step.old_text is not None and step.new_text is not None
    ] == [("urzędników", "pracowników"), ("niższych funkcjonariuszów", "innych pracowników")]
    assert instruction.to_jsonable()["replay_authorized"] is False


def test_real_du_1975_234_elliptical_compound_replacement_is_typed() -> None:
    result = parse_poland_amendment_clause(
        '7) w art. 59 wyrazy: „żona rozwiedziona, która wskutek zawarcia '
        'małżeństwa zmieniła” zastępuje się wyrazami: „małżonek rozwiedziony, '
        'który wskutek zawarcia małżeństwa zmienił” oraz wyrazy: „które nosiła” '
        '- wyrazami: „które nosił” ;',
        source_work_id="DU/1975/234",
        target_work_id="DU/1964/59",
    )

    assert result.instruction is not None
    assert len(result.instruction.compound_operations) == 2
    assert result.instruction.compound_operations[1].new_text is not None
    assert result.instruction.compound_operations[1].new_text.text == "które nosił"


def test_compound_replacement_mixed_with_delete_is_not_split() -> None:
    result = parse_poland_amendment_clause(
        'w art. 5 wyrazy „a” zastępuje się wyrazami „b”, a wyrazy „c” '
        'skreśla się.',
        source_work_id="DU/1960/70-compound-mixed",
        target_work_id="DU/1939/476",
    )

    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.TEXT_DELETE_PREFIX_COMPOUND_UNADMITTED"


def test_exact_word_insertion_after_anchor_is_typed() -> None:
    result = parse_poland_amendment_clause(
        'w ust. 2 dodaje się po wyrazach „kwalifikacje sędziowskie” '
        'wyrazy „lub prokuratorskie” ,',
        source_work_id="DU/1967/55-insert-after",
        target_work_id="DU/1963/309",
    )

    assert result.instruction is not None
    instruction = result.instruction
    assert instruction.kind is PLInstructionKind.INSERT_TEXT
    assert instruction.rule_id == "POLAND.AST.TEXT_INSERT_AFTER_EXACT_WORDS"
    assert instruction.target is not None
    assert instruction.target.label == "2"
    assert instruction.old_text is not None
    assert instruction.old_text.text == "kwalifikacje sędziowskie"
    assert instruction.new_text is not None
    assert instruction.new_text.text == "lub prokuratorskie"


def test_real_du_1967_55_insert_after_words_witness_is_typed() -> None:
    result = parse_poland_amendment_clause(
        'b) w ust. 2 dodaje się po wyrazach „kwalifikacje sędziowskie” '
        'wyrazy „lub prokuratorskie” ,',
        source_work_id="DU/1967/55",
        target_work_id="DU/1963/309",
    )

    assert result.instruction is not None
    assert result.instruction.rule_id == "POLAND.AST.TEXT_INSERT_AFTER_EXACT_WORDS"


def test_compound_exact_word_insertions_preserve_elliptical_source_order() -> None:
    result = parse_poland_amendment_clause(
        'a) w ust. 1 dodaje się po wyrazach „aplikacji sądowej” wyrazy '
        '„lub prokuratorskiej” , a po wyrazach „egzaminu sędziowskiego” '
        'wyrazy „lub prokuratorskiego” ,',
        source_work_id="DU/1967/55-compound-insert",
        target_work_id="DU/1963/309",
    )

    assert result.instruction is not None
    assert result.instruction.rule_id == (
        "POLAND.AST.TEXT_INSERT_AFTER_EXACT_WORDS_COMPOUND"
    )
    assert [
        operation.new_text.text
        for operation in result.instruction.compound_operations
        if operation.new_text is not None
    ] == ["lub prokuratorskiej", "lub prokuratorskiego"]


def test_terminal_exact_word_insertion_is_typed_without_anchor() -> None:
    result = parse_poland_amendment_clause(
        'w art. 5 w ust. 2 na końcu dodaje się wyrazy „i dalej” ;',
        source_work_id="DU/1985/167-terminal-insert",
        target_work_id="DU/1982/113",
    )

    assert result.instruction is not None
    assert result.instruction.rule_id == "POLAND.AST.TEXT_INSERT_AT_END_EXACT"
    assert result.instruction.old_text is None
    assert result.instruction.new_text is not None
    assert result.instruction.new_text.text == "i dalej"
    assert result.instruction.target is not None
    assert [part.label for part in result.instruction.target.chain()] == ["5", "2"]


def test_terminal_sentence_insertion_accepts_inverse_marker_order() -> None:
    result = parse_poland_amendment_clause(
        'w art. 5 w ust. 2 dodaje się na końcu zdanie w brzmieniu: '
        '„Nowe zdanie.” ;',
        source_work_id="DU/1985/167-terminal-sentence",
        target_work_id="DU/1982/113",
    )

    assert result.instruction is not None
    assert result.instruction.rule_id == "POLAND.AST.TEXT_INSERT_AT_END_EXACT"
    assert result.instruction.new_text is not None
    assert result.instruction.new_text.text == "Nowe zdanie."


def test_terminal_insert_does_not_shadow_mixed_actions() -> None:
    result = parse_poland_amendment_clause(
        'w art. 5 wyraz „stary” zastępuje się wyrazem „nowy”, a na końcu '
        'dodaje się wyrazy „i dalej” ;',
        source_work_id="DU/1985/167-terminal-mixed",
        target_work_id="DU/1982/113",
    )

    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id != "POLAND.AST.TEXT_INSERT_AT_END_EXACT"


def test_exact_word_insertion_with_punctuation_is_not_lossily_admitted() -> None:
    result = parse_poland_amendment_clause(
        'po wyrazach „20 lipca 2013 r.” dodaje się przecinek i wyrazy '
        '„do 20 stycznia 2014 r.” ;',
        source_work_id="DU/2013/844-insert-after-punctuation",
        target_work_id="DU/2012/1391",
    )

    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.INSERT_TARGET_MISSING"


def test_mixed_word_and_punctuation_insertion_stays_with_incumbent_family() -> None:
    result = parse_poland_amendment_clause(
        'w art. 51 po wyrazie „jego” dodaje się wyraz „małżonek” '
        'oraz przecinek po tym wyrazie;',
        source_work_id="DU/1960/70-insertion-punctuation",
        target_work_id="DU/1939/476",
    )

    assert result.instruction is not None
    assert result.instruction.rule_id == "POLAND.AST.TEXT_INSERT_EXACT_WORDS"
    assert result.instruction.new_text is not None
    assert result.instruction.new_text.text == "małżonek"


def test_punctuation_insert_mismatched_level_remains_residual() -> None:
    result = parse_poland_amendment_clause(
        'w § 1 w pkt 2 kropkę zastępuje się średnikiem i dodaje się ust. 3 '
        'w brzmieniu: „3. nowy”.',
        source_work_id="DU/2013/1451-mismatch",
        target_work_id="DU/2012/1474",
    )

    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.COMPOUND_PUNCTUATION_INSERT_INVALID"


def test_real_du_2015_1928_multi_article_repeal_preserves_both_targets() -> None:
    result = parse_poland_amendment_clause(
        "5) uchyla się art. 136 i art. 137;",
        source_work_id="DU/2015/1928",
        target_work_id="DU/2015/1064",
    )

    assert result.disposition is PLParserDisposition.PARSED
    assert result.instruction is not None
    instruction = result.instruction
    assert instruction.kind is PLInstructionKind.REPEAL_LIST
    assert instruction.rule_id == "POLAND.AST.REPEAL_TARGET_LIST"
    assert [member.target.label for member in instruction.target_members] == ["136", "137"]
    assert [member.target.kind for member in instruction.target_members] == [
        PLTargetKind.ARTICLE,
        PLTargetKind.ARTICLE,
    ]
    assert instruction.to_jsonable()["replay_authorized"] is False


def test_pre_marker_same_level_repeal_list_preserves_both_targets() -> None:
    result = parse_poland_amendment_clause(
        "art. 219 i art. 225 skreśla się;",
        source_work_id="DU/1985/167-pre-marker-repeal",
        target_work_id="DU/1982/113",
    )

    assert result.disposition is PLParserDisposition.PARSED
    assert result.instruction is not None
    instruction = result.instruction
    assert instruction.kind is PLInstructionKind.REPEAL_LIST
    assert instruction.rule_id == "POLAND.AST.REPEAL_TARGET_LIST_PREMARKER"
    assert [member.target.label for member in instruction.target_members] == [
        "219",
        "225",
    ]
    assert [member.target.kind for member in instruction.target_members] == [
        PLTargetKind.ARTICLE,
        PLTargetKind.ARTICLE,
    ]


def test_pre_marker_same_level_repeal_list_with_comma_stays_residual() -> None:
    result = parse_poland_amendment_clause(
        "art. 219, art. 225 skreśla się;",
        source_work_id="DU/1985/167-pre-marker-repeal-negative",
        target_work_id="DU/1982/113",
    )

    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.REPEAL_TARGET_LIST_UNADMITTED"


def test_plural_section_repeal_list_is_typed() -> None:
    result = parse_poland_amendment_clause(
        "w art. 13 §§ 2, 3 i 4 skreśla się;",
        source_work_id="DU/1950/46-plural-section-repeal",
        target_work_id="DU/1948/90",
    )

    assert result.disposition is PLParserDisposition.PARSED
    assert result.instruction is not None
    instruction = result.instruction
    assert instruction.kind is PLInstructionKind.REPEAL_LIST
    assert instruction.rule_id == "POLAND.AST.REPEAL_PLURAL_SECTION_LIST"
    assert [member.target.label for member in instruction.target_members] == [
        "2",
        "3",
        "4",
    ]
    assert all(member.target.parent is not None for member in instruction.target_members)
    assert all(member.target.parent.label == "13" for member in instruction.target_members if member.target.parent is not None)


def test_plural_section_repeal_mixed_qualifier_stays_residual() -> None:
    result = parse_poland_amendment_clause(
        "w art. 238 skreśla się §§ 2 i 3 oraz oznaczenie § 1,",
        source_work_id="DU/1950/46-plural-section-repeal-negative",
        target_work_id="DU/1948/90",
    )

    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.REPEAL_TARGET_LIST_UNADMITTED"


def test_numeric_repeal_range_is_expanded_into_exact_members() -> None:
    result = parse_poland_amendment_clause(
        "art. 73-76 skreśla się;",
        source_work_id="DU/1960/70-repeal-range",
        target_work_id="DU/1939/476",
    )

    assert result.instruction is not None
    instruction = result.instruction
    assert instruction.rule_id == "POLAND.AST.REPEAL_RANGE_ENUMERATED"
    assert instruction.kind is PLInstructionKind.REPEAL_LIST
    assert [member.target.label for member in instruction.target_members] == [
        "73",
        "74",
        "75",
        "76",
    ]


def test_numeric_replacement_range_still_requires_payload_enumeration() -> None:
    result = parse_poland_amendment_clause(
        "art. 73-76 otrzymują brzmienie: „new”;",
        source_work_id="DU/1960/70-replace-range-negative",
        target_work_id="DU/1939/476",
    )

    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.RANGE_REQUIRES_ENUMERATION"


def test_repeal_list_with_unproved_connector_remains_conserved_residual() -> None:
    result = parse_poland_amendment_clause(
        "uchyla się art. 136, art. 137;",
        source_work_id="DU/2015/1928-negative",
        target_work_id="DU/2015/1064",
    )

    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.REPEAL_TARGET_LIST_UNADMITTED"
    assert "art. 136" in result.residual.source_text
    assert "art. 137" in result.residual.source_text


def test_real_du_1950_46_mixed_repeal_targets_remain_conserved_residual() -> None:
    result = parse_poland_amendment_clause(
        "W ustawie uchyla się przepisy art. 40 ust. 2, art. 47 ust. 2 lit. b), "
        "art. 61 ust. 1 lit a) i ust. 2.",
        source_work_id="DU/1950/46",
        target_work_id="DU/1948/90",
    )

    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.REPEAL_TARGET_LIST_UNADMITTED"
    assert "art. 40 ust. 2" in result.residual.source_text
    assert "art. 61 ust. 1" in result.residual.source_text


def test_delete_word_list_does_not_admit_a_sentence_payload() -> None:
    result = parse_poland_amendment_clause(
        'w art. 5 skreśla się wyrazy „stary” oraz zdanie „nowe”.',
        source_work_id="DU/1998/1-delete-list-negative",
        target_work_id="DU/1980/1",
    )

    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.FAMILY_NOT_ADMITTED"


def test_uchyla_word_delete_does_not_admit_mixed_sentence_payload() -> None:
    result = parse_poland_amendment_clause(
        'w art. 5 uchyla się wyrazy „stary” oraz zdanie „nowe”.',
        source_work_id="DU/2012/1389-uchyla-negative",
        target_work_id="DU/2000/1",
    )

    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.FAMILY_NOT_ADMITTED"


def test_exact_word_insertion_accepts_comma_and_words_witness() -> None:
    result = parse_poland_amendment_clause(
        '2) w art. 113 w ust. 4 po wyrazach „i rachunków bieżących” '
        'dodaje się przecinek oraz wyrazy „nie realizowanych przez bank '
        'poleceń przelewu na rachunki organów podatkowych lub na rachunki '
        'gmin” ;',
        source_work_id="DU/1997/926",
        target_work_id="DU/1995/137",
    )

    assert result.disposition is PLParserDisposition.PARSED
    assert result.instruction is not None
    assert result.instruction.rule_id == "POLAND.AST.TEXT_INSERT_EXACT_WORDS"
    assert result.instruction.target is not None
    assert [part.label for part in result.instruction.target.chain()] == ["113", "4"]
    assert result.instruction.old_text is not None
    assert result.instruction.old_text.text == "i rachunków bieżących"
    assert result.instruction.new_text is not None
    assert result.instruction.new_text.text.startswith("nie realizowanych przez bank")


def test_exact_word_replacement_accepts_wstawia_witness() -> None:
    result = parse_poland_amendment_clause(
        'b) w ust. 3 wstawia się w miejsce słów: „Senatu Administracyjnego '
        'przy Sądzie Apelacyjnym w Poznaniu” słowa: „Najwyższego Trybunału '
        'Administracyjnego”.',
        source_work_id="DU/1927/298",
        target_work_id="DU/1921/1",
    )

    assert result.disposition is PLParserDisposition.PARSED
    assert result.instruction is not None
    assert result.instruction.rule_id == "POLAND.AST.TEXT_REPLACE_EXACT_WORDS"
    assert result.instruction.target is not None
    assert result.instruction.target.label == "3"
    assert result.instruction.old_text is not None
    assert result.instruction.old_text.text == "Senatu Administracyjnego przy Sądzie Apelacyjnym w Poznaniu"
    assert result.instruction.new_text is not None
    assert result.instruction.new_text.text == "Najwyższego Trybunału Administracyjnego"


def test_unquoted_citation_replacement_is_typed_without_scope_hijack() -> None:
    result = parse_poland_amendment_clause(
        "w ust. 5 powołanie art. 57 ust. 2 pkt 2 zastępuje się "
        "powołaniem art. 57 ust. 1 pkt 2;",
        source_work_id="DU/1985/167-citation",
        target_work_id="DU/1982/113",
    )

    assert result.instruction is not None
    instruction = result.instruction
    assert instruction.rule_id == "POLAND.AST.TEXT_REPLACE_EXACT_CITATION"
    assert instruction.target is not None
    assert [part.label for part in instruction.target.chain()] == ["5"]
    assert instruction.old_text is not None
    assert instruction.old_text.text == "art. 57 ust. 2 pkt 2"
    assert instruction.new_text is not None
    assert instruction.new_text.text == "art. 57 ust. 1 pkt 2"


def test_citation_replacement_with_extra_prose_stays_residual() -> None:
    result = parse_poland_amendment_clause(
        "w ust. 5 powołanie art. 57 ust. 2 zastępuje się "
        "powołaniem art. 57 ust. 1 w odpowiednim przypadku;",
        source_work_id="DU/1985/167-citation-negative",
        target_work_id="DU/1982/113",
    )

    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.FAMILY_NOT_ADMITTED"


def test_quoted_citation_list_replacement_is_typed() -> None:
    result = parse_poland_amendment_clause(
        'w ust. 7 powołanie „ust. 1, 2 i 4” zastępuje się '
        'powołaniem „ust. 1-4”;',
        source_work_id="DU/1985/167-quoted-citation",
        target_work_id="DU/1982/113",
    )

    assert result.disposition is PLParserDisposition.PARSED
    assert result.instruction is not None
    instruction = result.instruction
    assert instruction.rule_id == "POLAND.AST.TEXT_REPLACE_EXACT_CITATION_QUOTED"
    assert instruction.target is not None
    assert [part.label for part in instruction.target.chain()] == ["7"]
    assert instruction.old_text is not None
    assert instruction.old_text.text == "ust. 1, 2 i 4"
    assert instruction.new_text is not None
    assert instruction.new_text.text == "ust. 1-4"


def test_quoted_citation_replacement_with_prose_stays_residual() -> None:
    result = parse_poland_amendment_clause(
        'w ust. 7 powołanie „ust. 1, 2 i 4” zastępuje się '
        'powołaniem „ust. 1 w odpowiednim przypadku”;',
        source_work_id="DU/1985/167-quoted-citation-negative",
        target_work_id="DU/1982/113",
    )

    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.FAMILY_NOT_ADMITTED"


def test_same_level_target_list_shares_one_exact_replacement_pair() -> None:
    result = parse_poland_amendment_clause(
        'w art. 36 i art. 53 wyrazy „Rada Ministrów” zastępuje się '
        'wyrazami „Minister Finansów”;',
        source_work_id="DU/1989/192-same-level-list",
        target_work_id="DU/1980/1",
    )

    assert result.disposition is PLParserDisposition.PARSED
    assert result.instruction is not None
    instruction = result.instruction
    assert instruction.rule_id == "POLAND.AST.TEXT_REPLACE_EXACT_WORDS_TARGET_LIST"
    assert instruction.kind is PLInstructionKind.COMPOUND_SEQUENCE
    assert [operation.target.label for operation in instruction.compound_operations] == [
        "36",
        "53",
    ]
    assert all(
        operation.old_text is not None
        and operation.old_text.text == "Rada Ministrów"
        and operation.new_text is not None
        and operation.new_text.text == "Minister Finansów"
        for operation in instruction.compound_operations
    )


def test_nested_or_mixed_target_list_replacement_stays_residual() -> None:
    result = parse_poland_amendment_clause(
        'w art. 36 w ust. 1 i art. 53 wyrazy „Rada Ministrów” '
        'zastępuje się wyrazami „Minister Finansów”;',
        source_work_id="DU/1989/192-mixed-list-negative",
        target_work_id="DU/1980/1",
    )

    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.TARGET_CHAIN_AMBIGUOUS"


def test_position_insertion_uses_real_du_2013_590_witness() -> None:
    result = parse_poland_amendment_clause(
        '1) po poz. 13 dodaje się poz. 13a w brzmieniu: „ 13a. Benazir YG ” ;',
        source_work_id="DU/2013/590",
        target_work_id="DU/2013/39",
    )

    assert result.instruction is not None
    instruction = result.instruction
    assert instruction.kind is PLInstructionKind.INSERT_UNIT
    assert instruction.rule_id == "POLAND.AST.INSERT_POSITION"
    assert instruction.target is not None
    assert instruction.target.kind is PLTargetKind.POSITION
    assert instruction.target.label == "13a"
    assert instruction.anchor is not None
    assert instruction.anchor.kind is PLTargetKind.POSITION
    assert instruction.anchor.label == "13"


def test_full_form_paragraph_insertion_uses_typed_target_and_scope() -> None:
    result = parse_poland_amendment_clause(
        'a) dodaje się ustęp 1: „Wojewódzkie związki komunalne.” ;',
        source_work_id="DU/1927/298",
        target_work_id="DU/1920/1",
        scope=PLTargetRef(
            kind=PLTargetKind.SECTION,
            label="1",
            source_text="§ 1",
        ),
    )

    assert result.disposition is PLParserDisposition.PARSED
    assert result.instruction is not None
    instruction = result.instruction
    assert instruction.rule_id == "POLAND.AST.INSERT_UNIT"
    assert instruction.target is not None
    assert instruction.target.kind is PLTargetKind.PARAGRAPH
    assert instruction.target.label == "1"
    assert instruction.target.parent is not None
    assert instruction.target.parent.kind is PLTargetKind.SECTION
    assert instruction.target.parent.label == "1"


def test_full_form_point_insertion_uses_numeric_target() -> None:
    result = parse_poland_amendment_clause(
        'w art. 8 dodaje się punkt 5 w brzmieniu: „5) Nowy punkt.” ;',
        source_work_id="DU/1971/115",
        target_work_id="DU/1960/1",
    )

    assert result.disposition is PLParserDisposition.PARSED
    assert result.instruction is not None
    assert result.instruction.target is not None
    assert result.instruction.target.kind is PLTargetKind.POINT
    assert result.instruction.target.label == "5"


def test_full_form_article_inflection_and_bis_label_are_typed() -> None:
    result = parse_poland_amendment_clause(
        'W artykule 15 Konwencji dodaje się ustęp 3bis: '
        '„3bis. Niezależna treść.”',
        source_work_id="DU/2012/146",
        target_work_id="DU/1999/1",
    )

    assert result.disposition is PLParserDisposition.PARSED
    assert result.instruction is not None
    assert result.instruction.target is not None
    assert result.instruction.target.kind is PLTargetKind.PARAGRAPH
    assert result.instruction.target.label == "3bis"
    assert result.instruction.target.parent is not None
    assert result.instruction.target.parent.kind is PLTargetKind.ARTICLE
    assert result.instruction.target.parent.label == "15"


def test_parenthesized_abbreviation_insertion_is_typed() -> None:
    result = parse_poland_amendment_clause(
        'w art. 255 dodaje się ust. (2) o brzmieniu: '
        '„(2) Władza nadzorcza nie może zawieszać decyzji.” ;',
        source_work_id="DU/1939/476",
        target_work_id="DU/1938/1",
    )

    assert result.disposition is PLParserDisposition.PARSED
    assert result.instruction is not None
    assert result.instruction.target is not None
    assert result.instruction.target.kind is PLTargetKind.PARAGRAPH
    assert result.instruction.target.label == "2"
    assert result.instruction.payload is not None
    assert result.instruction.payload.text == "(2) Władza nadzorcza nie może zawieszać decyzji."


def test_full_form_plural_insertion_is_not_narrowed_to_first_target() -> None:
    result = parse_poland_amendment_clause(
        'po pkt 4 dodaje się punkty 4a i 4b w brzmieniu: „4a) A; 4b) B.” ;',
        source_work_id="DU/1975/91",
        target_work_id="DU/1970/1",
    )

    assert result.disposition is PLParserDisposition.RESIDUAL
    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.INSERT_TARGET_LIST_UNADMITTED"


def test_full_form_ordinal_placeholder_stays_residual() -> None:
    result = parse_poland_amendment_clause(
        'w art. 2 dodaje się ustęp następujący: „Nowa treść.” ;',
        source_work_id="DU/1931/877",
        target_work_id="DU/1920/1",
    )

    assert result.disposition is PLParserDisposition.RESIDUAL
    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.INSERT_TARGET_MISSING"


def test_existing_content_paragraph_wrap_plus_insert_is_typed_sequence() -> None:
    result = parse_poland_amendment_clause(
        '6) w § 8 dotychczasową treść oznacza się jako ust. 1 i dodaje się ust. 2 '
        'w brzmieniu: „2. Nowy obowiązek.” ;',
        source_work_id="DU/2012/673",
        target_work_id="DU/2011/1",
    )

    assert result.disposition is PLParserDisposition.PARSED
    assert result.instruction is not None
    instruction = result.instruction
    assert instruction.rule_id == "POLAND.AST.COMPOUND_RENUMBER_INSERT"
    assert instruction.kind is PLInstructionKind.COMPOUND_SEQUENCE
    renumber, insertion = instruction.compound_operations
    assert renumber.kind is PLInstructionKind.RENUMBER_UNIT
    assert renumber.target.kind is PLTargetKind.SECTION
    assert renumber.destination is not None
    assert renumber.destination.kind is PLTargetKind.PARAGRAPH
    assert renumber.destination.label == "1"
    assert insertion.kind is PLInstructionKind.INSERT_UNIT
    assert insertion.target.kind is PLTargetKind.PARAGRAPH
    assert insertion.target.label == "2"
    assert insertion.target.parent == renumber.destination.parent
    assert insertion.payload is not None
    assert insertion.payload.text == "2. Nowy obowiązek."
    assert insertion.anchor is None
    assert instruction.to_jsonable()["replay_authorized"] is False


def test_existing_content_section_wrap_plus_insert_uses_real_drafting_shape() -> None:
    result = parse_poland_amendment_clause(
        'w art. 7 dotychczasową treść oznacza się jako § 1 oraz dodaje się § 2 '
        'w brzmieniu: „§ 2. Nowe uprawnienie.” ;',
        source_work_id="DU/1960/70-section-wrap",
        target_work_id="DU/1939/476",
    )

    assert result.disposition is PLParserDisposition.PARSED
    assert result.instruction is not None
    instruction = result.instruction
    assert instruction.rule_id == "POLAND.AST.COMPOUND_SECTION_RENUMBER_INSERT"
    renumber, insertion = instruction.compound_operations
    assert renumber.target.kind is PLTargetKind.ARTICLE
    assert renumber.destination is not None
    assert renumber.destination.kind is PLTargetKind.SECTION
    assert renumber.destination.label == "1"
    assert insertion.target.kind is PLTargetKind.SECTION
    assert insertion.target.label == "2"
    assert insertion.payload is not None
    assert insertion.payload.text == "§ 2. Nowe uprawnienie."


def test_existing_content_section_wrap_rejects_mixed_clause_tail() -> None:
    result = parse_poland_amendment_clause(
        'w art. 7 dotychczasową treść oznacza się jako § 1 i dodaje się § 2 '
        'w brzmieniu: „§ 2. Nowe uprawnienie.”; 3) kolejna zmiana',
        source_work_id="DU/1960/70-section-wrap-mixed",
        target_work_id="DU/1939/476",
    )

    assert result.disposition is PLParserDisposition.RESIDUAL
    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.COMPOUND_RENUMBER_INSERT_UNADMITTED"


def test_existing_content_paragraph_range_stays_conserved_residual() -> None:
    result = parse_poland_amendment_clause(
        'w § 8 dotychczasową treść oznacza się jako ust. 1 i dodaje się ust. 2-3 '
        'w brzmieniu: „2. Pierwszy. 3. Drugi.”',
        source_work_id="DU/2012/673-range",
        target_work_id="DU/2011/1",
    )

    assert result.disposition is PLParserDisposition.RESIDUAL
    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.COMPOUND_RENUMBER_INSERT_UNADMITTED"
    assert "ust. 2-3" in result.residual.source_text


def test_existing_content_brzmienie_variant_accepts_long_nested_payload() -> None:
    payload = "2. " + ("Nowy obowiązek „z cytatem” " * 80)
    result = parse_poland_amendment_clause(
        "w § 87 dotychczasowe brzmienie oznacza się jako ust. 1 i dodaje się ust. 2 "
        f"w brzmieniu: „{payload}”.",
        source_work_id="DU/2015/1846",
        target_work_id="DU/2013/937",
    )

    assert result.instruction is not None
    assert result.instruction.rule_id == "POLAND.AST.COMPOUND_RENUMBER_INSERT"
    assert len(result.instruction.compound_operations) == 2
    insertion = result.instruction.compound_operations[1]
    assert insertion.payload is not None
    assert insertion.payload.text == payload.strip()
    assert insertion.payload.source_span is not None


def test_existing_content_multiple_new_children_stays_conserved_residual() -> None:
    result = parse_poland_amendment_clause(
        'w § 34 dotychczasową treść oznacza się jako ust. 1 i dodaje się ust. 2 i 3 '
        'w brzmieniu: „2. Pierwszy. 3. Drugi.”',
        source_work_id="DU/2016/1051-multi",
        target_work_id="DU/2013/212",
    )

    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.COMPOUND_RENUMBER_INSERT_UNADMITTED"


def test_existing_point_renumber_uses_source_unit_as_typed_target() -> None:
    result = parse_poland_amendment_clause(
        'dotychczasowy pkt 5.2.56 „Strefa ruchu” oznacza się jako '
        'pkt 5.2.57 „Strefa ruchu”,',
        source_work_id="DU/2013/1326",
        target_work_id="DU/2012/123",
    )

    assert result.instruction is not None
    assert result.instruction.rule_id == "POLAND.AST.RENUMBER_EXISTING_UNIT"
    assert result.instruction.target is not None
    assert result.instruction.destination is not None
    assert result.instruction.target.kind is PLTargetKind.POINT
    assert result.instruction.target.label == "5.2.56"
    assert result.instruction.destination.kind is PLTargetKind.POINT
    assert result.instruction.destination.label == "5.2.57"


def test_existing_unit_cross_level_renumber_is_not_authorized() -> None:
    result = parse_poland_amendment_clause(
        "w art. 5 dotychczasowy ust. 2 oznacza się jako pkt 3",
        source_work_id="DU/2013/1326-cross-level",
        target_work_id="DU/2012/123",
    )

    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.RENUMBER_DESTINATION_LEVEL_MISMATCH"


def test_untyped_table_position_insertion_remains_residual() -> None:
    result = parse_poland_amendment_clause(
        'po pozycji dotyczącej zawodu „Technik” dodaje się pozycję dotyczącą '
        'zawodu „Technik nowy” w brzmieniu: 123 Technik nowy.',
        source_work_id="DU/2014/1140-position-negative",
        target_work_id="DU/2012/7",
    )

    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.INSERT_TARGET_MISSING"


def test_compound_wstawia_replacements_remain_residual() -> None:
    result = parse_poland_amendment_clause(
        'w § 3 zamiast słów: „Gnieźnieński 2 czł.” wstawia się: '
        '„Gnieźnieński miejski 1 czł.”, „Gnieźnieński wiejski 1 czł.”, '
        'następnie zamiast słów: „Inowrocławski 3 czł.” wstawia się: '
        '„Inowrocławski miejski 1 czł.”, „Inowrocławski wiejski 2 czł.”',
        source_work_id="DU/1927/298-compound",
        target_work_id="DU/1921/1",
    )

    assert result.disposition is PLParserDisposition.RESIDUAL
    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.FAMILY_NOT_ADMITTED"


def test_comma_insertion_with_sentence_payload_remains_residual() -> None:
    result = parse_poland_amendment_clause(
        'w art. 113 w ust. 4 po wyrazach „i rachunków bieżących” '
        'dodaje się przecinek oraz zdanie „nowe zdanie”.',
        source_work_id="DU/1997/926-negative",
        target_work_id="DU/1995/137",
    )

    assert result.disposition is PLParserDisposition.RESIDUAL
    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.INSERT_TARGET_MISSING"


def test_unenumerated_range_replacement_remains_a_typed_residual() -> None:
    result = parse_poland_amendment_clause(
        "pkt 1–3 otrzymują brzmienie: wspólna treść.",
        source_work_id="DU/2025/3-range",
        target_work_id="DU/2000/2",
    )

    assert result.disposition is PLParserDisposition.RESIDUAL
    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.RANGE_REQUIRES_ENUMERATION"
    assert "pkt 1–3" in result.residual.source_text


def test_enumerated_range_replacement_keeps_group_and_member_witnesses() -> None:
    result = parse_poland_amendment_clause(
        "pkt 1–3 otrzymują brzmienie: 1) A; 2) B; 3) C.",
        source_work_id="DU/2025/3-range-positive",
        target_work_id="DU/2000/2",
    )

    assert result.disposition is PLParserDisposition.PARSED
    assert result.instruction is not None
    instruction = result.instruction
    assert instruction.kind is PLInstructionKind.REPLACE_RANGE
    assert len(instruction.members) == 3
    assert [member.target.label for member in instruction.members] == ["1", "2", "3"]
    assert [member.payload.text for member in instruction.members] == ["1) A;", "2) B;", "3) C."]
    assert all(member.source_span is not None for member in instruction.members)
    assert instruction.to_jsonable()["replay_authorized"] is False


def test_range_payload_with_a_skipped_member_remains_blocking() -> None:
    result = parse_poland_amendment_clause(
        "pkt 1–3 otrzymują brzmienie: 1) A; 3) C.",
        source_work_id="DU/2025/3-range-gap",
        target_work_id="DU/2000/2",
    )

    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.RANGE_REQUIRES_ENUMERATION"
    assert "expected=(1, 2, 3)" in result.residual.reason


def test_unenumerated_same_level_target_list_remains_a_typed_residual() -> None:
    result = parse_poland_amendment_clause(
        "art. 5 i art. 6 otrzymują brzmienie: wspólna treść.",
        source_work_id="DU/2025/3-list",
        target_work_id="DU/2000/2",
    )

    assert result.disposition is PLParserDisposition.RESIDUAL
    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.RANGE_REQUIRES_ENUMERATION"


def test_enumerated_same_level_target_list_lowers_as_one_source_group() -> None:
    result = parse_poland_amendment_clause(
        "art. 5 i art. 6 otrzymują brzmienie: 5) A; 6) B.",
        source_work_id="DU/2025/3-list-positive",
        target_work_id="DU/2000/2",
    )

    assert result.instruction is not None
    assert result.instruction.kind is PLInstructionKind.REPLACE_RANGE
    assert [member.target.label for member in result.instruction.members] == ["5", "6"]
    assert result.instruction.notes == ("target_list=explicit_same_level",)


def test_exact_text_target_scan_does_not_treat_quoted_target_like_text_as_scope() -> None:
    result = parse_poland_amendment_clause(
        'w art. 5 wyrazy „art. 6” zastępuje się wyrazami „art. 7”.',
        source_work_id="DU/2025/3-text-target",
        target_work_id="DU/2000/2",
    )

    assert result.instruction is not None
    assert result.instruction.target is not None
    assert result.instruction.target.label == "5"


def test_program_uses_explicit_article_label_to_skip_source_heading() -> None:
    program = parse_poland_amendment_program(
        (
            PLSourceClause(
                source_work_id="DU/1996/350",
                target_work_id="DU/1980/1",
                article_label="48",
                text=(
                    'Art. 48. W Kodeksie postępowania cywilnego w art. 833 '
                    'w § 2 wyrazy „do diet posłów” zastępuje się '
                    'wyrazami „do uposażeń posłów i senatorów”.'
                ),
            ),
        ),
        source_work_id="DU/1996/350",
        target_work_id="DU/1980/1",
    )

    assert len(program.changes) == 1
    assert not program.residuals
    target = program.changes[0].target
    assert target is not None
    assert [component.label for component in target.chain()] == ["833", "2"]


def test_source_heading_is_not_skipped_without_structural_article_label() -> None:
    result = parse_poland_amendment_clause(
        'Art. 48. W Kodeksie postępowania cywilnego w art. 833 '
        'w § 2 wyrazy „do diet posłów” zastępuje się '
        'wyrazami „do uposażeń posłów i senatorów”.',
        source_work_id="DU/1996/350",
        target_work_id="DU/1980/1",
    )

    assert result.instruction is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.AST.TARGET_CHAIN_AMBIGUOUS"


def test_source_heading_skip_does_not_scan_ustawie_as_a_target_marker() -> None:
    result = parse_poland_amendment_clause(
        "Art. 2. W ustawie z dnia 9 maja 1996 r. o wykonywaniu mandatu "
        "posła i senatora ( Dz. U. z 2011 r. Nr 7, poz. 29 ) w art. 44 "
        "ust. 1 otrzymuje brzmienie: „ 1. Posłowie i senatorowie "
        "otrzymują bezpłatnie druki sejmowe lub senackie. ” .",
        source_work_id="DU/2011/676",
        target_work_id="DU/1996/350",
        source_article="2",
    )

    assert result.instruction is not None
    target = result.instruction.target
    assert target is not None
    assert [item.label for item in target.chain()] == ["44", "1"]


def test_real_du_1921_447_publication_citation_does_not_become_subsection() -> None:
    """The historical ``Dz. Ust. Rz. P.`` cite is not ``ust. rz`` scope."""

    result = parse_poland_amendment_clause(
        "Art. 1. Art. 9 ustawy z dnia 13 lipca 1920 r. o szkołach akademickich "
        "(Dz. Ust. Rz. P. № 72, poz. 494) otrzymuje brzmienie następujące: "
        "„Językiem wykładowym i urzędowym szkół akademickich jest język polski”.",
        source_work_id="DU/1921/447",
        target_work_id="DU/1920/494",
        source_article="1",
        source_heading=PLTargetRef(
            kind=PLTargetKind.ARTICLE,
            label="1",
            source_text="Art. 1",
        ),
    )

    assert result.instruction is not None
    target = result.instruction.target
    assert target is not None
    assert [item.label for item in target.chain()] == ["9"]
    assert len(result.instruction.target_citation_boundaries) == 1
    boundary = result.instruction.target_citation_boundaries[0]
    assert boundary.rule_id == "POLAND.AST.TARGET_CITATION_BOUNDARY"
    assert boundary.excluded_target_tokens == ("Ust. Rz.",)
    assert result.instruction.to_jsonable()["replay_authorized"] is False
    assert boundary.to_jsonable()["replay_authorized"] is False


def test_target_after_publication_citation_remains_nested() -> None:
    result = parse_poland_amendment_clause(
        "Art. 1. W ustawie z dnia 13 lipca 1920 r. (Dz. Ust. Rz. P. № 72) "
        "w art. 9 ust. 2 otrzymuje brzmienie: „Nowa treść”.",
        source_work_id="DU/2025/citation-after",
        target_work_id="DU/2000/2",
        source_article="1",
        source_heading=PLTargetRef(
            kind=PLTargetKind.ARTICLE,
            label="1",
            source_text="Art. 1",
        ),
    )

    assert result.instruction is not None
    target = result.instruction.target
    assert target is not None
    assert [item.label for item in target.chain()] == ["9", "2"]


def test_section_source_heading_skip_preserves_nested_regulation_target() -> None:
    result = parse_poland_amendment_clause(
        "§ 1. W rozporządzeniu Rady Ministrów w § 8 otrzymuje brzmienie: "
        "„ 8. Nowa treść. ”",
        source_work_id="DU/2012/1001",
        target_work_id="DU/2010/1",
        source_article="1",
    )

    assert result.instruction is not None
    target = result.instruction.target
    assert target is not None
    assert target.kind is PLTargetKind.SECTION
    assert target.label == "8"


def test_structural_paragraph_heading_is_distinct_from_enclosing_article() -> None:
    result = parse_poland_amendment_clause(
        "§ 3. W art. 42 ustawy dodaje się ust. 3 w brzmieniu: „ 3. Nowa treść. ”",
        source_work_id="DU/1966/151",
        target_work_id="DU/1960/121",
        source_article="169",
        source_heading=PLTargetRef(
            kind=PLTargetKind.SECTION,
            label="3",
            source_text="§ 3",
        ),
    )

    assert result.instruction is not None
    target = result.instruction.target
    assert target is not None
    assert [item.label for item in target.chain()] == ["42", "3"]


def test_unknown_or_incomplete_clause_is_a_residual_with_source_witness() -> None:
    result = parse_poland_amendment_clause(
        "dodaje się przepisy zależne od komunikatu ministra.",
        source_work_id="DU/2025/4",
        target_work_id="DU/2000/2",
    )
    assert result.disposition is PLParserDisposition.RESIDUAL
    assert result.residual is not None
    assert result.residual.source_text.startswith("dodaje się")
    assert result.instruction is None


def test_program_conserves_order_and_residuals() -> None:
    program = parse_poland_amendment_program(
        (
            PLSourceClause(
                source_work_id="DU/2025/5",
                target_work_id="DU/2000/2",
                text="Art. 1 otrzymuje brzmienie: Art. 1. A.",
            ),
            PLSourceClause(
                source_work_id="DU/2025/5",
                target_work_id="DU/2000/2",
                text="zmienia się odpowiednio w tabeli.",
            ),
        ),
        source_work_id="DU/2025/5",
        target_work_id="DU/2000/2",
    )
    assert len(program.changes) == 1
    assert len(program.residuals) == 1
    assert program.changes[0].instruction_id < program.residuals[0].rule_id


def test_nested_leaf_inherits_typed_parent_scope() -> None:
    scope = parse_poland_declared_scope("2) w art. 9 w ust. 2: a) pkt 2 otrzymuje brzmienie")
    assert scope is not None
    program = parse_poland_amendment_program(
        (
            PLSourceClause(
                source_work_id="DU/2011/676",
                target_work_id="DU/2000/718",
                text="a) pkt 2 otrzymuje brzmienie: „ 2) nowa treść. ”",
                scope=scope,
            ),
        ),
        source_work_id="DU/2011/676",
        target_work_id="DU/2000/718",
    )
    assert len(program.changes) == 1
    target = program.changes[0].target
    assert target is not None
    assert [item.label for item in target.chain()] == ["9", "2", "2"]


def test_deeper_local_target_matching_section_scope_keeps_typed_prefix() -> None:
    """A local point/letter target may continue below a ``§`` scope."""

    scope = parse_poland_declared_scope("w § 1:")
    assert scope is not None
    program = parse_poland_amendment_program(
        (
            PLSourceClause(
                source_work_id="DU/2013/797",
                target_work_id="DU/2013/119",
                text="w § 1 w pkt 1 lit. f otrzymuje brzmienie: „nowa treść”",
                scope=scope,
            ),
        ),
        source_work_id="DU/2013/797",
        target_work_id="DU/2013/119",
    )
    assert len(program.changes) == 1
    target = program.changes[0].target
    assert target is not None
    assert [item.label for item in target.chain()] == ["1", "1", "f"]


def test_real_du_2013_797_section_point_letter_witness_parses() -> None:
    """The archived DU/2013/797 clause is a real deeper-scope witness."""

    result = parse_poland_amendment_clause(
        "1) w § 1 w pkt 1 lit. f otrzymuje brzmienie: "
        "„ f) podstawowe usługi dla gospodarki i ludności wiejskiej, "
        "z podziałem na środki przeznaczone na priorytet infrastruktura "
        "szerokopasmowego Internetu na obszarach wiejskich, o którym mowa "
        "w art. 16a ust. 1 lit. g rozporządzenia nr 1698/2005, i na "
        "pozostałe operacje w ramach tego działania, ” ;",
        source_work_id="DU/2013/797",
        target_work_id="DU/2013/119",
    )
    assert result.instruction is not None
    target = result.instruction.target
    assert target is not None
    assert [item.label for item in target.chain()] == ["1", "1", "f"]


def test_declared_scope_does_not_narrow_a_multi_target_chapeau() -> None:
    with pytest.raises(PLDeclaredScopeParseError) as caught:
        parse_poland_declared_scope("w art. 5 i art. 6: pkt 1 otrzymuje brzmienie")

    assert caught.value.rule_id == "POLAND.AST.DECLARED_SCOPE_AMBIGUOUS"
    assert "art. 5 i art. 6" in caught.value.source_text
