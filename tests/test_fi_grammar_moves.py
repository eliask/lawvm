"""Worked examples for the SIIRTAA (move / renumber) recognizer family.

Each move recognizer is a faithful port of one context-free helper in the
retired surface parser (``_parse_cross_verb_move_tail``,
``_parse_relabel_from_context``, ``_leading_move_destination_part``,
``_inline_move_clause_tail_destination``). The objective ground truth is the old
helper's output on the IDENTICAL filtered token stream, recorded before the
parser was deleted: these tests assert the recognizer + emitter reproduce the
old helper's node fields AND its final cursor position (including its
rewind-vs-advance behavior) byte-for-byte.

There is no standalone single-SIIRTAA-verb-group clause subset in the corpus
(every move clause is entangled with the jolloin renumber path, cross-verb-group
context, or sibling verb-group families), so the differential is asserted at the
recognizer-helper level rather than via a full-clause comparison.
"""

from dataclasses import asdict, is_dataclass
from typing import Optional

import pytest

from lawvm.finland.johtolause.grammar import moves
from lawvm.finland.johtolause.grammar.diff import _jsonify
from lawvm.finland.johtolause.grammar.parser import parse
from lawvm.core.recognizer import Cursor
from lawvm.finland.johtolause.grammar.sections import _Scan
from lawvm.finland.johtolause.lexer import tokenize
from lawvm.finland.johtolause.scan import apply_annotations_with_jolloin_pairs
from lawvm.finland.johtolause.surface_model import (
    SurfaceTargetRef,
    SurfaceWitness,
    TargetKind,
)
from lawvm.finland.source_verb import SourceVerb
from tests.fixtures.fi_retired_surface_parser import retired_value

def _tokens(text: str):
    raw = tokenize(text)
    toks, _ = apply_annotations_with_jolloin_pairs(raw)
    return toks


def _scan(text: str) -> _Scan:
    return _Scan(Cursor(_tokens(text)))


def test_observation_cannot_supply_a_grammar_group() -> None:
    prefilled = parse(_tokens("kumotaan 987 §.")).verb_groups
    observed = list(prefilled)
    expected = parse(_tokens("kumotaan 6 §."))
    assert parse(_tokens("kumotaan 6 §."), observe_groups=observed.extend) == expected
    assert tuple(observed) == (*prefilled, *expected.verb_groups)


def _node_fields(node: object) -> Optional[dict]:
    if node is None:
        return None
    assert is_dataclass(node) and not isinstance(node, type)
    fields = _jsonify(asdict(node))
    assert isinstance(fields, dict)
    return fields


def _old_helper(kind: str, text: str) -> tuple[int, object]:
    """The retired helper's (final cursor position, result) for ``text``."""
    recorded = retired_value(kind, text)
    assert isinstance(recorded, list) and len(recorded) == 2
    pos, value = recorded
    assert isinstance(pos, int)
    return pos, value


# ---------------------------------------------------------------------------
# Cross-verb move retarget: [muutettu] N § M lukuun.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "muutettu 85 b § 9 lukuun",
        "85 b § 9 lukuun",
        "muutettu 85 b §, 9 lukuun",
        "5 § 3 lukuun",
    ],
)
def test_cross_verb_move_matches_old(text: str) -> None:
    old_pos, old = _old_helper("cross_verb_move_tail", text)
    assert old is not None

    scan = _scan(text)
    parsed = moves.recognize_cross_verb_move_tail(scan)
    assert parsed is not None
    new_nodes = moves.emit_cross_verb_move_nodes(parsed)
    assert len(new_nodes) == 1

    assert _node_fields(new_nodes[0]) == old
    assert scan.pos == old_pos


# ---------------------------------------------------------------------------
# Direct relabel from context: [N luvun] M §:ksi.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "7 luvun 61 §:ksi",
        "61 §:ksi",
        "5 luvun 9 §:ksi",
    ],
)
def test_relabel_matches_old(text: str) -> None:
    old_pos, old = _old_helper("relabel_from_context", text)
    assert old is not None

    scan = _scan(text)
    parsed = moves.recognize_relabel_from_context(scan)
    assert parsed is not None
    new_nodes = moves.emit_relabel_nodes(parsed)
    assert len(new_nodes) == 1

    assert _node_fields(new_nodes[0]) == old
    assert scan.pos == old_pos


# ---------------------------------------------------------------------------
# Leading move destination part: N osaan [,].
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text,expected",
    [
        ("I osaan, 5 §", "I"),
        ("I osaan 5", "I"),
        ("II osaan,", "II"),
    ],
)
def test_leading_move_part_matches_old(text: str, expected: str) -> None:
    old_pos, old = _old_helper("leading_move_destination_part", text)

    scan = _scan(text)
    parsed = moves.recognize_leading_move_destination_part(scan)

    assert old == expected
    assert parsed is not None
    assert parsed.destination_part == old
    assert scan.pos == old_pos


# ---------------------------------------------------------------------------
# Inline move tail: , jotka samalla siirretään N lukuun / N osaan.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text,expected",
    [
        (", jotka samalla siirretään 5 lukuun", ("5", "")),
        ("jotka samalla siirretään 5 lukuun", ("5", "")),
        (", jotka samalla siirretään I osaan", ("", "I")),
    ],
)
def test_inline_move_tail_matches_old(text: str, expected: tuple[str, str]) -> None:
    old_pos, recorded = _old_helper("inline_move_tail_destination", text)
    assert isinstance(recorded, list)
    old = tuple(recorded)

    scan = _scan(text)
    parsed = moves.recognize_inline_move_tail(scan)

    assert old == expected
    assert parsed is not None
    assert (parsed.destination_chapter, parsed.destination_part) == old
    assert scan.pos == old_pos


@pytest.mark.parametrize(
    "text,expected_start",
    [
        ("johon samalla siirretään 10 §", 0),
        (", johon siirretään muutettu 11 §", 1),
    ],
)
def test_relative_move_destination_bridge_stops_before_typed_verb(
    text: str, expected_start: int
) -> None:
    scan = _scan(text)
    parsed = moves.recognize_relative_move_destination_bridge(scan)

    assert parsed is not None
    assert parsed.span.start == expected_start
    next_token = scan.peek()
    assert next_token is not None
    assert next_token.verb_code is SourceVerb.SIIRTAA
    # The bridge is syntax evidence only; the ordinary SIIRTAA recognizer owns
    # the target at the cursor left by this helper.
    assert scan.pos == parsed.span.end


def test_relative_move_destination_bridge_rejects_completed_past_tense() -> None:
    scan = _scan("johon samalla on siirretty 10 §")

    assert moves.recognize_relative_move_destination_bridge(scan) is None
    assert scan.pos == 0


@pytest.mark.parametrize("same_time", ["samalla ", ""])
def test_coordinated_section_move_binds_exact_adjacent_subjects(
    same_time: str,
) -> None:
    scan = _scan(
        f"joista 33 ja 34 § {same_time}siirretään 5 lukuun"
    )
    parsed = moves.recognize_coordinated_section_move(scan)

    assert parsed is not None
    assert parsed.form is moves.MoveForm.COORDINATED_SECTION
    assert parsed.source_section_labels == ("33", "34")
    assert parsed.destination_chapter == "5"
    assert parsed.source_subject_span is not None
    assert (
        parsed.source_subject_span.start,
        parsed.source_subject_span.end,
    ) == (1, 5)

    antecedents = [
        SurfaceTargetRef(
            kind=TargetKind.SECTION,
            label=label,
            witness=SurfaceWitness(
                rule_id="fi.section_ref",
                source_span=(0, 1),
            ),
        )
        for label in ("31", "32", "33", "34")
    ]
    validation = moves.validate_coordinated_section_move(
        parsed,
        antecedents,
        SourceVerb.MUUTTAA,
    )
    assert validation.rejection is None
    assert validation.accepted is not None

    emitted = moves.emit_coordinated_section_move_nodes(
        validation.accepted
    )
    assert [
        (
            node.label,
            node.chapter,
            node.renumber_dest,
            node.renumber_dest_chapter,
            node.move_clause_target_unit_kind,
            node.witness.rule_id if node.witness is not None else "",
            node.witness.source_span if node.witness is not None else None,
        )
        for node in emitted
        if isinstance(node, SurfaceTargetRef)
    ] == [
        (
            "33",
            "",
            "33",
            "5",
            "chapter",
            "fi.coordinated_same_label_section_move",
            (1, 5),
        ),
        (
            "34",
            "",
            "34",
            "5",
            "chapter",
            "fi.coordinated_same_label_section_move",
            (1, 5),
        ),
    ]


def test_coordinated_section_move_rejects_non_antecedent_subject() -> None:
    parsed = moves.recognize_coordinated_section_move(
        _scan("joista 33 ja 35 § samalla siirretään 5 lukuun")
    )
    assert parsed is not None
    antecedents = [
        SurfaceTargetRef(
            kind=TargetKind.SECTION,
            label=label,
            witness=SurfaceWitness(
                rule_id="fi.section_ref",
                source_span=(0, 1),
            ),
        )
        for label in ("31", "32", "33", "34")
    ]

    validation = moves.validate_coordinated_section_move(
        parsed,
        antecedents,
        SourceVerb.MUUTTAA,
    )

    assert validation.accepted is None
    assert (
        validation.rejection
        is moves.CoordinatedMoveRejection.SUBJECT_NOT_EXACT_ANTECEDENT
    )


# ---------------------------------------------------------------------------
# Negative tests — shapes the family correctly DECLINES (None, no advance).
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "recognizer,text",
    [
        # cross-verb needs a LUKU:ILL destination, not a part.
        (moves.recognize_cross_verb_move_tail, "muutettu 85 b § 9 osaan"),
        # relabel needs the §:ksi translative, not a bare §.
        (moves.recognize_relabel_from_context, "61 §"),
        # inline tail requires the SIIRTAA verb, not MUUTTAA.
        (moves.recognize_inline_move_tail, ", jotka samalla muutetaan 5 lukuun"),
        # inline tail requires a LUKU/OSA:ILL destination, not a bare §.
        (moves.recognize_inline_move_tail, ", jotka samalla siirretään 5 §"),
    ],
)
def test_declines_and_rewinds(recognizer, text: str) -> None:
    scan = _scan(text)
    start = scan.pos
    parsed = recognizer(scan)
    assert parsed is None
    assert scan.pos == start  # recoverable failure rewound the cursor


def test_emit_moves_nodes_dispatch() -> None:
    # The standalone forms emit nodes; the carrier-only forms emit nothing.
    cross = moves.recognize_cross_verb_move_tail(_scan("muutettu 85 b § 9 lukuun"))
    assert cross is not None
    assert len(moves.emit_moves_nodes(cross)) == 1

    relabel = moves.recognize_relabel_from_context(_scan("61 §:ksi"))
    assert relabel is not None
    assert len(moves.emit_moves_nodes(relabel)) == 1

    inline = moves.recognize_inline_move_tail(_scan(", jotka samalla siirretään 5 lukuun"))
    assert inline is not None
    assert moves.emit_moves_nodes(inline) == []  # carrier-only: retags a batch
