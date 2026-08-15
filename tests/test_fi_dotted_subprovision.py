"""Dotted Finnish sub-provision parsing, proof, and replay regressions."""

from __future__ import annotations

from dataclasses import replace

from lxml import etree

from lawvm.core.expression_account import LanguageTag
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.apply_item_ops import _ItemApplyView, _apply_item_repeal
from lawvm.finland.consolidated_artifacts import ConsolidatedArtifactSelector
from lawvm.finland.expression_lane import FinlandExpressionLane
from lawvm.finland.johtolause.api import parse_clause
from lawvm.finland.johtolause.dotted_target_resolution import (
    DOTTED_SOURCE_PROOF_RULE_ID,
    resolve_dotted_subprovision_operations,
)
from lawvm.finland.johtolause.surface_resolve import (
    ResolvedDescendantCoordination,
    ResolvedTargetRef,
)
from lawvm.finland.ops import AmendmentOp, OpType, get_replay_profile
from lawvm.finland.replay_entrypoint import replay_xml
from lawvm.finland.replay_request import ReplayXmlRequest
from lawvm.finland.statute import ReplayState
from lawvm.finland.source_model import AmendmentSourceModel
from tests.corpus_pin_helpers import pinned_replay
from lawvm.finland.target_selector_facades import fi_section_target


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


def test_coordinated_dotted_targets_are_one_typed_surface_node_per_arm() -> None:
    result = parse_clause(
        "muutetaan 1 §:n 4.1., 4.2. sekä 6.1. kohdat seuraavasti"
    )
    assert result.resolved is not None
    target = result.resolved.verb_groups[0].nodes[0]
    assert isinstance(target, ResolvedDescendantCoordination)
    assert [
        arm.dotted_coordinate.parts
        for arm in target.arms
        if arm.dotted_coordinate is not None
    ] == [(4, 1), (4, 2), (6, 1)]
    assert result.parsed_ops == []
    assert [
        diagnostic.reason_code for diagnostic in result.lowering_diagnostics
    ] == [
        "DOTTED_SUBPROVISION_REQUIRES_SOURCE_STRUCTURE",
    ] * 3


def test_malformed_dotted_coordinate_stays_typed_residual_without_crashing() -> None:
    result = parse_clause("kumotaan 1 §:n 0.1. kohta")
    assert result.parsed_ops == []
    assert any(
        diagnostic.reason_code == "SPECIAL_SUBPROVISION_HAS_NO_TYPED_ADDRESS"
        for diagnostic in result.lowering_diagnostics
    )


def test_flat_dotted_payload_lookup_admits_only_requested_sv_descendants() -> None:
    operation_tree = etree.fromstring(
        """
        <akomaNtoso><body>
          <hcontainer name="statuteTextWrapper"><content>
            <p><b>4. Finskt stycke</b></p>
            <p>4.1. Operation text</p>
          </content></hcontainer>
        </body></akomaNtoso>
        """.encode()
    )
    payload_tree = etree.fromstring(
        """
        <akomaNtoso><body>
          <hcontainer name="statuteTextWrapper"><content>
            <p><b>4. Behandling av tillståndsansökan</b></p>
            <p>4.1. Svensk måltext.</p>
            <p>4.2. Obeordrad kamrat ska inte tas med.</p>
            <p class="omission"/>
          </content></hcontainer>
        </body></akomaNtoso>
        """.encode()
    )
    model = AmendmentSourceModel.from_tree(
        operation_tree,
        source_ref="2003/101",
        payload_tree=payload_tree,
        payload_language=LanguageTag(value="sv"),
    )
    requested = (
        LegalAddress(
            path=(
                ("section", "1"),
                ("subsection", "4"),
                ("item", "1"),
            )
        ),
    )
    result = model.lookup_flat_dotted_body_payload_ir("1", requested)
    assert result.lookup_status == "unique"
    assert result.payload_basis == "flat_dotted_body"
    assert result.payload_ir is not None
    subsection = next(
        child
        for child in result.payload_ir.children
        if child.kind is IRNodeKind.SUBSECTION
    )
    assert [
        child.label
        for child in subsection.children
        if child.kind is IRNodeKind.PARAGRAPH
    ] == ["1"]
    paragraph = next(
        child
        for child in subsection.children
        if child.kind is IRNodeKind.PARAGRAPH
    )
    assert "Svensk måltext" in paragraph.children[0].text
    missing = model.lookup_flat_dotted_body_payload_ir(
        "1",
        (
            LegalAddress(
                path=(
                    ("section", "1"),
                    ("subsection", "4"),
                    ("item", "3"),
                )
            ),
        ),
    )
    assert missing.lookup_status == "missing"
    assert missing.payload_ir is None

    from lawvm.finland.compile_group_surface import (
        BuildGroupSurfaceRequest,
        build_group_surface,
    )

    operation = AmendmentOp(
        op_id="synthetic-flat-dotted-replace",
        op_type=OpType.REPLACE,
        **fi_section_target("1", subsection=4, item="1"),
        source_statute="2003/101",
    )
    surface = build_group_surface(
        BuildGroupSurfaceRequest(
            group_ops=[operation],
            amendment_group_ops=(operation,),
            target_unit_kind="section",
            target_norm="1",
            target_chapter=None,
            target_part=None,
            source_model=model,
        )
    )
    assert surface.output.body_ir is not None
    surface_paragraph = next(
        child
        for subsection in surface.output.body_ir.children
        if subsection.kind is IRNodeKind.SUBSECTION
        for child in subsection.children
        if child.kind is IRNodeKind.PARAGRAPH
    )
    assert "Svensk måltext" in surface_paragraph.children[0].text
    finding = next(
        finding
        for finding in surface.findings()
        if finding.kind == "ELAB.FLAT_DOTTED_BODY_PAYLOAD_SURFACE"
    )
    assert finding.detail["payload_basis"] == "flat_dotted_body"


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


def test_dotted_subparagraph_repeal_counts_only_subparagraph_children() -> None:
    """An unlabeled intro carrier must not shift the replacement ordinal."""

    target = IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="2", text="Target")
    sibling = IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="3", text="Keep")
    paragraph = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="3",
        children=(IRNode(kind=IRNodeKind.INTRO, text="3.3."), target, sibling),
    )
    subsection = IRNode(kind=IRNodeKind.SUBSECTION, label="3", children=(paragraph,))
    section = IRNode(kind=IRNodeKind.SECTION, label="1", children=(subsection,))
    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY, children=(section,)))
    view = _ItemApplyView(
        op_type="REPEAL",
        source_statute="2007/180",
        source_effective="2007-02-22",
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
        "dotted-intro-ordinal-test",
    )

    assert result is not None
    live_parent = result.ir.children[0].children[0].children[0]
    live_subitems = [
        child for child in live_parent.children if child.kind is IRNodeKind.SUBPARAGRAPH
    ]
    assert [child.label for child in live_subitems] == ["2", "3"]
    assert live_subitems[0].attrs.get("lawvm_repeal_placeholder") == "1"
    assert live_subitems[1].text == "Keep"


def test_real_2002_1000_dotted_repeal_reaches_pit_materialization() -> None:
    replay = pinned_replay(
        "2002/1000",
        mode="official_consolidation",
        as_of="2026-08-10",
        quiet=True,
    )
    folded = replay.replay_fold_state.find_section("1")
    materialized = replay.materialized_state.find_section("1")
    assert folded is not None
    assert materialized is not None

    folded_subsection = next(
        child
        for child in folded.children
        if child.kind is IRNodeKind.SUBSECTION and child.label == "3"
    )
    folded_paragraph = next(
        child
        for child in folded_subsection.children
        if child.kind is IRNodeKind.PARAGRAPH and child.label == "3"
    )
    folded_subitems = [
        child
        for child in folded_paragraph.children
        if child.kind is IRNodeKind.SUBPARAGRAPH
    ]
    assert [child.label for child in folded_subitems] == ["1", "2", "3"]
    assert folded_subitems[1].attrs.get("lawvm_repeal_placeholder") == "1"

    materialized_subsection = next(
        child
        for child in materialized.children
        if child.kind is IRNodeKind.SUBSECTION and child.label == "3"
    )
    materialized_paragraph = next(
        child
        for child in materialized_subsection.children
        if child.kind is IRNodeKind.PARAGRAPH and child.label == "3"
    )
    assert [
        child.label
        for child in materialized_paragraph.children
        if child.kind is IRNodeKind.SUBPARAGRAPH
    ] == ["1", "3"]


def test_real_2002_1000_dotted_repeal_survives_explicit_sv_body_lane() -> None:
    replay = replay_xml(
        request=ReplayXmlRequest(
            parent_id="2002/1000",
            mode="official_consolidation",
            as_of="2026-08-10",
            quiet=True,
            oracle_selector=ConsolidatedArtifactSelector.exact_embedded_version(
                "20070180"
            ),
            expression_lane=FinlandExpressionLane.fi_johtolause_sv_body(),
        )
    )
    folded = replay.replay_fold_state.find_section("1")
    materialized = replay.materialized_state.find_section("1")
    assert folded is not None
    assert materialized is not None

    # The Swedish payload keeps §6's dotted 6.3 peer and its subparagraph list
    # as a source-shaped peer.  The expression-profile normalizer may recover
    # only the exact paragraph coordinate; it must not import FI's reparenting
    # decision or leave the parser's positional ``1`` in the structural key.
    base_section = next(
        child
        for container in replay.ctx.base_ir.children
        for child in container.children
        if child.kind is IRNodeKind.SECTION and child.label == "1"
    )
    base_subsection = next(
        child
        for child in base_section.children
        if child.kind is IRNodeKind.SUBSECTION and child.label == "6"
    )
    assert [
        child.label
        for child in base_subsection.children
        if child.kind is IRNodeKind.PARAGRAPH
    ] == ["1", "2", "3", "4"]
    dotted_peer = next(
        child
        for child in base_subsection.children
        if child.kind is IRNodeKind.PARAGRAPH and child.label == "3"
    )
    assert any(child.kind is IRNodeKind.SUBPARAGRAPH for child in dotted_peer.children)

    folded_subitem_labels = [
        child.label
        for subsection in folded.children
        if subsection.kind is IRNodeKind.SUBSECTION and subsection.label == "3"
        for paragraph in subsection.children
        if paragraph.kind is IRNodeKind.PARAGRAPH and paragraph.label == "3"
        for child in paragraph.children
        if child.kind is IRNodeKind.SUBPARAGRAPH
    ]
    materialized_subitem_labels = [
        child.label
        for subsection in materialized.children
        if subsection.kind is IRNodeKind.SUBSECTION and subsection.label == "3"
        for paragraph in subsection.children
        if paragraph.kind is IRNodeKind.PARAGRAPH and paragraph.label == "3"
        for child in paragraph.children
        if child.kind is IRNodeKind.SUBPARAGRAPH
    ]
    assert folded_subitem_labels == ["1", "2", "3"]
    assert materialized_subitem_labels == ["1", "3"]
    dotted_proof_coordinates = {
        str(finding.detail["coordinate"])
        for finding in replay.findings
        if finding.kind == "FI.DOTTED_SUBPROVISION_SOURCE_PROOF"
        and finding.source_statute == "2003/101"
    }
    assert dotted_proof_coordinates == {"4.1", "4.2", "4.4", "6.1"}
    assert not any(
        finding.kind == "ELAB.STRICT_REJECTED_OPERATION"
        and finding.source_statute == "2003/101"
        for finding in replay.findings
    )
    section_four = next(
        child
        for child in folded.children
        if child.kind is IRNodeKind.SUBSECTION and child.label == "4"
    )
    section_four_item_one = next(
        child
        for child in section_four.children
        if child.kind is IRNodeKind.PARAGRAPH and child.label == "1"
    )
    assert "Utrikesministeriet" in section_four_item_one.children[-1].text
    assert "Ulkoasiainministeriö" not in section_four_item_one.children[-1].text
    source_adjudication = replay.products.source_adjudication
    assert source_adjudication is not None
    assert source_adjudication.oracle_suspect == (
        "2007/180 eff 2007-02-22 > cutoff 2007-02-15"
    )
    commensurability = source_adjudication.commensurability
    assert commensurability is not None
    assert (
        commensurability.status.value
        == "SV_ORACLE_NEWER"
    )
    assert not any(
        finding.kind == "REPLAY_APPLY_BOUNDARY_TOUCH_OUTSIDE_TARGET"
        and finding.detail.get("op_id")
        == "fi_dotted_subprovision_2007_180_0_1_3_3_2"
        for finding in replay.findings
    )
