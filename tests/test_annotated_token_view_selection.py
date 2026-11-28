"""AnnotatedTokenView keeps omitted and explicit-empty selections apart."""

from dataclasses import replace

from lawvm.core.token_tape import (
    AnnotatedTokenView,
    TokenAnnotation,
    TokenLexeme,
    TokenTape,
    VisibleIndexSelection,
)


def _tape() -> TokenTape:
    return TokenTape(
        source_text="one two",
        lexemes=(
            TokenLexeme(text="one", lemma="one", category="word"),
            TokenLexeme(text="two", lemma="two", category="word"),
        ),
    )


def test_replace_keeps_omitted_selection_covering_the_tape() -> None:
    tape = _tape()
    omitted = AnnotatedTokenView(tape=tape)
    annotation = TokenAnnotation(annotation_id="ann", kind="span", start=0, end=1, sentinel_kind="SPAN")

    replaced = replace(omitted)
    replaced_annotation = replace(omitted, annotations=(annotation,))

    assert omitted.visible_indices is VisibleIndexSelection.OMITTED
    assert omitted.index_selection() is VisibleIndexSelection.OMITTED
    assert [lexeme.text for lexeme in replaced.structural_view()] == ["one", "two"]
    assert replaced.index_selection() is VisibleIndexSelection.OMITTED
    assert replaced.visible_indices is VisibleIndexSelection.OMITTED
    structural, view_to_raw = replaced_annotation.structural_view_with_map()
    assert [lexeme.text for lexeme in structural] == ["SPAN", "two"]
    assert view_to_raw == ((0, 1), (1, 2))
    assert replaced_annotation.index_selection() is VisibleIndexSelection.OMITTED


def test_replace_keeps_explicit_empty_selection_empty() -> None:
    tape = _tape()
    explicit_empty = AnnotatedTokenView(tape=tape, visible_indices=())
    annotation = TokenAnnotation(annotation_id="ann", kind="span", start=0, end=1, sentinel_kind="SPAN")

    replaced = replace(explicit_empty)
    replaced_annotation = replace(explicit_empty, annotations=(annotation,))

    assert explicit_empty.visible_indices == ()
    assert explicit_empty.index_selection() is VisibleIndexSelection.EXPLICIT
    assert replaced.structural_view() == ()
    assert replaced.index_selection() is VisibleIndexSelection.EXPLICIT
    assert replaced_annotation.structural_view() == ()
    assert replaced_annotation.visible_count() == 0


def test_replace_keeps_explicit_index_selection() -> None:
    tape = _tape()
    explicit_one = AnnotatedTokenView(tape=tape, visible_indices=(0,))

    replaced = replace(explicit_one)
    replaced_schema = replace(explicit_one, view_schema="lawvm.annotated_token_view.v1")

    assert [lexeme.text for lexeme in replaced.structural_view()] == ["one"]
    assert replaced.visible_indices == (0,)
    assert replaced.index_selection() is VisibleIndexSelection.EXPLICIT
    assert [lexeme.text for lexeme in replaced_schema.structural_view()] == ["one"]
    assert replaced_schema.to_dict()["visible_indices"] == [0]
