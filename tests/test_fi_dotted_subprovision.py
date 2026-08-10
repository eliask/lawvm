"""Dotted Finnish sub-provision parsing, proof, and replay regressions."""

from __future__ import annotations

from dataclasses import replace

from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.apply_item_ops import _ItemApplyView, _apply_item_repeal
from lawvm.finland.johtolause.api import parse_clause
from lawvm.finland.johtolause.dotted_target_resolution import (
    DOTTED_SOURCE_PROOF_RULE_ID,
    resolve_dotted_subprovision_operations,
)
from lawvm.finland.johtolause.surface_resolve import ResolvedTargetRef
from lawvm.finland.ops import get_replay_profile
from lawvm.finland.statute import ReplayState


def _dotted_source_ir(*, include_target: bool = True) -> IRNode:
    subparagraphs = (
        IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="2", attrs={"eId": "sec_1__subsec_3__para_3__subpara_2"}),
        IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="3"),
    ) if include_target else (IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="3"),)
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="3",
                        children=(
                            IRNode(
                                kind=IRNodeKind.PARAGRAPH,
                                label="3",
                                children=subparagraphs,
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )


def test_dotted_coordinate_survives_canonical_parser_and_stays_out_of_generic_lowering() -> None:
    result = parse_clause("kumotaan 1 §:n 3.3.2. kohta")
    assert result.resolved is not None
    target = result.resolved.verb_groups[0].nodes[0]
    assert isinstance(target, ResolvedTargetRef)
    dotted = target.sub_refs[0].dotted_coordinate
    assert dotted is not None
    assert dotted.parts == (3, 3, 2)
    assert result.parsed_ops == []
    assert any(
        diagnostic.reason_code == "DOTTED_SUBPROVISION_REQUIRES_SOURCE_STRUCTURE"
        for diagnostic in result.lowering_diagnostics
    )


def test_dotted_coordinate_promotes_only_unique_source_structure() -> None:
    result = parse_clause("kumotaan 1 §:n 3.3.2. kohta")
    proved = resolve_dotted_subprovision_operations(
        result.resolved,
        source_ir=_dotted_source_ir(),
    )
    assert len(proved.operations) == 1
    operation = proved.operations[0]
    assert operation.action.value == "repeal"
    assert operation.target.path == (
        ("section", "1"),
        ("subsection", "3"),
        ("item", "3"),
        ("subitem", "2"),
    )
    assert operation.witness_rule_id == DOTTED_SOURCE_PROOF_RULE_ID

    unresolved = resolve_dotted_subprovision_operations(
        result.resolved,
        source_ir=_dotted_source_ir(include_target=False),
    )
    assert unresolved.operations == ()
    assert unresolved.resolutions[0].status == "missing"


def test_dotted_subparagraph_repeal_preserves_parent_item_and_siblings() -> None:
    subparagraph_two = IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="2", text="Target")
    subparagraph_three = IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="3", text="Keep")
    paragraph = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="3",
        children=(subparagraph_two, subparagraph_three),
    )
    subsection = IRNode(kind=IRNodeKind.SUBSECTION, label="3", children=(paragraph,))
    section = IRNode(kind=IRNodeKind.SECTION, label="1", children=(subsection,))
    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY, children=(section,)))
    view = _ItemApplyView(
        op_type="REPEAL",
        source_statute="2007/180",
        source_effective="2007-02-15",
        target_unit_kind="section",
        target_section="1",
        target_paragraph=3,
        target_item="32",
        target_subitem="2",
        target_special=None,
        post_repeal_item_shift_label=None,
        post_repeal_item_shift_effect=None,
        witness_rule_id=DOTTED_SOURCE_PROOF_RULE_ID,
    )
    result = _apply_item_repeal(
        state,
        view,
        (("section", "1"),),
        section,
        [subsection],
        get_replay_profile("official_consolidation"),
        "dotted-test",
    )
    assert result is not None
    live_section = result.ir.children[0]
    live_subsection = live_section.children[0]
    live_parent = live_subsection.children[0]
    assert live_parent.kind is IRNodeKind.PARAGRAPH
    assert [child.label for child in live_parent.children] == ["2", "3"]
    assert live_parent.children[0].attrs.get("lawvm_repeal_placeholder") == "1"
    assert live_parent.children[1].text == "Keep"

    ordinary_result = _apply_item_repeal(
        state,
        replace(view, witness_rule_id=None),
        (("section", "1"),),
        section,
        [subsection],
        get_replay_profile("official_consolidation"),
        "ordinary-subitem-test",
    )
    assert ordinary_result is state
    assert (
        "lawvm_repeal_placeholder"
        not in state.ir.children[0].children[0].children[0].children[0].attrs
    )
