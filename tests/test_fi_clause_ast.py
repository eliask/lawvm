"""Tests for ClauseAST construction from ParsedOp lists.

Covers:
  - Simple single-verb case
  - Multi-verb case
  - Scoped case (chapter context → ScopedBlock)
  - Renumber (verb=S → LabelAmend)
  - extract_ops_diagnostic emits clause_ast field
  - Typed enum accessors (Pro #16 Step 3)
"""

from dataclasses import fields
import pytest

from lawvm.core.clause_ast import (
    CLAUSE_AST_UNSUPPORTED_GENERIC_LOWERING_KIND,
    CLAUSE_AST_UNSUPPORTED_GENERIC_LOWERING_RULE_ID,
    ClauseAST,
    ClauseAstLoweringDiagnostic,
    ItemShiftClause,
    LabelAmend,
    MetaClause,
    NamedRowClause,
    RefAmend,
    ScopedBlock,
    TextAmend,
    VerbGroup,
    clause_ast_to_legal_ops_with_diagnostics,
    clause_node_to_legal_operation,
    legal_op_to_clause_node,
)
from lawvm.core.ir import LegalAddress, LegalOperation, TextPatchSpec, TextSelector
from lawvm.core.parse_witness import ParseWitness, ResolutionWitness
from lawvm.core.semantic_types import FacetKind, LabelAction, MetaClauseKind, StructuralAction, TextPatchKindEnum
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.finland.johtolause.api import infer_move_clause_target_unit_kind
from lawvm.finland.johtolause.parsed_op_clause_ast import build_clause_ast, parsed_op_to_clause_node
from lawvm.finland.johtolause.types import ParsedOp
from lawvm.finland.johtolause.diagnostics import extract_ops_diagnostic
from typing import Any, Optional, cast

def _op(
    verb: str,
    kind: str,
    number: str,
    chapter: str = "",
    momentti: int = 0,
    item: str = "",
    facet: Optional[FacetKind] = None,
    part: str = "",
    special: str = "",
) -> ParsedOp:
    """Construct a minimal ParsedOp for testing."""
    return ParsedOp(
        verb=verb,
        kind=kind,
        chapter=chapter,
        number=number,
        momentti=momentti,
        item=item,
        facet=facet,
        raw="",
        part=part,
        special=special,
    )


def test_clause_ast_lowering_diagnostic_to_dict_uses_typed_wire_fields() -> None:
    diagnostic = ClauseAstLoweringDiagnostic(
        kind=CLAUSE_AST_UNSUPPORTED_GENERIC_LOWERING_KIND,
        rule_id=CLAUSE_AST_UNSUPPORTED_GENERIC_LOWERING_RULE_ID,
        phase="lowering",
        family="lowering_filter",
        node_kind="MetaClause",
        sequence=1,
        reason="unsupported generic node",
        blocking=True,
        strict_disposition="block",
        quirks_disposition=QuirksDisposition.RECORD,
        scope=LegalAddress(path=(("section", "1"),)),
        detail="meta_kind=other",
    )

    assert diagnostic.to_dict() == {
        "kind": CLAUSE_AST_UNSUPPORTED_GENERIC_LOWERING_KIND,
        "rule_id": CLAUSE_AST_UNSUPPORTED_GENERIC_LOWERING_RULE_ID,
        "phase": "lowering",
        "family": "lowering_filter",
        "node_kind": "MetaClause",
        "sequence": 1,
        "reason": "unsupported generic node",
        "blocking": True,
        "strict_disposition": "block",
        "quirks_disposition": "record",
        "scope": "section:1",
        "detail": "meta_kind=other",
    }


# ---------------------------------------------------------------------------
# Test 1: single-verb, single-section → one VerbGroup, one RefAmend
# ---------------------------------------------------------------------------


def test_single_verb_single_section():
    """muutetaan 6 § → ClauseAST with one VerbGroup(replace), one RefAmend."""
    ops = [_op("M", "P", "6")]
    ast = build_clause_ast(ops, "muutetaan 6 §")

    assert isinstance(ast, ClauseAST)
    assert ast.source_text == "muutetaan 6 §"
    assert len(ast.verb_groups) == 1

    vg = ast.verb_groups[0]
    assert isinstance(vg, VerbGroup)
    assert vg.verb == StructuralAction.REPLACE
    assert isinstance(vg.verb, StructuralAction)
    assert len(vg.nodes) == 1

    node = vg.nodes[0]
    assert isinstance(node, RefAmend)
    assert node.action == StructuralAction.REPLACE
    assert node.target == LegalAddress(path=(("section", "6"),))


# ---------------------------------------------------------------------------
# Test 2: multi-verb → two VerbGroups in order
# ---------------------------------------------------------------------------


def test_multi_verb():
    """kumotaan 16 §, muutetaan 6 § → two VerbGroups (repeal, replace)."""
    ops = [_op("K", "P", "16"), _op("M", "P", "6")]
    ast = build_clause_ast(ops, "kumotaan 16 §, muutetaan 6 §")

    assert len(ast.verb_groups) == 2

    vg_repeal = ast.verb_groups[0]
    assert vg_repeal.verb == StructuralAction.REPEAL
    assert len(vg_repeal.nodes) == 1
    repeal_node = vg_repeal.nodes[0]
    assert isinstance(repeal_node, RefAmend)
    assert repeal_node.action == StructuralAction.REPEAL
    assert repeal_node.target == LegalAddress(path=(("section", "16"),))

    vg_replace = ast.verb_groups[1]
    assert vg_replace.verb == StructuralAction.REPLACE
    assert len(vg_replace.nodes) == 1
    replace_node = vg_replace.nodes[0]
    assert isinstance(replace_node, RefAmend)
    assert replace_node.action == StructuralAction.REPLACE
    assert replace_node.target == LegalAddress(path=(("section", "6"),))


def test_repeated_verbs_stay_in_separate_runs():
    """Interleaved repeated verbs should produce separate VerbGroups."""
    ops = [_op("M", "P", "1"), _op("K", "P", "2"), _op("M", "P", "3")]
    ast = build_clause_ast(ops, "muutetaan 1 §, kumotaan 2 §, muutetaan 3 §")

    assert [vg.verb for vg in ast.verb_groups] == [
        StructuralAction.REPLACE,
        StructuralAction.REPEAL,
        StructuralAction.REPLACE,
    ]
    assert [len(vg.nodes) for vg in ast.verb_groups] == [1, 1, 1]


# ---------------------------------------------------------------------------
# Test 3: scoped case — ops sharing a chapter context → ScopedBlock
# ---------------------------------------------------------------------------


def test_scoped_block_same_chapter():
    """Two ops in chapter 2 → ScopedBlock wrapping both children."""
    ops = [
        _op("M", "P", "3", chapter="2"),
        _op("M", "P", "4", chapter="2"),
    ]
    ast = build_clause_ast(ops, "muutetaan 2 luvun 3 ja 4 §")

    assert len(ast.verb_groups) == 1
    vg = ast.verb_groups[0]
    assert vg.verb == StructuralAction.REPLACE
    assert len(vg.nodes) == 1

    block = vg.nodes[0]
    assert isinstance(block, ScopedBlock)
    assert block.scope == LegalAddress(path=(("chapter", "2"),))
    assert len(block.children) == 2

    child0, child1 = block.children
    assert isinstance(child0, RefAmend)
    assert child0.target == LegalAddress(path=(("chapter", "2"), ("section", "3")))
    assert isinstance(child1, RefAmend)
    assert child1.target == LegalAddress(path=(("chapter", "2"), ("section", "4")))


def test_scoped_block_canonicalizes_source_chapter_marker():
    ast = build_clause_ast(
        [_op("M", "P", "3", chapter="7kap"), _op("M", "P", "4", chapter="7kap")],
        "muutetaan 7 kap. 3 ja 4 §",
    )

    block = ast.verb_groups[0].nodes[0]
    assert isinstance(block, ScopedBlock)
    assert block.scope == LegalAddress(path=(("chapter", "7"),))
    assert [child.target for child in block.children if isinstance(child, RefAmend)] == [
        LegalAddress(path=(("chapter", "7"), ("section", "3"))),
        LegalAddress(path=(("chapter", "7"), ("section", "4"))),
    ]


def test_scoped_block_distinguishes_part_and_chapter() -> None:
    """Same chapter label under different parts must not collapse into one scope."""
    ops = [
        _op("M", "P", "3", chapter="2", part="1"),
        _op("M", "P", "4", chapter="2", part="2"),
    ]
    ast = build_clause_ast(ops, "muutetaan I osan 2 luvun 3 ja II osan 2 luvun 4 §")

    vg = ast.verb_groups[0]
    assert len(vg.nodes) == 2

    first, second = vg.nodes
    assert isinstance(first, ScopedBlock)
    assert isinstance(second, ScopedBlock)
    assert first.scope == LegalAddress(path=(("part", "1"), ("chapter", "2")))
    assert second.scope == LegalAddress(path=(("part", "2"), ("chapter", "2")))


def test_parsed_op_special_otsikko_routes_heading_replace():
    """`special='otsikko'` should map to LabelAmend(heading_replace)."""
    op = _op("M", "P", "5", chapter="3", special="otsikko")
    op.facet = None
    node = parsed_op_to_clause_node(op)

    assert isinstance(node, LabelAmend)
    assert node.action == LabelAction.HEADING_REPLACE
    assert node.target == LegalAddress(path=(("chapter", "3"), ("section", "5")), special=FacetKind.HEADING)


# ---------------------------------------------------------------------------
# Test 4: renumber case — verb=S → LabelAmend
# ---------------------------------------------------------------------------


def test_renumber_verb():
    """siirretään 7 § → LabelAmend(action='renumber')."""
    ops = [_op("S", "P", "7")]
    ast = build_clause_ast(ops, "siirretään 7 §")

    assert len(ast.verb_groups) == 1
    vg = ast.verb_groups[0]
    assert vg.verb == StructuralAction.RENUMBER
    assert len(vg.nodes) == 1

    node = vg.nodes[0]
    assert isinstance(node, LabelAmend)
    assert node.action == LabelAction.RENUMBER
    assert node.target == LegalAddress(path=(("section", "7"),))


def test_core_carriers_do_not_store_move_tail_residue():
    """Move-tail inference stays bridge-local, not on shared core carriers."""
    from lawvm.core.clause_ast import clause_node_to_legal_operation

    op = _op("S", "P", "5", chapter="3")
    op.renumber_dest = "7"
    op.renumber_dest_chapter = "3"

    node = parsed_op_to_clause_node(op)
    assert isinstance(node, LabelAmend)
    assert not hasattr(node, "move_clause_target_unit_kind")
    assert "move_clause_target_unit_kind" not in {field.name for field in fields(type(node))}

    lo = clause_node_to_legal_operation(node)
    assert isinstance(lo, LegalOperation)
    assert lo.move_destination is None


def test_clause_parse_witness_survives_legal_operation_round_trip() -> None:
    witness = ParseWitness(
        rule_id="fi.section_ref",
        source_span=(7, 10),
        resolution=ResolutionWitness(
            resolver_rule_id="resolution.backref_singular",
            antecedent_span=(2, 5),
            context={"antecedent": "section:2"},
        ),
    )
    node = RefAmend(
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "2"),)),
        source_tokens=(7, 10),
        witness_rule_id="fi.section_ref",
        parse_witness=witness,
    )

    lo = clause_node_to_legal_operation(node)

    assert lo is not None
    assert lo.parse_witness is not None
    assert lo.parse_witness.rule_id == "fi.section_ref"
    assert lo.parse_witness.source_span == (7, 10)
    assert lo.parse_witness.resolution == witness.resolution
    round_tripped = legal_op_to_clause_node(lo)
    assert isinstance(round_tripped, RefAmend)
    assert round_tripped.source_tokens == (7, 10)
    assert round_tripped.witness_rule_id == "fi.section_ref"
    assert round_tripped.parse_witness == witness


def test_text_amend_parse_witness_survives_clause_bridge() -> None:
    witness = ParseWitness(rule_id="fi.text_replace", source_span=(4, 9))
    operation = LegalOperation(
        op_id="source-local",
        sequence=2,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("section", "4"),)),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="old"),
            replacement="new",
        ),
        parse_witness=witness,
    )

    node = legal_op_to_clause_node(operation)
    assert isinstance(node, TextAmend)
    assert node.parse_witness == witness
    restored = clause_node_to_legal_operation(node)
    assert restored is not None
    assert restored.parse_witness == witness


def test_clause_node_rejects_conflicting_parse_witness_projection() -> None:
    with pytest.raises(ValueError, match="must match parse_witness.rule_id"):
        RefAmend(
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "2"),)),
            witness_rule_id="fi.section_ref",
            parse_witness=ParseWitness(
                rule_id="fi.backref_singular",
                source_span=(7, 10),
            ),
        )

    with pytest.raises(TypeError, match="must be ParseWitness"):
        TextAmend(
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "2"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.DELETE,
                selector=TextSelector(match_text="obsolete"),
            ),
            parse_witness=cast(Any, "dynamic-shape"),
        )

    with pytest.raises(ValueError, match="resolution_kind must match"):
        RefAmend(
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "7"),)),
            source_tokens=(4, 8),
            witness_rule_id="fi.backref_singular",
            resolution_kind="backref_plural",
            parse_witness=ParseWitness(
                rule_id="fi.backref_singular",
                source_span=(4, 8),
                resolution=ResolutionWitness(
                    resolver_rule_id=(
                        "fi.surface_resolution.backref_singular.v1"
                    ),
                    context={
                        "resolution_kind": "backref_singular",
                        "resolution_detail": "7",
                    },
                ),
            ),
        )


# ---------------------------------------------------------------------------
# Test 5: extract_ops_diagnostic emits a ClauseAST
# ---------------------------------------------------------------------------


def test_diagnostic_clause_ast_field():
    """extract_ops_diagnostic populates clause_ast with a ClauseAST."""
    diag = extract_ops_diagnostic("muutetaan 6 §")

    assert diag.clause_ast is not None
    assert isinstance(diag.clause_ast, ClauseAST)
    assert diag.clause_ast.source_text == "muutetaan 6 §"
    # The ClauseAST should mirror the flat ops list
    assert len(diag.clause_ast.verb_groups) == len({op.verb for op in diag.ops})


# ---------------------------------------------------------------------------
# Test 6: empty ops → empty ClauseAST
# ---------------------------------------------------------------------------


def test_empty_ops():
    """Empty ops list → ClauseAST with no verb_groups."""
    ast = build_clause_ast([], "")
    assert isinstance(ast, ClauseAST)
    assert ast.verb_groups == ()


def test_scoped_block_rejects_empty_scope_path() -> None:
    with pytest.raises(ValueError, match="non-empty path"):
        ScopedBlock(scope=LegalAddress(path=()), children=(RefAmend(
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "1"),)),
        ),))


def test_scoped_block_rejects_nested_scoped_blocks() -> None:
    inner = ScopedBlock(
        scope=LegalAddress(path=(("chapter", "2"),)),
        children=(RefAmend(action=StructuralAction.REPLACE, target=LegalAddress(path=(("section", "3"),))),),
    )
    with pytest.raises(ValueError, match="nested ScopedBlock"):
        ScopedBlock(scope=LegalAddress(path=(("part", "I"),)), children=(inner,))


def test_ref_amend_rejects_non_insert_anchor() -> None:
    with pytest.raises(ValueError, match="only valid for insert"):
        RefAmend(
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "1"),)),
            anchor=LegalAddress(path=(("section", "0"),)),
        )


def test_text_amend_rejects_structural_action() -> None:
    with pytest.raises(ValueError, match="text_patch action"):
        TextAmend(
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "1"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="x"),
                replacement="y",
            ),
        )


def test_label_amend_rejects_heading_replace_without_heading_target() -> None:
    with pytest.raises(ValueError, match="heading_replace requires a heading target"):
        LabelAmend(
            action=LabelAction.HEADING_REPLACE,
            target=LegalAddress(path=(("section", "1"),)),
        )


def test_label_amend_rejects_renumber_without_destination_or_new_label() -> None:
    with pytest.raises(ValueError, match="requires destination or new_label"):
        LabelAmend(
            action=LabelAction.RENUMBER,
            target=LegalAddress(path=(("section", "1"),)),
        )


def test_label_amend_rejects_mismatched_destination_leaf_kind() -> None:
    with pytest.raises(ValueError, match="preserve target leaf kind"):
        LabelAmend(
            action=LabelAction.RENUMBER,
            target=LegalAddress(path=(("section", "1"),)),
            destination=LegalAddress(path=(("chapter", "2"),)),
        )


def test_meta_clause_rejects_empty_raw_text() -> None:
    with pytest.raises(ValueError, match="must be non-empty"):
        MetaClause(kind=MetaClauseKind.OTHER, raw_text="")


def test_item_shift_clause_rejects_mismatched_lengths() -> None:
    with pytest.raises(ValueError, match="equal length"):
        ItemShiftClause(source_items=("e",), target_items=("d", "e"))


def test_named_row_clause_rejects_empty_targets() -> None:
    with pytest.raises(ValueError, match="must be non-empty"):
        NamedRowClause(action=StructuralAction.REPEAL, named_targets=())


# ---------------------------------------------------------------------------
# Test 7: NUMERO-based renumber carries destination through full pipeline
# ---------------------------------------------------------------------------


def test_numero_renumber_destination_end_to_end():
    """muutetaan 1 §:n numero 3:ksi → LegalOperation.destination populated.

    The NUMERO-based renumber path now lowers to a true renumber op with
    destination=LegalAddress(section:3).
    """
    from lawvm.finland.johtolause.api import parse_clause
    from lawvm.core.clause_ast import clause_ast_to_legal_ops

    ops = clause_ast_to_legal_ops(parse_clause("muutetaan 1 §:n numero 3:ksi").clause_ast)
    assert len(ops) == 1
    lo = ops[0]
    assert lo.action == StructuralAction.RENUMBER
    assert lo.target == LegalAddress(path=(("section", "1"),))
    assert lo.destination is not None, "NUMERO renumber must populate LegalOperation.destination"
    assert lo.destination == LegalAddress(path=(("section", "3"),))


@pytest.mark.parametrize(
    ("text", "scope", "destination", "end_token"),
    [
        ("muutetaan 73 §:n numero 61 §:ksi", (), ("61", ""), 6),
        ("muutetaan 7 luvun 73 §:n numero 61 §:ksi", (("chapter", "7"),), ("61", ""), 8),
        (
            "muutetaan II osan 7 luvun 73 §:n numero 61 a §:ksi",
            (("part", "II"), ("chapter", "7")),
            ("61", "a"),
            11,
        ),
    ],
)
def test_numero_renumber_carries_translative_section_marker(text, scope, destination, end_token):
    from lawvm.core.clause_ast import clause_ast_to_legal_ops
    from lawvm.finland.johtolause.api import parse_clause
    from lawvm.finland.johtolause.source_expression_denominator import (
        SourceExpressionDenominatorAccount,
    )

    parsed = parse_clause(text)
    (operation,) = clause_ast_to_legal_ops(parsed.clause_ast)
    assert operation.action == StructuralAction.RENUMBER
    assert operation.target == LegalAddress(path=(*scope, ("section", "73")))
    assert operation.destination == LegalAddress(path=(("section", "".join(destination)),))
    assert operation.payload is None
    assert operation.parse_witness is not None
    assert operation.parse_witness.rule_id == "fi.section_renumber"
    assert operation.parse_witness.source_span == (1, end_token)
    denominator = parsed.source_expression_denominator
    assert isinstance(denominator, SourceExpressionDenominatorAccount)
    (expression,) = denominator.expressions
    (observed_destination,) = expression.draft.renumber_targets
    assert (observed_destination.number, observed_destination.suffix) == destination
    assert expression.draft.span == operation.parse_witness.source_span


@pytest.mark.parametrize(
    "text",
    [
        "muutetaan 73 §:n numero",
        "muutetaan 73 §:n numero 61 §",
        "muutetaan 73 §:n numero 61:ksi §:ksi",
        "muutetaan 5 ja 6 §:n numero 7 §:ksi",
        "muutetaan 5 § ja II osan 7 luvun 73 §:n numero 61 §",
    ],
)
def test_numero_renumber_incomplete_destination_declines_before_lowering(text):
    from lawvm.core.clause_ast import clause_ast_to_legal_ops
    from lawvm.finland.johtolause.api import parse_clause

    parsed = parse_clause(text)
    assert clause_ast_to_legal_ops(parsed.clause_ast) == []
    assert parsed.grammar_decline_evidence is not None
    assert parsed.grammar_decline_evidence.reason == (
        "section renumber requires one explicit destination per source"
    )
    assert parsed.grammar_decline_evidence.parser_text == text
    assert parsed.grammar_decline_evidence.source_span is not None


@pytest.mark.parametrize(
    "text",
    [
        "siirretään II osan 7 luvun 73 § 61 §:ksi",
        "siirretään 73 §, 61 a §:ksi",
        "siirretään 73 § ja 8 luvun 61 §:ksi",
        "siirretään 73 § II osan 8 luvun 61 §:ksi",
        "siirretään 73 § uudeksi 61 §:ksi",
        "siirretään 73 §, nykyinen 63 §:ksi uudeksi 69 §:ksi",
        "muutetaan 12 §:ää sekä siirretään 73 § ja 61 §: ksi",
    ],
)
def test_standalone_move_cannot_use_destination_section_as_source(text: str) -> None:
    from lawvm.core.clause_ast import clause_ast_to_legal_ops
    from lawvm.finland.johtolause.api import parse_clause

    parsed = parse_clause(text)
    assert clause_ast_to_legal_ops(parsed.clause_ast) == []
    decline = parsed.grammar_decline_evidence
    assert decline is not None
    assert decline.reason == "section move has an unbound destination §:ksi"
    assert decline.parser_text == text
    marker = "§: ksi" if "§: ksi" in text else "§:ksi"
    start = text.index(marker)
    assert decline.source_span == (start, start + len(marker))


def test_standalone_move_retains_owned_section_relabels_after_heading_placement() -> None:
    from lawvm.core.clause_ast import clause_ast_to_legal_ops
    from lawvm.core.semantic_types import StructuralAction
    from lawvm.finland.johtolause.api import parse_clause

    parsed = parse_clause(
        "siirretään 8 luvun otsikko uuden 67 §:n edelle sekä "
        "nykyinen 63 § uudeksi 69 §:ksi ja nykyinen 64 § uudeksi 70 §:ksi seuraavasti:"
    )
    assert parsed.grammar_decline_evidence is None
    assert [
        (str(op.target), str(op.destination))
        for op in clause_ast_to_legal_ops(parsed.clause_ast)
        if op.action is StructuralAction.RENUMBER and op.parse_witness is not None
        and op.parse_witness.rule_id == "fi.current_section_renumber_tail"
    ] == [
        ("chapter:8/section:63", "section:69"),
        ("chapter:8/section:64", "section:70"),
    ]


@pytest.mark.parametrize(
    ("text", "source", "replacement"),
    [
        ("muutetaan 73 §:n numero 61 §:ksi ja 62 §:ää", "section:73", "section:62"),
        ("muutetaan 73 §:n numero 61 §:ksi, sekä 62 §:ää", "section:73", "section:62"),
        (
            "muutetaan 73 §:n numero 61 §:ksi ja mainitun pykälän 1 momentti, seuraavasti:",
            "section:73",
            "section:73/subsection:1",
        ),
        (
            "muutetaan II osan 6 luvun 3 §:n numero 61 §:ksi ja mainittu pykälä",
            "part:II/chapter:6/section:3",
            "part:II/chapter:6/section:3",
        ),
    ],
)
def test_explicit_numero_renumber_preserves_owned_section_continuation(
    text: str, source: str, replacement: str,
) -> None:
    from lawvm.core.clause_ast import clause_ast_to_legal_ops
    from lawvm.finland.johtolause.api import parse_clause

    move, replace = clause_ast_to_legal_ops(parse_clause(text).clause_ast)
    assert move.action == StructuralAction.RENUMBER
    assert str(move.target) == source
    assert move.destination == LegalAddress(path=(("section", "61"),))
    assert replace.action == StructuralAction.REPLACE
    assert str(replace.target) == replacement
    assert replace.destination is None


@pytest.mark.parametrize(
    "tail",
    [
        ",",
        " 62 §:ksi",
        ", jolla muutetaan lain nimeke",
        ", jollei viranomainen toisin päätä",
        " sillä edellytyksellä, että hyväksytään",
        " ja 62 §:ää kun lupa myönnetään",
        " seuraavasti: jos viranomainen suostuu",
        " väliaikaisesti",
    ],
)
def test_explicit_numero_renumber_withholds_unowned_continuation(tail: str) -> None:
    from lawvm.core.clause_ast import clause_ast_to_legal_ops
    from lawvm.finland.johtolause.api import parse_clause

    text = "muutetaan 73 §:n numero 61 §:ksi" + tail
    parsed = parse_clause(text)
    assert clause_ast_to_legal_ops(parsed.clause_ast) == []
    assert parsed.grammar_decline_evidence is not None
    assert parsed.grammar_decline_evidence.reason == (
        "explicit section renumber has an unowned clause continuation"
    )
    assert parsed.grammar_decline_evidence.parser_text == text


def test_numero_renumber_requires_explicit_join_to_backreference() -> None:
    from lawvm.core.clause_ast import clause_ast_to_legal_ops
    from lawvm.finland.johtolause.api import parse_clause

    parsed = parse_clause("muutetaan 73 §:n numero 61 §:ksi mainitun pykälän 1 momentti")
    assert clause_ast_to_legal_ops(parsed.clause_ast) == []
    assert parsed.grammar_decline_evidence is not None
    assert parsed.grammar_decline_evidence.reason == (
        "section renumber backreference must be explicitly joined"
    )


def test_numero_renumber_declines_conflicting_governing_verb() -> None:
    from lawvm.core.clause_ast import clause_ast_to_legal_ops
    from lawvm.finland.johtolause.api import parse_clause

    parsed = parse_clause("kumotaan 73 §:n numero 61 §:ksi")
    assert clause_ast_to_legal_ops(parsed.clause_ast) == []
    assert parsed.grammar_decline_evidence is not None
    assert parsed.grammar_decline_evidence.reason == (
        "section number replacement requires the change verb"
    )


@pytest.mark.parametrize("targets", ["7 ja 8:ksi", "7 §:ksi ja 8 §:ksi"])
def test_numero_renumber_multi_section_destination(targets: str) -> None:
    """Both spellings keep the one-to-one pairing of renumber targets."""
    from lawvm.finland.johtolause.api import parse_clause
    from lawvm.core.clause_ast import clause_ast_to_legal_ops

    ops = clause_ast_to_legal_ops(parse_clause(f"muutetaan 5 ja 6 §:n numero {targets}").clause_ast)
    assert len(ops) == 2
    assert ops[0].destination == LegalAddress(path=(("section", "7"),))
    assert ops[1].destination == LegalAddress(path=(("section", "8"),))


def test_numero_renumber_backref_subref_no_destination():
    """Sub-ref backrefs on renumbered sections should NOT get destination.

    Only whole-section ops get the renumber destination; subsection-level
    ops (from backref continuation) are regular replace ops.
    """
    from lawvm.finland.johtolause.api import parse_clause
    from lawvm.core.clause_ast import clause_ast_to_legal_ops

    ops = clause_ast_to_legal_ops(
        parse_clause("muutetaan 2 §:n numero 4:ksi ja mainitun pykälän 1 momentti").clause_ast
    )
    assert len(ops) == 2
    # Whole section: has destination
    assert ops[0].destination == LegalAddress(path=(("section", "4"),))
    # Sub-ref backref: no destination
    assert ops[1].destination is None


def test_native_backref_resolution_witness_reaches_legal_operation() -> None:
    from lawvm.finland.johtolause.api import parse_clause
    from lawvm.core.clause_ast import clause_ast_to_legal_ops

    ops = clause_ast_to_legal_ops(
        parse_clause("muutetaan 7 § ja mainitun pykälän 2 momentti").clause_ast
    )

    assert len(ops) == 2
    assert ops[1].parse_witness is not None
    assert ops[1].parse_witness.rule_id == "fi.backref_singular"
    assert ops[1].parse_witness.source_span == (4, 8)
    assert ops[1].parse_witness.resolution is not None
    assert (
        ops[1].parse_witness.resolution.resolver_rule_id
        == "fi.surface_resolution.backref_singular.v1"
    )
    assert ops[1].parse_witness.resolution.context == {
        "resolution_kind": "backref_singular",
        "resolution_detail": "7",
        "antecedent_label": "7",
        "antecedent_chapter": "",
        "resolution_source_span": (4, 8),
    }


def test_verb_s_renumber_destination():
    """Jolloin-based chapter renumber: verb=S with renumber_dest → destination."""
    op = _op("S", "L", "3kap")
    op.renumber_dest = "5kap"
    ast = build_clause_ast([op], "jolloin 3 luku muuttuu 5 luvuksi")

    from lawvm.core.clause_ast import clause_ast_to_legal_ops

    legal_ops = clause_ast_to_legal_ops(ast)
    assert len(legal_ops) == 1
    assert legal_ops[0].action == StructuralAction.RENUMBER
    assert legal_ops[0].destination == LegalAddress(path=(("chapter", "5"),))


def test_direct_section_relabel_preserves_full_destination_path():
    """Relative-clause relabel should keep source and full destination path."""
    from lawvm.finland.johtolause.api import parse_clause
    from lawvm.core.clause_ast import clause_ast_to_legal_ops

    ops = clause_ast_to_legal_ops(parse_clause("muutetaan 7 luvun 73 §:ää, joka siirretään 61 §:ksi,").clause_ast)
    relabel = next(op for op in ops if op.action == StructuralAction.RENUMBER)

    assert relabel.target == LegalAddress(path=(("chapter", "7"), ("section", "73")))
    assert relabel.destination == LegalAddress(path=(("chapter", "7"), ("section", "61")))


def test_direct_section_relabel_preserves_part_scoped_destination_path():
    """Part-scoped relative-clause relabel should keep source and destination part."""
    from lawvm.finland.johtolause.api import parse_clause
    from lawvm.core.clause_ast import clause_ast_to_legal_ops

    ops = clause_ast_to_legal_ops(
        parse_clause("muutetaan II osan 7 luvun 73 §:ää, joka siirretään 61 §:ksi,").clause_ast
    )
    relabel = next(op for op in ops if op.action == StructuralAction.RENUMBER)

    assert relabel.target == LegalAddress(path=(("part", "II"), ("chapter", "7"), ("section", "73")))
    assert relabel.destination == LegalAddress(path=(("part", "II"), ("chapter", "7"), ("section", "61")))


def test_old_move_destination_part_preserves_full_destination_path():
    """Old move continuations should lower destination-part moves natively."""
    from lawvm.finland.johtolause.api import parse_clause
    from lawvm.core.clause_ast import clause_ast_to_legal_ops

    ops = clause_ast_to_legal_ops(parse_clause("siirretään I osaan, II osan 4 luvun otsikko sekä 38-40 §").clause_ast)
    renumbers = [op for op in ops if op.action == StructuralAction.RENUMBER]

    assert len(renumbers) == 4
    chapter_heading, sec38, sec39, sec40 = renumbers
    assert chapter_heading.target == LegalAddress(path=(("part", "II"), ("chapter", "4")), special=FacetKind.HEADING)
    assert chapter_heading.destination == LegalAddress(path=(("part", "I"), ("chapter", "4")))
    assert sec38.target == LegalAddress(path=(("part", "II"), ("chapter", "4"), ("section", "38")))
    assert sec38.destination == LegalAddress(path=(("part", "I"), ("section", "38")))
    assert sec39.destination == LegalAddress(path=(("part", "I"), ("section", "39")))
    assert sec40.destination == LegalAddress(path=(("part", "I"), ("section", "40")))


def test_relative_move_to_part_tail_retargets_prior_section_refs():
    """Relative-clause move tails to a part should keep the retargeted sections alive."""
    from lawvm.finland.johtolause.api import parse_clause
    from lawvm.core.clause_ast import clause_ast_to_legal_ops

    ops = clause_ast_to_legal_ops(
        parse_clause("muutetaan I osa, 30 ja 31§, jotka samalla siirretään I osaan").clause_ast
    )
    replaces = [
        op
        for op in ops
        if op.action == StructuralAction.REPLACE and op.target and op.target.leaf_kind() == "section"
    ]

    assert len(replaces) == 2
    sec30, sec31 = replaces
    assert sec30.target == LegalAddress(path=(("part", "I"), ("section", "30")))
    assert sec31.target == LegalAddress(path=(("part", "I"), ("section", "31")))


# ---------------------------------------------------------------------------
# Move semantics: ParsedOp bridge preserves from→to addresses
# ---------------------------------------------------------------------------


def test_move_parsed_op_infers_source_and_destination_kind():
    """verb=S with renumber_dest → LabelAmend preserves target=source, destination=dest.

    This verifies the Finland ParsedOp bridge path (parsed_op_to_clause_node) preserves
    explicit from→to move semantics, while the core node stays field-free.
    """
    op = _op("S", "P", "5", chapter="3")
    op.renumber_dest = "7"
    op.renumber_dest_chapter = "3"

    node = parsed_op_to_clause_node(op)
    assert isinstance(node, LabelAmend)
    assert node.action == LabelAction.RENUMBER
    # Source address (where it currently lives)
    assert node.target == LegalAddress(path=(("chapter", "3"), ("section", "5")))
    # Destination address (where it moves to)
    assert node.destination == LegalAddress(path=(("chapter", "3"), ("section", "7")))
    assert node.new_label == "7"
    assert infer_move_clause_target_unit_kind(node.destination) == "chapter"


def test_cross_part_move_parsed_op():
    """Cross-part move via ParsedOp: source part in target, dest part in destination."""
    op = _op("S", "P", "38", part="II")
    op.renumber_dest = "38"
    op.renumber_dest_part = "I"

    node = parsed_op_to_clause_node(op)
    assert isinstance(node, LabelAmend)
    # Source: part II, section 38
    assert node.target == LegalAddress(path=(("part", "II"), ("section", "38")))
    # Destination: part I, section 38
    assert node.destination is not None
    assert node.destination == LegalAddress(path=(("part", "I"), ("section", "38")))
    assert infer_move_clause_target_unit_kind(node.destination) == "part"


def test_provenance_heavy_relative_move_to_part_tail_retargets_prior_section_refs():
    """Provenance after a part ref should still preserve later moved section refs."""
    from lawvm.finland.johtolause.api import parse_clause
    from lawvm.core.clause_ast import clause_ast_to_legal_ops

    ops = clause_ast_to_legal_ops(
        parse_clause(
            "muutetaan I osa, sellaisena kuin se on siihen myöhemmin tehtyine muutoksineen, "
            "30 ja 31§, jotka samalla siirretään I osaan"
        ).clause_ast
    )
    replaces = [
        op
        for op in ops
        if op.action == StructuralAction.REPLACE and op.target and op.target.leaf_kind() == "section"
    ]

    assert len(replaces) == 2
    sec30, sec31 = replaces
    assert sec30.target == LegalAddress(path=(("part", "I"), ("section", "30")))
    assert sec31.target == LegalAddress(path=(("part", "I"), ("section", "31")))


# ============================================================================
# Typed enum accessor tests (Pro #16 Step 3)
# ============================================================================


class TestTypedFacetHelper:
    """LegalAddress.special is already typed; direct access should stay typed."""

    def test_none_special_returns_none_facet(self):
        addr = LegalAddress(path=(("section", "1"),))
        assert addr.special is None

    def test_heading_special(self):
        addr = LegalAddress(path=(("section", "1"),), special=FacetKind.HEADING)
        assert addr.special is FacetKind.HEADING

    def test_intro_special(self):
        addr = LegalAddress(path=(("section", "1"),), special=FacetKind.INTRO)
        assert addr.special is FacetKind.INTRO

    def test_unknown_special_returns_none_facet(self):
        """Unrecognised special values fall back to None."""
        addr = LegalAddress(path=(("section", "1"),), special=None)
        assert addr.special is None


def test_clause_node_to_legal_operation_renumber_new_label_preserves_parent_path():
    """Renumber fallback destination should preserve the full parent path."""
    from lawvm.core.clause_ast import clause_node_to_legal_operation

    node = LabelAmend(
        action=LabelAction.RENUMBER,
        target=LegalAddress(path=(("part", "I"), ("chapter", "7"), ("section", "73"))),
        new_label="61",
    )
    lo = clause_node_to_legal_operation(node)

    assert lo is not None
    assert lo.destination == LegalAddress(path=(("part", "I"), ("chapter", "7"), ("section", "61")))


def test_parsed_op_bridge_rejects_unknown_kind():
    """Finland ParsedOp bridge rejects unsupported ParsedOp kinds explicitly."""
    op = _op("M", "Z", "1")
    with pytest.raises(ValueError, match="Unsupported ParsedOp kind"):
        parsed_op_to_clause_node(op)


def test_parsed_op_bridge_rejects_unknown_verb():
    """Finland ParsedOp bridge rejects unsupported ParsedOp verbs explicitly."""
    op = _op("X", "P", "1")
    with pytest.raises(ValueError, match="Unsupported ParsedOp verb"):
        parsed_op_to_clause_node(op)


# ---------------------------------------------------------------------------
# ItemShiftClause and NamedRowClause lowering: explicit skip (returns None)
# ---------------------------------------------------------------------------


class TestItemShiftClauseLowering:
    """ItemShiftClause remains an explicit non-generic bridge node."""

    def test_item_shift_clause_returns_none(self) -> None:
        node = ItemShiftClause(
            source_items=("e", "f", "g", "h"),
            target_items=("d", "e", "f", "g"),
            target_paragraph=1,
            target_section="2",
        )
        result = clause_node_to_legal_operation(node)
        assert result is None

    def test_item_shift_clause_skipped_in_clause_ast_to_legal_ops(self) -> None:
        from lawvm.core.clause_ast import (
            ClauseAST,
            ItemShiftClause,
            VerbGroup,
            clause_ast_to_legal_ops,
        )

        shift = ItemShiftClause(
            source_items=("e", "f"),
            target_items=("d", "e"),
            target_paragraph=1,
            target_section="5",
        )
        replace = RefAmend(
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "5"),)),
        )
        ast = ClauseAST(
            source_text="test",
            verb_groups=(
                VerbGroup(verb=StructuralAction.REPLACE, nodes=(replace, shift)),
            ),
        )
        ops = clause_ast_to_legal_ops(ast)
        # Only the RefAmend should produce a LegalOperation; ItemShiftClause is skipped
        assert len(ops) == 1
        assert ops[0].action == StructuralAction.REPLACE


class TestNamedRowClauseLowering:
    """NamedRowClause remains an explicit non-generic bridge node."""

    def test_named_row_clause_returns_none(self) -> None:
        node = NamedRowClause(
            action=StructuralAction.REPEAL,
            named_targets=("iitin", "juvan"),
            target_section="1",
        )
        result = clause_node_to_legal_operation(node)
        assert result is None

    def test_named_row_clause_skipped_in_clause_ast_to_legal_ops(self) -> None:
        from lawvm.core.clause_ast import (
            ClauseAST,
            NamedRowClause,
            VerbGroup,
            clause_ast_to_legal_ops,
        )

        named_row = NamedRowClause(
            action=StructuralAction.REPEAL,
            named_targets=("kouvolan",),
            target_section="1",
        )
        repeal = RefAmend(
            action=StructuralAction.REPEAL,
            target=LegalAddress(path=(("section", "3"),)),
        )
        ast = ClauseAST(
            source_text="test",
            verb_groups=(
                VerbGroup(verb=StructuralAction.REPEAL, nodes=(repeal, named_row)),
            ),
        )
        ops = clause_ast_to_legal_ops(ast)
        # Only the RefAmend should produce a LegalOperation; NamedRowClause is skipped
        assert len(ops) == 1
        assert ops[0].action == StructuralAction.REPEAL


def test_clause_ast_to_legal_ops_with_diagnostics_records_unsupported_generic_nodes() -> None:
    replace = RefAmend(
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "5"),)),
    )
    shift = ItemShiftClause(
        source_items=("e", "f"),
        target_items=("d", "e"),
        target_paragraph=1,
        target_section="5",
    )
    named_row = NamedRowClause(
        action=StructuralAction.REPEAL,
        named_targets=("kouvolan",),
        target_section="1",
    )
    meta = MetaClause(kind=MetaClauseKind.OTHER, raw_text="voimaantulo erikseen")
    ast = ClauseAST(
        source_text="test",
        verb_groups=(
            VerbGroup(
                verb=StructuralAction.REPLACE,
                nodes=(
                    ScopedBlock(
                        scope=LegalAddress(path=(("chapter", "2"),)),
                        children=(replace, shift),
                    ),
                    named_row,
                    meta,
                ),
            ),
        ),
    )

    ops, diagnostics = clause_ast_to_legal_ops_with_diagnostics(ast)

    assert [op.target for op in ops] == [
        LegalAddress(path=(("chapter", "2"), ("section", "5"))),
    ]
    assert [diagnostic.node_kind for diagnostic in diagnostics] == [
        "ItemShiftClause",
        "NamedRowClause",
        "MetaClause",
    ]
    assert {diagnostic.kind for diagnostic in diagnostics} == {
        CLAUSE_AST_UNSUPPORTED_GENERIC_LOWERING_KIND,
    }
    assert {diagnostic.rule_id for diagnostic in diagnostics} == {
        CLAUSE_AST_UNSUPPORTED_GENERIC_LOWERING_RULE_ID,
    }
    assert all(diagnostic.phase == "lowering" for diagnostic in diagnostics)
    assert all(diagnostic.family == "lowering_filter" for diagnostic in diagnostics)
    assert all(diagnostic.blocking for diagnostic in diagnostics)
    assert all(diagnostic.strict_disposition == "block" for diagnostic in diagnostics)
    assert all(diagnostic.quirks_disposition == "record" for diagnostic in diagnostics)
    assert diagnostics[0].scope == LegalAddress(path=(("chapter", "2"),))
    assert diagnostics[1].scope is None
    assert diagnostics[2].scope is None
    assert "source_items" in (diagnostics[0].detail or "")
    assert "named_targets" in (diagnostics[1].detail or "")
    assert diagnostics[2].detail == "meta_kind=other"


# ---------------------------------------------------------------------------
# Rank-17: ingress seam routes through the diagnostic twin (no silent drop)
# ---------------------------------------------------------------------------


def test_extract_legal_ops_from_parse_result_records_unsupported_nodes() -> None:
    """An unsupported clause node at the ingress seam yields a residual."""
    from lawvm.finland.johtolause import extract_legal_ops_from_parse_result
    from lawvm.finland.johtolause.api import ClauseParseResult
    from lawvm.core.clause_ast import (
        CLAUSE_AST_UNSUPPORTED_GENERIC_LOWERING_KIND,
    )

    replace = RefAmend(
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "5"),)),
    )
    meta = MetaClause(kind=MetaClauseKind.OTHER, raw_text="voimaantulo erikseen")
    ast = ClauseAST(
        source_text="test",
        verb_groups=(
            VerbGroup(
                verb=StructuralAction.REPLACE,
                nodes=(replace, meta),
            ),
        ),
    )
    result = ClauseParseResult(clause_ast=ast)

    diagnostics: list[ClauseAstLoweringDiagnostic] = []
    ops = extract_legal_ops_from_parse_result(result, diagnostics_out=diagnostics)

    # Supported node still lowers identically; the unsupported node is a residual.
    assert [op.target for op in ops] == [LegalAddress(path=(("section", "5"),))]
    assert len(diagnostics) == 1
    assert diagnostics[0].kind == CLAUSE_AST_UNSUPPORTED_GENERIC_LOWERING_KIND
    assert diagnostics[0].node_kind == "MetaClause"


def test_extract_legal_ops_from_parse_result_supported_only_no_residual() -> None:
    """Negative: an all-supported clause produces no diagnostics."""
    from lawvm.finland.johtolause import extract_legal_ops_from_parse_result
    from lawvm.finland.johtolause.api import ClauseParseResult
    ast = ClauseAST(
        source_text="test",
        verb_groups=(
            VerbGroup(
                verb=StructuralAction.REPLACE,
                nodes=(
                    RefAmend(
                        action=StructuralAction.REPLACE,
                        target=LegalAddress(path=(("section", "5"),)),
                    ),
                ),
            ),
        ),
    )
    result = ClauseParseResult(clause_ast=ast)

    diagnostics: list[ClauseAstLoweringDiagnostic] = []
    ops = extract_legal_ops_from_parse_result(result, diagnostics_out=diagnostics)

    assert len(ops) == 1
    assert diagnostics == []


def test_extract_legal_ops_from_parse_result_ops_identical_to_silent() -> None:
    """Routing through the diagnostic twin must not change which ops are produced."""
    from lawvm.finland.johtolause import extract_legal_ops_from_parse_result
    from lawvm.finland.johtolause.api import ClauseParseResult
    from lawvm.core.clause_ast import clause_ast_to_legal_ops

    ast = ClauseAST(
        source_text="test",
        verb_groups=(
            VerbGroup(
                verb=StructuralAction.REPLACE,
                nodes=(
                    RefAmend(
                        action=StructuralAction.REPLACE,
                        target=LegalAddress(path=(("section", "5"),)),
                    ),
                    MetaClause(kind=MetaClauseKind.OTHER, raw_text="x"),
                    RefAmend(
                        action=StructuralAction.REPEAL,
                        target=LegalAddress(path=(("section", "9"),)),
                    ),
                ),
            ),
        ),
    )
    result = ClauseParseResult(clause_ast=ast)

    seam_ops = extract_legal_ops_from_parse_result(result)
    silent_ops = clause_ast_to_legal_ops(ast)
    assert [op.target for op in seam_ops] == [op.target for op in silent_ops]
    assert [op.action for op in seam_ops] == [op.action for op in silent_ops]


def test_parse_clause_carries_input_bound_parser_evidence() -> None:
    """The canonical parse result carries the exact tape used to parse it."""
    from lawvm.finland.johtolause.api import parse_clause

    text = "muutetaan 5 §"
    result = parse_clause(text)

    assert result.parser_input_text == text
    assert result.parser_evidence is not None
    assert result.parser_evidence.parser_text == text
    assert result.parser_evidence.parser_tokens


def test_hand_built_parse_result_has_no_reusable_parser_evidence() -> None:
    """Compatibility/test carriers without a tape remain explicitly unbound."""
    from lawvm.finland.johtolause.api import ClauseParseResult

    result = ClauseParseResult(
        clause_ast=ClauseAST(source_text="test", verb_groups=())
    )

    assert result.parser_evidence is None
    assert result.parser_input_text == ""
