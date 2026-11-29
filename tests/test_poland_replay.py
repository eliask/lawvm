"""Shared apply-seam replay gates for the Poland frontend."""

import pytest

from lawvm.core.ir import IRNode, LegalAddress, LegalOperation
from lawvm.core.semantic_types import IRNodeKind
from lawvm.poland.amendatory import PLLoweringContext, lower_poland_instruction
from lawvm.poland.amendment_parser import PLAmendmentParseError, parse_poland_amendment_clause
from lawvm.poland.replay import replay_poland_operations
from lawvm.poland.dry_run import PLDryRunDisposition, dry_run_poland_operations
from lawvm.poland.pipeline import compile_poland_program
from lawvm.poland.amendment_ast import PLSourceClause
from lawvm.poland.target_resolution import bind_poland_operation_targets
from lawvm.core.semantic_types import StructuralAction

def _body() -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(kind=IRNodeKind.SECTION, label="5", text="old"),
            IRNode(kind=IRNodeKind.SECTION, label="6", text="six"),
        ),
    )


def _range_body() -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="5",
                children=tuple(
                    IRNode(kind=IRNodeKind.ITEM, label=str(index), text=f"old-{index}")
                    for index in range(1, 4)
                ),
            ),
            IRNode(kind=IRNodeKind.SECTION, label="6", text="six"),
        ),
    )


def _lower(clause: str, source_id: str = "DU/2025/20"):
    parsed = parse_poland_amendment_clause(
        clause,
        source_work_id=source_id,
        target_work_id="DU/2000/2",
    )
    assert parsed.instruction is not None
    result = lower_poland_instruction(
        parsed.instruction,
        PLLoweringContext(source_work_id=source_id, target_work_id="DU/2000/2"),
        sequence=0,
    )
    assert result.operation is not None
    return result.operation


def test_replace_and_repeal_replay_through_shared_seam() -> None:
    replace = _lower("Art. 5 otrzymuje brzmienie: Art. 5. new")
    replaced = replay_poland_operations(_body(), [replace])
    assert replaced.state.children[0].text == "Art. 5. new"
    assert replaced.steps[0].result.applied

    repeal = _lower("uchyla się art. 6.", source_id="DU/2025/21")
    repealed = replay_poland_operations(replaced.state, [repeal])
    assert [child.label for child in repealed.state.children] == ["5"]


def test_semicolon_quoted_replacement_replays_at_exact_nested_target() -> None:
    operation = _lower(
        "1) art. 18 ust. 1 otrzymuje brzmienie; „ 1. Paszporty zwyczajne "
        "podlegają opłacie skarbowej. ” ,",
        source_id="DU/1958/1",
    )
    state = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="18",
                children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="old"),),
            ),
        ),
    )

    result = replay_poland_operations(state, [operation], strict=True)

    assert not result.residuals
    assert result.steps[0].result.applied
    assert result.state.children[0].children[0].text == " 1. Paszporty zwyczajne podlegają opłacie skarbowej. "


def test_source_attested_sentence_delete_replays_at_exact_target() -> None:
    operation = _lower(
        'w art. 847 skreśla się zdanie: „Od postanowienia sądu drugiej '
        'instancji nie ma środka odwoławczego.”',
        source_id="DU/1950/349",
    )
    old_sentence = "Od postanowienia sądu drugiej instancji nie ma środka odwoławczego."
    state = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="847", text=old_sentence),),
    )

    result = replay_poland_operations(state, [operation], strict=True)

    assert not result.residuals
    assert result.steps[0].result.applied
    assert result.state.children[0].text == ""


def test_terminal_text_insertion_replays_as_typed_append() -> None:
    operation = _lower(
        'w art. 5 w ust. 2 na końcu dodaje się wyrazy „i dalej” ;',
        source_id="DU/1985/167-terminal-replay",
    )
    state = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="5",
                children=(IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="old"),),
            ),
        ),
    )

    result = replay_poland_operations(state, [operation], strict=True)

    assert not result.residuals
    assert result.steps[0].result.applied
    assert result.state.children[0].children[0].text == "old i dalej"


def test_quoted_citation_replacement_replays_exactly() -> None:
    operation = _lower(
        'w art. 5 w ust. 7 powołanie „ust. 1, 2 i 4” zastępuje się '
        'powołaniem „ust. 1-4”;',
        source_id="DU/1985/167-quoted-citation-replay",
    )
    state = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="5",
                children=(
                    IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="7",
                        text="ust. 1, 2 i 4",
                    ),
                ),
            ),
        ),
    )

    result = replay_poland_operations(state, [operation], strict=True)

    assert not result.residuals
    assert result.steps[0].result.applied
    assert result.state.children[0].children[0].text == "ust. 1-4"


def test_repeal_list_replays_all_witnessed_targets_without_sibling_loss() -> None:
    parsed = parse_poland_amendment_clause(
        "5) uchyla się art. 5 i art. 6;",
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
        sequence=0,
    )
    result = replay_poland_operations(_body(), lowered.operations, strict=True)
    assert not result.residuals
    assert all(step.result.applied for step in result.steps)
    assert result.state.children == ()


def test_insert_replay_requires_unoccupied_exact_target() -> None:
    insert = _lower(
        "po art. 5 dodaje się art. 5a w brzmieniu: Art. 5a. inserted",
        source_id="DU/2025/22",
    )
    result = replay_poland_operations(_body(), [insert])
    assert result.steps[0].result.applied
    assert [child.label for child in result.state.children] == ["5", "5a", "6"]

    occupied = _lower(
        "po art. 5 dodaje się art. 5a w brzmieniu: Art. 5a. other",
        source_id="DU/2025/23",
    )
    blocked = replay_poland_operations(result.state, [occupied])
    assert not blocked.steps[0].result.applied
    assert blocked.state is result.state
    assert any(item.rule_id == "POLAND.REPLAY.INSERT_TARGET_OCCUPIED" for item in blocked.residuals)


def test_enumerated_range_replay_replaces_only_declared_members() -> None:
    parsed = parse_poland_amendment_clause(
        "w art. 5 pkt 1–3 otrzymują brzmienie: 1) A; 2) B; 3) C.",
        source_work_id="DU/2025/22-range",
        target_work_id="DU/2000/2",
    )
    assert parsed.instruction is not None
    lowered = lower_poland_instruction(
        parsed.instruction,
        PLLoweringContext(source_work_id="DU/2025/22-range", target_work_id="DU/2000/2"),
        sequence=0,
    )
    assert len(lowered.operations) == 3
    result = replay_poland_operations(_range_body(), lowered.operations, strict=True)

    assert not result.residuals
    section = result.state.children[0]
    assert [child.label for child in section.children] == ["1", "2", "3"]
    assert [child.text for child in section.children] == ["1) A;", "2) B;", "3) C."]
    assert result.state.children[1].text == "six"


def test_numeric_repeal_range_replays_only_declared_members() -> None:
    parsed = parse_poland_amendment_clause(
        "art. 73-76 skreśla się;",
        source_work_id="DU/1960/70-repeal-range-replay",
        target_work_id="DU/1939/476",
    )
    assert parsed.instruction is not None
    lowered = lower_poland_instruction(
        parsed.instruction,
        PLLoweringContext(
            source_work_id="DU/1960/70-repeal-range-replay",
            target_work_id="DU/1939/476",
        ),
        sequence=0,
    )
    state = IRNode(
        kind=IRNodeKind.BODY,
        children=tuple(
            IRNode(kind=IRNodeKind.SECTION, label=str(label), text=f"old-{label}")
            for label in range(73, 77)
        )
        + (IRNode(kind=IRNodeKind.SECTION, label="77", text="keep"),),
    )

    result = replay_poland_operations(state, lowered.operations, strict=True)

    assert not result.residuals
    assert all(step.result.applied for step in result.steps)
    assert [child.label for child in result.state.children] == ["77"]


def test_pre_marker_repeal_list_replays_only_declared_members() -> None:
    parsed = parse_poland_amendment_clause(
        "art. 219 i art. 225 skreśla się;",
        source_work_id="DU/1985/167-pre-marker-repeal-replay",
        target_work_id="DU/1982/113",
    )
    assert parsed.instruction is not None
    lowered = lower_poland_instruction(
        parsed.instruction,
        PLLoweringContext(
            source_work_id="DU/1985/167-pre-marker-repeal-replay",
            target_work_id="DU/1982/113",
        ),
        sequence=0,
    )
    state = IRNode(
        kind=IRNodeKind.BODY,
        children=tuple(
            IRNode(kind=IRNodeKind.SECTION, label=str(label), text=f"old-{label}")
            for label in (219, 225, 226)
        ),
    )

    result = replay_poland_operations(state, lowered.operations, strict=True)

    assert not result.residuals
    assert all(step.result.applied for step in result.steps)
    assert [child.label for child in result.state.children] == ["226"]


def test_plural_section_repeal_list_replays_only_declared_members() -> None:
    parsed = parse_poland_amendment_clause(
        "w art. 13 §§ 2, 3 i 4 skreśla się;",
        source_work_id="DU/1950/46-plural-section-repeal-replay",
        target_work_id="DU/1948/90",
    )
    assert parsed.instruction is not None
    lowered = lower_poland_instruction(
        parsed.instruction,
        PLLoweringContext(
            source_work_id="DU/1950/46-plural-section-repeal-replay",
            target_work_id="DU/1948/90",
        ),
        sequence=0,
    )
    state = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="13",
                children=tuple(
                    IRNode(kind=IRNodeKind.SECTION, label=str(label), text=f"old-{label}")
                    for label in (2, 3, 4, 5)
                ),
            ),
        ),
    )

    result = replay_poland_operations(state, lowered.operations, strict=True)

    assert not result.residuals
    assert all(step.result.applied for step in result.steps)
    assert [child.label for child in result.state.children[0].children] == ["5"]


def test_exact_text_replay_is_cardinality_checked() -> None:
    patch = _lower(
        'w art. 5 wyrazy „old” zastępuje się wyrazami „new”.',
        source_id="DU/2025/24",
    )
    result = replay_poland_operations(_body(), [patch])
    assert result.state.children[0].text == "new"

    ambiguous_body = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="5", text="old old"),),
    )
    blocked = replay_poland_operations(ambiguous_body, [patch])
    assert blocked.state is ambiguous_body
    assert any(item.rule_id == "POLAND.REPLAY.TEXT_SELECTOR_CARDINALITY" for item in blocked.residuals)


def test_exact_punctuation_replacement_replays_without_sibling_change() -> None:
    patch = _lower(
        "w art. 5 w ust. 2 kropkę zastępuje się średnikiem;",
        source_id="DU/1998/1-punctuation",
    )
    state = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="5",
                children=(
                    IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="2",
                        text="prefix. suffix",
                    ),
                ),
            ),
            IRNode(kind=IRNodeKind.SECTION, label="6", text="sibling."),
        ),
    )
    result = replay_poland_operations(state, [patch], strict=True)
    assert not result.residuals
    assert result.state.children[0].children[0].text == "prefix; suffix"
    assert result.state.children[1].text == "sibling."


def test_exact_text_delete_list_replays_each_witnessed_edit() -> None:
    parsed = parse_poland_amendment_clause(
        'w art. 5 skreśla się wyrazy „old” oraz „second”.',
        source_work_id="DU/1998/1-delete-list",
        target_work_id="DU/2000/2",
    )
    assert parsed.instruction is not None
    lowered = lower_poland_instruction(
        parsed.instruction,
        PLLoweringContext(
            source_work_id="DU/1998/1-delete-list",
            target_work_id="DU/2000/2",
        ),
        sequence=0,
    )
    assert len(lowered.operations) == 2
    state = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="5", text="old and second"),),
    )
    result = replay_poland_operations(state, lowered.operations, strict=True)
    assert not result.residuals
    assert result.state.children[0].text == " and "
    assert all(step.result.applied for step in result.steps)


def test_uchyla_sie_word_delete_replays_with_exact_cardinality() -> None:
    patch = _lower(
        'w art. 5 uchyla się wyrazy „old”.',
        source_id="DU/2012/1389-uchyla",
    )
    state = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="5", text="old and kept"),),
    )
    result = replay_poland_operations(state, [patch], strict=True)
    assert not result.residuals
    assert result.state.children[0].text == " and kept"
    assert result.steps[0].result.applied


def test_dry_run_is_non_mutating_and_conserves_rejection() -> None:
    replace = _lower("Art. 5 otrzymuje brzmienie: Art. 5. new", source_id="DU/2025/25")
    missing = _lower("uchyla się art. 9.", source_id="DU/2025/26")
    report = dry_run_poland_operations(_body(), [replace, missing])
    assert report.would_apply_count == 1
    assert report.rejected_count == 1
    assert report.rows[0].disposition is PLDryRunDisposition.WOULD_APPLY
    assert report.rows[1].disposition is PLDryRunDisposition.TARGET_ABSENT
    assert report.replay_authorized is False


def test_strict_replay_keeps_state_on_missing_target() -> None:
    missing = _lower("uchyla się art. 9.", source_id="DU/2025/27")
    before = _body()
    result = replay_poland_operations(before, [missing], strict=True)
    assert result.state is before
    assert not result.steps[0].result.applied


def test_pipeline_preserves_parse_lower_dry_run_and_replay_accounts() -> None:
    result = compile_poland_program(
        _body(),
        [
            PLSourceClause(
                source_work_id="DU/2025/28",
                target_work_id="DU/2000/2",
                text="Art. 5 otrzymuje brzmienie: Art. 5. pipeline",
            ),
            PLSourceClause(
                source_work_id="DU/2025/28",
                target_work_id="DU/2000/2",
                text="z chwilą spełnienia warunku zewnętrznego",
            ),
        ],
        source_work_id="DU/2025/28",
        target_work_id="DU/2000/2",
    )
    assert len(result.program.changes) == 1
    assert len(result.program.residuals) == 1
    assert result.dry_run.would_apply_count == 1
    assert result.replay.state.children[0].text == "Art. 5. pipeline"
    assert result.replay_authorized is False


@pytest.mark.parametrize(
    ("text", "rule_id"),
    [
        ("Nie uchyla się art. 5.", "POLAND.AST.NEGATED_AMENDMENT_MARKER"),
        ("Jeżeli warunek zostanie spełniony, uchyla się art. 5.",
         "POLAND.AST.STRUCTURAL_FRAME_UNPROVED"),
        ("W art. 5, gdy upłynie termin, uchyla się ust. 1.",
         "POLAND.AST.STRUCTURAL_FRAME_UNPROVED"),
        ("Po uzyskaniu zgody ministra uchyla się art. 5.",
         "POLAND.AST.STRUCTURAL_FRAME_UNPROVED"),
        ("Uchyla się art. 5, jeżeli minister zatwierdzi wniosek.",
         "POLAND.AST.STRUCTURAL_FRAME_UNPROVED"),
        ("Uchyla się art. 5 i art. 6 w przypadku wygaśnięcia pozwolenia.",
         "POLAND.AST.STRUCTURAL_FRAME_UNPROVED"),
        ("Art. 5–6 uchyla się pod warunkiem zgody ministra.",
         "POLAND.AST.STRUCTURAL_FRAME_UNPROVED"),
        ("Zdania pierwsze w art. 5–6 uchyla się.",
         "POLAND.AST.STRUCTURAL_FRAME_UNPROVED"),
        ("Zdania pierwsze w art. 5 i art. 6 uchyla się.",
         "POLAND.AST.STRUCTURAL_FRAME_UNPROVED"),
        ("Uchyla się art. 5–6.", "POLAND.AST.STRUCTURAL_FRAME_UNPROVED"),
        ("Art. 5, 6 i 7 uchyla się.", "POLAND.AST.STRUCTURAL_FRAME_UNPROVED"),
        ("Dodaje się, za zgodą ministra, art. 5a w brzmieniu: „Nowa norma.”",
         "POLAND.AST.INSERT_PAYLOAD_MISSING"),
        ("W zdaniu pierwszym art. 5 dodaje się ust. 1 w brzmieniu: „Nowy ustęp.”",
         "POLAND.AST.STRUCTURAL_FRAME_UNPROVED"),
        ("W art. 5 kropkę zastępuje się przecinkiem, po uzyskaniu zgody, i dodaje się art. 5a: „Nowe.”",
         "POLAND.AST.COMPOUND_PUNCTUATION_INSERT_INVALID"),
        ("W art. 5 dotychczasową treść oznacza się jako ust. 1 i dodaje się ust. 2 "
         "w brzmieniu: „2. Nowe.”, jeżeli wyda się pozwolenie.",
         "POLAND.AST.COMPOUND_RENUMBER_INSERT_UNADMITTED"),
        ("Zdania pierwsze art. 5 i art. 6 otrzymują brzmienie: 5) A; 6) B.",
         "POLAND.AST.STRUCTURAL_FRAME_UNPROVED"),
        ("Art. 5–6 otrzymują brzmienie: 5) A; 6) B; uchyla się art. 7.",
         "POLAND.AST.RANGE_REQUIRES_ENUMERATION"),
        ("W art. 5 z wyjątkiem zdań warunkowych ust. 1 i 2 otrzymują brzmienie: „1. A.” „2. B.”",
         "POLAND.AST.STRUCTURAL_FRAME_UNPROVED"),
        ("Dotychczasowy art. 5 po uzyskaniu zgody oznacza się jako art. 5a.",
         "POLAND.AST.STRUCTURAL_FRAME_UNPROVED"),
        ("W art. 5 zdanie pierwsze otrzymuje brzmienie: „Nowe zdanie.”",
         "POLAND.AST.WHOLE_REPLACEMENT_SCOPE_UNPROVED"),
        ("Z wyjątkiem przepisów przejściowych art. 5 otrzymuje brzmienie: „Nowe.”",
         "POLAND.AST.WHOLE_REPLACEMENT_SCOPE_UNPROVED"),
        ("Art. 5 otrzymuje brzmienie: „Nowe zdanie.”; uchyla się art. 6.",
         "POLAND.AST.REPLACE_UNIT_INCOMPLETE"),
        ("Art. 5 otrzymuje brzmienie: Nowe zdanie; uchyla się art. 6.",
         "POLAND.AST.REPLACE_UNIT_INCOMPLETE"),
        ("Art. 5 otrzymuje brzmienie po spełnieniu warunku: nowe zdanie.",
         "POLAND.AST.REPLACE_UNIT_INCOMPLETE"),
        ("W art. 5 nie dodaje się wyrazu „nowy”.", "POLAND.AST.NEGATED_AMENDMENT_MARKER"),
        ("uchyla się art. 5 ust. 1.", "POLAND.AST.REPEAL_TARGET_LIST_UNADMITTED"),
        (
            "W art. 5 ustawy z dnia 1 stycznia 2000 r. o „innym celu” skreśla się wyraz „old”.",
            "POLAND.AST.GOVERNING_ACT_UNPROVED",
        ),
        (
            "W art. 5 „Nagłówek” otrzymuje brzmienie: „Art. 5. nowe”.",
            "POLAND.AST.NAMED_PROVISION_SELECTOR_UNADMITTED",
        ),
    ],
)
def test_public_program_protects_article_from_unproved_amendment(text: str, rule_id: str) -> None:
    before = _body()
    result = compile_poland_program(
        before, [PLSourceClause("DU/2025/28", "DU/2000/2", text)],
        source_work_id="DU/2025/28", target_work_id="DU/2000/2", strict=True,
    )

    assert result.replay.state is before
    assert result.replay.steps == ()
    (residual,) = result.program.residuals
    assert residual.rule_id == rule_id
    assert residual.source_text == text


def test_public_program_rejects_clause_from_another_target_work() -> None:
    before = _body()
    with pytest.raises(PLAmendmentParseError, match="target_work_id does not match"):
        compile_poland_program(
            before, [PLSourceClause("DU/2025/28", "DU/2000/5", "uchyla się art. 5.")],
            source_work_id="DU/2025/28", target_work_id="DU/2000/2", strict=True,
        )
    assert before.children[0].text == "old"


def test_replacement_wording_owns_its_quoted_verbs_in_strict_replay() -> None:
    wording = "Jeżeli ustawa stanowi inaczej, nie uchyla się art. 6."
    result = compile_poland_program(
        _body(), [PLSourceClause("DU/2025/28", "DU/2000/2", f"Art. 5 otrzymuje brzmienie: „{wording}”.")],
        source_work_id="DU/2025/28", target_work_id="DU/2000/2", strict=True,
    )
    assert len(result.replay.steps) == 1
    assert result.replay.steps[0].operation.action is StructuralAction.REPLACE
    assert [(node.label, node.text) for node in result.replay.state.children] == [("5", wording), ("6", "six")]


def test_inserted_wording_cannot_change_the_action_on_a_sibling() -> None:
    wording = "Art. 5a. Uchyla się art. 6."
    result = compile_poland_program(
        _body(), [PLSourceClause(
            "DU/2025/28", "DU/2000/2", f"Po art. 5 dodaje się art. 5a w brzmieniu: „{wording}”.",
        )],
        source_work_id="DU/2025/28", target_work_id="DU/2000/2", strict=True,
    )
    assert result.program.residuals == ()
    assert [step.operation.action for step in result.replay.steps] == [StructuralAction.INSERT]
    assert {node.label: node.text for node in result.replay.state.children} == {
        "5": "old", "5a": wording, "6": "six",
    }


def test_locative_container_does_not_replace_the_inserted_or_repealed_unit() -> None:
    before = _body()
    result = compile_poland_program(
        before, [
            PLSourceClause(
                "DU/2025/28", "DU/2000/2",
                "W art. 5 dodaje się nowy ust. 1 w brzmieniu: „1. Pierwszy.”",
            ),
            PLSourceClause(
                "DU/2025/28", "DU/2000/2",
                "W art. 5 uchyla się ust. 1.",
            ),
        ],
        source_work_id="DU/2025/28", target_work_id="DU/2000/2", strict=True,
    )
    assert result.program.residuals == ()
    assert [
        (step.operation.action, str(step.operation.target), step.result.applied)
        for step in result.replay.steps
    ] == [
        (StructuralAction.INSERT, "section:5/subsection:1", True),
        (StructuralAction.REPEAL, "section:5/subsection:1", True),
    ]
    assert [(child.label, child.text) for child in result.replay.state.children] == [("5", "old"), ("6", "six")]
    assert result.replay.state.children[0].children == ()


def test_public_program_preserves_negation_in_the_replacement_words() -> None:
    authored = "Nie uchyla się art. 6."
    result = compile_poland_program(
        _body(), [PLSourceClause(
            "DU/2025/28", "DU/2000/2", f"W art. 5 wyraz „old” zastępuje się wyrazem „{authored}”.",
        )],
        source_work_id="DU/2025/28", target_work_id="DU/2000/2", strict=True,
    )

    assert result.replay.state.children[0].text == authored
    assert result.replay.state.children[1].text == "six"


def test_pipeline_binds_unique_chapter_context_before_replay() -> None:
    state = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="I",
                children=(
                    IRNode(kind=IRNodeKind.SECTION, label="44", text="old"),
                ),
            ),
        ),
    )
    operation = LegalOperation(
        op_id="DU/2011/676:replace",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "44"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="44", text="new"),
    )
    binding = bind_poland_operation_targets(state, (operation,))
    replay = replay_poland_operations(state, binding.operations)

    assert not replay.residuals
    assert replay.steps[0].result.applied
    assert replay.state.children[0].children[0].text == "new"


def test_insert_anchor_binding_preserves_contextual_parent() -> None:
    state = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="I",
                children=(IRNode(kind=IRNodeKind.SECTION, label="5", text="five"),),
            ),
        ),
    )
    operation = LegalOperation(
        op_id="DU/2025/insert-context",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "5a"),)),
        anchor=LegalAddress(path=(("section", "5"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="5a", text="inserted"),
    )
    binding = bind_poland_operation_targets(state, (operation,))
    replay = replay_poland_operations(state, binding.operations)

    assert not replay.residuals
    assert replay.steps[0].result.applied
    chapter = replay.state.children[0]
    assert [child.label for child in chapter.children] == ["5", "5a"]
    assert chapter.children[1].text == "inserted"


def test_insert_with_absent_anchor_cannot_fall_back_to_root() -> None:
    operation = LegalOperation(
        op_id="DU/2025/insert-anchor-absent",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("subsection", "13a"),)),
        anchor=LegalAddress(path=(("section", "1"), ("subsection", "13"))),
        payload=IRNode(kind=IRNodeKind.SUBSECTION, label="13a", text="inserted"),
    )
    result = replay_poland_operations(
        IRNode(kind=IRNodeKind.BODY),
        [operation],
        strict=True,
    )

    assert not result.steps[0].result.applied
    assert result.residuals[0].rule_id == "POLAND.REPLAY.INSERT_ANCHOR_ABSENT"


def test_insert_after_applied_repeal_uses_declared_parent_recovery() -> None:
    state = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="27",
                children=(IRNode(kind=IRNodeKind.SUBSECTION, label="2a", text="old"),),
            ),
        ),
    )
    repeal = _lower(
        "w art. 27 uchyla się ust. 2a,",
        source_id="DU/2011/676-repeal-insert",
    )
    insert = _lower(
        'w art. 27 po ust. 2a dodaje się ust. 2b w brzmieniu: "2b. new",',
        source_id="DU/2011/676-repeal-insert",
    )

    result = replay_poland_operations(state, [repeal, insert], strict=True)

    assert all(step.result.applied for step in result.steps)
    assert not result.residuals
    assert any(
        finding.rule_id == "POLAND.REPLAY.INSERT_AFTER_REPEALED_ANCHOR"
        for finding in result.findings
    )
    assert [child.label for child in result.state.children[0].children] == ["2b"]


def test_insert_after_repeal_does_not_cross_parent_context() -> None:
    state = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(kind=IRNodeKind.SECTION, label="26", text="old"),
            IRNode(kind=IRNodeKind.SECTION, label="27"),
        ),
    )
    anchor = LegalAddress(path=(("section", "26"),))
    repeal = LegalOperation(
        op_id="DU/2011/676:repeal-26",
        sequence=0,
        action=StructuralAction.REPEAL,
        target=anchor,
    )
    insert = LegalOperation(
        op_id="DU/2011/676:insert-27a",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "27"), ("subsection", "27a"))),
        anchor=anchor,
        payload=IRNode(kind=IRNodeKind.SUBSECTION, label="27a", text="new"),
    )

    result = replay_poland_operations(state, [repeal, insert])

    assert result.steps[0].result.applied
    assert not result.steps[1].result.applied
    assert any(
        item.rule_id == "POLAND.REPLAY.INSERT_ANCHOR_ABSENT"
        for item in result.residuals
    )
    assert [child.label for child in result.state.children] == ["27"]


def test_pipeline_replays_punctuation_insert_sequence() -> None:
    state = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="5",
                children=(IRNode(kind=IRNodeKind.ITEM, label="2", text="old."),),
            ),
        ),
    )
    result = compile_poland_program(
        state,
        [
            PLSourceClause(
                source_work_id="DU/2013/1451-sequence",
                target_work_id="DU/2012/1474",
                text=(
                    'w art. 5 w pkt 2 kropkę zastępuje się średnikiem i dodaje się pkt 3 '
                    'w brzmieniu: „3) nowy”.'
                ),
            )
        ],
        source_work_id="DU/2013/1451-sequence",
        target_work_id="DU/2012/1474",
    )

    assert not result.program.residuals
    assert not result.lowered.residuals
    assert [operation.action for operation in result.lowered.operations] == [
        StructuralAction.TEXT_PATCH,
        StructuralAction.INSERT,
    ]
    assert all(step.result.applied for step in result.replay.steps)
    assert result.replay.state.children[0].children[0].text == "old;"
    assert result.replay.state.children[0].children[1].label == "3"
    assert result.replay.state.children[0].children[1].text == "3) nowy"


def test_pipeline_replays_punctuation_text_insert_sequence() -> None:
    state = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="83",
                children=(IRNode(kind=IRNodeKind.ITEM, label="2", text="old."),),
            ),
        ),
    )
    result = compile_poland_program(
        state,
        [
            PLSourceClause(
                source_work_id="DU/1960/70-punctuation-text-replay",
                target_work_id="DU/1939/476",
                text=(
                    'w art. 83 pkt 2 kropkę zastępuje się przecinkiem i dodaje się '
                    'słowa „jeśli byli zatrudnieni.” ;'
                ),
            )
        ],
        source_work_id="DU/1960/70-punctuation-text-replay",
        target_work_id="DU/1939/476",
        strict=True,
    )

    assert not result.program.residuals
    assert not result.lowered.residuals
    assert not result.binding.residuals
    assert not result.replay.residuals
    assert result.replay.state.children[0].children[0].text == (
        "old, jeśli byli zatrudnieni."
    )


def test_pipeline_replays_existing_content_wrap_then_paragraph_insert() -> None:
    state = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="8", text="old section text"),),
    )
    result = compile_poland_program(
        state,
        [
            PLSourceClause(
                source_work_id="DU/2012/673-wrap",
                target_work_id="DU/2011/1",
                text=(
                    'w § 8 dotychczasową treść oznacza się jako ust. 1 i dodaje się ust. 2 '
                    'w brzmieniu: „2. Nowy obowiązek.”'
                ),
            )
        ],
        source_work_id="DU/2012/673-wrap",
        target_work_id="DU/2011/1",
        strict=True,
    )

    assert not result.program.residuals
    assert not result.lowered.residuals
    assert not result.binding.residuals
    assert not result.replay.residuals
    section = result.replay.state.children[0]
    assert section.kind is IRNodeKind.SECTION
    assert section.label == "8"
    assert section.text == ""
    assert [child.label for child in section.children] == ["1", "2"]
    assert section.children[0].text == "old section text"
    assert section.children[1].text == "2. Nowy obowiązek."


def test_pipeline_replays_full_form_paragraph_insert_with_scope() -> None:
    state = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                children=(IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="old"),),
            ),
        ),
    )
    result = compile_poland_program(
        state,
        [
            PLSourceClause(
                source_work_id="DU/1927/298-full-form-replay",
                target_work_id="DU/1920/1",
                text='w art. 1 dodaje się ustęp 3: „Nowy ustęp.”',
            )
        ],
        source_work_id="DU/1927/298-full-form-replay",
        target_work_id="DU/1920/1",
        strict=True,
    )

    assert not result.program.residuals
    assert not result.lowered.residuals
    assert not result.binding.residuals
    assert not result.replay.residuals
    assert result.replay.steps[0].result.applied
    article = result.replay.state.children[0]
    assert [child.label for child in article.children] == ["2", "3"]
    assert article.children[1].text == "Nowy ustęp."


def test_pipeline_replays_parenthesized_paragraph_insert() -> None:
    state = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="255",
                children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="old"),),
            ),
        ),
    )
    result = compile_poland_program(
        state,
        [
            PLSourceClause(
                source_work_id="DU/1939/476-parenthesized-replay",
                target_work_id="DU/1938/1",
                text=(
                    'w art. 255 dodaje się ust. (2) o brzmieniu: '
                    '„(2) Władza nadzorcza.”'
                ),
            )
        ],
        source_work_id="DU/1939/476-parenthesized-replay",
        target_work_id="DU/1938/1",
        strict=True,
    )

    assert not result.program.residuals
    assert not result.lowered.residuals
    assert not result.binding.residuals
    assert not result.replay.residuals
    article = result.replay.state.children[0]
    assert [child.label for child in article.children] == ["1", "2"]


def test_pipeline_replays_existing_content_section_wrap_then_insert() -> None:
    state = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="7", text="old section"),),
    )
    result = compile_poland_program(
        state,
        [
            PLSourceClause(
                source_work_id="DU/1960/70-section-wrap-replay",
                target_work_id="DU/1939/476",
                text=(
                    'w art. 7 dotychczasową treść oznacza się jako § 1 i dodaje się § 2 '
                    'w brzmieniu: „§ 2. Nowa treść.”'
                ),
            )
        ],
        source_work_id="DU/1960/70-section-wrap-replay",
        target_work_id="DU/1939/476",
        strict=True,
    )

    assert not result.program.residuals
    assert not result.lowered.residuals
    assert not result.binding.residuals
    assert not result.replay.residuals
    article = result.replay.state.children[0]
    assert article.kind is IRNodeKind.SECTION
    assert article.label == "7"
    assert article.text == ""
    assert [child.label for child in article.children] == ["1", "2"]
    assert [child.kind for child in article.children] == [
        IRNodeKind.SECTION,
        IRNodeKind.SECTION,
    ]
    assert article.children[0].text == "old section"
    assert article.children[1].text == "§ 2. Nowa treść."


def test_pipeline_replays_position_insertion_against_subsection_witness() -> None:
    state = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="13", text="13. old"),),
    )
    result = compile_poland_program(
        state,
        [
            PLSourceClause(
                source_work_id="DU/2013/590",
                target_work_id="DU/2013/39",
                text=(
                    'po poz. 13 dodaje się poz. 13a w brzmieniu: '
                    '„ 13a. Benazir YG ” ;'
                ),
            )
        ],
        source_work_id="DU/2013/590",
        target_work_id="DU/2013/39",
    )

    assert not result.program.residuals
    assert not result.lowered.residuals
    assert result.replay.steps[0].result.applied
    assert result.replay.state.children[1].label == "13a"
    assert result.replay.state.children[1].kind is IRNodeKind.SUBSECTION


def test_renumber_binding_binds_vacant_destination_parent_only() -> None:
    state = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="I",
                children=(IRNode(kind=IRNodeKind.SECTION, label="5", text="five"),),
            ),
        ),
    )
    operation = LegalOperation(
        op_id="DU/2025/renumber-context",
        sequence=0,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("section", "5"),)),
        destination=LegalAddress(path=(("section", "5a"),)),
    )
    binding = bind_poland_operation_targets(state, (operation,))

    assert not any(f.component.value == "destination" for f in binding.residuals)
    assert binding.operations[0].destination is not None
    assert binding.operations[0].destination.path == (
        ("chapter", "I"),
        ("section", "5a"),
    )
    replay = replay_poland_operations(state, binding.operations)
    assert replay.steps[0].result.applied
    assert replay.state.children[0].children[0].label == "5a"
