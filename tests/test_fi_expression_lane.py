"""Synthetic witnesses for the explicit FI-johto/SV-body expression lane."""

from dataclasses import dataclass, replace
from typing import cast

from farchive import Farchive
from lxml import etree
import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.expression_account import LanguageTag, LegalExpressionRef
from lawvm.core.compile_result import SourcePathology
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.observation_registry import get_finding_spec
from lawvm.core.phase_result import PhaseResult
from lawvm.core.source_witness import DigestWitness
from lawvm.core.timeline_addresses import _iter_nodes_with_address
from lawvm.finland.expression_lane import (
    FI_EXPRESSION_DIRECT_SECTION_CHAPTER_PROJECTION_RULE_ID,
    FI_EXPRESSION_EXISTING_PAYLOAD_PART_WRAPPER_RULE_ID,
    FI_EXPRESSION_MISSING_PAYLOAD_SECTION_SHELL_RULE_ID,
    FI_EXPRESSION_MISSING_PAYLOAD_SUBSECTION_SHELL_RULE_ID,
    FI_EXPRESSION_SUBSECTION_STRUCTURE_PROJECTION_RULE_ID,
    ExpressionLaneSourceMalformed,
    ExpressionLaneSourceMissing,
    FinlandExpressionLane,
    FinlandExpressionSourceGap,
    FinlandExpressionSourceReader,
    require_expression_source_reader,
)
from lawvm.finland.johtolause import extract_legal_ops_from_parse_result
from lawvm.finland.johtolause.api import parse_clause
from lawvm.finland.johtolause_supplements import (
    supplemented_fi_effect_target_evidence,
)
from lawvm.finland.metadata import get_johtolause
from lawvm.finland.language import FinlandExpressionLanguage, finland_sid_to_work_ref
from lawvm.finland.payload_realization_binding import (
    PayloadRealizationBindingStatus,
    PayloadRealizationRelation,
)
from lawvm.finland.process_acquisition import ProcessAcquisitionContext
from lawvm.finland.process_findings import ProcessFindingRecorder
from lawvm.finland.ops import AmendmentOp, FailedOp
from lawvm.finland.replay_entrypoint import replay_xml
from lawvm.finland.replay_request import ReplayXmlRequest, ReplayXmlSinks
from lawvm.finland.replay_history_emission import (
    FI_PAIRED_SOURCE_PAYLOAD_EXACT_TIMELINE_RULE_ID,
    _paired_source_payload_exact_timeline_rule_id,
)
from lawvm.finland.source_model import (
    FI_EFFECT_TARGET_RENUMBER_SCOPE_RULE_ID,
    FI_EFFECT_TARGET_RENUMBER_SCOPE_PROOF_REF,
    FI_EFFECT_TARGET_SCOPE_DEDUP_PROOF_REF,
    AmendmentSourceModel,
    EXPRESSION_PAYLOAD_EXACT_STRUCTURE_PROJECTION_RULE_ID,
    EXPRESSION_PAYLOAD_EFFECT_TARGET_DESCENDANT_SEQUENCE_PROOF_REF,
    EXPRESSION_PAYLOAD_NESTED_NUMERIC_SUBSECTION_PROJECTION_RULE_ID,
    EXPRESSION_PAYLOAD_NESTED_NUMERIC_TARGET_RELABEL_PROOF_REF,
    EXPRESSION_PAYLOAD_LETTERED_TAIL_INTRO_RECONCILIATION_PROOF_REF,
    EXPRESSION_PAYLOAD_TERMINAL_CONTENT_COUNT_PROOF_REF,
    EXPRESSION_PAYLOAD_TERMINAL_CONTENT_RECONCILIATION_PROOF_REF,
    EXPRESSION_PAYLOAD_TERMINAL_CONTENT_RECONCILIATION_RULE_ID,
    EXPRESSION_PAYLOAD_POSITIONAL_WRAP_UP_PROJECTION_RULE_ID,
    EXPRESSION_PAYLOAD_SUBSECTION_BOUNDARY_PROJECTION_RULE_ID,
    EXPRESSION_PAYLOAD_UNLABELLED_SUBSECTION_PROJECTION_RULE_ID,
    EXPRESSION_PAYLOAD_WHOLE_SECTION_POSITIONAL_PROJECTION_RULE_ID,
    _project_lettered_tail_children,
)
from lawvm.finland.lowering_scope_recovery import resolve_group_surface_scope
from lawvm.finland.body_coverage import BodyCoveragePayloadRef
from lawvm.finland.effect_terminal_account import FiSvEffectTerminalStatus
from lawvm.finland.source_coordinate_lexer import lex_finlex_source_coordinates
from lawvm.finland.source_normalize import (
    SourceNormalizationProfile,
    normalize_source_ir,
)
from lawvm.finland.source_normalization_kinds import FI_EMBEDDED_PARAGRAPH_SPLIT_LABELS_ATTR
from lawvm.finland.statute import ReplayResult, ReplayState, StatuteContext
from lawvm.finland.structural_source import (
    normalize_finlex_part_cross_heading_text,
    parse_finlex_part_cross_heading_text,
)
from lawvm.finland.swedish_source_reference import parse_swedish_source_references
from lawvm.finland.source_language import TargetVersionLanguage
from lawvm.finland.transparent_store import TransparentCorpusStore

_FI_XML = b"""
<akomaNtoso><act><meta><FRBRname value="Finnish"/></meta><body>
  <section><num>1</num><heading>FI</heading><content><p>finsk text</p></content></section>
</body></act></akomaNtoso>
"""
_SV_XML = b"""
<akomaNtoso><act><meta><FRBRname value="Swedish"/></meta><body>
  <section><num>1</num><heading>SV</heading><content><p>svensk text</p></content></section>
</body></act></akomaNtoso>
"""


_FINLEX_ARCHIVE = resolve_farchive_path("finlex.farchive")[0]


def _section_num_label(element: etree._Element) -> str:
    number = element.find("{*}num")
    return "" if number is None else (number.text or "").replace(" ", "")


def _iter_ir_nodes(root: IRNode):
    pending = [root]
    while pending:
        node = pending.pop()
        yield node
        pending.extend(reversed(node.children))


@dataclass
class _ExpressionStore:
    values: dict[tuple[str, str], bytes]

    def read_source_expression(self, ref: LegalExpressionRef) -> bytes | None:
        return self.values.get((ref.work.local_id, ref.language.value))


def test_expression_lane_binds_exact_sources_and_preserves_digests() -> None:
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    store = _ExpressionStore({("359/2015", "fi"): _FI_XML, ("359/2015", "sv"): _SV_XML})

    pair = lane.source_pair(store, "2015/359")

    assert pair.operation_language is FinlandExpressionLanguage.FI
    assert pair.payload_language is FinlandExpressionLanguage.SV
    assert pair.operation_bytes == _FI_XML
    assert pair.payload_bytes == _SV_XML
    assert pair.operation_digest.digest != pair.payload_digest.digest
    projected = lane.compose_document_bytes(pair)
    assert b'FRBRname value="Finnish"' in projected
    assert b"svensk text" in projected
    assert b"finsk text" not in projected


def test_operation_only_source_gap_is_payload_language_specific() -> None:
    gap = FinlandExpressionSourceGap(
        statute_id="2026/480",
        operation_language=FinlandExpressionLanguage.FI,
        payload_language=FinlandExpressionLanguage.SV,
        missing_language=FinlandExpressionLanguage.SV,
        operation_digest="0" * 64,
    )

    detail = gap.as_detail()
    assert detail["disposition"] == "retain_payload_free_operations_only"
    assert detail["operation_language"] == "fi"
    assert detail["payload_language"] == "sv"
    assert detail["operation_digest"] == "0" * 64
    with pytest.raises(ValueError, match="payload expression"):
        FinlandExpressionSourceGap(
            statute_id="2026/480",
            operation_language=FinlandExpressionLanguage.FI,
            payload_language=FinlandExpressionLanguage.SV,
            missing_language=FinlandExpressionLanguage.FI,
            operation_digest="0" * 64,
        )


def test_swedish_source_reference_owns_language_qualified_coordinate() -> None:
    parsed = parse_swedish_source_references(
        "ändras 5 § och 12 § 2 mom. I sin finska språkdräkt samt 13 §"
    )

    scoped = tuple(
        reference
        for reference in parsed.references
        if reference.language_scope is not None
    )
    assert len(scoped) == 1
    assert scoped[0].address.path == (
        ("section", "12"),
        ("subsection", "2"),
    )
    assert scoped[0].language_scope is not None
    assert scoped[0].language_scope.language is TargetVersionLanguage.FINNISH
    assert scoped[0].language_scope.source_span == "I sin finska språkdräkt"


def test_fi_sv_pair_accounts_for_explicit_other_language_section_scope() -> None:
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    fi = b"""
    <akomaNtoso><act><body>
      <section><num>12</num><subsection><num>2</num><content>fi</content></subsection></section>
    </body></act></akomaNtoso>
    """
    sv = """
    <akomaNtoso><act><formula name="enactingClause"><p>
      ändras 12 § 2 mom. I sin finska språkdräkt
    </p></formula><body>
    </body></act></akomaNtoso>
    """.encode()

    pair = lane.source_pair_from_bytes(
        "1974/911",
        operation_bytes=fi,
        payload_bytes=sv,
    )

    assert pair.missing_payload_section_labels == ()
    assert pair.payload_language_scoped_section_labels == ("12",)
    assert pair.as_detail()["pair_status"] == "BOUND_WITH_LANGUAGE_SCOPED_EXCLUSIONS"


def test_fi_sv_pair_keeps_unqualified_missing_section_as_source_residual() -> None:
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    fi = b"""
    <akomaNtoso><act><body><section><num>12</num></section></body></act></akomaNtoso>
    """
    sv = """
    <akomaNtoso><act><formula name="enactingClause"><p>ändras 12 §</p></formula>
      <body></body></act></akomaNtoso>
    """.encode()

    pair = lane.source_pair_from_bytes(
        "1974/911",
        operation_bytes=fi,
        payload_bytes=sv,
    )

    assert pair.missing_payload_section_labels == ("12",)
    assert pair.payload_language_scoped_section_labels == ()
    assert pair.as_detail()["pair_status"] == "SOURCE_EXPRESSION_CONTRADICTION"


def test_operation_structure_projection_scaffolds_sv_missing_section_without_fi_text() -> None:
    """FI containment may supply an absent SV address, never its prose."""

    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    fi = etree.fromstring(
        """
        <akomaNtoso><act><body><part><num>II osa</num><chapter>
          <num>16 luku</num><section><num>160 §</num>
            <content><p>finsk operation prose must not cross the seam</p></content>
          </section>
        </chapter></part></body></act></akomaNtoso>
        """.encode()
    )
    sv = lane.normalized_payload_tree(
        """
        <akomaNtoso><act><body><chapter><num>16 kap.</num>
          <section><num>159 §</num><content><p>svensk 159</p></content></section>
          <section><num>161 §</num><content><p>svensk 161</p></content></section>
        </chapter></body></act></akomaNtoso>
        """.encode()
    )

    projected, witness = lane.project_operation_structure_onto_payload(
        operation_bytes=etree.tostring(fi),
        payload_tree=sv,
    )

    section_160 = next(
        element
        for element in projected.iter()
        if etree.QName(element).localname == "section"
        and _section_num_label(element) == "160§"
    )
    assert etree.QName(section_160.getparent()).localname == "chapter"
    assert witness.missing_payload_section_shell_labels == ("160",)
    assert witness.as_detail()["projection_status"] == "qualified"
    assert witness.as_detail()["missing_payload_section_shell_rule_id"] == (
        FI_EXPRESSION_MISSING_PAYLOAD_SECTION_SHELL_RULE_ID
    )
    projected_text = etree.tostring(projected)
    assert b"svensk 159" in projected_text and b"svensk 161" in projected_text
    assert b"finsk operation prose" not in projected_text


def test_operation_structure_projection_preserves_existing_payload_part_wrapper() -> None:
    """A paired payload part is structural evidence, not a shell to duplicate."""

    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    operation = etree.fromstring(
        """
        <akomaNtoso><act><body><part><num>2 osa</num><chapter>
          <num>3 luku</num><section><num>12 §</num>
            <content><p>finsk operation prose must not cross the seam</p></content>
          </section>
        </chapter></part></body></act></akomaNtoso>
        """.encode()
    )
    payload = lane.normalized_payload_tree(
        """
        <akomaNtoso><act><body><part><num>2 avdelningen</num><chapter>
          <num>3 kap.</num><section><num>12 §</num>
            <content><p>svensk body</p></content>
          </section>
        </chapter></part></body></act></akomaNtoso>
        """.encode()
    )

    projected, witness = lane.project_operation_structure_onto_payload(
        operation_bytes=etree.tostring(operation),
        payload_tree=payload,
    )

    parts = [
        element
        for element in projected.iter()
        if etree.QName(element).localname == "part"
    ]
    assert len(parts) == 1
    chapters = [
        element
        for element in projected.iter()
        if etree.QName(element).localname == "chapter"
    ]
    assert len(chapters) == 1
    assert etree.QName(chapters[0].getparent()).localname == "part"
    assert witness.moved_chapter_labels == ()
    assert witness.preserved_payload_part_labels == ("2",)
    assert witness.as_detail()["preserved_payload_part_rule_id"] == (
        FI_EXPRESSION_EXISTING_PAYLOAD_PART_WRAPPER_RULE_ID
    )
    assert b"svensk body" in etree.tostring(projected)
    assert b"finsk operation prose" not in etree.tostring(projected)


def test_operation_structure_projection_preserves_compact_swedish_part_wrapper() -> None:
    """The Swedish ``delII`` source wrapper binds to FI part ``2`` directly."""

    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    operation = etree.fromstring(
        """
        <akomaNtoso><act><body><part><num>2 osa</num><chapter>
          <num>3 luku</num><section><num>12 §</num>
            <content><p>finsk operation prose must not cross the seam</p></content>
          </section>
        </chapter></part></body></act></akomaNtoso>
        """.encode()
    )
    payload = lane.normalized_payload_tree(
        """
        <akomaNtoso><act><body><part><num>delii osa</num><chapter>
          <num>3 kap.</num><section><num>12 §</num>
            <content><p>svensk body</p></content>
          </section>
        </chapter></part></body></act></akomaNtoso>
        """.encode()
    )

    projected, witness = lane.project_operation_structure_onto_payload(
        operation_bytes=etree.tostring(operation),
        payload_tree=payload,
    )

    parts = [
        element
        for element in projected.iter()
        if etree.QName(element).localname == "part"
    ]
    assert len(parts) == 1
    assert _section_num_label(next(parts[0].iter("section"))) == "12§"
    assert witness.preserved_payload_part_labels == ("2",)
    assert b"svensk body" in etree.tostring(projected)
    assert b"finsk operation prose" not in etree.tostring(projected)


def test_operation_structure_projection_reparents_direct_section_run_into_chapter() -> None:
    """A flattened payload tail follows the exact FI chapter/eId witness."""

    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    operation = etree.fromstring(
        """
        <akomaNtoso><act><body><hcontainer>
          <chapter eId="chp_7"><num>7 luku</num>
            <section eId="chp_7__sec_28"><num>28 §</num></section>
            <crossHeading eId="chp_7__crossHeading"/>
            <section eId="chp_7__sec_34"><num>34 §</num></section>
            <crossHeading eId="chp_7__crossHeading_2"/>
            <section eId="chp_7__sec_35"><num>35 §</num></section>
          </chapter>
          <chapter eId="chp_8"><num>8 luku</num></chapter>
        </hcontainer></body></act></akomaNtoso>
        """.encode()
    )
    payload = lane.normalized_payload_tree(
        """
        <akomaNtoso><act><body><hcontainer>
          <chapter eId="chp_7"><num>7 kap.</num>
            <section eId="chp_7__sec_28"><num>28 §</num><content><p>28</p></content></section>
          </chapter>
          <crossHeading eId="chp_7__crossHeading"/>
          <section eId="chp_7__sec_34"><num>34 §</num><content><p>34</p></content></section>
          <crossHeading eId="chp_7__crossHeading_2"/>
          <section eId="chp_7__sec_35"><num>35 §</num><content><p>35</p></content></section>
          <chapter eId="chp_8"><num>8 kap.</num></chapter>
        </hcontainer></body></act></akomaNtoso>
        """.encode()
    )

    projected, witness = lane.project_operation_structure_onto_payload(
        operation_bytes=etree.tostring(operation),
        payload_tree=payload,
    )

    chapter_7 = next(
        element
        for element in projected.iter()
        if etree.QName(element).localname == "chapter"
        and element.get("eId") == "chp_7"
    )
    assert [
        (etree.QName(child).localname, child.get("eId"))
        for child in chapter_7
        if etree.QName(child).localname in {"section", "crossHeading"}
    ] == [
        ("section", "chp_7__sec_28"),
        ("crossHeading", "chp_7__crossHeading"),
        ("section", "chp_7__sec_34"),
        ("crossHeading", "chp_7__crossHeading_2"),
        ("section", "chp_7__sec_35"),
    ]
    assert not any(
        element.getparent() is not None
        and etree.QName(element.getparent()).localname == "hcontainer"
        and etree.QName(element).localname == "section"
        and element.get("eId") in {"chp_7__sec_34", "chp_7__sec_35"}
        for element in projected.iter()
    )
    assert len(witness.direct_section_projections) == 1
    assert witness.direct_section_projections[0].chapter_label == "7"
    assert witness.direct_section_projections[0].section_labels == ("34", "35")
    assert witness.direct_section_projections[0].as_detail()["rule_id"] == (
        FI_EXPRESSION_DIRECT_SECTION_CHAPTER_PROJECTION_RULE_ID
    )


def test_operation_structure_projection_rejects_unbound_flattened_heading() -> None:
    """A flattened section without a stable heading witness stays residual."""

    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    operation = etree.fromstring(
        """
        <akomaNtoso><act><body><chapter><num>7 luku</num>
          <section><num>1 §</num></section>
          <crossHeading eId="chp_7__crossHeading"/>
          <section><num>2 §</num></section>
        </chapter></body></act></akomaNtoso>
        """.encode()
    )
    payload = lane.normalized_payload_tree(
        """
        <akomaNtoso><act><body>
          <chapter><num>7 kap.</num><section><num>1 §</num></section></chapter>
          <crossHeading/>
          <section><num>2 §</num><content><p>svensk text</p></content></section>
        </body></act></akomaNtoso>
        """.encode()
    )

    projected, witness = lane.project_operation_structure_onto_payload(
        operation_bytes=etree.tostring(operation),
        payload_tree=payload,
    )

    section_2 = next(
        element
        for element in projected.iter()
        if etree.QName(element).localname == "section"
        and _section_num_label(element) == "2§"
    )
    assert etree.QName(section_2.getparent()).localname == "body"
    assert witness.direct_section_projections == ()


def test_paired_base_context_keeps_metadata_and_body_sources_separate() -> None:
    """The SV body owns base IR without manufacturing a hybrid source XML."""

    fi = b"""
    <akomaNtoso><act><meta>
      <identification><FRBRname value="FI metadata"/>
        <FRBRdate name="dateIssued" date="2015-02-03"/>
      </identification>
      <docNumber>359/2015</docNumber><docTitle>FI title</docTitle>
    </meta><body><section><num>1</num><content><p>finsk text</p></content></section></body></act></akomaNtoso>
    """
    sv = b"""
    <akomaNtoso><act><body>
      <section><num>1</num><content><p>svensk text</p></content></section>
    </body></act></akomaNtoso>
    """

    ctx = StatuteContext.from_xml_with_body_source(
        metadata_xml_bytes=fi,
        body_xml_bytes=sv,
    )

    assert ctx.base_xml_bytes == fi
    assert ctx.base_body_xml_bytes == sv
    assert ctx.operative_body_xml_bytes == sv
    assert ctx.id == "359/2015"
    assert ctx.issue_date == "2015-02-03"
    assert "svensk text" in irnode_to_text(ctx.base_ir)
    assert "finsk text" not in irnode_to_text(ctx.base_ir)


def test_expression_payload_profile_preserves_unowned_paragraph_peers() -> None:
    """A paired body keeps source peers instead of applying FI-only repairs.

    The source has two unnumbered paragraphs before an explicit numbered item
    and one unnumbered paragraph after it.  Native-FI normalization historically
    assigns positional labels, absorbs the tail, and prunes the resulting
    normalized duplicate.  The expression-payload profile keeps every source
    unit, leaves positional coordinates unresolved, and still preserves the
    explicit item coordinate used by FI operations.
    """

    fi = b"""
    <akomaNtoso><act><meta><docNumber>359/2015</docNumber>
      <docTitle>FI title</docTitle></meta><body>
      <section><num>1</num></section>
    </body></act></akomaNtoso>
    """
    sv = b"""
    <akomaNtoso><act><body><section><num>1</num><subsection><num>1</num>
      <paragraph><content><p>source peer one</p></content></paragraph>
      <paragraph><content><p>source peer two</p></content></paragraph>
      <paragraph><num>1.</num><content><p>explicit item.</p></content></paragraph>
      <paragraph><content><p>source tail peer</p></content></paragraph>
    </subsection></section></body></act></akomaNtoso>
    """

    ctx = StatuteContext.from_xml_with_body_source(
        metadata_xml_bytes=fi,
        body_xml_bytes=sv,
        normalization_profile=SourceNormalizationProfile.EXPRESSION_PAYLOAD,
    )
    section = next(child for child in ctx.base_ir.children if child.label == "1")
    paragraphs: list[IRNode] = []
    pending = list(section.children)
    while pending:
        node = pending.pop()
        if node.kind is IRNodeKind.PARAGRAPH:
            paragraphs.append(node)
        pending.extend(node.children)

    # XML ingest may split a terminal peer into a following subsection before
    # the normalization waist; the source text must still survive and the
    # explicit item must remain bound.
    assert len(paragraphs) >= 3
    assert any(paragraph.label is None for paragraph in paragraphs)
    assert any(paragraph.label == "1." for paragraph in paragraphs)
    assert all(
        paragraph.attrs.get("lawvm_source_positional_label")
        for paragraph in paragraphs
        if paragraph.label is None
    )
    assert all(
        paragraph.attrs.get(
            "lawvm_expression_payload_source_positional_witness"
        ) is True
        for paragraph in paragraphs
        if paragraph.attrs.get("lawvm_source_positional_label")
    )
    text = irnode_to_text(section)
    assert all(marker in text for marker in ("source peer one", "explicit item", "source tail peer"))
    assert not any(
        fact.kind_value in {"base_tail_prose_absorb", "base_duplicate_sibling_drop"}
        for fact in ctx.source_normalization_facts
    )
    assert any(
        fact.kind_value == "base_expression_payload_positional_label_unresolved"
        for fact in ctx.source_normalization_facts
    )


def test_expression_payload_profile_parses_proven_flat_item_marker_run() -> None:
    """A flat paired-body list becomes typed source structure only as a run."""

    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="221",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="221 §"),
            IRNode(kind=IRNodeKind.OMISSION),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="3. Intro."),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="a) first."),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="3",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="b) second."),),
            ),
        ),
    )

    normalized, facts = normalize_source_ir(
        section,
        "2099/221",
        allow_dotted_paragraph_subsection_promotion=False,
        profile=SourceNormalizationProfile.EXPRESSION_PAYLOAD,
    )

    slots = [child for child in normalized.children if child.kind is IRNodeKind.SUBSECTION]
    assert [child.children[0].kind for child in slots] == [
        IRNodeKind.INTRO,
        IRNodeKind.PARAGRAPH,
        IRNodeKind.PARAGRAPH,
    ]
    assert [slots[index].children[0].label for index in (1, 2)] == ["a", "b"]
    assert [
        child.children[1].text
        for child in (slots[1].children[0], slots[2].children[0])
    ] == ["first.", "second."]
    assert sum(
        fact.kind_value == "base_expression_payload_flat_item_marker"
        for fact in facts
    ) == 3


def test_expression_payload_profile_does_not_promote_one_item_like_prose_slot() -> None:
    """A lone ``a)`` sentence remains unresolved source prose."""

    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="a) ordinary prose."),),
            ),
        ),
    )

    normalized, facts = normalize_source_ir(
        section,
        "2099/1",
        allow_dotted_paragraph_subsection_promotion=False,
        profile=SourceNormalizationProfile.EXPRESSION_PAYLOAD,
    )

    subsection = next(child for child in normalized.children if child.kind is IRNodeKind.SUBSECTION)
    assert subsection.children[0].kind is IRNodeKind.CONTENT
    assert not any(
        fact.kind_value == "base_expression_payload_flat_item_marker" for fact in facts
    )


def _nested_numeric_expression_section(*, final_marker: str = "6.") -> IRNode:
    def letter(kind: IRNodeKind, label: str, text: str) -> IRNode:
        return IRNode(
            kind=kind,
            label=label,
            children=(
                IRNode(kind=IRNodeKind.NUM, text=f"{label})"),
                IRNode(kind=IRNodeKind.CONTENT, text=text),
            ),
        )

    nested_three = IRNode(
        kind=IRNodeKind.SUBPARAGRAPH,
        children=(
            IRNode(kind=IRNodeKind.INTRO, text="3. Third moment."),
            letter(IRNodeKind.SUBPARAGRAPH, "a", "third a."),
            letter(IRNodeKind.SUBPARAGRAPH, "b", "third b."),
        ),
    )
    nested_four = IRNode(
        kind=IRNodeKind.SUBPARAGRAPH,
        children=(
            IRNode(kind=IRNodeKind.INTRO, text="4. Fourth moment."),
            letter(IRNodeKind.SUBPARAGRAPH, "a", "fourth a."),
        ),
    )
    second = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="2.",
        children=(
            IRNode(kind=IRNodeKind.INTRO, text="2. Second moment."),
            letter(IRNodeKind.SUBPARAGRAPH, "a", "second a."),
            letter(IRNodeKind.SUBPARAGRAPH, "b", "second b."),
            nested_three,
            nested_four,
        ),
    )
    fifth = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="5.",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="5."),
            IRNode(kind=IRNodeKind.CONTENT, text="fifth moment."),
        ),
    )
    final = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label=final_marker,
        children=(
            IRNode(kind=IRNodeKind.NUM, text=final_marker),
            IRNode(kind=IRNodeKind.CONTENT, text="final moment."),
        ),
    )
    first = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.INTRO, text="1. First moment."),
            letter(IRNodeKind.PARAGRAPH, "a", "first a."),
            second,
            fifth,
            final,
        ),
    )
    return IRNode(
        kind=IRNodeKind.SECTION,
        label="24a",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="24 a §"),
            IRNode(kind=IRNodeKind.HEADING, text="Synthetic"),
            first,
        ),
    )


def test_expression_payload_profile_splits_witnessed_nested_numeric_moments() -> None:
    normalized, facts = normalize_source_ir(
        _nested_numeric_expression_section(),
        "2099/24a",
        allow_dotted_paragraph_subsection_promotion=False,
        preserve_explicit_subsection_boundaries=True,
        profile=SourceNormalizationProfile.EXPRESSION_PAYLOAD,
    )

    subsections = [
        child for child in normalized.children if child.kind is IRNodeKind.SUBSECTION
    ]
    assert [subsection.label for subsection in subsections] == ["1", "2", "3", "4", "5", "6"]
    assert [subsection.children[0].kind for subsection in subsections[:4]] == [
        IRNodeKind.INTRO,
        IRNodeKind.INTRO,
        IRNodeKind.INTRO,
        IRNodeKind.INTRO,
    ]
    assert [subsection.children[0].kind for subsection in subsections[4:]] == [
        IRNodeKind.CONTENT,
        IRNodeKind.CONTENT,
    ]
    assert sum(
        fact.kind_value == "base_expression_payload_nested_numeric_subsection_split"
        for fact in facts
    ) == 1


def test_expression_payload_profile_preserves_terminal_nested_omission() -> None:
    """A terminal source omission stays attached to its typed moment slot."""

    section = _nested_numeric_expression_section()
    first = next(child for child in section.children if child.label == "1")
    second = next(child for child in first.children if child.label == "2.")
    nested_four_index = next(
        index
        for index, child in enumerate(second.children)
        if any(
            descendant.kind is IRNodeKind.INTRO
            and str(descendant.text or "").startswith("4.")
            for descendant in child.children
        )
    )
    nested_four = second.children[nested_four_index]
    nested_four = replace(
        nested_four,
        children=(*nested_four.children, IRNode(kind=IRNodeKind.OMISSION, text="omitted")),
    )
    second = replace(
        second,
        children=(
            *second.children[:nested_four_index],
            nested_four,
            *second.children[nested_four_index + 1 :],
        ),
    )
    second_index = first.children.index(next(child for child in first.children if child.label == "2."))
    first = replace(
        first,
        children=(
            *first.children[:second_index],
            second,
            *first.children[second_index + 1 :],
        ),
    )
    first_index = section.children.index(next(child for child in section.children if child.label == "1"))
    section = replace(
        section,
        children=(
            *section.children[:first_index],
            first,
            *section.children[first_index + 1 :],
        ),
    )

    normalized, _facts = normalize_source_ir(
        section,
        "2099/24a",
        allow_dotted_paragraph_subsection_promotion=False,
        preserve_explicit_subsection_boundaries=True,
        profile=SourceNormalizationProfile.EXPRESSION_PAYLOAD,
    )

    subsection_four = next(
        child
        for child in normalized.children
        if child.kind is IRNodeKind.SUBSECTION and child.label == "4"
    )
    assert subsection_four.children[-1].kind is IRNodeKind.OMISSION


def test_expression_payload_profile_rejects_nested_numeric_marker_gap() -> None:
    normalized, facts = normalize_source_ir(
        _nested_numeric_expression_section(final_marker="7."),
        "2099/24a",
        allow_dotted_paragraph_subsection_promotion=False,
        preserve_explicit_subsection_boundaries=True,
        profile=SourceNormalizationProfile.EXPRESSION_PAYLOAD,
    )

    assert normalized == _nested_numeric_expression_section(final_marker="7.")
    assert not any(
        fact.kind_value == "base_expression_payload_nested_numeric_subsection_split"
        for fact in facts
    )


def test_expression_payload_profile_splits_punctuationless_numeric_run() -> None:
    """A witnessed SV ``1 text`` paragraph still maps to FI moment slots.

    The first Swedish paragraph in one historical Finlex family has no
    punctuation-bearing ``<num>``; the importer carries its source-order label
    and the body starts with the same explicit number.  The second paragraph
    is conventionally dotted.  The pair is admitted only as one contiguous
    typed numeric run, never from ordinal position alone.
    """

    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="94",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="94 §"),
            IRNode(kind=IRNodeKind.HEADING, text="SV"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                attrs={
                    "lawvm_source_positional_label": "1",
                    "lawvm_expression_payload_source_positional_witness": True,
                },
                children=(
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="1",
                        attrs={
                            "lawvm_source_positional_label": "1",
                            "lawvm_expression_payload_source_positional_witness": True,
                        },
                        children=(IRNode(kind=IRNodeKind.CONTENT, text="1 First."),),
                    ),
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="2.",
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="2."),
                            IRNode(kind=IRNodeKind.CONTENT, text="Second."),
                        ),
                    ),
                ),
            ),
        ),
    )

    normalized, facts = normalize_source_ir(
        section,
        "2099/94",
        allow_dotted_paragraph_subsection_promotion=False,
        preserve_explicit_subsection_boundaries=True,
        profile=SourceNormalizationProfile.EXPRESSION_PAYLOAD,
    )

    subsections = [
        child for child in normalized.children if child.kind is IRNodeKind.SUBSECTION
    ]
    assert [subsection.label for subsection in subsections] == ["1", "2"]
    assert all(
        subsection.children[0].kind is IRNodeKind.CONTENT
        for subsection in subsections
    )
    assert "First." in irnode_to_text(subsections[0])
    assert "Second." in irnode_to_text(subsections[1])
    assert sum(
        fact.kind_value == "base_expression_payload_nested_numeric_subsection_split"
        for fact in facts
    ) == 1


def test_expression_payload_profile_does_not_split_unwitnessed_numeric_prose() -> None:
    """A matching ``1 text`` prefix without the source witness stays prose."""

    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="94",
        children=(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="1",
                        children=(IRNode(kind=IRNodeKind.CONTENT, text="1 ordinary."),),
                    ),
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="2.",
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="2."),
                            IRNode(kind=IRNodeKind.CONTENT, text="second."),
                        ),
                    ),
                ),
            ),
        ),
    )

    normalized, facts = normalize_source_ir(
        section,
        "2099/94",
        allow_dotted_paragraph_subsection_promotion=False,
        preserve_explicit_subsection_boundaries=True,
        profile=SourceNormalizationProfile.EXPRESSION_PAYLOAD,
    )

    assert normalized == section
    assert not any(
        fact.kind_value == "base_expression_payload_nested_numeric_subsection_split"
        for fact in facts
    )


def test_expression_payload_projects_numeric_item_split_witness() -> None:
    """FI's source-split item 4 keeps its Swedish body at the FI address."""

    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    fi = """
    <akomaNtoso><act><preamble><formula><p>muutetaan 17 § seuraavasti:</p></formula></preamble><body>
      <section><num>17 §</num><subsection><intro><p>FI intro</p></intro>
        <paragraph><num>3)</num><content><p>FI three; 4) FI four;</p></content></paragraph>
        <paragraph><num>5)</num><content><p>FI five.</p></content></paragraph>
      </subsection></section>
    </body></act></akomaNtoso>
    """.encode()
    sv = """
    <akomaNtoso><act><preamble><formula name="enactingClause"><p>17 § ändras som följer:</p></formula></preamble><body>
      <section><num>17 §</num><subsection><intro><p>SV intro</p></intro>
        <paragraph><num>3)</num><content><p>sv three,</p></content></paragraph>
        <paragraph><num>4)</num><content><p>sv four,</p></content></paragraph>
        <paragraph><num>5)</num><content><p>sv five.</p></content></paragraph>
      </subsection></section>
    </body></act></akomaNtoso>
    """.encode()
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="2011/266",
        source_bytes=fi,
        payload_tree=lane.normalized_payload_tree(sv),
        payload_source_bytes=sv,
        payload_language=LanguageTag(value="sv"),
    )
    payload = model.lookup_payload_ir("section", "17").payload_ir
    assert payload is not None

    projection = model.project_expression_payload_operation_structure(
        "section", "17", None, None, "", payload
    )

    assert projection.status == "proved"
    assert (
        projection.projection_rule_id
        == EXPRESSION_PAYLOAD_EXACT_STRUCTURE_PROJECTION_RULE_ID
    )
    assert projection.payload_ir is not None
    subsection = next(
        child
        for child in projection.payload_ir.children
        if child.kind is IRNodeKind.SUBSECTION
    )
    paragraphs = [child for child in subsection.children if child.kind is IRNodeKind.PARAGRAPH]
    assert [paragraph.label for paragraph in paragraphs] == ["3", "4", "5"]
    assert irnode_to_text(paragraphs[0]) == "3) sv three,"
    assert irnode_to_text(paragraphs[1]) == "4) sv four,"
    assert FI_EMBEDDED_PARAGRAPH_SPLIT_LABELS_ATTR not in paragraphs[0].attrs
    assert "fi_operation_embedded_item_marker_witness" in projection.proof_refs

    mismatched_target = model.project_expression_payload_operation_structure(
        "section", "17", None, None, "99", payload
    )
    assert mismatched_target.status != "proved"


def test_expression_payload_numeric_item_split_requires_typed_fi_witness() -> None:
    """A Swedish-only extra item cannot create a structural projection."""

    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    fi = """
    <akomaNtoso><act><preamble><formula><p>muutetaan 17 § seuraavasti:</p></formula></preamble><body>
      <section><num>17 §</num><subsection><intro><p>FI intro</p></intro>
        <paragraph><num>3)</num><content><p>FI three; 4) FI four;</p></content></paragraph>
        <paragraph><num>6)</num><content><p>FI six.</p></content></paragraph>
      </subsection></section>
    </body></act></akomaNtoso>
    """.encode()
    sv = """
    <akomaNtoso><act><preamble><formula name="enactingClause"><p>17 § ändras som följer:</p></formula></preamble><body>
      <section><num>17 §</num><subsection><intro><p>SV intro</p></intro>
        <paragraph><num>3)</num><content><p>sv three,</p></content></paragraph>
        <paragraph><num>4)</num><content><p>sv four,</p></content></paragraph>
        <paragraph><num>6)</num><content><p>sv six.</p></content></paragraph>
      </subsection></section>
    </body></act></akomaNtoso>
    """.encode()
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="2011/266",
        source_bytes=fi,
        payload_tree=lane.normalized_payload_tree(sv),
        payload_source_bytes=sv,
        payload_language=LanguageTag(value="sv"),
    )
    payload = model.lookup_payload_ir("section", "17").payload_ir
    assert payload is not None

    projection = model.project_expression_payload_operation_structure(
        "section", "17", None, None, "", payload
    )

    assert projection.status == "unresolved"
    assert projection.payload_ir is None
    assert "lacks a FI split witness" in projection.residual


def test_expression_payload_projects_exact_fi_structure_with_nested_subparagraphs() -> None:
    """Exact FI/SV hierarchy uses FI labels while taking Swedish leaf text."""

    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    fi = """
    <akomaNtoso><act>
      <preamble><formula><p>Muutetaan 101 § seuraavasti:</p></formula></preamble>
      <body><section><num>101 §</num><heading>FI heading</heading>
        <subsection><num>1)</num><intro><p>FI intro</p></intro>
          <paragraph><num>1)</num><content><p>FI one.</p></content></paragraph>
          <paragraph><num>2)</num><intro><p>FI list:</p></intro>
            <subparagraph><num>a)</num><content><p>FI a.</p></content></subparagraph>
            <subparagraph><num>b)</num><content><p>FI b.</p></content></subparagraph>
          </paragraph>
        </subsection>
      </section></body>
    </act></akomaNtoso>
    """.encode()
    sv = """
    <akomaNtoso><act>
      <preamble><formula name="enactingClause"><p>101 § ändras som följer:</p></formula></preamble>
      <body><section><num>101 §</num><heading>SV heading</heading>
        <subsection><num>1)</num><intro><p>SV intro</p></intro>
          <paragraph><num>1)</num><content><p>SV one.</p></content></paragraph>
          <paragraph><num>2)</num><intro><p>SV list:</p></intro>
            <subparagraph><num>a)</num><content><p>SV a.</p></content></subparagraph>
            <subparagraph><num>b)</num><content><p>SV b.</p></content></subparagraph>
          </paragraph>
        </subsection>
      </section></body>
    </act></akomaNtoso>
    """.encode()
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="2099/439",
        source_bytes=fi,
        payload_tree=lane.normalized_payload_tree(sv),
        payload_source_bytes=sv,
        payload_language=LanguageTag(value="sv"),
    )
    payload = model.lookup_payload_ir("section", "101").payload_ir
    assert payload is not None
    projection = model.project_expression_payload_operation_structure(
        "section", "101", None, None, "", payload
    )

    assert projection.status == "proved"
    assert projection.projection_rule_id == EXPRESSION_PAYLOAD_EXACT_STRUCTURE_PROJECTION_RULE_ID
    assert projection.payload_ir is not None
    assert "SV a." in irnode_to_text(projection.payload_ir)
    assert "FI a." not in irnode_to_text(projection.payload_ir)
    subsection = next(
        child
        for child in projection.payload_ir.children
        if child.kind is IRNodeKind.SUBSECTION
    )
    paragraph_two = next(
        child
        for child in subsection.children
        if child.kind is IRNodeKind.PARAGRAPH and child.label == "2"
    )
    assert paragraph_two.label == "2"
    assert [child.label for child in paragraph_two.children if child.kind is IRNodeKind.SUBPARAGRAPH] == [
        "a",
        "b",
    ]


def test_expression_payload_projects_whole_section_positional_fi_structure() -> None:
    """A section-wide replacement may own one unnumbered FI subsection body."""

    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    fi = """
    <akomaNtoso><act>
      <preamble><formula><p>Muutetaan 101 § seuraavasti:</p></formula></preamble>
      <body><section><num>101 §</num><heading>FI heading</heading>
        <subsection><intro><p>FI intro</p></intro>
          <paragraph><num>1)</num><content><p>FI one.</p></content></paragraph>
          <paragraph><num>2)</num><intro><p>FI list:</p></intro>
            <subparagraph><num>a)</num><content><p>FI a.</p></content></subparagraph>
            <subparagraph><num>b)</num><content><p>FI b.</p></content></subparagraph>
          </paragraph>
        </subsection>
      </section></body>
    </act></akomaNtoso>
    """.encode()
    sv = """
    <akomaNtoso><act>
      <preamble><formula name="enactingClause"><p>101 § ändras som följer:</p></formula></preamble>
      <body><section><num>101 §</num><heading>SV heading</heading>
        <subsection><intro><p>SV intro</p></intro>
          <paragraph><num>1)</num><content><p>SV one.</p></content></paragraph>
          <paragraph><num>2)</num><intro><p>SV list:</p></intro>
            <subparagraph><num>a)</num><content><p>SV a.</p></content></subparagraph>
            <subparagraph><num>b)</num><content><p>SV b.</p></content></subparagraph>
          </paragraph>
        </subsection>
      </section></body>
    </act></akomaNtoso>
    """.encode()
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="2099/441",
        source_bytes=fi,
        payload_tree=lane.normalized_payload_tree(sv),
        payload_source_bytes=sv,
        payload_language=LanguageTag(value="sv"),
    )
    payload = model.lookup_payload_ir("section", "101").payload_ir
    assert payload is not None

    projection = model.project_expression_payload_operation_structure(
        "section", "101", None, None, "", payload
    )

    assert projection.status == "proved"
    assert (
        projection.projection_rule_id
        == EXPRESSION_PAYLOAD_WHOLE_SECTION_POSITIONAL_PROJECTION_RULE_ID
    )
    assert projection.payload_ir is not None
    assert "SV a." in irnode_to_text(projection.payload_ir)
    assert "FI a." not in irnode_to_text(projection.payload_ir)
    assert "fi_operation_whole_section_positional_structure_unique" in projection.proof_refs


def test_expression_payload_bridges_swedish_wrap_up_onto_fi_subparagraph() -> None:
    """A typed Swedish sentencing wrap-up keeps the FI paragraph shape."""

    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    fi = """
    <akomaNtoso><act>
      <preamble><formula><p>Muutetaan 185 §:n 1 momentti seuraavasti:</p></formula></preamble>
      <body><section><num>185 §</num><heading>FI heading</heading>
        <subsection><intro><p>FI intro</p></intro>
          <paragraph><num>1)</num><content><p>FI one.</p></content></paragraph>
          <paragraph><num>2)</num><intro><p>FI sentencing lead.</p></intro>
            <subparagraph><content><p>FI sentencing.</p></content></subparagraph>
            <hcontainer name="omission"/>
          </paragraph>
        </subsection>
      </section></body>
    </act></akomaNtoso>
    """.encode()
    sv = """
    <akomaNtoso><act>
      <preamble><formula name="enactingClause"><p>185 § ändras som följer:</p></formula></preamble>
      <body><section><num>185 §</num><heading>SV heading</heading>
        <subsection><intro><p>SV intro</p></intro>
          <paragraph><num>1)</num><content><p>SV one.</p></content></paragraph>
          <paragraph><num>2)</num><content><p>SV sentencing lead.</p></content></paragraph>
          <wrapUp><p>SV sentencing.</p></wrapUp>
        </subsection>
      </section></body>
    </act></akomaNtoso>
    """.encode()
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="2099/440",
        source_bytes=fi,
        payload_tree=lane.normalized_payload_tree(sv),
        payload_source_bytes=sv,
        payload_language=LanguageTag(value="sv"),
    )
    payload = model.lookup_payload_ir("section", "185").payload_ir
    assert payload is not None
    projection = model.project_expression_payload_operation_structure(
        "section", "185", None, None, "1", payload
    )

    assert projection.status == "proved"
    assert (
        projection.projection_rule_id
        == EXPRESSION_PAYLOAD_POSITIONAL_WRAP_UP_PROJECTION_RULE_ID
    )
    assert projection.payload_ir is not None
    projected_text = irnode_to_text(projection.payload_ir)
    assert "SV sentencing" in projected_text
    assert "FI sentencing" not in projected_text
    assert any(
        node.kind is IRNodeKind.SUBPARAGRAPH
        and "SV sentencing" in irnode_to_text(node)
        for node in _iter_ir_nodes(projection.payload_ir)
    )


def test_real_2009_323_projects_exact_swedish_body_onto_fi_structure() -> None:
    """A corpus pair with nested moments uses the exact-shape rule."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            pair = lane.source_pair(store, "2009/323")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 2009/323 expression pair")
        model = AmendmentSourceModel.from_tree(
            etree.fromstring(pair.operation_bytes),
            source_ref="2009/323",
            source_bytes=pair.operation_bytes,
            payload_tree=lane.normalized_payload_tree(pair.payload_bytes),
            payload_source_bytes=pair.payload_bytes,
            payload_language=LanguageTag(value="sv"),
        )
        payload = model.lookup_payload_ir(
            "section", "185", target_chapter="12"
        ).payload_ir
        assert payload is not None
        projection = model.project_expression_payload_operation_structure(
            "section", "185", "12", None, "1", payload
        )

        assert projection.status == "proved"
        assert projection.projection_rule_id == EXPRESSION_PAYLOAD_EXACT_STRUCTURE_PROJECTION_RULE_ID
        assert projection.payload_ir is not None
        projected_text = irnode_to_text(projection.payload_ir)
        assert "Utlänningsförseelse" in projected_text
        assert "Ulkomaalaisrikkomus" not in projected_text
        assert any(
            node.kind is IRNodeKind.SUBPARAGRAPH
            for node in _iter_ir_nodes(projection.payload_ir)
        )
    finally:
        store.close()


def test_real_2007_360_projects_swedish_wrap_up_onto_fi_subparagraph() -> None:
    """The corpus sentencing wrap-up keeps FI's nested paragraph identity."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            pair = lane.source_pair(store, "2007/360")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 2007/360 expression pair")
        model = AmendmentSourceModel.from_tree(
            etree.fromstring(pair.operation_bytes),
            source_ref="2007/360",
            source_bytes=pair.operation_bytes,
            payload_tree=lane.normalized_payload_tree(pair.payload_bytes),
            payload_source_bytes=pair.payload_bytes,
            payload_language=LanguageTag(value="sv"),
        )
        payload = model.lookup_payload_ir(
            "section", "185", target_chapter="10"
        ).payload_ir
        assert payload is not None
        projection = model.project_expression_payload_operation_structure(
            "section", "185", "10", None, "1", payload
        )

        assert projection.status == "proved"
        assert (
            projection.projection_rule_id
            == EXPRESSION_PAYLOAD_POSITIONAL_WRAP_UP_PROJECTION_RULE_ID
        )
        assert projection.payload_ir is not None
        assert "skall för utlänningsförseelse dömas till böter" in irnode_to_text(
            projection.payload_ir
        )
    finally:
        store.close()


def test_real_fi_sv_projects_whole_section_positional_nested_bodies() -> None:
    """FI section replacements with unnumbered subsections use FI structure."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        for source_ref, section, chapter in (
            ("2015/194", "101", "6"),
            ("2018/720", "46", "4"),
        ):
            try:
                pair = lane.source_pair(store, source_ref)
            except ExpressionLaneSourceMissing:
                pytest.skip(f"the local archive lacks the FI/SV {source_ref} expression pair")
            model = AmendmentSourceModel.from_tree(
                etree.fromstring(pair.operation_bytes),
                source_ref=source_ref,
                source_bytes=pair.operation_bytes,
                payload_tree=lane.normalized_payload_tree(pair.payload_bytes),
                payload_source_bytes=pair.payload_bytes,
                payload_language=LanguageTag(value="sv"),
            )
            payload = model.lookup_payload_ir(
                "section", section, target_chapter=chapter
            ).payload_ir
            assert payload is not None
            projection = model.project_expression_payload_operation_structure(
                "section", section, chapter, None, "", payload
            )

            assert projection.status == "proved"
            assert (
                projection.projection_rule_id
                == EXPRESSION_PAYLOAD_WHOLE_SECTION_POSITIONAL_PROJECTION_RULE_ID
            )
            assert projection.payload_ir is not None
            assert "fi_operation_whole_section_positional_structure_unique" in projection.proof_refs
            assert any(
                node.kind is IRNodeKind.SUBPARAGRAPH
                for node in _iter_ir_nodes(projection.payload_ir)
            )
    finally:
        store.close()


def test_expression_payload_projects_one_positional_subsection_onto_fi_target() -> None:
    """A positional body slot may take its subsection label only from FI."""

    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    fi = """
    <akomaNtoso><act>
      <preamble><formula name="enactingClause"><p>Muutetaan 1 §:n 2 momentti seuraavasti:</p></formula></preamble>
      <body><section><num>1 §</num><heading>FI heading</heading>
        <hcontainer name="omission"/>
        <subsection><intro><p>FI intro</p></intro>
          <paragraph><num>1)</num><content><p>FI one.</p></content></paragraph>
          <paragraph><num>2)</num><content><p>FI two.</p></content></paragraph>
          <hcontainer name="omission"/>
        </subsection>
      </section></body>
    </act></akomaNtoso>
    """.encode()
    sv = """
    <akomaNtoso><act>
      <preamble><formula name="enactingClause"><p>1 § ändras som följer:</p></formula></preamble>
      <body><section><num>1 §</num><heading>SV heading</heading>
        <hcontainer name="omission"/>
        <subsection><intro><p>SV intro</p></intro>
          <paragraph><num>1)</num><content><p>SV one.</p></content></paragraph>
          <paragraph><num>2)</num><content><p>SV two.</p></content></paragraph>
          <hcontainer name="omission"/>
        </subsection>
      </section></body>
    </act></akomaNtoso>
    """.encode()
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="2099/437",
        source_bytes=fi,
        payload_tree=lane.normalized_payload_tree(sv),
        payload_source_bytes=sv,
        payload_language=LanguageTag(value="sv"),
    )
    payload = model.lookup_payload_ir("section", "1").payload_ir
    assert payload is not None
    projection = model.project_expression_payload_operation_structure(
        "section", "1", None, None, "2", payload
    )
    assert projection.status == "proved"
    assert (
        projection.projection_rule_id
        == EXPRESSION_PAYLOAD_UNLABELLED_SUBSECTION_PROJECTION_RULE_ID
    )
    assert projection.payload_ir is not None
    subsection = next(
        child
        for child in projection.payload_ir.children
        if child.kind is IRNodeKind.SUBSECTION
    )
    assert subsection.label == "2"
    assert "SV two." in irnode_to_text(subsection)


def test_expression_payload_preserves_typed_swedish_lettered_parent_intro() -> None:
    """Family-A projection carries a Swedish parent intro with its tail."""

    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    fi = """
    <akomaNtoso><act>
      <preamble><formula name="enactingClause"><p>Muutetaan 12 §:n 1 momentti seuraavasti:</p></formula></preamble>
      <body><section><num>12 §</num><heading>FI</heading>
        <subsection><intro><p>FI intro.</p></intro>
          <paragraph><num>a)</num><content><p>FI a.</p></content></paragraph>
          <paragraph><num>b)</num><content><p>FI b.</p></content></paragraph>
          <paragraph><num>c)</num><content><p>FI c.</p></content></paragraph>
          <paragraph><num>d)</num><intro><p>FI parent.</p></intro>
            <subparagraph><num>i)</num><content><p>FI i.</p></content></subparagraph>
            <subparagraph><num>ii)</num><content><p>FI ii.</p></content></subparagraph>
          </paragraph>
          <paragraph><num>v)</num><content><p>FI v.</p></content></paragraph>
          <paragraph><num>vi)</num><content><p>FI vi.</p></content></paragraph>
          <hcontainer name="omission"/>
        </subsection>
      </section></body>
    </act></akomaNtoso>
    """.encode()
    sv = """
    <akomaNtoso><act>
      <preamble><formula name="enactingClause"><p>12 § ändras som följer:</p></formula></preamble>
      <body><section><num>12 §</num><heading>SV</heading>
        <subsection><intro><p>SV intro.</p></intro>
          <paragraph><num>a)</num><content><p>SV a.</p></content></paragraph>
          <paragraph><num>b)</num><content><p>SV b.</p></content></paragraph>
          <paragraph><num>c)</num><content><p>SV c.</p></content></paragraph>
          <paragraph><num>d)</num><intro><p>den svenska parent-introt:</p></intro>
            <subparagraph><num>i)</num><content><p>SV i.</p></content></subparagraph>
            <subparagraph><num>ii)</num><content><p>SV ii.</p></content></subparagraph>
            <subparagraph><num>v)</num><content><p>SV v.</p></content></subparagraph>
            <subparagraph><num>vi)</num><content><p>SV vi.</p></content></subparagraph>
          </paragraph>
        </subsection>
      </section></body>
    </act></akomaNtoso>
    """.encode()
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="2099/446",
        source_bytes=fi,
        payload_tree=lane.normalized_payload_tree(sv),
        payload_source_bytes=sv,
        payload_language=LanguageTag(value="sv"),
    )
    payload = model.lookup_payload_ir("section", "12").payload_ir
    assert payload is not None
    payload, _facts = normalize_source_ir(
        payload,
        "2099/446",
        allow_dotted_paragraph_subsection_promotion=False,
        preserve_explicit_subsection_boundaries=True,
        profile=SourceNormalizationProfile.EXPRESSION_PAYLOAD,
    )

    projection = model.project_expression_payload_operation_structure(
        "section", "12", None, None, "1", payload
    )

    assert projection.status == "proved", projection.residual
    assert (
        EXPRESSION_PAYLOAD_LETTERED_TAIL_INTRO_RECONCILIATION_PROOF_REF
        in projection.proof_refs
    )
    assert projection.payload_ir is not None
    subsection = next(
        child
        for child in projection.payload_ir.children
        if child.kind is IRNodeKind.SUBSECTION
    )
    parent = next(
        child
        for child in subsection.children
        if child.kind is IRNodeKind.PARAGRAPH and child.label == "d"
    )
    parent_intro = next(child for child in parent.children if child.kind is IRNodeKind.INTRO)
    assert parent_intro.text == "den svenska parent-introt:"
    assert "FI parent." not in irnode_to_text(parent)


def test_lettered_tail_projection_rejects_duplicate_normalized_paragraph_labels() -> None:
    """A duplicate FI label stays unresolved instead of overwriting a sibling."""

    def item(label: str, text: str) -> IRNode:
        return IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label=label,
            children=(
                IRNode(kind=IRNodeKind.NUM, label=label, text=f"{label})"),
                IRNode(kind=IRNodeKind.CONTENT, text=text),
            ),
        )

    operation_parent = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="b",
        children=(
            IRNode(kind=IRNodeKind.INTRO, text="FI parent"),
            IRNode(
                kind=IRNodeKind.SUBPARAGRAPH,
                label="i",
                children=(
                    IRNode(kind=IRNodeKind.NUM, label="i", text="i)"),
                    IRNode(kind=IRNodeKind.CONTENT, text="FI i"),
                ),
            ),
        ),
    )
    payload_parent = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="b",
        children=(
            IRNode(kind=IRNodeKind.INTRO, text="SV parent"),
            IRNode(
                kind=IRNodeKind.SUBPARAGRAPH,
                label="i",
                children=(
                    IRNode(kind=IRNodeKind.NUM, label="i", text="i)"),
                    IRNode(kind=IRNodeKind.CONTENT, text="SV i"),
                ),
            ),
            IRNode(
                kind=IRNodeKind.SUBPARAGRAPH,
                label="b",
                children=(
                    IRNode(kind=IRNodeKind.NUM, label="b", text="b)"),
                    IRNode(kind=IRNodeKind.CONTENT, text="SV tail"),
                ),
            ),
        ),
    )
    result = _project_lettered_tail_children(
        (
            IRNode(kind=IRNodeKind.INTRO, text="FI intro"),
            item("a", "FI a"),
            operation_parent,
            item("b", "FI duplicate tail"),
            IRNode(kind=IRNodeKind.OMISSION),
        ),
        (
            IRNode(kind=IRNodeKind.INTRO, text="SV intro"),
            item("a", "SV a"),
            payload_parent,
        ),
        require_parent_intro=False,
        require_parent_num=False,
        allow_payload_parent_omission=False,
    )

    assert result.status == "unresolved"
    assert "duplicated" in result.residual


def test_expression_payload_relocates_terminal_sv_omission_to_fi_boundary() -> None:
    """A typed terminal omission may move from the SV slot to FI's section edge."""

    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    fi = """
    <akomaNtoso><act>
      <preamble><formula name="enactingClause"><p>Muutetaan 1 §:n 2 momentti seuraavasti:</p></formula></preamble>
      <body><section><num>1 §</num>
        <subsection><intro><p>FI intro</p></intro>
          <paragraph><num>1)</num><content><p>FI one.</p></content></paragraph>
          <paragraph><num>2)</num><content><p>FI two.</p></content></paragraph>
        </subsection>
        <hcontainer name="omission"/>
      </section></body>
    </act></akomaNtoso>
    """.encode()
    sv = """
    <akomaNtoso><act>
      <preamble><formula name="enactingClause"><p>1 § ändras som följer:</p></formula></preamble>
      <body><section><num>1 §</num>
        <subsection><intro><p>SV intro</p></intro>
          <paragraph><num>1)</num><content><p>SV one.</p></content></paragraph>
          <paragraph><num>2)</num><content><p>SV two.</p></content></paragraph>
          <hcontainer name="omission"/>
        </subsection>
      </section></body>
    </act></akomaNtoso>
    """.encode()
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="2099/442",
        source_bytes=fi,
        payload_tree=lane.normalized_payload_tree(sv),
        payload_source_bytes=sv,
        payload_language=LanguageTag(value="sv"),
    )
    payload = model.lookup_payload_ir("section", "1").payload_ir
    assert payload is not None

    projection = model.project_expression_payload_operation_structure(
        "section", "1", None, None, "2", payload
    )

    assert projection.status == "proved"
    assert "fi_sv_terminal_omission_boundary_reconciled" in projection.proof_refs
    assert projection.payload_ir is not None
    subsection = next(
        child
        for child in projection.payload_ir.children
        if child.kind is IRNodeKind.SUBSECTION
    )
    assert "SV two." in irnode_to_text(subsection)
    assert not any(child.kind is IRNodeKind.OMISSION for child in subsection.children)
    assert projection.payload_ir.children[-1].kind is IRNodeKind.OMISSION


def test_expression_payload_reconciles_terminal_fi_content_tail() -> None:
    """A terminal FI content fragment may be carried by the SV intro."""

    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    fi = """
    <akomaNtoso><act>
      <preamble><formula name="enactingClause"><p>Muutetaan 4 § seuraavasti:</p></formula></preamble>
      <body><section><num>4 §</num><heading>FI heading</heading>
        <subsection><intro><p>FI intro.</p></intro>
          <paragraph><num>1)</num><content><p>FI one.</p></content></paragraph>
          <paragraph><num>2)</num><content><p>FI two.</p></content></paragraph>
          <paragraph><num>3)</num><content><p>FI three.</p></content><content><p>FI tail.</p></content></paragraph>
        </subsection>
      </section></body>
    </act></akomaNtoso>
    """.encode()
    sv = """
    <akomaNtoso><act>
      <preamble><formula name="enactingClause"><p>4 § ändras som följer:</p></formula></preamble>
      <body><section><num>4 §</num><heading>SV heading</heading>
        <subsection><intro><p>SV intro with the terminal tail.</p></intro>
          <paragraph><num>1)</num><content><p>SV one.</p></content></paragraph>
          <paragraph><num>2)</num><content><p>SV two.</p></content></paragraph>
          <paragraph><num>3)</num><content><p>SV three.</p></content></paragraph>
        </subsection>
      </section></body>
    </act></akomaNtoso>
    """.encode()
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="2099/445",
        source_bytes=fi,
        payload_tree=lane.normalized_payload_tree(sv),
        payload_source_bytes=sv,
        payload_language=LanguageTag(value="sv"),
    )
    payload = model.lookup_payload_ir("section", "4").payload_ir
    assert payload is not None
    projection = model.project_expression_payload_operation_structure(
        "section", "4", None, None, "", payload
    )
    assert projection.status == "proved", projection.residual
    assert (
        projection.projection_rule_id
        == EXPRESSION_PAYLOAD_TERMINAL_CONTENT_RECONCILIATION_RULE_ID
    )
    assert {
        EXPRESSION_PAYLOAD_TERMINAL_CONTENT_RECONCILIATION_PROOF_REF,
        EXPRESSION_PAYLOAD_TERMINAL_CONTENT_COUNT_PROOF_REF,
    } <= set(projection.proof_refs)
    assert projection.payload_ir is not None
    projected_text = irnode_to_text(projection.payload_ir)
    assert "SV intro with the terminal tail." in projected_text
    assert "FI tail." not in projected_text


def test_expression_payload_projects_sv_content_onto_fi_positional_intro() -> None:
    """A one-fragment SV content slot keeps the FI subsection intro shape."""

    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    fi = """
    <akomaNtoso><act>
      <preamble><formula name="enactingClause"><p>Muutetaan 1 §:n 2 momentti seuraavasti:</p></formula></preamble>
      <body><section><num>1 §</num><hcontainer name="omission"/>
        <subsection><intro><p>FI body.</p></intro></subsection>
      </section></body>
    </act></akomaNtoso>
    """.encode()
    sv = """
    <akomaNtoso><act>
      <preamble><formula name="enactingClause"><p>1 § ändras som följer:</p></formula></preamble>
      <body><section><num>1 §</num><hcontainer name="omission"/>
        <subsection><content><p>SV body.</p></content></subsection>
        <hcontainer name="omission"/>
      </section></body>
    </act></akomaNtoso>
    """.encode()
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="2099/443",
        source_bytes=fi,
        payload_tree=lane.normalized_payload_tree(sv),
        payload_source_bytes=sv,
        payload_language=LanguageTag(value="sv"),
    )
    payload = model.lookup_payload_ir("section", "1").payload_ir
    assert payload is not None

    projection = model.project_expression_payload_operation_structure(
        "section", "1", None, None, "2", payload
    )

    assert projection.status == "proved"
    assert (
        "fi_sv_positional_intro_content_reconciled"
        in projection.proof_refs
    )
    assert "fi_sv_section_omission_boundary_reconciled" in projection.proof_refs
    assert projection.payload_ir is not None
    subsection = next(
        child
        for child in projection.payload_ir.children
        if child.kind is IRNodeKind.SUBSECTION
    )
    intro = next(child for child in subsection.children if child.kind is IRNodeKind.INTRO)
    assert intro.text == "SV body."
    assert projection.payload_ir.children[-1].kind is IRNodeKind.SUBSECTION


def test_expression_payload_projects_sv_numbered_paragraph_onto_fi_content_slot() -> None:
    """A singleton FI content slot may be numbered in the paired body."""

    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    fi = """
    <akomaNtoso><act>
      <preamble><formula name="enactingClause"><p>Muutetaan 1 §:n 1 momentti seuraavasti:</p></formula></preamble>
      <body><section><num>1 §</num>
        <subsection><content><p>FI body.</p></content></subsection>
        <hcontainer name="omission"/>
      </section></body>
    </act></akomaNtoso>
    """.encode()
    sv = """
    <akomaNtoso><act>
      <preamble><formula name="enactingClause"><p>1 § ändras som följer:</p></formula></preamble>
      <body><section><num>1 §</num>
        <subsection><paragraph><num>1.</num><content><p>SV body.</p></content></paragraph>
          <hcontainer name="omission"/>
        </subsection>
      </section></body>
    </act></akomaNtoso>
    """.encode()
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="2099/444",
        source_bytes=fi,
        payload_tree=lane.normalized_payload_tree(sv),
        payload_source_bytes=sv,
        payload_language=LanguageTag(value="sv"),
    )
    payload = model.lookup_payload_ir("section", "1").payload_ir
    assert payload is not None

    projection = model.project_expression_payload_operation_structure(
        "section", "1", None, None, "1", payload
    )

    assert projection.status == "proved"
    assert (
        "fi_sv_content_paragraph_reconciled" in projection.proof_refs
    )
    assert projection.payload_ir is not None
    subsection = next(
        child
        for child in projection.payload_ir.children
        if child.kind is IRNodeKind.SUBSECTION
    )
    assert subsection.children[0].kind is IRNodeKind.CONTENT
    assert "SV body." in irnode_to_text(subsection)


def test_expression_payload_projects_one_positional_content_slot_onto_fi_target() -> None:
    """A positional subsection carrying direct content keeps FI identity."""

    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    fi = """
    <akomaNtoso><act>
      <preamble><formula name="enactingClause"><p>Muutetaan 1 §:n 2 momentti seuraavasti:</p></formula></preamble>
      <body><section><num>1 §</num><hcontainer name="omission"/>
        <subsection><content><p>2. FI direct content.</p></content></subsection>
      </section></body>
    </act></akomaNtoso>
    """.encode()
    sv = """
    <akomaNtoso><act>
      <preamble><formula name="enactingClause"><p>1 § ändras som följer:</p></formula></preamble>
      <body><section><num>1 §</num><hcontainer name="omission"/>
        <subsection><content><p>2. SV direct content.</p></content></subsection>
      </section></body>
    </act></akomaNtoso>
    """.encode()
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="2099/438",
        source_bytes=fi,
        payload_tree=lane.normalized_payload_tree(sv),
        payload_source_bytes=sv,
        payload_language=LanguageTag(value="sv"),
    )
    payload = model.lookup_payload_ir("section", "1").payload_ir
    assert payload is not None
    projection = model.project_expression_payload_operation_structure(
        "section", "1", None, None, "2", payload
    )

    assert projection.status == "proved"
    assert projection.projection_rule_id == EXPRESSION_PAYLOAD_UNLABELLED_SUBSECTION_PROJECTION_RULE_ID
    assert projection.payload_ir is not None
    assert "SV direct content." in irnode_to_text(projection.payload_ir)
    assert "FI direct content." not in irnode_to_text(projection.payload_ir)


def test_real_2019_437_projects_positional_swedish_subsection_onto_fi_target() -> None:
    """The unlabelled 2019/437 body slot takes its identity from FI only."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            pair = lane.source_pair(store, "2019/437")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 2019/437 expression pair")
        model = AmendmentSourceModel.from_tree(
            etree.fromstring(pair.operation_bytes),
            source_ref="2019/437",
            source_bytes=pair.operation_bytes,
            payload_tree=lane.normalized_payload_tree(pair.payload_bytes),
            payload_source_bytes=pair.payload_bytes,
            payload_language=LanguageTag(value="sv"),
        )
        payload = model.lookup_payload_ir(
            "section",
            "79",
            target_chapter="5",
        ).payload_ir
        assert payload is not None
        projection = model.project_expression_payload_operation_structure(
            "section",
            "79",
            "5",
            None,
            "2",
            payload,
        )
        assert projection.status == "proved"
        assert (
            projection.projection_rule_id
            == EXPRESSION_PAYLOAD_UNLABELLED_SUBSECTION_PROJECTION_RULE_ID
        )
        assert projection.payload_ir is not None
        subsection = next(
            child
            for child in projection.payload_ir.children
            if child.kind is IRNodeKind.SUBSECTION
        )
        assert subsection.label == "2"
        assert "sex månader" in irnode_to_text(subsection)
        assert "Työnantajan" not in irnode_to_text(projection.payload_ir)
    finally:
        store.close()


def test_real_2011_997_preserves_fi_positional_subsection_witness() -> None:
    """The FI 2-moment target survives an unlabelled paired body slot.

    The amendment source contains one unlabelled subsection while its
    johtolause targets ``1 §:n 2 momentti``.  The Swedish payload has the same
    source-positioned slot.  The projection must carry the parser witness
    through the FI lookup and relabel only from the typed FI target.
    """

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            pair = lane.source_pair(store, "2011/997")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 2011/997 expression pair")
        model = AmendmentSourceModel.from_tree(
            etree.fromstring(pair.operation_bytes),
            source_ref="2011/997",
            source_bytes=pair.operation_bytes,
            payload_tree=lane.normalized_payload_tree(pair.payload_bytes),
            payload_source_bytes=pair.payload_bytes,
            payload_language=LanguageTag(value="sv"),
        )
        payload = model.lookup_payload_ir("section", "1").payload_ir
        assert payload is not None
        projection = model.project_expression_payload_operation_structure(
            "section", "1", None, None, "2", payload
        )

        assert projection.status == "proved"
        assert (
            projection.projection_rule_id
            == EXPRESSION_PAYLOAD_UNLABELLED_SUBSECTION_PROJECTION_RULE_ID
        )
        assert projection.payload_ir is not None
        subsection = next(
            child
            for child in projection.payload_ir.children
            if child.kind is IRNodeKind.SUBSECTION
        )
        assert subsection.label == "2"
        assert "Bästämmelser om projektstöd" in irnode_to_text(subsection)
    finally:
        store.close()


def test_real_1996_752_projects_terminal_swedish_omission_onto_fi_boundary() -> None:
    """The 1996/752 section 32 export differs only in omission placement."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            pair = lane.source_pair(store, "1996/752")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 1996/752 expression pair")
        model = AmendmentSourceModel.from_tree(
            etree.fromstring(pair.operation_bytes),
            source_ref="1996/752",
            source_bytes=pair.operation_bytes,
            payload_tree=lane.normalized_payload_tree(pair.payload_bytes),
            payload_source_bytes=pair.payload_bytes,
            payload_language=LanguageTag(value="sv"),
        )
        raw_payload = model.lookup_payload_ir(
            "section", "32", target_chapter="3"
        ).payload_ir
        assert raw_payload is not None
        payload, _facts = normalize_source_ir(
            raw_payload,
            "1996/752",
            allow_dotted_paragraph_subsection_promotion=False,
            preserve_explicit_subsection_boundaries=True,
            profile=SourceNormalizationProfile.EXPRESSION_PAYLOAD,
        )
        projection = model.project_expression_payload_operation_structure(
            "section", "32", "3", None, "1", payload
        )

        assert projection.status == "proved"
        assert "fi_sv_terminal_omission_boundary_reconciled" in projection.proof_refs
        assert projection.payload_ir is not None
        assert "Behörighetsvillkor är" in irnode_to_text(projection.payload_ir)
        assert "Kelpoisuusehtona" not in irnode_to_text(projection.payload_ir)
        subsection = next(
            child
            for child in projection.payload_ir.children
            if child.kind is IRNodeKind.SUBSECTION
        )
        assert not any(child.kind is IRNodeKind.OMISSION for child in subsection.children)
        assert projection.payload_ir.children[-1].kind is IRNodeKind.OMISSION
    finally:
        store.close()


def test_real_1996_752_sv_replay_uses_projected_fi_boundary() -> None:
    """The production replay consumes the proved projection, not raw SV shape."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            lane.source_pair(store, "1996/752")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 1996/752 expression pair")
        replay = replay_xml(
            request=ReplayXmlRequest(
                parent_id="1987/320",
                mode="legal_pit",
                stop_before="2026/480",
                as_of="2026-02-01",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=lane,
            )
        )
        section = replay.materialized_state.find_section("32", None)
        assert section is not None
        assert "Behörighetsvillkor är" in irnode_to_text(section)
        projections = [
            finding
            for finding in replay.findings
            if finding.kind == "ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION"
            and finding.source_statute == "1996/752"
            and finding.detail.get("target_subsection") == "1"
        ]
        assert any(
            "fi_sv_terminal_omission_boundary_reconciled"
            in finding.detail.get("proof_refs", ())
            for finding in projections
        )
    finally:
        store.close()


def test_real_1994_674_sv_expression_lane_has_no_fi_timeline_authority_gaps() -> None:
    """The paired FI-structure/SV-body lane owns its proved timeline seams."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(
        Farchive(str(archive_path), readonly=True),
        cache_only=True,
    )
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            lane.source_pair(store, "1994/674")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 1994/674 expression pair")
        replay = replay_xml(
            request=ReplayXmlRequest(
                parent_id="1994/674",
                mode="legal_pit",
                as_of="2026-02-01",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=lane,
            )
        )
        authority_gaps = [
            row
            for row in replay.source_pathology_rows()
            if row.get("code") == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
            and row.get("source_statute")
            in {"2009/1688", "2013/264", "2015/872"}
        ]
        assert authority_gaps == []
        assert any(
            finding.kind == "ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION"
            and finding.source_statute == "2009/1688"
            and finding.detail.get("projection_status") == "proved"
            for finding in replay.findings
        )
    finally:
        store.close()


def test_real_1987_320_sv_lane_preserves_missing_declared_relabel_body() -> None:
    """A missing §34(3) body remains a typed source residual, not a guessed shift."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    source_pathologies: list = []
    try:
        try:
            lane.source_pair(store, "2000/722")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 2000/722 expression pair")
        replay = replay_xml(
            request=ReplayXmlRequest(
                parent_id="1987/320",
                mode="official_consolidation",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=lane,
            ),
            sinks=ReplayXmlSinks(source_pathologies_out=source_pathologies),
        )

        blocked = [
            finding
            for finding in replay.findings
            if finding.kind == "APPLY.ATOMIC_SUBSECTION_RELABEL_WAVE_BLOCKED"
            and finding.source_statute == "2000/722"
        ]
        assert {finding.detail.get("op_id") for finding in blocked} == {"op_0", "op_1"}
        assert {
            finding.detail.get("failure_code") for finding in blocked
        } == {"vacated_source_insert_missing_or_ambiguous"}
        assert {
            finding.detail.get("wave_id") for finding in blocked
        } == {
            "fi.atomic_subsection_relabel_wave.v1:2000/722:2001-01-01:section:34:3->4,4->5"
        }

        authority_gaps = [
            row
            for row in source_pathologies
            if row.code == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
            and row.source_statute == "2000/722"
        ]
        assert {
            (row.detail.get("op_id"), row.detail.get("reason_code"))
            for row in authority_gaps
        } >= {
            ("op_0", "landed_migration_apply_not_applied"),
            ("op_1", "landed_migration_apply_not_applied"),
        }
        terminal_rows = [
            row
            for row in replay.products.fi_sv_effect_terminal_account
            if row.source_statute == "2000/722" and row.op_id in {"op_0", "op_1"}
        ]
        assert {row.disposition for row in terminal_rows} == {"APPLY_FAILED"}
    finally:
        store.close()


def test_real_2003_1200_projects_sv_content_onto_fi_section_34() -> None:
    """The 2003/1200 §34 positional body has a typed intro/content seam."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            pair = lane.source_pair(store, "2003/1200")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 2003/1200 expression pair")
        model = AmendmentSourceModel.from_tree(
            etree.fromstring(pair.operation_bytes),
            source_ref="2003/1200",
            source_bytes=pair.operation_bytes,
            payload_tree=lane.normalized_payload_tree(pair.payload_bytes),
            payload_source_bytes=pair.payload_bytes,
            payload_language=LanguageTag(value="sv"),
        )
        raw_payload = model.lookup_payload_ir("section", "34").payload_ir
        assert raw_payload is not None
        payload, _facts = normalize_source_ir(
            raw_payload,
            "2003/1200",
            allow_dotted_paragraph_subsection_promotion=False,
            preserve_explicit_subsection_boundaries=True,
            profile=SourceNormalizationProfile.EXPRESSION_PAYLOAD,
        )
        projection = model.project_expression_payload_operation_structure(
            "section", "34", None, None, "4", payload
        )

        assert projection.status == "proved"
        assert "fi_sv_positional_intro_content_reconciled" in projection.proof_refs
        assert "fi_sv_section_omission_boundary_reconciled" in projection.proof_refs
        assert projection.payload_ir is not None
        subsection = next(
            child
            for child in projection.payload_ir.children
            if child.kind is IRNodeKind.SUBSECTION
        )
        assert subsection.label == "4"
        assert subsection.children[0].kind is IRNodeKind.INTRO
        assert "Biträdande byråchefen" in irnode_to_text(subsection)
        assert projection.payload_ir.children[-1].kind is IRNodeKind.SUBSECTION
    finally:
        store.close()


def test_real_2003_1200_sv_replay_uses_projected_section_34() -> None:
    """Production replay consumes the proved FI structure for §34."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            lane.source_pair(store, "2003/1200")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 2003/1200 expression pair")
        replay = replay_xml(
            request=ReplayXmlRequest(
                parent_id="1987/320",
                mode="legal_pit",
                stop_before="2026/480",
                as_of="2026-02-01",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=lane,
            )
        )
        section = replay.materialized_state.find_section("34", None)
        assert section is not None
        subsection = next(
            child
            for child in section.children
            if child.kind is IRNodeKind.SUBSECTION and child.label == "4"
        )
        assert subsection.children[0].kind is IRNodeKind.INTRO
        assert "Biträdande byråchefen" in irnode_to_text(subsection)
        assert "ADB-chefen" in irnode_to_text(subsection)
        assert not any(
            finding.kind == "ELAB.SOURCE_PATHOLOGY"
            and finding.source_statute == "2003/1200"
            and finding.detail.get("target_path")
            == (("section", "34"), ("subsection", "4"))
            for finding in replay.findings
        )
        projections = [
            finding
            for finding in replay.findings
            if finding.kind == "ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION"
            and finding.source_statute == "2003/1200"
            and finding.detail.get("target_subsection") == "4"
        ]
        assert any(
            "fi_sv_positional_intro_content_reconciled"
            in finding.detail.get("proof_refs", ())
            for finding in projections
        )
    finally:
        store.close()


def test_real_1993_530_projects_positional_swedish_slots_with_lettered_items() -> None:
    """The FI slot projection also accepts an exact lettered item run."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            pair = lane.source_pair(store, "1993/530")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 1993/530 expression pair")
        model = AmendmentSourceModel.from_tree(
            etree.fromstring(pair.operation_bytes),
            source_ref="1993/530",
            source_bytes=pair.operation_bytes,
            payload_tree=lane.normalized_payload_tree(pair.payload_bytes),
            payload_source_bytes=pair.payload_bytes,
            payload_language=LanguageTag(value="sv"),
        )
        payload = model.lookup_payload_ir(
            "section", "273", target_chapter="17"
        ).payload_ir
        assert payload is not None
        projection = model.project_expression_payload_operation_structure(
            "section", "273", "17", None, "1", payload
        )
        assert projection.status == "proved"
        assert projection.payload_ir is not None
        assert "Bilregistercentralens" in irnode_to_text(projection.payload_ir)
        assert "Autorekisterikeskuksen" not in irnode_to_text(projection.payload_ir)
    finally:
        store.close()


@pytest.mark.parametrize(
    ("source_ref", "section", "subsection", "proof_ref"),
    (
        ("1993/530", "12", "1", "fi_sv_lettered_tail_subparagraph_reconciled"),
        ("1993/1569", "13", "1", "fi_sv_content_paragraph_reconciled"),
        ("1996/760", "270", "3", "fi_sv_positional_paragraph_reconciled"),
    ),
)
def test_real_positional_structural_reconciliations_use_fi_shape(
    source_ref: str,
    section: str,
    subsection: str,
    proof_ref: str,
) -> None:
    """Known FI/SV serialization variants stay on the typed projection seam."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            pair = lane.source_pair(store, source_ref)
        except ExpressionLaneSourceMissing:
            pytest.skip(f"the local archive lacks the FI/SV {source_ref} expression pair")
        model = AmendmentSourceModel.from_tree(
            etree.fromstring(pair.operation_bytes),
            source_ref=source_ref,
            source_bytes=pair.operation_bytes,
            payload_tree=lane.normalized_payload_tree(pair.payload_bytes),
            payload_source_bytes=pair.payload_bytes,
            payload_language=LanguageTag(value="sv"),
        )
        raw_payload = model.lookup_payload_ir("section", section).payload_ir
        assert raw_payload is not None
        payload, _facts = normalize_source_ir(
            raw_payload,
            source_ref,
            allow_dotted_paragraph_subsection_promotion=False,
            preserve_explicit_subsection_boundaries=True,
            profile=SourceNormalizationProfile.EXPRESSION_PAYLOAD,
        )
        projection = model.project_expression_payload_operation_structure(
            "section", section, None, None, subsection, payload
        )
        assert projection.status == "proved"
        assert projection.payload_ir is not None
        assert proof_ref in projection.proof_refs
    finally:
        store.close()


def test_real_2011_393_reconciles_terminal_content_tail_on_fi_shape() -> None:
    """The 2011/393 §4 tail is carried by the Swedish subsection intro."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            pair = lane.source_pair(store, "2011/393")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 2011/393 expression pair")
        model = AmendmentSourceModel.from_tree(
            etree.fromstring(pair.operation_bytes),
            source_ref="2011/393",
            source_bytes=pair.operation_bytes,
            payload_tree=lane.normalized_payload_tree(pair.payload_bytes),
            payload_source_bytes=pair.payload_bytes,
            payload_language=LanguageTag(value="sv"),
        )
        raw_payload = model.lookup_payload_ir("section", "4").payload_ir
        assert raw_payload is not None
        payload, _facts = normalize_source_ir(
            raw_payload,
            "2011/393",
            allow_dotted_paragraph_subsection_promotion=False,
            preserve_explicit_subsection_boundaries=True,
            profile=SourceNormalizationProfile.EXPRESSION_PAYLOAD,
        )
        projection = model.project_expression_payload_operation_structure(
            "section", "4", None, None, "", payload
        )
        assert projection.status == "proved", projection.residual
        assert (
            projection.projection_rule_id
            == EXPRESSION_PAYLOAD_TERMINAL_CONTENT_RECONCILIATION_RULE_ID
        )

        result = replay_xml(
            request=ReplayXmlRequest(
                parent_id="2010/756",
                mode="legal_pit",
                as_of="2026-02-01",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=lane,
            )
        )
        projected_findings = [
            finding
            for finding in result.findings
            if finding.kind == "ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION"
            and finding.source_statute == "2011/393"
        ]
        assert projected_findings, [
            (finding.source_statute, finding.detail) for finding in result.findings
            if finding.source_statute == "2011/393"
        ]
        assert any(
            finding.kind == "ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION"
            and finding.source_statute == "2011/393"
            and finding.detail.get("projection_status") == "proved"
            and finding.detail.get("rule_id")
            == EXPRESSION_PAYLOAD_TERMINAL_CONTENT_RECONCILIATION_RULE_ID
            for finding in result.findings
        ), [finding.detail for finding in projected_findings]
        assert not any(
            finding.kind == "ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_REQUIRED"
            and finding.source_statute == "2011/393"
            for finding in result.findings
        )
    finally:
        store.close()


def test_native_profile_retains_fi_tail_repair_contract() -> None:
    """The explicit payload profile does not weaken the native-FI default."""

    numbered = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="1."),
            IRNode(kind=IRNodeKind.CONTENT, text="explicit item."),
        ),
    )
    tail = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        children=(IRNode(kind=IRNodeKind.CONTENT, text="native tail repair"),),
    )
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="1",
                        children=(numbered, tail),
                    ),
                ),
            ),
        ),
    )
    _normalized, facts = normalize_source_ir(body, "359/2015-fixture")

    assert any(
        fact.kind_value == "base_tail_prose_absorb" for fact in facts
    )


def test_real_sv_expression_payload_keeps_1993_1709_long_list() -> None:
    """The motivating SV base body is not collapsed by FI tail repair."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    try:
        try:
            pair = lane.source_pair(store, "1993/1709")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 1993/1709 pair")

        payload_tree = lane.normalized_payload_tree(pair.payload_bytes)
        ctx = StatuteContext.from_xml_with_body_source(
            metadata_xml_bytes=pair.operation_bytes,
            body_xml_bytes=etree.tostring(payload_tree, encoding="utf-8"),
            normalization_profile=SourceNormalizationProfile.EXPRESSION_PAYLOAD,
        )

        sections: list[IRNode] = []
        pending = list(ctx.base_ir.children)
        while pending:
            node = pending.pop()
            if node.kind is IRNodeKind.SECTION:
                sections.append(node)
            pending.extend(node.children)
        section = next(node for node in sections if node.label == "1")
        subsection = next(
            child
            for child in section.children
            if child.kind is IRNodeKind.SUBSECTION
        )
        paragraphs = [
            child
            for child in subsection.children
            if child.kind is IRNodeKind.PARAGRAPH
        ]

        assert len(paragraphs) >= 280
        text = irnode_to_text(subsection)
        assert "Acetylalfametylfentanyl" in text
        assert "beredningar som innehåller" in text
        assert not any(
            fact.kind_value in {"base_tail_prose_absorb", "base_duplicate_sibling_drop"}
            for fact in ctx.source_normalization_facts
        )
        assert any(
            fact.kind_value == "base_expression_payload_positional_label_unresolved"
            for fact in ctx.source_normalization_facts
        )

    finally:
        store.close()


def test_native_profile_keeps_positional_label_witness_out_of_ir_identity() -> None:
    """Native parser recovery must not dirty semantic IR with an evidence attr."""

    xml = b"""
    <akomaNtoso><act><meta><docNumber>1/2026</docNumber>
      <docTitle>Native witness boundary</docTitle></meta><body>
      <section><num>1</num><subsection><num>1</num>
        <paragraph><content><p>first source paragraph</p></content></paragraph>
        <paragraph><content><p>second source paragraph</p></content></paragraph>
      </subsection></section>
    </body></act></akomaNtoso>
    """

    ctx = StatuteContext.from_xml(xml)
    paragraphs: list[IRNode] = []
    pending = [ctx.base_ir]
    while pending:
        node = pending.pop()
        if node.kind is IRNodeKind.PARAGRAPH:
            paragraphs.append(node)
        pending.extend(node.children)

    assert sorted(paragraph.label for paragraph in paragraphs if paragraph.label is not None) == ["1", "2"]
    assert all(
        "lawvm_source_positional_label" not in paragraph.attrs
        for paragraph in paragraphs
    )


def test_expression_lane_pair_seam_is_payload_language_explicit() -> None:
    """The shared FI lane does not hard-code Swedish into its carrier."""

    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.FI,
    )
    pair = lane.source_pair_from_bytes(
        "2099/2",
        operation_bytes=_FI_XML,
        payload_bytes=_FI_XML.replace(b"Finnish", b"Finnish payload"),
    )

    assert pair.operation_language is FinlandExpressionLanguage.FI
    assert pair.payload_language is FinlandExpressionLanguage.FI
    assert pair.rule_id == "fi.expression_lane.fi_johtolause_payload_body.v1"
    payload_text = lane.normalized_payload_tree(pair.payload_bytes).find(".//{*}p")
    assert payload_text is not None
    assert payload_text.text == "finsk text"


def test_swedish_source_reference_parser_is_typed_and_coordinate_only() -> None:
    parsed = parse_swedish_source_references(
        "ändras 8 § 8 punkten lagen (360/68) som följer:"
    )

    assert parsed.status == "recognized"
    assert len(parsed.references) == 1
    assert str(parsed.references[0].address) == "section:8/item:8"
    assert "360/68" not in parsed.references[0].source_span
    assert parsed.references[0].source_span == "8 § 8 punkten"


def test_finlex_source_coordinate_lexer_is_language_neutral() -> None:
    """The coordinate substrate is shared; Swedish parsing owns the grammar."""

    expected_kinds = [
        "word",
        "number",
        "range",
        "number",
        "section",
        "slash",
        "number",
        "slash",
        "number",
    ]
    for text in ("ändras 1–7 § / 360/68", "muutetaan 1–7 § / 360/68"):
        tokens = lex_finlex_source_coordinates(text)
        assert [token.kind for token in tokens] == expected_kinds
        assert tokens[1].text == "1"
        assert tokens[4].text == "§"
        assert tokens[1].end == text.index("1") + 1


def test_payload_binding_uses_open_payload_language_for_exact_inventory_identity() -> None:
    """Shared FI structure must not force a non-Swedish payload into SV."""

    fi = """
    <akomaNtoso><act><preamble><p>muutetaan 1 § seuraavasti:</p></preamble>
      <body><section><num>1 §</num><content><p>finsk</p></content></section></body>
    </act></akomaNtoso>
    """.encode()
    payload = """
    <akomaNtoso><act><preamble><formula name="enactingClause"><p>amend section 1 as follows:</p></formula></preamble><body>
      <section><num>1 §</num><content><p>payload</p></content></section>
    </body></act></akomaNtoso>
    """.encode()
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="2099/1",
        source_bytes=fi,
        payload_tree=etree.fromstring(payload),
        payload_source_bytes=payload,
        payload_language=LanguageTag(value="en"),
    )

    binding = model.payload_realization_binding("section", "1")

    assert binding.binding_status is PayloadRealizationBindingStatus.PROVED
    assert binding.payload_expression_ref.expression.language.value == "en"
    assert "payload_language_reference_parser_unavailable" in binding.proof_refs
    assert binding.replay_authorized is False


def test_coverage_payload_lookup_emits_exact_binding_for_recovery() -> None:
    """A body-driven recovery payload keeps its typed source receipt."""

    fi = """
    <akomaNtoso><act><preamble><p>lisätään 1 § seuraavasti:</p></preamble>
      <body><section><num>1 §</num><content><p>finsk</p></content></section></body>
    </act></akomaNtoso>
    """.encode()
    sv = """
    <akomaNtoso><act><preamble><formula name="enactingClause">
      <p>en ny 1 § fogas till lagen (1/2000):</p>
    </formula></preamble>
      <body><section><num>1 §</num><content><p>svensk payload</p></content></section></body>
    </act></akomaNtoso>
    """.encode()
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="2002/1300",
        source_bytes=fi,
        payload_tree=etree.fromstring(sv),
        payload_source_bytes=sv,
        payload_language=LanguageTag(value="sv"),
    )
    source_ref = next(
        unit.payload_ref
        for unit in model.body_coverage_units()
        if unit.kind == "section"
    )
    assert isinstance(source_ref, BodyCoveragePayloadRef)

    lookup = model.lookup_payload_ir_for_coverage_ref(source_ref)

    assert lookup.lookup_status == "unique"
    assert lookup.payload_ir is not None
    assert lookup.payload_binding is not None
    assert lookup.payload_binding.binding_status is PayloadRealizationBindingStatus.PROVED
    assert lookup.payload_binding.relation is PayloadRealizationRelation.IDENTICAL_ADDRESS
    assert str(lookup.payload_binding.legal_target) == "section:1"
    assert "coverage_payload_ref_unique" in lookup.payload_binding.proof_refs
    assert lookup.payload_binding.payload_subtree_digest is not None


def test_paired_source_payload_timeline_proof_requires_exact_bound_payload() -> None:
    """The timeline seam admits only a typed exact paired-expression subtree."""

    fi = """
    <akomaNtoso><act><preamble><p>muutetaan 1 § seuraavasti:</p></preamble>
      <body><section><num>1 §</num><content><p>finsk</p></content></section></body>
    </act></akomaNtoso>
    """.encode()
    sv = """
    <akomaNtoso><act><preamble><p>1 § ändras enligt följande:</p></preamble>
      <body><section><num>1 §</num><content><p>svenskt payload</p></content></section></body>
    </act></akomaNtoso>
    """.encode()
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="2099/1300",
        source_bytes=fi,
        payload_tree=lane.normalized_payload_tree(sv),
        payload_source_bytes=sv,
        payload_language=LanguageTag(value="sv"),
    )
    payload = model.lookup_payload_ir("section", "1").payload_ir
    assert payload is not None
    target_path = (("section", "1"),)

    assert (
        _paired_source_payload_exact_timeline_rule_id(
            model,
            target_path=target_path,
            landed_payload=payload,
        )
        == FI_PAIRED_SOURCE_PAYLOAD_EXACT_TIMELINE_RULE_ID
    )
    assert (
        _paired_source_payload_exact_timeline_rule_id(
            model,
            target_path=target_path,
            landed_payload=replace(payload, children=()),
        )
        is None
    )
    native_model = AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="2099/1300",
        source_bytes=fi,
    )
    assert (
        _paired_source_payload_exact_timeline_rule_id(
            native_model,
            target_path=target_path,
            landed_payload=payload,
        )
        is None
    )


def test_swedish_source_reference_parser_expands_ranges_and_coordinate_lists() -> None:
    parsed = parse_swedish_source_references(
        "ändras 1–7 § samt fogas nya kapitelrubriker före 1, 3 och 6 §"
    )

    assert parsed.status == "recognized"
    assert [str(reference.address) for reference in parsed.references] == [
        *(f"section:{label}" for label in range(1, 8)),
        "section:1",
        "section:3",
        "section:6",
    ]
    assert all(reference.source_span.startswith("1–7 §") for reference in parsed.references[:7])
    assert parsed.references[-1].source_span == "1, 3 och 6 §"


def test_swedish_source_reference_parser_expands_horizontal_bar_ranges() -> None:
    """Historical Swedish source XML uses U+2015 in ``1―7 §`` spans."""

    parsed = parse_swedish_source_references("ändras 1―7 § som följer:")

    assert tuple(str(reference.address) for reference in parsed.references) == tuple(
        f"section:{label}" for label in range(1, 8)
    )
    assert parsed.residual_text == ""


def test_swedish_source_reference_parser_keeps_oversized_range_as_residual() -> None:
    parsed = parse_swedish_source_references("ändras 1–5001 § som följer:")

    assert parsed.references == ()
    assert parsed.status == "residual"
    assert parsed.residual_text == "1–5001 §"


def test_fi_target_and_sv_payload_coordinate_are_separate_typed_carriers() -> None:
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    fi = """
    <akomaNtoso><act><preamble><formula><p>muutetaan 3 §:n 8 kohta näin kuuluvaksi:</p></formula></preamble>
      <body><section><num>8 §</num><subsection><paragraph><num>8)</num><content><p>finsk</p></content></paragraph></subsection></section></body>
    </act></akomaNtoso>
    """.encode()
    sv = """
    <akomaNtoso><act><preamble><formula name="enactingClause"><blockContainer><p>ändras 8 § 8 punkten lagen (360/68) som följer:</p></blockContainer></formula></preamble>
      <body><section><num>8 §</num><subsection><paragraph><num>8)</num><content><p>svensk payload</p></content></paragraph></subsection></section></body>
    </act></akomaNtoso>
    """.encode()
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="1971/525",
        source_bytes=fi,
        payload_tree=lane.normalized_payload_tree(sv),
        payload_source_bytes=sv,
        payload_language=LanguageTag(value="sv"),
    )

    binding = model.payload_realization_binding("section", "3")
    assert binding.binding_status is PayloadRealizationBindingStatus.PROVED
    assert binding.relation is PayloadRealizationRelation.SOURCE_ADDRESS_ALIAS
    assert str(binding.legal_target) == "section:3"
    assert str(binding.payload_source_address) == "section:8/item:8"
    assert binding.replay_authorized is False

    payload = model.lookup_payload_ir("section", "3")
    assert payload.lookup_status == "unique"
    assert payload.payload_ir is not None
    assert "svensk payload" in irnode_to_text(payload.payload_ir)
    assert payload.payload_binding == binding

    unrelated = model.payload_realization_binding("section", "4")
    assert unrelated.binding_status is PayloadRealizationBindingStatus.CONTRADICTION
    assert model.lookup_payload_ir("section", "4").payload_ir is None


def test_payload_lookup_revalidates_binding_unit_and_digest_before_consumption() -> None:
    """A serialized proved binding cannot smuggle a different payload unit."""

    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    fi = """
    <akomaNtoso><act><preamble><formula><p>muutetaan 3 § näin:</p></formula></preamble>
      <body><section><num>3 §</num><content><p>finsk</p></content></section></body>
    </act></akomaNtoso>
    """.encode()
    sv = """
    <akomaNtoso><act><preamble><formula name="enactingClause"><p>
      ändras 8 § lagen (360/68) som följer:
    </p></formula></preamble><body>
      <section><num>8 §</num><content><p>svensk payload</p></content></section>
    </body></act></akomaNtoso>
    """.encode()
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="1971/525",
        source_bytes=fi,
        payload_tree=lane.normalized_payload_tree(sv),
        payload_source_bytes=sv,
        payload_language=LanguageTag(value="sv"),
    )
    binding = model.payload_realization_binding("section", "3")
    assert binding.binding_status is PayloadRealizationBindingStatus.PROVED

    wrong_unit = replace(binding, payload_source_unit_id="section:999")
    rejected_unit = model.lookup_payload_ir_for_binding(wrong_unit)
    assert rejected_unit.lookup_status == "missing"
    assert rejected_unit.payload_ir is None
    assert rejected_unit.payload_binding is not None
    assert (
        rejected_unit.payload_binding.binding_status
        is PayloadRealizationBindingStatus.UNRESOLVED
    )
    assert "source unit id" in rejected_unit.payload_binding.blocking_residual

    wrong_digest = replace(
        binding,
        payload_subtree_digest=DigestWitness(
            digest_algorithm="sha256",
            digest="0" * 64,
        ),
    )
    rejected_digest = model.lookup_payload_ir_for_binding(wrong_digest)
    assert rejected_digest.lookup_status == "missing"
    assert rejected_digest.payload_ir is None
    assert rejected_digest.payload_binding is not None
    assert "digest" in rejected_digest.payload_binding.blocking_residual


def test_partial_sv_johtolause_uses_exact_fi_target_body_inventory() -> None:
    """FI ClauseAST targets remain usable when SV johtolause is only partial."""

    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    fi = """
    <akomaNtoso><act><preamble><formula>
      <p>muutetaan 46 §:n 4 momentti näin kuuluvaksi:</p>
    </formula></preamble><body>
      <section><num>46 §</num><subsection><num>4 mom.</num>
        <content><p>finsk target</p></content></subsection></section>
    </body></act></akomaNtoso>
    """.encode()
    sv = """
    <akomaNtoso><act><preamble><formula name="enactingClause"><p>
      fogas till 3 § en ny 1 mom. och till 22 § ett nytt 1 mom., som följer:
    </p></formula></preamble><body>
      <section><num>3 §</num><content><p>första svenska payloaden</p></content></section>
      <section><num>22 §</num><content><p>andra svenska payloaden</p></content></section>
      <section><num>46 §</num><subsection><num>4 mom.</num>
        <content><p>exakt svensk target payload</p></content></subsection></section>
    </body></act></akomaNtoso>
    """.encode()
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="1995/1171",
        source_bytes=fi,
        payload_tree=lane.normalized_payload_tree(sv),
        payload_source_bytes=sv,
        payload_language=LanguageTag(value="sv"),
    )

    binding = model.payload_realization_binding("section", "46")

    assert binding.binding_status is PayloadRealizationBindingStatus.PROVED
    assert binding.relation is PayloadRealizationRelation.IDENTICAL_ADDRESS
    assert str(binding.legal_target) == "section:46"
    assert binding.payload_source_unit_id == "section:46"
    assert "sv_payload_inventory_exact_target" in binding.proof_refs
    assert "sv_source_reference_partial_nonblocking" in binding.proof_refs
    assert binding.replay_authorized is False

    payload = model.lookup_payload_ir("section", "46")
    assert payload.lookup_status == "unique"
    assert payload.payload_ir is not None
    assert "exakt svensk target payload" in irnode_to_text(payload.payload_ir)
    assert payload.payload_binding == binding
    projected_bindings = model.payload_realization_bindings()
    assert any(
        projected.legal_target == binding.legal_target
        and "sv_payload_inventory_exact_target" in projected.proof_refs
        for projected in projected_bindings
    )


def test_fi_supplement_target_evidence_binds_mixed_sv_payload_targets() -> None:
    """Mixed FI target residue is reused for the paired Swedish body seam."""

    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    fi = """
    <akomaNtoso><act><preamble><formula><p>
      muutetaan 2 §:n 2 momentin 6 kohta ja 15 ja 16 § sekä lisätään
      2 §:n 2 momenttiin uusi 7 kohta, jolloin nykyinen 7 kohta siirtyy
      8 kohdaksi, asetukseen uusi 16 a ja 16 b § sekä 19 §:ään uusi
      3 momentti, jolloin nykyinen 3 momentti siirtyy 4 momentiksi,
      seuraavasti:
    </p></formula></preamble><body>
      <section><num>15 §</num><content><p>finsk femton</p></content></section>
      <section><num>16 §</num><content><p>finsk sexton</p></content></section>
      <section><num>19 §</num><subsection><num>3 mom.</num>
        <content><p>finsk nitton</p></content></subsection></section>
    </body></act></akomaNtoso>
    """.encode()
    sv = """
    <akomaNtoso><act><preamble><formula name="enactingClause"><p>
      ändras 15, 16 och 19 §§ som följer:
    </p></formula></preamble><body>
      <section><num>15 §</num><content><p>svensk femton</p></content></section>
      <section><num>16 §</num><content><p>svensk sexton</p></content></section>
      <section><num>19 §</num><subsection><num>3 mom.</num>
        <content><p>svensk nitton</p></content></subsection></section>
    </body></act></akomaNtoso>
    """.encode()
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="1980/375",
        source_bytes=fi,
        payload_tree=lane.normalized_payload_tree(sv),
        payload_source_bytes=sv,
        payload_language=LanguageTag(value="sv"),
    )

    targets = {str(target) for target in model.fi_effect_target_addresses()}
    assert "section:19/subsection:3" in targets
    assert "section:16" in targets

    bindings = {
        str(binding.legal_target): binding
        for binding in model.payload_realization_bindings()
    }
    assert bindings["section:19"].binding_status is PayloadRealizationBindingStatus.PROVED
    assert bindings["section:16"].binding_status is PayloadRealizationBindingStatus.PROVED
    assert "fi.mixed_explicit_target_supplement.v1" in bindings["section:19"].proof_refs


def test_fi_target_evidence_joins_carried_chapter_scope_to_canonical_target() -> None:
    """A carried FI chapter must not mint a second unscoped payload target."""

    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    fi = """
    <akomaNtoso><act><preamble><formula><p>
      muutetaan 8 luvun 1 §, 19 luvun 3 § ja 4 §:n 2 momentti,
      24 luvun 4 §:n 1 momentti, 7 §:n 4 momentti ja 9 §:n 2 momentti,
      seuraavasti:
    </p></formula></preamble><body>
      <chapter><num>8 luku</num><section><num>1 §</num><content><p>8</p></content></section></chapter>
      <chapter><num>19 luku</num>
        <section><num>3 §</num><content><p>3</p></content></section>
        <section><num>4 §</num><subsection><num>2 mom.</num><content><p>4</p></content></subsection></section>
      </chapter>
      <chapter><num>24 luku</num>
        <section><num>4 §</num><subsection><num>1 mom.</num><content><p>4</p></content></subsection></section>
        <section><num>7 §</num><subsection><num>4 mom.</num><content><p>7</p></content></subsection></section>
        <section><num>9 §</num><subsection><num>2 mom.</num><content><p>9</p></content></subsection></section>
      </chapter>
    </body></act></akomaNtoso>
    """.encode()
    sv = """
    <akomaNtoso><act><preamble><formula name="enactingClause"><p>
      ändras 8 kap. 1 §, 19 kap. 3 § och 4 § 2 mom.,
      24 kap. 4 § 1 mom., 7 § 4 mom. och 9 § 2 mom. som följer:
    </p></formula></preamble><body/></act></akomaNtoso>
    """.encode()
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="1995/1691",
        source_bytes=fi,
        payload_tree=lane.normalized_payload_tree(sv),
        payload_source_bytes=sv,
        payload_language=LanguageTag(value="sv"),
    )

    targets = {str(target) for target in model.fi_effect_target_addresses()}
    assert "chapter:19/section:4/subsection:2" in targets
    assert "section:4/subsection:2" not in targets
    evidence = next(
        item
        for item in model._fi_effect_target_evidence()
        if str(item.address) == "chapter:19/section:4/subsection:2"
    )
    assert FI_EFFECT_TARGET_SCOPE_DEDUP_PROOF_REF in evidence.proof_refs


def test_real_1995_1691_does_not_emit_unscoped_carried_chapter_target() -> None:
    """The corpus witness keeps ``19 luvun ... 4 §`` on chapter 19."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    try:
        try:
            pair = lane.source_pair(store, "1995/1691")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the 1995/1691 expression pair")
        model = AmendmentSourceModel.from_tree(
            etree.fromstring(pair.operation_bytes),
            source_ref="1995/1691",
            source_bytes=pair.operation_bytes,
            payload_tree=lane.normalized_payload_tree(pair.payload_bytes),
            payload_source_bytes=pair.payload_bytes,
            payload_language=LanguageTag(value="sv"),
        )
        targets = {str(target) for target in model.fi_effect_target_addresses()}
        assert "chapter:19/section:4/subsection:2" in targets
        assert "section:4/subsection:2" not in targets
    finally:
        store.close()


def test_real_1997_677_preserves_scoped_renumber_candidates() -> None:
    """A ``jolloin`` destination keeps every parser-owned chapter candidate."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    try:
        try:
            pair = lane.source_pair(store, "1997/677")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the 1997/677 expression pair")
        model = AmendmentSourceModel.from_tree(
            etree.fromstring(pair.operation_bytes),
            source_ref="1997/677",
            source_bytes=pair.operation_bytes,
            payload_tree=lane.normalized_payload_tree(pair.payload_bytes),
            payload_source_bytes=pair.payload_bytes,
            payload_language=LanguageTag(value="sv"),
        )
        targets = {str(target) for target in model.fi_effect_target_addresses()}
        assert "section:1/subsection:2" not in targets
        assert "chapter:18/section:1/subsection:2" in targets
        assert "chapter:21/section:1/subsection:2" in targets
        for address in (
            "chapter:18/section:1/subsection:2",
            "chapter:21/section:1/subsection:2",
        ):
            evidence = next(
                item for item in model._fi_effect_target_evidence()
                if str(item.address) == address
            )
            assert FI_EFFECT_TARGET_RENUMBER_SCOPE_RULE_ID in evidence.proof_refs
            assert FI_EFFECT_TARGET_RENUMBER_SCOPE_PROOF_REF in evidence.proof_refs
    finally:
        store.close()


def test_real_1996_936_preserves_both_scoped_renumber_destinations() -> None:
    """An inherited ``jolloin`` list does not create an unscoped target."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    try:
        try:
            pair = lane.source_pair(store, "1996/936")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the 1996/936 expression pair")
        model = AmendmentSourceModel.from_tree(
            etree.fromstring(pair.operation_bytes),
            source_ref="1996/936",
            source_bytes=pair.operation_bytes,
            payload_tree=lane.normalized_payload_tree(pair.payload_bytes),
            payload_source_bytes=pair.payload_bytes,
            payload_language=LanguageTag(value="sv"),
        )
        targets = {str(target) for target in model.fi_effect_target_addresses()}
        assert "section:4/subsection:2" not in targets
        for address in (
            "chapter:18/section:4/subsection:2",
            "chapter:24/section:4/subsection:2",
        ):
            assert address in targets
            evidence = next(
                item for item in model._fi_effect_target_evidence()
                if str(item.address) == address
            )
            assert FI_EFFECT_TARGET_RENUMBER_SCOPE_RULE_ID in evidence.proof_refs
            assert FI_EFFECT_TARGET_RENUMBER_SCOPE_PROOF_REF in evidence.proof_refs
    finally:
        store.close()


def test_fi_supplement_target_evidence_does_not_promote_non_insert_moment_text() -> None:
    """A nearby ``19 §:ssä`` phrase is not an inserted-moment target."""

    evidence = supplemented_fi_effect_target_evidence(
        "muutetaan 19 §:ssä oleva 3 momentti seuraavasti:"
    )
    assert all(str(item.address) != "section:19/subsection:3" for item in evidence)


def test_chapter_scoped_payload_reconciles_unscoped_fi_clause_leaf() -> None:
    """A mixed historical wrapper may supply scope; FI still owns the leaf."""

    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    fi = """
    <akomaNtoso><act><preamble><formula>
      <p>muutetaan 27 §:n 1 momentti näin kuuluvaksi:</p>
    </formula></preamble><body>
      <chapter><num>5 luku</num><section><num>27 §</num>
        <subsection><num>1 mom.</num><content><p>finsk target</p></content></subsection>
      </section></chapter>
    </body></act></akomaNtoso>
    """.encode()
    sv = """
    <akomaNtoso><act><preamble><formula name="enactingClause"><p>
      ändras 27 § som följer:
    </p></formula></preamble><body>
      <chapter><num>5 kap.</num><section><num>27 §</num>
        <subsection><num>1 mom.</num><content><p>svensk target</p></content></subsection>
      </section></chapter>
    </body></act></akomaNtoso>
    """.encode()
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="2014/502",
        source_bytes=fi,
        payload_tree=lane.normalized_payload_tree(sv),
        payload_source_bytes=sv,
        payload_language=LanguageTag(value="sv"),
    )

    binding = model.payload_realization_binding(
        "section",
        "27",
        target_chapter="5",
    )

    assert binding.binding_status is PayloadRealizationBindingStatus.PROVED
    assert binding.relation is PayloadRealizationRelation.IDENTICAL_ADDRESS
    assert binding.payload_source_unit_id == "section:5/27"
    assert "fi_clause_ast_target_scope_reconciled" in binding.proof_refs
    assert binding.replay_authorized is False


def test_scoped_fi_target_reconciles_unique_unscoped_payload_section() -> None:
    """A payload root may omit FI chapter wrappers without losing identity."""

    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    fi = """
    <akomaNtoso><act><preamble><formula>
      <p>lisätään 5 lukuun uusi 27 §, seuraavasti:</p>
    </formula></preamble><body>
      <chapter><num>5 luku</num><section><num>27 §</num>
        <heading>FI otsikko</heading><subsection><content><p>FI rakenne</p></content></subsection>
      </section></chapter>
    </body></act></akomaNtoso>
    """.encode()
    sv = """
    <akomaNtoso><act><preamble><formula name="enactingClause"><p>
      en ny 27 § fogas till 5 kap. som följer:
    </p></formula></preamble><body>
      <section><num>27 §</num><heading>SV rubrik</heading>
        <subsection><content><p>svensk struktur</p></content></subsection>
      </section>
    </body></act></akomaNtoso>
    """.encode()
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="1998/703",
        source_bytes=fi,
        payload_tree=lane.normalized_payload_tree(sv),
        payload_source_bytes=sv,
        payload_language=LanguageTag(value="sv"),
    )

    binding = model.payload_realization_binding(
        "section",
        "27",
        target_chapter="5",
    )

    assert binding.binding_status is PayloadRealizationBindingStatus.PROVED
    assert binding.relation is PayloadRealizationRelation.IDENTICAL_ADDRESS
    assert binding.payload_source_unit_id == "section:27"
    assert str(binding.payload_source_address) == "section:27"
    assert "fi.payload_binding.unscoped_scope_reconciled.v1" in binding.proof_refs
    lookup = model.lookup_payload_ir("section", "27", target_chapter="5")
    assert lookup.lookup_status == "unique"
    assert lookup.payload_ir is not None
    assert "svensk struktur" in irnode_to_text(lookup.payload_ir)
    assert model.has_proved_unscoped_payload_scope_reconciliation(
        "27", target_chapter="5"
    )
    assert resolve_group_surface_scope(
        source_model=model,
        target_unit_kind="section",
        target_norm="27",
        target_chapter="5",
        target_part=None,
        group_ops=(),
    ) == ("5", None)


def test_chapter_scoped_payload_does_not_cross_reconcile_explicit_fi_scope() -> None:
    """An explicit FI chapter remains authoritative over a same-label body."""

    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    fi = """
    <akomaNtoso><act><preamble><formula>
      <p>muutetaan 5 luvun 27 §:n 1 momentti näin kuuluvaksi:</p>
    </formula></preamble><body/>
    </act></akomaNtoso>
    """.encode()
    sv = """
    <akomaNtoso><act><preamble><formula name="enactingClause"><p>
      ändras 27 § som följer:
    </p></formula></preamble><body>
      <chapter><num>6 kap.</num><section><num>27 §</num>
        <content><p>fel svensk target</p></content>
      </section></chapter>
    </body></act></akomaNtoso>
    """.encode()
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="2014/503",
        source_bytes=fi,
        payload_tree=lane.normalized_payload_tree(sv),
        payload_source_bytes=sv,
        payload_language=LanguageTag(value="sv"),
    )

    binding = model.payload_realization_binding(
        "section",
        "27",
        target_chapter="6",
    )

    assert binding.binding_status is PayloadRealizationBindingStatus.CONTRADICTION
    assert "cannot retarget" in binding.blocking_residual
    assert binding.replay_authorized is False


def test_payload_binding_rejects_two_distinct_swedish_source_units() -> None:
    """An exact candidate must not hide another admissible source unit."""

    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    fi = """
    <akomaNtoso><act><preamble><formula><p>muutetaan 3 §:n 8 kohta näin kuuluvaksi:</p></formula></preamble>
      <body><section><num>3 §</num><content><p>finsk</p></content></section></body>
    </act></akomaNtoso>
    """.encode()
    sv = """
    <akomaNtoso><act><preamble><formula name="enactingClause"><p>
      ändras 1 kap. 8 § och 2 kap. 8 § lagen (360/68) som följer:
    </p></formula></preamble><body>
      <chapter><num>1 kap.</num><section><num>8 §</num><content><p>ett</p></content></section></chapter>
      <chapter><num>2 kap.</num><section><num>8 §</num><content><p>två</p></content></section></chapter>
    </body></act></akomaNtoso>
    """.encode()
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="1971/525",
        source_bytes=fi,
        payload_tree=lane.normalized_payload_tree(sv),
        payload_source_bytes=sv,
        payload_language=LanguageTag(value="sv"),
    )

    binding = model.payload_realization_binding("section", "3")

    assert binding.binding_status is PayloadRealizationBindingStatus.AMBIGUOUS
    assert binding.relation is PayloadRealizationRelation.AMBIGUOUS
    assert "more than one" in binding.blocking_residual
    assert model.lookup_payload_ir("section", "3").payload_ir is None


def test_payload_binding_rejects_mismatched_fi_clause_target() -> None:
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    fi = """
    <akomaNtoso><act><preamble><formula><p>muutetaan 4 §:n 8 kohta näin kuuluvaksi:</p></formula></preamble>
      <body><section><num>4 §</num><content><p>finsk</p></content></section></body>
    </act></akomaNtoso>
    """.encode()
    sv = """
    <akomaNtoso><act><preamble><formula name="enactingClause"><p>
      ändras 8 § 8 punkten lagen (360/68) som följer:
    </p></formula></preamble><body>
      <section><num>8 §</num><subsection><paragraph><num>8)</num>
        <content><p>svensk payload</p></content></paragraph></subsection></section>
    </body></act></akomaNtoso>
    """.encode()
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="1971/525",
        source_bytes=fi,
        payload_tree=lane.normalized_payload_tree(sv),
        payload_source_bytes=sv,
        payload_language=LanguageTag(value="sv"),
    )

    binding = model.payload_realization_binding("section", "3")

    assert binding.binding_status is PayloadRealizationBindingStatus.CONTRADICTION
    assert "cannot retarget" in binding.blocking_residual


def test_payload_binding_conflicting_chapter_carrier_is_typed_not_a_crash() -> None:
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    fi = b"<akomaNtoso><act><body/></act></akomaNtoso>"
    sv = b"""<akomaNtoso><act><body>
      <chapter><num>2a kap.</num><section><num>1</num>
        <content><p>svensk payload</p></content>
      </section></chapter>
    </body></act></akomaNtoso>"""
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="2008/521",
        source_bytes=fi,
        payload_tree=lane.normalized_payload_tree(sv),
        payload_source_bytes=sv,
        payload_language=LanguageTag(value="sv"),
    )

    binding = model.payload_realization_binding(
        "chapter",
        "2a",
        target_chapter="3",
    )

    assert binding.binding_status is PayloadRealizationBindingStatus.CONTRADICTION
    assert "conflicting enclosing chapter" in binding.blocking_residual
    assert binding.replay_authorized is False


def test_real_1971_525_binds_fi_section_three_to_sv_section_eight() -> None:
    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    try:
        fi = store.read_source_expression(lane.expression_ref("1971/525", lane.operation_language))
        sv = store.read_source_expression(lane.expression_ref("1971/525", lane.payload_language))
        if fi is None or sv is None:
            pytest.skip("the local archive lacks the FI/SV 1971/525 pair")
        model = AmendmentSourceModel.from_tree(
            etree.fromstring(fi),
            source_ref="1971/525",
            source_bytes=fi,
            payload_tree=lane.normalized_payload_tree(sv),
            payload_source_bytes=sv,
            payload_language=LanguageTag(value="sv"),
        )
        binding = model.payload_realization_binding("section", "3")
        assert binding.binding_status is PayloadRealizationBindingStatus.PROVED
        assert str(binding.legal_target) == "section:3"
        assert str(binding.payload_source_address).startswith("section:8")
        assert model.lookup_payload_ir("section", "3").lookup_status == "unique"
    finally:
        store.close()


def test_real_1998_703_reconciles_root_payload_sections_to_fi_chapters() -> None:
    """The real FI/SV pair omits chapter wrappers in the Swedish body."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    try:
        try:
            pair = lane.source_pair(store, "1998/703")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 1998/703 expression pair")
        result = parse_clause(get_johtolause(pair.operation_bytes), statute_id="1998/703")
        assert result.parser_lane == "grammar_owned"
        assert [(op.action, str(op.target)) for op in extract_legal_ops_from_parse_result(result)] == [
            (StructuralAction.REPLACE, f"section:{label}")
            for label in ("15", "17", "18", "24a", "57", "63", "97", "103", "104")
        ] + [
            (StructuralAction.INSERT, "section:21a"),
            (StructuralAction.INSERT, "section:21b"),
            (StructuralAction.INSERT, "chapter:5/section:35c"),
            (StructuralAction.INSERT, "chapter:6/section:103a"),
            (StructuralAction.INSERT, "chapter:6/section:103b"),
            (StructuralAction.INSERT, "chapter:6/section:104b"),
        ]
        model = AmendmentSourceModel.from_tree(
            etree.fromstring(pair.operation_bytes),
            source_ref="1998/703",
            source_bytes=pair.operation_bytes,
            payload_tree=lane.normalized_payload_tree(pair.payload_bytes),
            payload_source_bytes=pair.payload_bytes,
            payload_language=LanguageTag(value="sv"),
        )
        for label, chapter in (("35c", "5"), ("103a", "6"), ("103b", "6"), ("104b", "6")):
            binding = model.payload_realization_binding(
                "section", label, target_chapter=chapter
            )
            assert binding.binding_status is PayloadRealizationBindingStatus.PROVED
            assert binding.payload_source_unit_id == f"section:{label}"
            assert "fi.payload_binding.unscoped_scope_reconciled.v1" in binding.proof_refs
            lookup = model.lookup_payload_ir("section", label, target_chapter=chapter)
            assert lookup.lookup_status == "unique"
            assert lookup.payload_ir is not None
    finally:
        store.close()


def test_real_1990_270_keeps_chained_named_row_target() -> None:
    """The FI johtolause must retain a target after a named-row descriptor.

    ``1990/270`` coordinates a section-16 insertion and then a section-21
    insertion with the source-language tail ``uusi merkkiä 318 koskeva kohta``.
    The descriptor is not itself a structural address, but it must not truncate
    the following typed target before FI operations are paired with the SV body.
    """
    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    try:
        source = store.read_source("1990/270")
        if source is None:
            pytest.skip("the local archive lacks the 1990/270 amendment")

        parsed = parse_clause(get_johtolause(source), statute_id="1990/270")

        assert parsed.parser_lane == "grammar_owned"
        assert [op.code() for op in parsed.parsed_ops] == [
            "M P 20 3",
            "L P 16 4",
            "L P 21 2",
        ]
    finally:
        store.close()


def test_real_2018_936_binds_swedish_range_payloads_to_all_fi_sections() -> None:
    """A Swedish ``1–7 §`` span must not collapse to its endpoint only."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    try:
        try:
            pair = lane.source_pair(store, "2018/936")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 2018/936 expression pair")
        model = AmendmentSourceModel.from_tree(
            etree.fromstring(pair.operation_bytes),
            source_ref="2018/936",
            source_bytes=pair.operation_bytes,
            payload_tree=lane.normalized_payload_tree(pair.payload_bytes),
            payload_source_bytes=pair.payload_bytes,
            payload_language=LanguageTag(value="sv"),
        )

        bindings = tuple(
            model.payload_realization_binding("section", str(label))
            for label in range(1, 8)
        )
        assert all(
            binding.binding_status is PayloadRealizationBindingStatus.PROVED
            for binding in bindings
        )
        assert [binding.payload_source_unit_id for binding in bindings] == [
            "section:1/1",
            "section:1/2",
            "section:2/3",
            "section:2/4",
            "section:2/5",
            "section:3/6",
            "section:3/7",
        ]
    finally:
        store.close()


def test_real_2014_502_reconciles_historical_chapter_wrappers() -> None:
    """Real FI/SV source pair: chapter-wrapped sections 27 and 28 are proved."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    try:
        try:
            pair = lane.source_pair(store, "2014/502")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 2014/502 expression pair")
        model = AmendmentSourceModel.from_tree(
            etree.fromstring(pair.operation_bytes),
            source_ref="2014/502",
            source_bytes=pair.operation_bytes,
            payload_tree=lane.normalized_payload_tree(pair.payload_bytes),
            payload_source_bytes=pair.payload_bytes,
            payload_language=LanguageTag(value="sv"),
        )
        bindings = tuple(
            model.payload_realization_binding("section", label, target_chapter="5")
            for label in ("27", "28")
        )
        assert all(
            binding.binding_status is PayloadRealizationBindingStatus.PROVED
            for binding in bindings
        )
        assert all(
            "fi_clause_ast_target_scope_reconciled" in binding.proof_refs
            for binding in bindings
        )
    finally:
        store.close()


def test_production_acquisition_emits_payload_binding_observation() -> None:
    """The live acquisition seam consumes the typed binding witness."""

    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    fi = """
    <akomaNtoso><act><meta><FRBRname value="Finnish"/></meta>
      <preamble><formula><p>muutetaan 3 §:n 8 kohta näin kuuluvaksi:</p></formula></preamble>
      <body><section><num>8 §</num><subsection><paragraph><num>8)</num>
        <content><p>finsk</p></content></paragraph></subsection></section></body>
    </act></akomaNtoso>
    """.encode()
    sv = """
    <akomaNtoso><act><meta><FRBRname value="Swedish"/></meta>
      <preamble><formula name="enactingClause"><blockContainer>
        <p>ändras 8 § 8 punkten lagen (360/68) som följer:</p>
      </blockContainer></formula></preamble>
      <body><section><num>8 §</num><subsection><paragraph><num>8)</num>
        <content><p>svensk payload</p></content></paragraph></subsection></section></body>
    </act></akomaNtoso>
    """.encode()
    pair = lane.source_pair_from_bytes(
        "1971/525",
        operation_bytes=fi,
        payload_bytes=sv,
    )
    recorder = ProcessFindingRecorder(process_findings=[])
    context = ProcessAcquisitionContext(
        amendment_id="1971/525",
        parent_id="1968/360",
        parent_title="",
        parent_issue_date="1971-01-01",
        xml_bytes=fi,
        strict_profile=None,
        processed_amendment_titles={},
        effect_relation_signals=[],
        finding_recorder=recorder,
        record_finding=recorder.record,
        replay_print=lambda _message: None,
        tree_title=lambda _tree: "",
        amendment_lacks_operative_structure=lambda _tree: (False, []),
        expression_source_pair=pair,
    )

    context.acquire()

    binding_findings = [
        finding
        for finding in recorder.process_findings
        if finding.kind == "SOURCE.EXPRESSION_PAYLOAD_BINDING"
    ]
    assert len(binding_findings) == 1
    detail = binding_findings[0].detail
    assert detail["binding_status"] == "PROVED"
    assert detail["legal_target"] == "section:3"
    assert detail["payload_source_address"] == "section:8/item:8"
    assert detail["replay_authorized"] is False


def test_expression_lane_witnesses_missing_payload_section_coverage() -> None:
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    fi = b"""
    <akomaNtoso><act><body><section><num>5 \xc2\xa7</num></section></body></act></akomaNtoso>
    """
    sv = b"""
    <akomaNtoso><act><body><section><num>1 \xc2\xa7</num></section></body></act></akomaNtoso>
    """

    pair = lane.source_pair_from_bytes(
        "104/1991", operation_bytes=fi, payload_bytes=sv
    )

    assert pair.operation_section_labels == ("5",)
    assert pair.payload_section_labels == ("1",)
    assert pair.missing_payload_section_labels == ("5",)
    assert pair.as_detail()["pair_status"] == "SOURCE_EXPRESSION_CONTRADICTION"


def test_expression_lane_witnesses_direct_structure_without_inventing_labels() -> None:
    """A source-only unit-count mismatch is evidence, not a replay coordinate."""

    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    fi = b"""
    <akomaNtoso><act><body><section><num>2 \xc2\xa7</num>
      <subsection eId="sec_2__subsec_1"><content><p>ett</p></content></subsection>
      <subsection eId="sec_2__subsec_2"><content><p>tva</p></content></subsection>
    </section></body></act></akomaNtoso>
    """
    sv = b"""
    <akomaNtoso><act><body><section><num>2 \xc2\xa7</num>
      <subsection eId="sec_2__subsec_1"><content><p>ett</p></content></subsection>
    </section></body></act></akomaNtoso>
    """

    pair = lane.source_pair_from_bytes(
        "104/1991", operation_bytes=fi, payload_bytes=sv
    )

    assert pair.operation_section_labels == ("2",)
    assert pair.payload_section_labels == ("2",)
    assert pair.missing_payload_section_labels == ()
    assert pair.divergent_structure_section_labels == ("2",)
    assert pair.as_detail()["divergent_structure_section_labels"] == ["2"]
    assert pair.as_detail()["pair_status"] == "BOUND"


def test_expression_lane_does_not_count_structural_marker_as_section() -> None:
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    fi = b"<akomaNtoso><act><body><section><num>3 luku</num></section></body></act></akomaNtoso>"
    sv = b"<akomaNtoso><act><body></body></act></akomaNtoso>"

    pair = lane.source_pair_from_bytes(
        "104/1991", operation_bytes=fi, payload_bytes=sv
    )

    assert pair.operation_section_labels == ()
    assert pair.missing_payload_section_labels == ()


def test_expression_lane_never_falls_back_to_finnish_payload() -> None:
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    store = _ExpressionStore({("359/2015", "fi"): _FI_XML})

    with pytest.raises(ExpressionLaneSourceMissing) as exc_info:
        lane.source_pair(store, "2015/359")

    assert exc_info.value.language is FinlandExpressionLanguage.SV
    assert "2015/359" in str(exc_info.value)


def test_expression_lane_rejects_non_expression_store_at_typed_seam() -> None:
    with pytest.raises(TypeError, match="read_source_expression"):
        require_expression_source_reader(cast(FinlandExpressionSourceReader, object()))


def test_expression_lane_malformed_source_is_typed_with_source_witness() -> None:
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    pair = lane.source_pair_from_bytes(
        "359/2015",
        operation_bytes=_FI_XML,
        payload_bytes=b"<akomaNtoso><act><body>",
    )

    with pytest.raises(ExpressionLaneSourceMalformed, match="source_snippet="):
        lane.compose_document_bytes(pair)


def test_expression_lane_only_normalizes_structural_sv_part_markers() -> None:
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    tree = lane.normalized_payload_tree(
        b"<akomaNtoso><act><body>"
        b"<crossHeading>II avdelningen</crossHeading>"
        b"<crossHeading>III osasto.</crossHeading>"
        b"<crossHeading>Avdelningen f\xc3\xb6r sj\xc3\xb6fart</crossHeading>"
        b"</body></act></akomaNtoso>"
    )
    headings = [
        "".join(str(fragment) for fragment in element.itertext())
        for element in tree.iter()
        if element.tag.endswith("crossHeading")
    ]
    assert headings == ["2 osa", "3 osa", "Avdelningen för sjöfart"]


def test_finlex_part_marker_normalizer_is_language_shared_and_title_safe() -> None:
    assert normalize_finlex_part_cross_heading_text("II avdelningen") == "2 osa"
    assert normalize_finlex_part_cross_heading_text("III osasto.") == "3 osa"
    assert normalize_finlex_part_cross_heading_text("Avdelningen för sjöfart") is None


def test_operation_structure_projection_restores_fi_subsection_run_from_sv_sentences() -> None:
    """FI subsection structure remains authoritative when SV flattens prose."""

    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    operation = etree.fromstring(
        """
        <akomaNtoso><act><body><section><num>7 §</num>
          <subsection eId="sec_7__subsec_1"><content><p>FI first.</p></content></subsection>
          <subsection eId="sec_7__subsec_2"><content><p>FI second.</p></content></subsection>
        </section></body></act></akomaNtoso>
        """.encode()
    )
    payload = etree.fromstring(
        """
        <akomaNtoso><act><body><section><num>7 §</num>
          <subsection><content><p>Första svenska meningen. Andra svenska meningen.</p></content></subsection>
        </section></body></act></akomaNtoso>
        """.encode()
    )

    projected, witness = lane.project_operation_structure_onto_payload(
        operation_bytes=etree.tostring(operation),
        payload_tree=payload,
    )

    section = next(
        element
        for element in projected.iter()
        if etree.QName(element).localname == "section"
    )
    subsections = [
        child for child in section if etree.QName(child).localname == "subsection"
    ]
    assert [subsection.get("eId") for subsection in subsections] == [
        "sec_7__subsec_1",
        "sec_7__subsec_2",
    ]
    assert [
        " ".join(
            "".join(str(fragment) for fragment in subsection.itertext()).split()
        )
        for subsection in subsections
    ] == [
        "Första svenska meningen.",
        "Andra svenska meningen.",
    ]
    assert witness.subsection_structure_projection_labels == ("7",)
    assert witness.as_detail()["subsection_structure_projection_rule_id"] == (
        FI_EXPRESSION_SUBSECTION_STRUCTURE_PROJECTION_RULE_ID
    )


def test_operation_structure_projection_keeps_finlex_abbreviation_inside_sentence() -> None:
    """A ``mom.`` citation is not mistaken for a Swedish subsection boundary."""

    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    operation = etree.fromstring(
        """
        <akomaNtoso><act><body><section><num>7 §</num>
          <subsection eId="sec_7__subsec_1"><content><p>FI first.</p></content></subsection>
          <subsection eId="sec_7__subsec_2"><content><p>FI second.</p></content></subsection>
        </section></body></act></akomaNtoso>
        """.encode()
    )
    payload = etree.fromstring(
        """
        <akomaNtoso><act><body><section><num>7 §</num>
          <subsection><content><p>Första svenska meningen. Vad i 4 § 3 mom. är stadgat.</p></content></subsection>
        </section></body></act></akomaNtoso>
        """.encode()
    )

    projected, witness = lane.project_operation_structure_onto_payload(
        operation_bytes=etree.tostring(operation),
        payload_tree=payload,
    )

    section = next(
        element
        for element in projected.iter()
        if etree.QName(element).localname == "section"
    )
    subsections = [
        child for child in section if etree.QName(child).localname == "subsection"
    ]
    assert [
        " ".join(
            "".join(str(fragment) for fragment in subsection.itertext()).split()
        )
        for subsection in subsections
    ] == [
        "Första svenska meningen.",
        "Vad i 4 § 3 mom. är stadgat.",
    ]
    assert witness.subsection_structure_projection_labels == ("7",)


def test_operation_structure_projection_realigns_witnessed_sv_merged_subsections() -> None:
    """A uniquely partitioned SV subsection run follows FI identities."""

    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    operation = etree.fromstring(
        """
        <akomaNtoso><act><body><section><num>21 §</num>
          <subsection eId="sec_21__subsec_1"><content><p>FI one.</p></content></subsection>
          <subsection eId="sec_21__subsec_2"><content><p>FI two.</p></content></subsection>
          <subsection eId="sec_21__subsec_3"><content><p>FI three. FI four.</p></content></subsection>
          <subsection eId="sec_21__subsec_4"><content><p>FI five.</p></content></subsection>
        </section></body></act></akomaNtoso>
        """.encode()
    )
    payload = etree.fromstring(
        """
        <akomaNtoso><act><body><section><num>21 §</num>
          <subsection eId="sec_21__subsec_1"><content><p>Svenska ett. Svenska två.</p></content></subsection>
          <subsection eId="sec_21__subsec_2"><content><p>Svenska tre. Svenska fyra.</p></content></subsection>
          <subsection eId="sec_21__subsec_3"><content><p>Svenska fem.</p></content></subsection>
        </section></body></act></akomaNtoso>
        """.encode()
    )

    projected, witness = lane.project_operation_structure_onto_payload(
        operation_bytes=etree.tostring(operation),
        payload_tree=payload,
    )

    section = next(
        element
        for element in projected.iter()
        if etree.QName(element).localname == "section"
    )
    subsections = [
        child for child in section if etree.QName(child).localname == "subsection"
    ]
    assert [subsection.get("eId") for subsection in subsections] == [
        "sec_21__subsec_1",
        "sec_21__subsec_2",
        "sec_21__subsec_3",
        "sec_21__subsec_4",
    ]
    assert [
        " ".join(
            "".join(str(fragment) for fragment in subsection.itertext()).split()
        )
        for subsection in subsections
    ] == [
        "Svenska ett.",
        "Svenska två.",
        "Svenska tre. Svenska fyra.",
        "Svenska fem.",
    ]
    assert witness.subsection_structure_projection_labels == ("21",)
    assert witness.missing_payload_subsection_shell_eids == ()


def test_operation_structure_projection_scaffolds_missing_sv_subsection_tail() -> None:
    """A proved FI eId prefix may admit empty shells for a missing SV tail."""

    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    operation = etree.fromstring(
        """
        <akomaNtoso><act><body><section><num>1 §</num>
          <subsection eId="sec_1__subsec_1"><content><p>FI one.</p></content></subsection>
          <subsection eId="sec_1__subsec_2"><content><p>FI two.</p></content></subsection>
          <subsection eId="sec_1__subsec_3"><content><p>FI three.</p></content></subsection>
        </section></body></act></akomaNtoso>
        """.encode()
    )
    payload = etree.fromstring(
        """
        <akomaNtoso><act><body><section><num>1 §</num>
          <subsection eId="sec_1__subsec_1"><content><p>Ett.</p></content></subsection>
          <subsection eId="sec_1__subsec_2"><content><p>Två.</p></content></subsection>
        </section></body></act></akomaNtoso>
        """.encode()
    )

    projected, witness = lane.project_operation_structure_onto_payload(
        operation_bytes=etree.tostring(operation),
        payload_tree=payload,
    )

    section = next(
        element
        for element in projected.iter()
        if etree.QName(element).localname == "section"
    )
    subsections = [
        child for child in section if etree.QName(child).localname == "subsection"
    ]
    assert [subsection.get("eId") for subsection in subsections] == [
        "sec_1__subsec_1",
        "sec_1__subsec_2",
        "sec_1__subsec_3",
    ]
    assert "".join(str(fragment) for fragment in subsections[-1].itertext()).strip() == ""
    assert witness.missing_payload_subsection_shell_labels == ("1",)
    assert witness.missing_payload_subsection_shell_eids == ("sec_1__subsec_3",)
    assert witness.as_detail()["missing_payload_subsection_shell_rule_id"] == (
        FI_EXPRESSION_MISSING_PAYLOAD_SUBSECTION_SHELL_RULE_ID
    )


def test_real_1972_572_projects_fi_subsection_structure_onto_sv_base() -> None:
    """The real flattened Swedish base keeps FI's two subsection identities."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            pair = lane.source_pair(store, "1972/572")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 1972/572 expression pair")
        payload = lane.normalized_payload_tree(pair.payload_bytes)
        projected, witness = lane.project_operation_structure_onto_payload(
            operation_bytes=pair.operation_bytes,
            payload_tree=payload,
        )
        section = next(
            element
            for element in projected.iter()
            if etree.QName(element).localname == "section"
            and any(
                " ".join(
                    "".join(str(fragment) for fragment in child.itertext()).split()
                )
                == "7 §"
                for child in element
                if etree.QName(child).localname == "num"
            )
        )
        subsections = [
            child for child in section if etree.QName(child).localname == "subsection"
        ]
        assert [subsection.get("eId") for subsection in subsections] == [
            "sec_7__subsec_1",
            "sec_7__subsec_2",
        ]
        assert "3 mom." in " ".join(
            "".join(str(fragment) for fragment in subsections[1].itertext()).split()
        )
        assert witness.subsection_structure_projection_labels == ("7",)
    finally:
        store.close()


def test_real_2007_508_projects_sv_direct_sections_under_fi_chapter_7() -> None:
    """The Swedish flat tail follows the Finnish chapter-7 source shape."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            pair = lane.source_pair(store, "2007/508")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 2007/508 expression pair")
        payload = lane.normalized_payload_tree(pair.payload_bytes)
        projected, witness = lane.project_operation_structure_onto_payload(
            operation_bytes=pair.operation_bytes,
            payload_tree=payload,
        )
        chapter_7 = next(
            element
            for element in projected.iter()
            if etree.QName(element).localname == "chapter"
            and element.get("eId") == "chp_7"
        )
        section_labels = tuple(
            _section_num_label(child).replace(" §", "")
            for child in chapter_7
            if etree.QName(child).localname == "section"
        )
        assert section_labels == tuple(f"{number}§" for number in range(28, 50))
        assert not any(
            etree.QName(element).localname == "section"
            and element.get("eId") in {f"chp_7__sec_{number}" for number in range(34, 50)}
            and etree.QName(element.getparent()).localname != "chapter"
            for element in projected.iter()
            if element.getparent() is not None
        )
        assert witness.direct_section_projections
        assert witness.direct_section_projections[0].chapter_label == "7"
        assert witness.direct_section_projections[0].section_labels == tuple(
            str(number) for number in range(34, 50)
        )
    finally:
        store.close()


def test_real_1997_199_projects_missing_fi_subsection_shell_onto_sv_base() -> None:
    """The real SV base's missing tail remains addressable for later FI ops."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            pair = lane.source_pair(store, "1997/199")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 1997/199 expression pair")
        payload = lane.normalized_payload_tree(pair.payload_bytes)
        projected, witness = lane.project_operation_structure_onto_payload(
            operation_bytes=pair.operation_bytes,
            payload_tree=payload,
        )
        section = next(
            element
            for element in projected.iter()
            if etree.QName(element).localname == "section"
            and any(
                " ".join(
                    "".join(str(fragment) for fragment in child.itertext()).split()
                )
                == "1 §"
                for child in element
                if etree.QName(child).localname == "num"
            )
        )
        subsections = [
            child for child in section if etree.QName(child).localname == "subsection"
        ]
        assert [subsection.get("eId") for subsection in subsections] == [
            "sec_1__subsec_1",
            "sec_1__subsec_2",
            "sec_1__subsec_3",
        ]
        assert "".join(str(fragment) for fragment in subsections[-1].itertext()).strip() == ""
        assert witness.missing_payload_subsection_shell_labels == ("1",)
    finally:
        store.close()


def test_real_2006_576_realigns_sv_merged_subsections_onto_fi_structure() -> None:
    """The real paired source keeps all four FI-owned subsection identities."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    try:
        try:
            pair = lane.source_pair(store, "2006/576")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 2006/576 expression pair")
        payload = lane.normalized_payload_tree(pair.payload_bytes)
        projected, witness = lane.project_operation_structure_onto_payload(
            operation_bytes=pair.operation_bytes,
            payload_tree=payload,
        )
        section = next(
            element
            for element in projected.iter()
            if etree.QName(element).localname == "section"
            and " ".join(
                "".join(str(fragment) for fragment in element.itertext()).split()
            ).startswith("21 §")
        )
        subsections = [
            child for child in section if etree.QName(child).localname == "subsection"
        ]
        assert [subsection.get("eId") for subsection in subsections] == [
            "chp_2__sec_21__subsec_1",
            "chp_2__sec_21__subsec_2",
            "chp_2__sec_21__subsec_3",
            "chp_2__sec_21__subsec_4",
        ]
        assert "Föredraganden granskar" in " ".join(
            "".join(str(fragment) for fragment in subsections[0].itertext()).split()
        )
        assert "Expeditionen undertecknas" in " ".join(
            "".join(str(fragment) for fragment in subsections[-1].itertext()).split()
        )
        assert witness.subsection_structure_projection_labels == ("21",)
        assert witness.missing_payload_subsection_shell_eids == ()
    finally:
        store.close()


def test_finlex_part_marker_parser_is_shared_with_apply_scaffolds() -> None:
    parsed = parse_finlex_part_cross_heading_text("II avdelningen Nya regler")

    assert parsed is not None
    assert parsed.label == "2"
    assert parsed.source_label == "II"
    assert parsed.marker == "avdelningen"
    assert parsed.title == "Nya regler"
    assert parsed.marker_only is False

    marker_only = parse_finlex_part_cross_heading_text("III osasto.")
    assert marker_only is not None
    assert marker_only.label == "3"
    assert marker_only.marker_only is True


def test_expression_lane_preserves_sv_payload_subtree_shape() -> None:
    """FI metadata is joined to the complete SV subtree, never ordinal-fitted."""

    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    fi = b"""
    <akomaNtoso><act><preamble>FI johtolause</preamble><body>
      <chapter><num>7 luku</num></chapter>
    </body></act></akomaNtoso>
    """
    sv = """
    <akomaNtoso><act><body>
      <chapter><num>7 kap.</num>
        <section><num>36 §</num>
          <subsection><num>1 mom.</num><content><p>första svenska delen</p></content></subsection>
          <subsection><num>2 mom.</num><content><p>andra svenska delen</p></content></subsection>
        </section>
      </chapter>
    </body></act></akomaNtoso>
    """.encode()

    pair = lane.source_pair_from_bytes(
        "359/2015", operation_bytes=fi, payload_bytes=sv
    )
    projected = etree.fromstring(lane.compose_document_bytes(pair))
    chapter = projected.find(".//chapter")
    assert chapter is not None
    assert chapter.findtext("num") == "7 luku"
    subsections = chapter.findall(".//subsection")
    assert [sub.findtext("num") for sub in subsections] == ["1 mom.", "2 mom."]
    assert [
        "".join(str(fragment) for fragment in sub.itertext()).strip()
        for sub in subsections
    ] == [
        "1 mom.första svenska delen",
        "2 mom.andra svenska delen",
    ]
    assert "FI johtolause" in etree.tostring(projected, encoding="unicode")


def test_source_model_reuses_fi_structure_with_sv_payload_body() -> None:
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    fi = b"""
    <akomaNtoso><act><preamble>FI johtolause</preamble><body>
      <section><num>1 \xc2\xa7</num><heading>FI rubrik</heading>
        <content><p>finsk payload</p></content>
      </section>
    </body></act></akomaNtoso>
    """
    sv = b"""
    <akomaNtoso><act><body>
      <section><num>1 \xc2\xa7</num><heading>SV rubrik</heading>
        <content><p>svensk payload</p></content>
      </section>
    </body></act></akomaNtoso>
    """
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="2015/359",
        source_bytes=fi,
        payload_tree=lane.normalized_payload_tree(sv),
        payload_source_bytes=sv,
        payload_language=LanguageTag(value="sv"),
    )

    assert "FI johtolause" in model.preamble_text()
    payload = model.lookup_section_payload_text("1")
    assert payload.lookup_status == "unique"
    assert "svensk payload" in payload.text

    compiler_tree = model.compiler_tree()
    projected = etree.tostring(compiler_tree, encoding="utf-8")
    assert b"FI johtolause" in projected
    assert b"svensk payload" in projected
    assert b"finsk payload" not in projected


def _subsection_boundary_projection_model(*, include_payload_continuation: bool) -> AmendmentSourceModel:
    """Build the witnessed FI/SV subsection-boundary source shape."""

    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    fi = """
    <akomaNtoso><act><preamble><formula><p>
      muutetaan 186 § seuraavasti:
    </p></formula></preamble><body>
      <section><num>186 §</num><heading>FI heading</heading>
        <subsection><intro><p>FI intro</p></intro>
          <paragraph><num>1)</num><content><p>FI one,</p></content></paragraph>
          <paragraph><num>2)</num><content><p>FI two,</p></content></paragraph>
          <paragraph><num>3)</num><content><p>FI three,</p></content></paragraph>
        </subsection>
        <subsection><content><p>FI sentencing.</p></content></subsection>
        <subsection><content><p>FI final.</p></content></subsection>
      </section>
    </body></act></akomaNtoso>
    """.encode()
    continuation = (
        "<paragraph><content><p>ska dömas till böter.</p></content></paragraph>"
        if include_payload_continuation
        else ""
    )
    sv = f"""
    <akomaNtoso><act><preamble><formula name="enactingClause"><p>
      186 § ändras som följer:
    </p></formula></preamble><body>
      <section><num>186 §</num><heading>SV heading</heading>
        <subsection><intro><p>SV intro</p></intro>
          <paragraph><num>1)</num><content><p>sv one,</p></content></paragraph>
          <paragraph><num>2)</num><content><p>sv two,</p></content></paragraph>
          <paragraph><num>3)</num><content><p>sv three,</p></content></paragraph>
          {continuation}
        </subsection>
        <subsection><content><p>SV final.</p></content></subsection>
      </section>
    </body></act></akomaNtoso>
    """.encode()
    return AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="2023/216",
        source_bytes=fi,
        payload_tree=lane.normalized_payload_tree(sv),
        payload_source_bytes=sv,
        payload_language=LanguageTag(value="sv"),
    )


def test_expression_payload_projects_sv_text_onto_fi_subsection_boundaries() -> None:
    """A typed FI boundary proof restores a subsection absent from SV XML."""

    model = _subsection_boundary_projection_model(include_payload_continuation=True)
    payload = model.lookup_payload_ir("section", "186").payload_ir
    assert payload is not None

    projection = model.project_expression_payload_operation_structure(
        "section",
        "186",
        None,
        None,
        "",
        payload,
    )

    assert projection.status == "proved"
    assert projection.projection_rule_id == EXPRESSION_PAYLOAD_SUBSECTION_BOUNDARY_PROJECTION_RULE_ID
    assert "fi_operation_subsection_boundary_unique" in projection.proof_refs
    assert projection.payload_ir is not None
    subsections = [
        child for child in projection.payload_ir.children if child.kind is IRNodeKind.SUBSECTION
    ]
    assert [subsection.label for subsection in subsections] == ["1", "2", "3"]
    assert "sv three" in irnode_to_text(subsections[0])
    assert "ska dömas" in irnode_to_text(subsections[1])
    assert "SV final" in irnode_to_text(subsections[2])
    assert "ska dömas" not in irnode_to_text(subsections[0])


def test_expression_payload_boundary_projection_rejects_unaccounted_gap() -> None:
    """A missing payload continuation remains unresolved, never ordinal-fitted."""

    model = _subsection_boundary_projection_model(include_payload_continuation=False)
    payload = model.lookup_payload_ir("section", "186").payload_ir
    assert payload is not None

    projection = model.project_expression_payload_operation_structure(
        "section",
        "186",
        None,
        None,
        "",
        payload,
    )

    assert projection.status == "unresolved"
    assert projection.payload_ir is None
    assert "exactly one trailing content fragment" in projection.residual


def test_real_2023_216_projects_swedish_section_186_onto_fi_boundaries() -> None:
    """The corpus witness keeps FI subsection 3 while retaining SV text."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            pair = lane.source_pair(store, "2023/216")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 2023/216 expression pair")
        model = AmendmentSourceModel.from_tree(
            etree.fromstring(pair.operation_bytes),
            source_ref="2023/216",
            source_bytes=pair.operation_bytes,
            payload_tree=lane.normalized_payload_tree(pair.payload_bytes),
            payload_source_bytes=pair.payload_bytes,
            payload_language=LanguageTag(value="sv"),
        )
        # This source-model seam is intentionally keyed by the structural
        # coordinates carried by the two authentic amendment expressions.
        # Both XML bodies place section 186 under chapter 5.  The replay
        # compiler later resolves the legal target to chapter 12 from the
        # base statute's typed scope witness; asking this source-only model
        # for that live target would conflate source and legal-state planes.
        payload = model.lookup_payload_ir(
            "section",
            "186",
            target_chapter="5",
        ).payload_ir
        assert payload is not None
        projection = model.project_expression_payload_operation_structure(
            "section",
            "186",
            "5",
            None,
            "",
            payload,
        )
        assert projection.status == "proved"
        assert projection.payload_ir is not None
        subsections = [
            child
            for child in projection.payload_ir.children
            if child.kind is IRNodeKind.SUBSECTION
        ]
        assert [subsection.label for subsection in subsections] == ["1", "2", "3"]
        assert "Straffansvaret för en arbetsgivare" in irnode_to_text(subsections[2])
    finally:
        store.close()


def test_real_1997_671_projects_nested_swedish_moments_onto_fi_structure() -> None:
    """The 24a paired body keeps FI moments 1--6 as exact sibling slots."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            pair = lane.source_pair(store, "1997/671")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 1997/671 expression pair")
        model = AmendmentSourceModel.from_tree(
            etree.fromstring(pair.operation_bytes),
            source_ref="1997/671",
            source_bytes=pair.operation_bytes,
            payload_tree=lane.normalized_payload_tree(pair.payload_bytes),
            payload_source_bytes=pair.payload_bytes,
            payload_language=LanguageTag(value="sv"),
        )
        raw_payload = model.lookup_payload_ir("section", "24a").payload_ir
        assert raw_payload is not None
        payload, facts = normalize_source_ir(
            raw_payload,
            "1997/671",
            allow_dotted_paragraph_subsection_promotion=False,
            preserve_explicit_subsection_boundaries=True,
            profile=SourceNormalizationProfile.EXPRESSION_PAYLOAD,
        )
        assert any(
            fact.kind_value == "base_expression_payload_nested_numeric_subsection_split"
            for fact in facts
        )
        projection = model.project_expression_payload_operation_structure(
            "section",
            "24a",
            None,
            None,
            "",
            payload,
        )
        assert projection.status == "proved"
        assert (
            projection.projection_rule_id
            == EXPRESSION_PAYLOAD_NESTED_NUMERIC_SUBSECTION_PROJECTION_RULE_ID
        )
        assert projection.payload_ir is not None
        subsections = [
            child
            for child in projection.payload_ir.children
            if child.kind is IRNodeKind.SUBSECTION
        ]
        assert [subsection.label for subsection in subsections] == [
            "1",
            "2",
            "3",
            "4",
            "5",
            "6",
        ]
        assert "Fordonets höjd" in irnode_to_text(subsections[2])
        assert "lastytans längd" in irnode_to_text(subsections[3])
        assert "Ajoneuvon" not in irnode_to_text(projection.payload_ir)
        assert all(
            node.attrs.get("lawvm_source_normalization_rule")
            != "fi_expression_payload_nested_numeric_subsection_split_v1"
            for node in _iter_ir_nodes(projection.payload_ir)
        )
    finally:
        store.close()


def test_real_1997_671_folds_swedish_formula_continuation_slots() -> None:
    """The Swedish 218a payload shares the FI formula-slot source repair."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            pair = lane.source_pair(store, "1997/671")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 1997/671 expression pair")
        model = AmendmentSourceModel.from_tree(
            etree.fromstring(pair.operation_bytes),
            source_ref="1997/671",
            source_bytes=pair.operation_bytes,
            payload_tree=lane.normalized_payload_tree(pair.payload_bytes),
            payload_source_bytes=pair.payload_bytes,
            payload_language=LanguageTag(value="sv"),
        )
        raw_payload = model.lookup_payload_ir(
            "section", "218a", target_chapter="13"
        ).payload_ir
        assert raw_payload is not None
        payload, facts = normalize_source_ir(
            raw_payload,
            "1997/671",
            allow_dotted_paragraph_subsection_promotion=False,
            preserve_explicit_subsection_boundaries=True,
            profile=SourceNormalizationProfile.EXPRESSION_PAYLOAD,
        )
        subsections = [
            child for child in payload.children if child.kind is IRNodeKind.SUBSECTION
        ]
        assert [child.label for child in subsections] == ["1", "2"]
        assert "där" in irnode_to_text(subsections[0])
        assert "L är påhängsvagnens bredd" in irnode_to_text(subsections[0])
        assert any(
            fact.kind_value == "base_formula_continuation_subsection_fold"
            for fact in facts
        )
    finally:
        store.close()


def test_real_1997_671_projects_nested_swedish_section_32a_moments() -> None:
    """Section 32a keeps a typed Swedish 4--5 moment continuation."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            pair = lane.source_pair(store, "1997/671")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 1997/671 expression pair")
        model = AmendmentSourceModel.from_tree(
            etree.fromstring(pair.operation_bytes),
            source_ref="1997/671",
            source_bytes=pair.operation_bytes,
            payload_tree=lane.normalized_payload_tree(pair.payload_bytes),
            payload_source_bytes=pair.payload_bytes,
            payload_language=LanguageTag(value="sv"),
        )
        raw_payload = model.lookup_payload_ir("section", "32a", target_chapter="5").payload_ir
        assert raw_payload is not None
        payload, facts = normalize_source_ir(
            raw_payload,
            "1997/671",
            allow_dotted_paragraph_subsection_promotion=False,
            preserve_explicit_subsection_boundaries=True,
            profile=SourceNormalizationProfile.EXPRESSION_PAYLOAD,
        )
        assert any(
            fact.kind_value == "base_expression_payload_nested_numeric_subsection_split"
            for fact in facts
        )
        assert [
            child.label
            for child in payload.children
            if child.kind is IRNodeKind.SUBSECTION
        ] == ["3", "4", "5"]
        projection = model.project_expression_payload_operation_structure(
            "section",
            "32a",
            "5",
            None,
            "",
            payload,
        )
        assert projection.status == "proved", projection.residual
        assert (
            projection.projection_rule_id
            == EXPRESSION_PAYLOAD_NESTED_NUMERIC_SUBSECTION_PROJECTION_RULE_ID
        )
        assert projection.payload_ir is not None
        assert {
            EXPRESSION_PAYLOAD_NESTED_NUMERIC_TARGET_RELABEL_PROOF_REF,
            EXPRESSION_PAYLOAD_EFFECT_TARGET_DESCENDANT_SEQUENCE_PROOF_REF,
        } <= set(projection.proof_refs)
        assert [
            child.label
            for child in projection.payload_ir.children
            if child.kind is IRNodeKind.SUBSECTION
        ] == ["3", "4", "5"]
        projected_text = irnode_to_text(projection.payload_ir)
        assert "Utöver den tillverkarskylt" in projected_text
        assert "Valmistajan" not in projected_text
        assert any(
            child.kind is IRNodeKind.OMISSION
            for child in projection.payload_ir.children[-1].children
        )
        for as_of in ("2018-06-27", "2026-02-01"):
            result = replay_xml(
                request=ReplayXmlRequest(
                    parent_id="1992/1256",
                    mode="legal_pit",
                    as_of=as_of,
                    corpus=store,
                    quiet=True,
                    build_full_products=True,
                    expression_lane=lane,
                )
            )
            strict_32a = [
                finding
                for finding in result.findings
                if finding.kind == "ELAB.STRICT_REJECTED_OPERATION"
                and finding.source_statute == "1997/671"
                and "section:32a" in str(finding.detail.get("target") or "")
            ]
            assert not strict_32a, [
                (finding.detail.get("target"), finding.detail.get("reason_code"))
                for finding in strict_32a
            ]
            assert any(
                finding.kind == "ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION"
                and finding.source_statute == "1997/671"
                and finding.detail.get("projection_status") == "proved"
                and finding.detail.get("operation_source_address")
                == "chapter:5/section:32a"
                for finding in result.findings
            )
    finally:
        store.close()


def test_real_2011_266_projects_swedish_item_four_onto_fi_item_four() -> None:
    """The 2011/266 17 § source split preserves the FI p4 address."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            pair = lane.source_pair(store, "2011/266")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 2011/266 expression pair")
        model = AmendmentSourceModel.from_tree(
            etree.fromstring(pair.operation_bytes),
            source_ref="2011/266",
            source_bytes=pair.operation_bytes,
            payload_tree=lane.normalized_payload_tree(pair.payload_bytes),
            payload_source_bytes=pair.payload_bytes,
            payload_language=LanguageTag(value="sv"),
        )
        payload = model.lookup_payload_ir("section", "17").payload_ir
        assert payload is not None
        projection = model.project_expression_payload_operation_structure(
            "section", "17", None, None, "", payload
        )
        assert projection.status == "proved"
        assert projection.payload_ir is not None
        subsection = next(
            child
            for child in projection.payload_ir.children
            if child.kind is IRNodeKind.SUBSECTION
        )
        paragraphs = [
            child for child in subsection.children if child.kind is IRNodeKind.PARAGRAPH
        ]
        assert [paragraph.label for paragraph in paragraphs][2:5] == ["3", "4", "5"]
        assert irnode_to_text(
            next(paragraph for paragraph in paragraphs if paragraph.label == "3")
        ) == "3) upptagande av en ansökan till prövning,"
        assert irnode_to_text(
            next(paragraph for paragraph in paragraphs if paragraph.label == "4")
        ) == "4) handläggning av ansökan,"
    finally:
        store.close()


def test_real_1988_460_keeps_missing_swedish_amendment_body_blocked() -> None:
    """A FI-only amendment body never becomes Swedish text by fallback.

    ``1992/172`` carries the Finnish leading clause and structured FI body,
    while its Swedish expression contains only the entry-into-force wrapper.
    The paired lane must preserve that source contradiction and leave every
    affected FI-derived effect accounted for as a typed payload-missing
    residual; copying the FI body would silently fabricate an SV expression.
    """

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            pair = lane.source_pair(store, "1992/172")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 1992/172 expression pair")

        assert pair.operation_section_labels == ("3", "4", "6", "7", "8", "11")
        assert pair.payload_section_labels == ()
        assert pair.missing_payload_section_labels == (
            "3",
            "4",
            "6",
            "7",
            "8",
            "11",
        )
        assert pair.as_detail()["pair_status"] == "SOURCE_EXPRESSION_CONTRADICTION"

        compiled: list[dict[str, object]] = []
        legal_operations: list[LegalOperation] = []
        result = replay_xml(
            request=ReplayXmlRequest(
                parent_id="1988/460",
                mode="legal_pit",
                as_of="2026-02-01",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=lane,
            ),
            sinks=ReplayXmlSinks(
                compiled_ops_out=compiled,
                lo_ops_out=legal_operations,
            ),
        )

        assert not any(
            str(row.get("source_statute") or row.get("amendment_id") or "")
            == "1992/172"
            for row in compiled
        )
        assert not any(
            getattr(getattr(operation, "source", None), "statute_id", "")
            == "1992/172"
            for operation in legal_operations
        )

        terminal_rows = tuple(result.products.fi_sv_effect_terminal_account or ())
        affected_rows = tuple(
            row for row in terminal_rows if row.source_statute == "1992/172"
        )
        assert affected_rows
        assert {row.target_norm for row in affected_rows} == {
            "3",
            "4",
            "6",
            "7",
            "8",
            "11",
        }
        assert all(
            row.status is FiSvEffectTerminalStatus.BLOCKED_PAYLOAD_MISSING
            for row in affected_rows
        )
        assert any(
            finding.kind == "SOURCE.EXPRESSION_PAIR_CONTRADICTION"
            and finding.source_statute == "1992/172"
            and finding.detail.get("missing_payload_section_labels")
            == ("3", "4", "6", "7", "8", "11")
            for finding in result.findings
        )
    finally:
        store.close()


def test_real_301_2004_sv_replay_preserves_2011_item_four_address() -> None:
    """The production paired lane keeps FI's witnessed p4 with SV text."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            lane.source_pair(store, "2011/266")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 2011/266 expression pair")
        result = replay_xml(
            request=ReplayXmlRequest(
                parent_id="2004/301",
                mode="legal_pit",
                as_of="2026-02-01",
                stop_before="2026/480",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=lane,
            ),
            sinks=ReplayXmlSinks(),
        )
        assert result.timelines is not None
        assert not any(
            finding.kind == "ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION"
            and finding.source_statute == "2011/266"
            and finding.detail.get("projection_status") == "unresolved"
            and finding.detail.get("operation_source_address")
            == "chapter:1/section:3"
            for finding in result.findings
        )
        assert not any(
            finding.kind == "ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION"
            and finding.source_statute == "2009/458"
            and finding.detail.get("projection_status") == "unresolved"
            and finding.detail.get("operation_source_address")
            == "chapter:13/section:202a"
            for finding in result.findings
        )
        deferred_target_version_sections = {
            str(finding.detail.get("target_section") or "")
            for finding in result.findings
            if finding.kind == "ELAB.TARGET_VERSION_SELECTOR_RECOVERY_DEFERRED"
            and finding.source_statute == "2023/389"
        }
        assert {"160", "163", "194"} <= deferred_target_version_sections
        assert not any(
            finding.kind == "ELAB.STRICT_REJECTED_OPERATION"
            and finding.source_statute == "2023/389"
            and finding.detail.get("reason_code")
            == "ELAB.TARGET_VERSION_SELECTOR_LEGAL_OP_MISSING"
            for finding in result.findings
        )
        rebound_target_version_sections = {
            str(finding.detail.get("target_section") or "")
            for finding in result.findings
            if finding.kind == "ELAB.TARGET_VERSION_SELECTOR_RECOVERY_REBOUND"
            and finding.source_statute == "2023/389"
        }
        assert rebound_target_version_sections >= {"160", "163", "194"}
        terminal_rows = tuple(result.products.fi_sv_effect_terminal_account or ())
        assert not any(
            row.source_statute == "2019/437"
            and row.status
            in {
                FiSvEffectTerminalStatus.BLOCKED_PAYLOAD_MISSING,
                FiSvEffectTerminalStatus.BLOCKED_PAYLOAD_AMBIGUOUS,
            }
            for row in terminal_rows
        )
        assert not any(
            row.source_statute == "2023/389"
            and row.status is FiSvEffectTerminalStatus.SOURCE_EXPRESSION_CONTRADICTION
            for row in terminal_rows
        )
        terminal_coverage = result.products.fi_sv_effect_terminal_coverage
        assert terminal_coverage is not None
        assert terminal_coverage.complete
        assert terminal_coverage.orphan_audit_count == 0
        p3_address = LegalAddress(
            path=(
                ("chapter", "3"),
                ("section", "17"),
                ("subsection", "1"),
                ("paragraph", "3"),
            )
        )
        p3_timeline = result.timelines.get(p3_address)
        assert p3_timeline is not None
        p3_versions = [
            version
            for version in p3_timeline.versions
            if version.source is not None and version.source.statute_id == "2011/266"
        ]
        assert len(p3_versions) == 1
        assert p3_versions[0].content is not None
        assert irnode_to_text(p3_versions[0].content) == (
            "3) upptagande av en ansökan till prövning,"
        )

        p4_address = LegalAddress(
            path=(
                ("chapter", "3"),
                ("section", "17"),
                ("subsection", "1"),
                ("paragraph", "4"),
            )
        )
        p4_timeline = result.timelines.get(p4_address)
        assert p4_timeline is not None
        p4_versions = [
            version
            for version in p4_timeline.versions
            if version.source is not None and version.source.statute_id == "2011/266"
        ]
        assert len(p4_versions) == 1
        assert p4_versions[0].content is not None
        assert irnode_to_text(p4_versions[0].content) == "4) handläggning av ansökan,"
        assert any(
            finding.kind == "ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION"
            and finding.source_statute == "2011/266"
            and "fi.expression_payload.exact_structure_projection.v1"
            in finding.detail.get("proof_refs", ())
            and "fi_operation_embedded_item_marker_witness"
            in finding.detail.get("proof_refs", ())
            for finding in result.findings
        )
        published_roots = (
            result.products.replay_fold_state.ir,
            result.products.materialized_state.ir,
        )
        assert all(
            FI_EMBEDDED_PARAGRAPH_SPLIT_LABELS_ATTR not in node.attrs
            for root in published_roots
            for node in _iter_ir_nodes(root)
        )
        assert result.products.timelines is not None
        assert all(
            FI_EMBEDDED_PARAGRAPH_SPLIT_LABELS_ATTR not in node.attrs
            for timeline in result.products.timelines.values()
            for version in timeline.versions
            if version.content is not None
            for node in _iter_ir_nodes(version.content)
        )
    finally:
        store.close()


def test_source_model_enrichment_does_not_consume_hybrid_projection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The production enrichment seam keeps the FI operation tree canonical."""

    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    fi = b"<akomaNtoso><act><body><section><num>1</num></section></body></act></akomaNtoso>"
    sv = b"<akomaNtoso><act><body><section><num>1</num><content><p>sv</p></content></section></body></act></akomaNtoso>"
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="2099/1",
        source_bytes=fi,
        payload_tree=lane.normalized_payload_tree(sv),
        payload_source_bytes=sv,
        payload_language=LanguageTag(value="sv"),
    )
    captured: dict[str, object] = {}

    def reject_compatibility_projection(_self: AmendmentSourceModel) -> etree._Element:
        pytest.fail("production enrichment must not call compiler_tree()")

    monkeypatch.setattr(
        AmendmentSourceModel,
        "compiler_tree",
        reject_compatibility_projection,
    )

    def capture_tree(*args: object, **_kwargs: object) -> list[AmendmentOp]:
        captured["tree"] = args[2]
        return []

    model.enrich_ops_from_amendment_tree(
        enrich_ops=capture_tree,
        ops=[],
        amendment_id="2099/1",
    )

    assert captured["tree"] is model.muutos_tree

    def capture_compile(*, muutos_tree: etree._Element, **_kwargs: object) -> PhaseResult:
        captured["compile_tree"] = muutos_tree
        return PhaseResult(output=[])

    model.normalize_and_compile_ops(
        compile_ops=capture_compile,
        johto="",
        master=cast(ReplayState, None),
        base_ir=None,
        amendment_id="2099/1",
        source_title="",
        used_preamble_body_fallback=False,
        parent_id="",
        strict_profile=None,
        parse_result=None,
        regex_recognition_coverage_out=None,
        amendment_metadata=None,
    )

    assert captured["compile_tree"] is model.muutos_tree


def test_chapter_container_binding_does_not_repeat_its_own_context() -> None:
    """A chapter target remains an exact source-unit proof, not an ambiguous nested query."""

    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    fi = """
    <akomaNtoso><act><preamble><formula><p>
      muutetaan 5 luvun otsikko ja 31 § seuraavasti:
    </p></formula></preamble><body>
      <chapter><num>5 luku</num><heading>FI</heading>
        <section><num>31 §</num><content><p>finsk body</p></content></section>
      </chapter>
    </body></act></akomaNtoso>
    """.encode()
    sv = """
    <akomaNtoso><act><preamble><formula><p>
      ändras rubriken för 5 kap. och 5 kap. 31 § som följer:
    </p></formula></preamble><body>
      <chapter><num>5 kap.</num><heading>SV</heading>
        <section><num>31 §</num><content><p>svensk body</p></content></section>
      </chapter>
    </body></act></akomaNtoso>
    """.encode()
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="1992/163",
        source_bytes=fi,
        payload_tree=lane.normalized_payload_tree(sv),
        payload_source_bytes=sv,
        payload_language=LanguageTag(value="sv"),
    )

    bindings = model.payload_realization_bindings()
    chapter = next(binding for binding in bindings if str(binding.legal_target) == "chapter:5")

    assert chapter.binding_status is PayloadRealizationBindingStatus.PROVED
    assert chapter.relation is PayloadRealizationRelation.IDENTICAL_ADDRESS
    assert chapter.payload_source_unit_id == "chapter:5"
    assert "fi.payload_binding.container_context.v1" in chapter.proof_refs


def test_real_1992_163_chapter_binding_is_proved_from_exact_sv_body() -> None:
    """Real source witness for the chapter self-context regression."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    try:
        pair = lane.source_pair(store, "1992/163")
    except ExpressionLaneSourceMissing:
        pytest.skip("the local archive lacks the 1992/163 FI/SV expression pair")

    model = AmendmentSourceModel.from_tree(
        etree.fromstring(pair.operation_bytes),
        source_ref="1992/163",
        source_bytes=pair.operation_bytes,
        payload_tree=lane.normalized_payload_tree(pair.payload_bytes),
        payload_source_bytes=pair.payload_bytes,
        payload_language=LanguageTag(value="sv"),
    )
    binding = next(
        binding
        for binding in model.payload_realization_bindings()
        if str(binding.legal_target) == "chapter:5"
    )

    assert binding.binding_status is PayloadRealizationBindingStatus.PROVED
    assert binding.relation is PayloadRealizationRelation.IDENTICAL_ADDRESS
    assert binding.payload_source_unit_id == "chapter:5"
    assert "fi.payload_binding.container_context.v1" in binding.proof_refs


def test_real_1980_375_mixed_targets_bind_exact_sv_payload_units() -> None:
    """Real FI/SV witness for the mixed explicit-target source seam."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    try:
        try:
            pair = lane.source_pair(store, "1980/375")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 1980/375 expression pair")

        model = AmendmentSourceModel.from_tree(
            etree.fromstring(pair.operation_bytes),
            source_ref="1980/375",
            source_bytes=pair.operation_bytes,
            payload_tree=lane.normalized_payload_tree(pair.payload_bytes),
            payload_source_bytes=pair.payload_bytes,
            payload_language=LanguageTag(value="sv"),
        )
        targets = {str(target) for target in model.fi_effect_target_addresses()}
        assert "section:19/subsection:3" in targets
        bindings = {
            str(binding.legal_target): binding
            for binding in model.payload_realization_bindings()
        }
        for target in ("section:16", "section:19"):
            assert bindings[target].binding_status is PayloadRealizationBindingStatus.PROVED
            assert bindings[target].payload_source_unit_id == target
    finally:
        store.close()


def test_source_model_pairs_translated_table_rows_by_unique_shared_tail() -> None:
    """A translated row name is admitted only from paired structural evidence."""
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    fi = """
    <akomaNtoso><act><body><section><num>1</num><subsection><content><table>
      <tr><td>Käräjäoikeus</td><td>Kanslia</td><td>Istunnot</td></tr>
      <tr><td>Oulu</td><td>Oulu</td><td>Muhos Pudasjärvi Pulkkila</td></tr>
    </table></content></subsection></section></body></act></akomaNtoso>
    """.encode()
    sv = """
    <akomaNtoso><act><body><section><num>1</num><subsection><content><table>
      <tr><td>Tingsrätt</td><td>Kansli</td><td>Sammanträde</td></tr>
      <tr><td>Uleåborg</td><td>Uleåborg</td><td>Muhos Pudasjärvi Pulkkila</td></tr>
    </table></content></subsection></section></body></act></akomaNtoso>
    """.encode()
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="2004/1133",
        source_bytes=fi,
        payload_tree=lane.normalized_payload_tree(sv),
        payload_source_bytes=sv,
        payload_language=LanguageTag(value="sv"),
    )

    aliases = model.lookup_expression_row_anchor_aliases("section", "1")

    assert [(alias.operation_anchor, alias.payload_anchor) for alias in aliases] == [
        ("oulu", "uleåborg")
    ]
    assert aliases[0].match_kind == "shared_tail_signature"


def test_real_replay_uses_fi_johto_and_sv_materialized_text() -> None:
    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    try:
        try:
            lane.source_pair(store, "1995/1071")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 1995/1071 expression pair")

        result = replay_xml(
            request=ReplayXmlRequest(
                parent_id="1995/1071",
                mode="legal_pit",
                corpus=store,
                quiet=True,
                build_full_products=False,
                expression_lane=lane,
            )
        )
        text = irnode_to_text(result.materialized_state.ir)
        pair_findings = [
            finding
            for finding in result.findings
            if finding.kind in {
                "SOURCE.EXPRESSION_PAIR_BOUND",
                "SOURCE.EXPRESSION_BASE_PAIR_BOUND",
            }
        ]
        assert pair_findings
        pair_descriptions = []
        for finding in pair_findings:
            spec = get_finding_spec(finding.kind)
            assert spec is not None
            pair_descriptions.append(spec.description.casefold())
        assert all(
            "finnish" not in description and "swedish" not in description
            for description in pair_descriptions
        )
        assert "Administrativ ställning" in text
        assert "Hallinnollinen asema" not in text
    finally:
        store.close()


@pytest.mark.slow
def test_real_301_2004_sv_gap_retains_typed_renumber_without_fi_payload() -> None:
    """A missing SV act keeps FI structural migration but never FI body text."""
    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
        allow_missing_payload_source=True,
    )
    try:
        try:
            lane.source_pair(store, "2026/480")
        except ExpressionLaneSourceMissing:
            pass
        else:
            pytest.skip("the local archive has a Swedish 2026/480 expression")
        failed_ops: list[FailedOp] = []
        result = replay_xml(
            request=ReplayXmlRequest(
                parent_id="2004/301",
                mode="legal_pit",
                as_of="2026-02-01",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=lane,
            ),
            sinks=ReplayXmlSinks(failed_ops_out=failed_ops),
        )
        assert any(
            str(event.from_address) == "chapter:4/section:40/subsection:5"
            and str(event.to_address) == "chapter:4/section:40/subsection:6"
            and event.source_statute == "2026/480"
            for event in result.products.migration_events
        )
        assert any(
            finding.kind == "SOURCE.EXPRESSION_SOURCE_MISSING"
            and finding.source_statute == "2026/480"
            and finding.detail.get("code") == "SV_SOURCE_MISSING"
            for finding in result.findings
        )
        assert any(
            getattr(operation, "reason_code", "") == "FI_EXPRESSION_SV_SOURCE_MISSING"
            for operation in failed_ops
        )
        assert any(
            row.source_statute == "2026/480"
            and row.status is FiSvEffectTerminalStatus.BLOCKED_SV_SOURCE_MISSING
            for row in result.products.fi_sv_effect_terminal_account
        )
        materialized = result.products.materialized_state.ir
        section_40_subsection_5 = next(
            irnode_to_text(node)
            for address, node in _iter_nodes_with_address(materialized)
            if str(address) == "chapter:4/section:40/subsection:5"
        )
        assert "utlänningars" in section_40_subsection_5
        assert "Ulkomaalaisen" not in section_40_subsection_5
    finally:
        store.close()


def _real_sv_boundary_replay(
    parent_id: str,
    required_source_statutes: tuple[str, ...],
) -> tuple[ReplayResult, list[object]]:
    """Run one capped-production-shaped FI/SV replay for a boundary witness."""
    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
        allow_missing_payload_source=True,
    )
    try:
        for source_statute in required_source_statutes:
            try:
                lane.source_pair(store, source_statute)
            except ExpressionLaneSourceMissing:
                pytest.skip(
                    "the local archive lacks the FI/SV expression pair for "
                    f"{source_statute}"
                )
        events: list[object] = []
        result = replay_xml(
            request=ReplayXmlRequest(
                parent_id=parent_id,
                mode="legal_pit",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=lane,
            ),
            sinks=ReplayXmlSinks(mutation_events_out=events),
        )
        return result, events
    finally:
        store.close()


@pytest.mark.slow
def test_real_1960_170_sv_lane_preserves_same_parent_relabel_boundary() -> None:
    """The 1970/89 §4a relabel keeps an omission carrier in place."""
    result, events = _real_sv_boundary_replay("1960/170", ("1970/89",))

    boundary_findings = [
        finding
        for finding in result.findings
        if finding.source_statute == "1970/89"
        and finding.detail.get("op_id") == "op_1"
        and finding.kind
        in {
            "APPLY.REPLAY_UNDECLARED_TREE_TOUCH",
            "APPLY.REPLAY_APPLY_BOUNDARY_TOUCH_OUTSIDE_TARGET",
        }
    ]
    assert boundary_findings == []
    assert any(
        getattr(event, "source_statute", None) == "1970/89"
        and getattr(event, "op_id", None) == "op_1"
        and getattr(event, "outcome", None) == "applied"
        for event in events
    )


@pytest.mark.slow
def test_real_2008_521_sv_lane_accounts_scoped_section_move_source() -> None:
    """The 2015/303 chapter move declares its canonical source host."""
    result, events = _real_sv_boundary_replay("2008/521", ("2015/303",))

    boundary_findings = [
        finding
        for finding in result.findings
        if finding.source_statute == "2015/303"
        and finding.detail.get("op_id")
        in {"uncovered_replace_26", "uncovered_replace_27"}
        and finding.kind
        in {
            "APPLY.REPLAY_UNDECLARED_TREE_TOUCH",
            "APPLY.REPLAY_APPLY_BOUNDARY_TOUCH_OUTSIDE_TARGET",
        }
    ]
    assert boundary_findings == []
    expected_source_host = (
        ("hcontainer", ""),
        ("part", "4"),
        ("chapter", "25"),
    )
    for op_id in ("uncovered_replace_26", "uncovered_replace_27"):
        matching_events = [
            event
            for event in events
            if getattr(event, "source_statute", None) == "2015/303"
            and getattr(event, "op_id", None) == op_id
        ]
        assert matching_events
        assert any(
            expected_source_host in allowance.paths
            for event in matching_events
            for allowance in getattr(event, "declared_allowances", ())
        )

    # The compact Swedish ``deliv osa`` wrapper is source syntax only.  Once
    # the paired body crosses the structural waist, it must not leave section
    # siblings at the document root when FI targets are replayed.
    assert [
        child
        for child in result.state.ir.children
        if child.kind is IRNodeKind.SECTION
    ] == []
    assert [
        finding
        for finding in result.findings
        if finding.kind == "APPLY.TREE_INVARIANT_VIOLATION"
        and finding.source_statute == "2015/303"
    ] == []


def test_real_1993_1501_sv_lane_preserves_fi_reinstatement_and_missing_base_scope() -> None:
    """The paired lane keeps §160/§163 on their FI structural addresses.

    The Swedish 1993/1501 base expression omits §160, while 2002/971
    reintroduces §163 from a part-only source wrapper whose johtolause cites
    chapter 17 without naming the enclosing part.  Both facts must remain
    typed source-structure evidence; neither may become a root-level section.
    """

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            lane.source_pair(store, "1993/1501")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 1993/1501 expression pair")
        try:
            result = replay_xml(
                request=ReplayXmlRequest(
                    parent_id="1993/1501",
                    mode="legal_pit",
                    stop_before="2026/322",
                    as_of="2026-02-01",
                    corpus=store,
                    quiet=True,
                    build_full_products=True,
                    expression_lane=lane,
                )
            )
        except ExpressionLaneSourceMissing as exc:
            pytest.skip(str(exc))

        for state in (
            result.products.replay_fold_state,
            result.products.materialized_state,
        ):
            section_160 = state.find_section_path("160")
            section_163 = state.find_section_path("163")
            assert section_160 is not None and section_160[-3:] == (
                ("part", "2"),
                ("chapter", "16"),
                ("section", "160"),
            )
            assert section_163 is not None and section_163[-3:] == (
                ("part", "2"),
                ("chapter", "17"),
                ("section", "163"),
            )
    finally:
        store.close()


def test_real_1999_754_raw_shape_is_reconciled_by_fi_source_model() -> None:
    """A raw SV extra subsection is consumed by the shared FI source model."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    try:
        try:
            pair = lane.source_pair(store, "1999/754")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 1999/754 expression pair")
        assert "63" in pair.divergent_structure_section_labels
        model = AmendmentSourceModel.from_tree(
            etree.fromstring(pair.operation_bytes),
            source_ref="1999/754",
            source_bytes=pair.operation_bytes,
            payload_tree=lane.normalized_payload_tree(pair.payload_bytes),
            payload_source_bytes=pair.payload_bytes,
            payload_language=LanguageTag(value="sv"),
        )
        assert model.reconciled_expression_structure_sections(("63",)) == ("63",)
    finally:
        store.close()


def test_real_2014_432_effect_scoped_shape_is_reconciled_by_fi_source_model() -> None:
    """A sparse SV unit is reconciled against the FI effect scope only.

    The FI source retains an unmodified contextual subsection in §12 while
    the Swedish expression carries the targeted §12(2) body in one
    positional subsection.  The source model may classify that raw shape as
    reconciled because the typed effect target and payload binding agree; it
    must not turn the payload into whole-section replay authority.
    """

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            pair = lane.source_pair(store, "2014/432")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 2014/432 expression pair")
        model = AmendmentSourceModel.from_tree(
            etree.fromstring(pair.operation_bytes),
            source_ref="2014/432",
            source_bytes=pair.operation_bytes,
            payload_tree=lane.normalized_payload_tree(pair.payload_bytes),
            payload_source_bytes=pair.payload_bytes,
            payload_language=LanguageTag(value="sv"),
        )
        assert model.reconciled_expression_structure_sections(("12",)) == ("12",)

        result = replay_xml(
            request=ReplayXmlRequest(
                parent_id="2010/756",
                mode="legal_pit",
                as_of="2026-02-01",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=lane,
            )
        )
        reconciled = [
            finding
            for finding in result.findings
            if finding.kind == "SOURCE.EXPRESSION_PAIR_STRUCTURE_RECONCILED"
            and finding.source_statute == "2014/432"
        ]
        assert reconciled
        assert reconciled[0].detail["target_path"] == (("section", "12"),)
        assert (
            reconciled[0].detail["reconciliation_rule_id"]
            == "fi.expression_payload.source_structure_reconciliation.v1"
        )
        assert (
            reconciled[0].detail["reconciliation_proof_ref"]
            == "fi_sv_source_structure_reconciled"
        )

        # The 1994/1122 table is flattened in Swedish without a row anchor;
        # equal direct subsection counts after normalization do not prove
        # that table's legal structure, so it remains an explicit residual.
        try:
            table_pair = lane.source_pair(store, "1994/1122")
        except ExpressionLaneSourceMissing:
            table_pair = None
        if table_pair is not None:
            table_model = AmendmentSourceModel.from_tree(
                etree.fromstring(table_pair.operation_bytes),
                source_ref="1994/1122",
                source_bytes=table_pair.operation_bytes,
                payload_tree=lane.normalized_payload_tree(table_pair.payload_bytes),
                payload_source_bytes=table_pair.payload_bytes,
                payload_language=LanguageTag(value="sv"),
            )
            assert "47" not in table_model.reconciled_expression_structure_sections(
                ("47",)
            )

    finally:
        store.close()


def test_real_fi_sv_replay_exports_complete_section_before_heading_noop() -> None:
    """A complete 2016/72 section replace owns its explicit heading member.

    The Finnish johtolause carries both ``12 §`` and its heading facet while
    the Swedish body supplies the replacement section.  The heading operation
    is an apply-owned ``NO_APPLY_PASS`` after the complete section write; the
    timeline must retain one source-complete section version and materialize
    the Swedish heading rather than falling back to the base version.
    """

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(
        Farchive(str(archive_path), readonly=True),
        cache_only=True,
    )
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            lane.source_pair(store, "2006/1272")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 2006/1272 pair")

        pathologies = []
        result = replay_xml(
            request=ReplayXmlRequest(
                parent_id="2006/1272",
                mode="legal_pit",
                as_of="2026-08-10",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=lane,
            ),
            sinks=ReplayXmlSinks(source_pathologies_out=pathologies),
        )
        address = LegalAddress(
            path=(("part", "2"), ("chapter", "3"), ("section", "12"))
        )
        timelines = result.timelines
        assert timelines is not None
        timeline = timelines.get(address)
        assert timeline is not None
        replacement_versions = [
            version
            for version in timeline.versions
            if version.effective == "2016-01-29"
            and version.source is not None
            and version.source.statute_id == "2016/72"
        ]
        assert len(replacement_versions) == 1
        content = replacement_versions[0].content
        assert content is not None
        assert content.children[1].text == (
            "Rätt till partiell förtida ålderspension"
        )
        assert not [
            pathology
            for pathology in pathologies
            if pathology.source_statute == "2016/72"
            and pathology.target_label == "chapter:3/section:12"
        ]
        section = result.materialized_state.find_section("12", "3", "2")
        assert section is not None
        assert section.children[1].text == (
            "Rätt till partiell förtida ålderspension"
        )
    finally:
        store.close()


def test_real_fi_sv_replay_materializes_expression_child_rows() -> None:
    """A paired SV body must survive exact child timeline export.

    2025/572 changes several child units of chapters 3 and 18 in the
    2011/587 parent.  The payload parser keeps a source-order label on some
    unnumbered Swedish paragraphs as witness-only metadata.  That witness
    must not make the exact child rows look semantically unproved: otherwise
    the replay fold contains the new body while PIT materialization silently
    falls back to the old base child.
    """

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(
        Farchive(str(archive_path), readonly=True),
        cache_only=True,
    )
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            lane.source_pair(store, "2011/587")
            lane.source_pair(store, "2025/572")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 2011/587 expression pair")

        pathologies = []
        result = replay_xml(
            request=ReplayXmlRequest(
                parent_id="2011/587",
                mode="official_consolidation",
                as_of="2026-01-01",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=lane,
            ),
            sinks=ReplayXmlSinks(source_pathologies_out=pathologies),
        )

        section_3_2 = result.materialized_state.find_section("2", "3")
        section_3_3 = result.materialized_state.find_section("3", "3")
        assert section_3_2 is not None
        assert section_3_3 is not None
        assert "Tillstånds- och tillsynsverket" in irnode_to_text(section_3_2)
        assert "Tillstånds- och tillsynsverket" in irnode_to_text(section_3_3)

        timelines = result.timelines
        assert timelines is not None
        for path in (
            (("chapter", "3"), ("section", "2"), ("subsection", "1")),
            (("chapter", "3"), ("section", "3"), ("subsection", "1")),
            (("chapter", "18"), ("section", "1"), ("subsection", "1")),
        ):
            timeline = timelines.get(LegalAddress(path=path))
            assert timeline is not None
            assert any(
                version.effective == "2026-01-01"
                and version.source is not None
                and version.source.statute_id == "2025/572"
                and version.content is not None
                for version in timeline.versions
            )

        assert not any(
            pathology.code == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
            and pathology.source_statute == "2025/572"
            and pathology.target_label.startswith("chapter:3/")
            for pathology in pathologies
        )
    finally:
        store.close()


def test_real_fi_sv_replay_preserves_source_owned_subsection_ordinals() -> None:
    """Visible ordinals in an SV body are not native-FI cleanup residue.

    The Swedish expression for 1997/671 §218a stores ``1.`` and ``2.`` in
    otherwise positional subsection bodies.  The expression-payload witness
    keeps those markers through replay, so the body text remains source-faithful
    while the positional labels stay evidence rather than legal identity.
    """

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(
        Farchive(str(archive_path), readonly=True),
        cache_only=True,
    )
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            lane.source_pair(store, "1992/1256")
            lane.source_pair(store, "1997/671")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the 1992/1256 FI/SV expression pair")

        result = replay_xml(
            request=ReplayXmlRequest(
                parent_id="1992/1256",
                mode="official_consolidation",
                as_of="2018-06-27",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=lane,
            )
        )

        section = result.materialized_state.find_section("218a", "13")
        assert section is not None
        subsections = [
            child for child in section.children if child.kind is IRNodeKind.SUBSECTION
        ]
        assert [child.label for child in subsections] == ["1", "2"]
        text = irnode_to_text(section)
        assert "1. En påhängsvagn skall kunna vända" in text
        assert "2. På tillverkarens begäran kan kraven" in text
        assert any(
            finding.kind == "BASE_FORMULA_CONTINUATION_SUBSECTION_FOLD"
            and finding.source_statute == "1997/671"
            for finding in result.findings
        )
    finally:
        store.close()


def test_real_fi_sv_replay_updates_subsection_markers_after_jolloin_renumber() -> None:
    """A typed FI subsection migration carries the Swedish printed marker."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(
        Farchive(str(archive_path), readonly=True),
        cache_only=True,
    )
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            lane.source_pair(store, "1992/1256")
            lane.source_pair(store, "1993/530")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the 1992/1256 FI/SV expression pair")

        result = replay_xml(
            request=ReplayXmlRequest(
                parent_id="1992/1256",
                mode="legal_pit",
                as_of="2018-06-27",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=lane,
            )
        )

        section = result.materialized_state.find_section("278")
        assert section is not None
        subsections = [
            child
            for child in section.children
            if child.kind is IRNodeKind.SUBSECTION
        ]
        assert [child.label for child in subsections] == [str(index) for index in range(1, 12)]
        assert irnode_to_text(subsections[7]).startswith(
            "8. Annan än i 133, 152 eller 202 §§"
        )
        assert irnode_to_text(subsections[8]).startswith("9. En släpvagn till bil")
        assert irnode_to_text(subsections[10]).startswith("11. En släpanordning")
    finally:
        store.close()


def test_real_fi_sv_replay_orders_conditional_commencement_before_later_amendment() -> None:
    """The FI date parser must preserve the source-declared insertion family.

    1994/773's ordinary commencement is 1995-01-01; its later paragraph only
    delays selected repeals.  If the ordinary date is mistaken for the later
    date, the Swedish expression lane sees an occupied target and publishes a
    replacement instead of the source's section insertion.
    """

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(
        Farchive(str(archive_path), readonly=True),
        cache_only=True,
    )
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    operations: list[LegalOperation] = []
    try:
        try:
            lane.source_pair(store, "1992/1256")
            lane.source_pair(store, "1994/773")
            lane.source_pair(store, "1995/849")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the 1992/1256 FI/SV expression pair")

        replay_xml(
            request=ReplayXmlRequest(
                parent_id="1992/1256",
                mode="legal_pit",
                as_of="2026-08-14",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=lane,
            ),
            sinks=ReplayXmlSinks(lo_ops_out=operations),
        )

        inserted_targets = {
            str(operation.target)
            for operation in operations
            if getattr(getattr(operation, "source", None), "statute_id", "")
            == "1994/773"
            and str(getattr(operation, "target", ""))
            in {
                "chapter:5/section:32a",
                "chapter:6/section:53a",
                "chapter:8/section:152a",
            }
            and operation.action is StructuralAction.INSERT
        }
        assert inserted_targets == {
            "chapter:5/section:32a",
            "chapter:6/section:53a",
            "chapter:8/section:152a",
        }
    finally:
        store.close()


def test_real_fi_sv_replay_preserves_lettered_subsection_insert_target() -> None:
    """1994/773 §99 keeps the FI ``1 a`` target in the SV-body timeline."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(
        Farchive(str(archive_path), readonly=True),
        cache_only=True,
    )
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    failed_ops: list[FailedOp] = []
    try:
        try:
            lane.source_pair(store, "1992/1256")
            lane.source_pair(store, "1994/773")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the 1992/1256 FI/SV expression pair")

        result = replay_xml(
            request=ReplayXmlRequest(
                parent_id="1992/1256",
                mode="legal_pit",
                as_of="2026-08-14",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=lane,
            ),
            sinks=ReplayXmlSinks(failed_ops_out=failed_ops),
        )

        section = result.materialized_state.find_section("99", "6")
        assert section is not None
        assert [
            child.label
            for child in section.children
            if child.kind is IRNodeKind.SUBSECTION
        ] == ["1", "1a", "2"]
        assert any(
            str(address) == "chapter:6/section:99/subsection:1a"
            for address in (result.timelines or {})
        )
        assert not any(
            failure.target_section == "99"
            and failure.target_subsection == "1a"
            for failure in failed_ops
        )
        assert not any(
            failure.target_statute_id == "1994/773"
            and failure.target_section == "25"
            and failure.target_subsection == "3a"
            for failure in failed_ops
        )
        assert not any(
            finding.kind == "ELAB.SOURCE_PATHOLOGY"
            and finding.source_statute == "1994/773"
            and finding.detail.get("reason_code") == "exact_semantic_projection_attrs_unproved"
            and finding.detail.get("target_path")
            == (("chapter", "6"), ("section", "99"), ("subsection", "1a"))
            for finding in result.findings
        )
    finally:
        store.close()


def test_real_fi_sv_replay_exports_whole_section_expression_timeline() -> None:
    """A proved whole-section SV projection receives timeline authority."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(
        Farchive(str(archive_path), readonly=True),
        cache_only=True,
    )
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    pathologies = []
    try:
        try:
            lane.source_pair(store, "1992/1256")
            lane.source_pair(store, "1997/671")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the 1992/1256 FI/SV expression pair")

        result = replay_xml(
            request=ReplayXmlRequest(
                parent_id="1992/1256",
                mode="official_consolidation",
                as_of="2018-06-27",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=lane,
            ),
            sinks=ReplayXmlSinks(source_pathologies_out=pathologies),
        )

        timeline = result.products.timelines.get(
            LegalAddress(path=(("chapter", "4"), ("section", "24a")))
        ) if result.products.timelines is not None else None
        assert timeline is not None
        assert any(
            version.source is not None
            and version.source.statute_id == "1997/671"
            and version.content is not None
            for version in timeline.versions
        )
        assert not any(
            pathology.code == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
            and pathology.source_statute == "1997/671"
            and pathology.target_label == "chapter:4/section:24a"
            for pathology in pathologies
        )
        # 1995/849 §32a(2) is an exact Swedish subsection replace whose
        # canonical payload is already present.  The apply receipt is a
        # typed no-write, not an unresolved timeline-export failure.
        assert not any(
            pathology.code == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
            and pathology.source_statute == "1995/849"
            and pathology.target_label
            == "chapter:5/section:32a/subsection:2"
            and pathology.detail.get("op_id") == "op_2"
            for pathology in pathologies
        )
        assert any(
            finding.kind == "ELAB.PAIRED_EXPRESSION_SPARSE_RECOVERY"
            and finding.source_statute == "1995/849"
            for finding in result.findings
        )
        assert not any(
            finding.kind == "ELAB.REJECTED_OPERATION"
            and finding.source_statute == "1995/849"
            and finding.detail.get("reason_code")
            == "UNSUPPORTED_PAYLOAD_DESTRUCTIVE_SHAPE_LOSS_RISK"
            for finding in result.findings
        )
        # Lettered FI/SV item runs are not the embedded-numeric recognizer's
        # family.  They must decline to that recognizer rather than manufacture
        # a paired-structure blocker for 1996/965.
        assert not any(
            finding.kind == "ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_REQUIRED"
            and finding.source_statute == "1996/965"
            for finding in result.findings
        )
    finally:
        store.close()


def test_real_fi_sv_replay_accounts_exact_heading_noop() -> None:
    """A Swedish body heading no-op is owned by the FI structural address."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(
        Farchive(str(archive_path), readonly=True),
        cache_only=True,
    )
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    pathologies = []
    try:
        try:
            lane.source_pair(store, "1995/370")
            lane.source_pair(store, "2010/1138")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the 1995/370 FI/SV expression pair")

        replay_xml(
            request=ReplayXmlRequest(
                parent_id="1995/370",
                mode="legal_pit",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=lane,
            ),
            sinks=ReplayXmlSinks(source_pathologies_out=pathologies),
        )

        assert not any(
            pathology.code == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
            and pathology.source_statute == "2010/1138"
            and pathology.target_label == "chapter:5/section:18/heading:"
            and pathology.detail.get("op_id") == "op_38"
            for pathology in pathologies
        )
    finally:
        store.close()


def test_real_fi_sv_replay_accounts_sparse_merges_and_jolloin_scope() -> None:
    """Sparse merges and FI ``jolloin`` scope use typed FI structure."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(
        Farchive(str(archive_path), readonly=True),
        cache_only=True,
    )
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    pathologies = []
    sparse_sources = {"2014/877", "2016/861", "2019/1403", "2024/1118"}
    try:
        try:
            lane.source_pair(store, "1995/370")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the 1995/370 FI/SV expression pair")

        replay_xml(
            request=ReplayXmlRequest(
                parent_id="1995/370",
                mode="legal_pit",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=lane,
            ),
            sinks=ReplayXmlSinks(source_pathologies_out=pathologies),
        )

        assert not any(
            pathology.code == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
            and pathology.source_statute in sparse_sources
            and pathology.detail.get("op_id") == "op_0"
            for pathology in pathologies
        )
        assert not any(
            pathology.code == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
            and pathology.source_statute == "2010/1138"
            and pathology.detail.get("op_id") == "op_0"
            for pathology in pathologies
        )
        assert not any(
            pathology.code == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
            and pathology.source_statute == "2004/543"
            and pathology.detail.get("op_id") == "op_9"
            and pathology.detail.get("reason_code")
            == "source_complete_chapter_omission_child_account_mismatch"
            for pathology in pathologies
        )
    finally:
        store.close()


def test_real_fi_sv_replay_uses_fi_structure_for_flat_sv_item_run() -> None:
    """FI subsection structure owns a flattened Swedish body realization.

    ``1997/671`` §221 replaces FI subsection 3 with Swedish intro/item text.
    The paired base expressions carry FI-owned subsection slots 1–6; the
    Swedish body does not provide prose for the tail slots 4–6, so the source
    seam retains those identities as empty, number-only shells rather than
    silently deleting FI structure.
    """

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(
        Farchive(str(archive_path), readonly=True),
        cache_only=True,
    )
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            lane.source_pair(store, "1992/1256")
            lane.source_pair(store, "1997/671")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the 1992/1256 FI/SV expression pair")

        legal_operations = []
        result = replay_xml(
            request=ReplayXmlRequest(
                parent_id="1992/1256",
                mode="official_consolidation",
                as_of="2018-06-27",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=lane,
            ),
            sinks=ReplayXmlSinks(lo_ops_out=legal_operations),
        )

        section = result.materialized_state.find_section("221", "13")
        assert section is not None
        subsections = [
            child for child in section.children if child.kind is IRNodeKind.SUBSECTION
        ]
        assert [subsection.label for subsection in subsections] == [
            "1",
            "2",
            "3",
            "4",
            "5",
            "6",
        ]
        subsection_three = next(
            subsection for subsection in subsections if subsection.label == "3"
        )
        assert irnode_to_text(subsection_three).startswith(
            "3. Särskilt sidoskydd krävs inte"
        )
        assert all(
            marker in irnode_to_text(subsection_three)
            for marker in ("a)", "b)", "c)", "d)")
        )
        assert "Erityisiä sivusuojia" not in irnode_to_text(subsection_three)
        assert all(
            not subsection.children and not subsection.text
            for subsection in subsections[3:]
        )
        assert any(
            finding.kind == "ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION"
            and finding.source_statute == "1997/671"
            and finding.detail.get("projection_status") == "proved"
            for finding in result.findings
        )
        published_roots = (
            result.products.replay_fold_state.ir,
            result.products.materialized_state.ir,
        )
        assert all(
            "lawvm_expression_payload_projection" not in node.attrs
            for root in published_roots
            for node in _iter_ir_nodes(root)
        )
        assert result.products.timelines is not None
        assert all(
            "lawvm_expression_payload_projection" not in node.attrs
            for timeline in result.products.timelines.values()
            for version in timeline.versions
            if version.content is not None
            for node in _iter_ir_nodes(version.content)
        )
        projected_operation = next(
            operation
            for operation in legal_operations
            if operation.source is not None
            and operation.source.statute_id == "1997/671"
            and str(operation.target).endswith("section:221/subsection:3")
        )
        assert (
            "fi.timeline.expression_payload_projection_marker_strip.v1"
            in projected_operation.provenance_tags
        )
    finally:
        store.close()


def test_real_fi_sv_root_payload_scope_reaches_replay_without_rejection() -> None:
    """A root-level SV section leaf is consumed at its proved FI chapter.

    Amendment 1998/703 carries sections 35c, 103a, 103b, and 104b at the
    Swedish body root even though the Finnish johtolause targets chapters 5/6.
    The source-binding proof must therefore survive scope recovery and the
    production constraint path; a direct source-model lookup alone is not
    enough to guard this seam.
    """

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(
        Farchive(str(archive_path), readonly=True),
        cache_only=True,
    )
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            lane.source_pair(store, "1998/703")
            lane.source_pair(store, "1992/1256")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the 1992/1256 FI/SV expression pair")

        result = replay_xml(
            request=ReplayXmlRequest(
                parent_id="1992/1256",
                mode="official_consolidation",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=lane,
            )
        )
        target_sections = {"35c", "103a", "103b", "104b"}
        rejected = [
            finding
            for finding in result.findings
            if finding.kind == "ELAB.STRICT_REJECTED_OPERATION"
            and finding.source_statute == "1998/703"
            and str(finding.detail.get("target_section", "")) in target_sections
        ]
        assert rejected == []
        reconciled = [
            finding
            for finding in result.findings
            if finding.kind == "ELAB.SOURCE_PATHOLOGY"
            and finding.source_statute == "1998/703"
            and finding.detail.get(
                "code"
            ) == "fi.payload_binding.unscoped_scope_reconciled.v1"
        ]
        assert len(reconciled) >= 4
    finally:
        store.close()


def test_real_fi_sv_complete_section_payload_replaces_old_expression_shape() -> None:
    """A complete SV section payload must not inherit the prior FI/SV shape.

    2018/1159 replaces section 3 of the 2005/654 parent.  Its Swedish source
    expresses the first list unit as an intro-only subsection and the remaining
    units as separate subsections.  The typed completeness witness means that
    shape is the whole replacement; the sparse/intro merge lane must not graft
    the earlier section's first subsection back into it.
    """

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(
        Farchive(str(archive_path), readonly=True),
        cache_only=True,
    )
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            lane.source_pair(store, "2013/223")
            lane.source_pair(store, "2018/1159")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 2005/654 expression pairs")

        pathologies = []
        result = replay_xml(
            request=ReplayXmlRequest(
                parent_id="2005/654",
                mode="official_consolidation",
                as_of="2026-08-10",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=lane,
            ),
            sinks=ReplayXmlSinks(source_pathologies_out=pathologies),
        )

        section = result.materialized_state.find_section("3")
        assert section is not None
        section_text = irnode_to_text(section)
        assert "Gränsbevakningsdräkten omfattar följande helheter" in section_text
        assert "blus, dam- och herrmodell" in section_text
        assert "vit skjortblus" not in section_text

        timelines = result.timelines
        assert timelines is not None
        timeline = timelines.get(LegalAddress(path=(("section", "3"),)))
        assert timeline is not None
        replacement_versions = [
            version
            for version in timeline.versions
            if version.effective == "2019-01-01"
            and version.source is not None
            and version.source.statute_id == "2018/1159"
        ]
        assert len(replacement_versions) == 1
        assert replacement_versions[0].content is not None
        assert "blus, dam- och herrmodell" in irnode_to_text(
            replacement_versions[0].content
        )
        assert not any(
            pathology.code == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
            and pathology.source_statute in {"2013/223", "2018/1159"}
            and pathology.target_label == "section:3"
            and pathology.detail.get("reason_code")
            == "landed_exact_payload_not_canonical_source"
            for pathology in pathologies
        )
    finally:
        store.close()


def test_real_fi_sv_mixed_explicit_targets_export_canonical_effects() -> None:
    """Mixed FI targets must retain Swedish body writes in timeline export.

    2020/937 has one Finnish johtolause coordinating a descendant target with
    four bare section targets.  The supplement owns those target claims and
    the paired Swedish payload owns their text.  Once scope enrichment proves
    each chapter, all four writes must cross the canonical operation waist;
    otherwise PIT materialization can hide the active Swedish descendants and
    emit ``landed_exact_canonical_operation_missing`` residuals.
    """

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(
        Farchive(str(archive_path), readonly=True),
        cache_only=True,
    )
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            lane.source_pair(store, "2007/174")
            lane.source_pair(store, "2020/937")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the 2007/174 FI/SV expression pair")

        pathologies = []
        result = replay_xml(
            request=ReplayXmlRequest(
                parent_id="2007/174",
                mode="legal_pit",
                as_of="2026-08-10",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=lane,
            ),
            sinks=ReplayXmlSinks(source_pathologies_out=pathologies),
        )

        target_addresses = {
            LegalAddress(path=(("chapter", "2"), ("section", "17"))),
            LegalAddress(path=(("chapter", "2"), ("section", "19"))),
            LegalAddress(path=(("chapter", "3"), ("section", "21"))),
            LegalAddress(path=(("chapter", "3"), ("section", "27"))),
        }
        effect_targets = {
            effect.target_address
            for effect in result.products.source_effects
            if effect.source_instrument.instrument_id == "2020/937"
        }
        assert target_addresses <= effect_targets

        timelines = result.timelines
        assert timelines is not None
        for address in target_addresses:
            timeline = timelines.get(address)
            assert timeline is not None
            assert any(
                # 2020/937 was issued on 2020-11-25, but its typed
                # commencement witness is 2021-01-01.
                version.effective == "2021-01-01"
                and version.source is not None
                and version.source.statute_id == "2020/937"
                and version.content is not None
                for version in timeline.versions
            )

        assert not any(
            pathology.code == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
            and pathology.source_statute == "2020/937"
            and pathology.detail.get("reason_code")
            == "landed_exact_canonical_operation_missing"
            and pathology.target_label
            in {
                "chapter:2/section:17",
                "chapter:2/section:19",
                "chapter:3/section:21",
                "chapter:3/section:27",
            }
            for pathology in pathologies
        )
    finally:
        store.close()


def test_real_fi_sv_payload_free_chapter_replace_recovers_exact_children() -> None:
    """A payload-free FI chapter shell must not suppress Swedish child recovery.

    The FI johtolause for 2007/1417 names chapters 16 and 17 as whole-chapter
    replacements, but the canonical chapter operations carry no payload.  The
    paired Swedish source still owns exact section bodies; same-label section
    operations in other chapters must not make those children PEG-owned.
    """

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(
        Farchive(str(archive_path), readonly=True),
        cache_only=True,
    )
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            lane.source_pair(store, "2001/1488")
            lane.source_pair(store, "2007/1417")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the 2001/1488 FI/SV pair")

        result = replay_xml(
            request=ReplayXmlRequest(
                parent_id="2001/1488",
                mode="official_consolidation",
                as_of="2026-08-12",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=lane,
            ),
            sinks=ReplayXmlSinks(),
        )

        source_bytes = store.read_source_expression(
            LegalExpressionRef(
                work=finland_sid_to_work_ref("2007/1417"),
                language=LanguageTag(value="sv"),
            )
        )
        assert source_bytes is not None
        source_model = AmendmentSourceModel.from_tree(
            etree.fromstring(source_bytes),
            source_ref="2007/1417",
        )
        for chapter in ("16", "17"):
            for section in ("1", "2", "3", "5", "6", "15"):
                source_payload = source_model.lookup_payload_ir(
                    "section",
                    section,
                    target_chapter=chapter,
                ).payload_ir
                live_section = result.materialized_state.find_section(section, chapter)
                assert source_payload is not None
                assert live_section is not None
                assert irnode_to_text(live_section) == irnode_to_text(source_payload)
    finally:
        store.close()


def test_real_fi_sv_replay_exports_fragmentary_section_shells() -> None:
    """FI 2023/216 shell writes remain export-authorized with an SV body.

    The section root is intentionally fragmentary: the FI operation payload
    owns the changed leading subsection and the apply fold preserves an
    unstated live tail.  The exporter must retain that typed proof and account
    the paired heading member instead of dropping the section from the FI
    timeline.
    """

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(
        Farchive(str(archive_path), readonly=True),
        cache_only=True,
    )
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    try:
        try:
            lane.source_pair(store, "2023/216")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 2023/216 pair")

        pathologies = []
        result = replay_xml(
            request=ReplayXmlRequest(
                parent_id="2004/301",
                mode="legal_pit",
                stop_before="2026/480",
                as_of="2026-02-01",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=lane,
            ),
            sinks=ReplayXmlSinks(source_pathologies_out=pathologies),
        )
        timelines = result.timelines
        assert timelines is not None
        # Tip corpus: 70/76 export clean fragmentary shells under the FI/SV
        # lane. 71 still materializes a 2023/216 row but carries
        # FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED
        # (landed_exact_member_write_proof_missing). 79 is mentioned by the
        # amendment but withheld entirely under the same family.
        for section_label in ("70", "76"):
            address = LegalAddress(
                path=(("chapter", "5"), ("section", section_label))
            )
            timeline = timelines.get(address)
            assert timeline is not None
            versions = [
                version
                for version in timeline.versions
                if version.effective == "2023-02-23"
                and version.source is not None
                and version.source.statute_id == "2023/216"
            ]
            assert len(versions) == 1
            assert versions[0].content is not None

        section_71 = LegalAddress(path=(("chapter", "5"), ("section", "71")))
        timeline_71 = timelines.get(section_71)
        assert timeline_71 is not None
        versions_71 = [
            version
            for version in timeline_71.versions
            if version.effective == "2023-02-23"
            and version.source is not None
            and version.source.statute_id == "2023/216"
        ]
        assert len(versions_71) == 1
        assert versions_71[0].content is not None
        assert any(
            pathology.source_statute == "2023/216"
            and pathology.code == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
            and pathology.target_label == "chapter:5/section:71"
            and pathology.detail.get("reason_code")
            == "landed_exact_member_write_proof_missing"
            for pathology in pathologies
        )

        section_79 = LegalAddress(path=(("chapter", "5"), ("section", "79")))
        timeline_79 = timelines.get(section_79)
        assert timeline_79 is not None
        assert not [
            version
            for version in timeline_79.versions
            if version.effective == "2023-02-23"
            and version.source is not None
            and version.source.statute_id == "2023/216"
        ]
        assert any(
            pathology.source_statute == "2023/216"
            and pathology.code == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
            and pathology.target_label == "chapter:5/section:79"
            for pathology in pathologies
        )

        # The source expressions above are chapter-5-shaped, but the
        # canonical replay target is chapter 12 in the base statute.  Keep
        # that source-to-legal-state distinction pinned at the real replay
        # seam rather than teaching the source lookup to guess a chapter.
        section_186 = timelines[
            LegalAddress(path=(("chapter", "12"), ("section", "186")))
        ]
        version_186 = next(
            version
            for version in section_186.versions
            if version.effective == "2023-02-23"
            and version.source is not None
            and version.source.statute_id == "2023/216"
        )
        assert version_186.content is not None
        assert "Straffansvaret för en arbetsgivare" in irnode_to_text(
            version_186.content
        )

        section_76 = timelines[
            LegalAddress(path=(("chapter", "5"), ("section", "76")))
        ]
        version_76 = next(
            version
            for version in section_76.versions
            if version.effective == "2023-02-23"
            and version.source is not None
            and version.source.statute_id == "2023/216"
        )
        assert version_76.content is not None
        assert "arbetsgivaren är ekonomiskt solvent" in irnode_to_text(
            version_76.content
        )
        assert not [
            pathology
            for pathology in pathologies
            if pathology.source_statute == "2023/216"
            and pathology.detail.get("reason_code")
            in {
                "landed_exact_payload_not_canonical_source",
                "landed_exact_member_write_proof_missing",
            }
            and pathology.target_label in {
                "chapter:5/section:70",
                "chapter:5/section:76",
            }
        ]
    finally:
        store.close()


def test_real_fi_sv_replay_exports_tombstone_tail_section_shell() -> None:
    """2009/1686's 2019/169 section-52 shell is tip-withheld under export authority.

    Tip corpus no longer admits a 2019-12-21 / 2019/169 timeline row for
    chapter:6/section:52; the lane emits FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED
    with landed_exact_payload_not_canonical_source. Pin that residual rather
    than treating silence as a successful tombstone export.
    """

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")
    store = TransparentCorpusStore(
        Farchive(str(archive_path), readonly=True),
        cache_only=True,
    )
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            lane.source_pair(store, "2019/169")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 2019/169 pair")
        pathologies: list[SourcePathology] = []
        result = replay_xml(
            request=ReplayXmlRequest(
                parent_id="2009/1686",
                mode="official_consolidation",
                as_of="2026-08-14",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=lane,
            ),
            sinks=ReplayXmlSinks(source_pathologies_out=pathologies),
        )
        timeline = (result.timelines or {}).get(
            LegalAddress(path=(("chapter", "6"), ("section", "52")))
        )
        assert timeline is not None
        versions = [
            version
            for version in timeline.versions
            if version.effective == "2019-12-21"
            and version.source is not None
            and version.source.statute_id == "2019/169"
        ]
        assert versions == []
        assert any(
            getattr(pathology, "source_statute", "") == "2019/169"
            and pathology.code == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
            and getattr(pathology, "detail", {}).get("reason_code")
            == "landed_exact_payload_not_canonical_source"
            and getattr(pathology, "target_label", "") == "chapter:6/section:52"
            for pathology in pathologies
        )
    finally:
        store.close()


def test_real_fi_sv_replay_exports_carried_heading_complete_section() -> None:
    """A Swedish complete section body retains its pre-existing heading.

    1999/1326's Swedish section-9 body omits the heading facet while the
    Finnish johtolause names the heading.  Apply preserves the live heading;
    the timeline row must admit that result only through the typed
    before/after carry proof, not by comparing the raw clause text.
    """

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(
        Farchive(str(archive_path), readonly=True),
        cache_only=True,
    )
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    try:
        try:
            lane.source_pair(store, "1999/1326")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 1999/1326 pair")

        pathologies = []
        result = replay_xml(
            request=ReplayXmlRequest(
                parent_id="1994/1293",
                mode="legal_pit",
                as_of="2026-08-10",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=lane,
            ),
            sinks=ReplayXmlSinks(source_pathologies_out=pathologies),
        )
        address = LegalAddress(path=(("section", "9"),))
        timelines = result.timelines
        assert timelines is not None
        timeline = timelines.get(address)
        assert timeline is not None
        replacement_versions = [
            version
            for version in timeline.versions
            if version.effective == "1999-12-30"
            and version.source is not None
            and version.source.statute_id == "1999/1326"
        ]
        assert len(replacement_versions) == 1
        content = replacement_versions[0].content
        assert content is not None
        assert content.children[1].text == (
            "Överlåtelse av gårdsbruksenhet till en förvärvare"
        )
        assert "Upphörandet med jordbruksproduktionen" in irnode_to_text(content)
        assert not [
            pathology
            for pathology in pathologies
            if pathology.detail.get("op_id") == "op_8"
            and pathology.detail.get("amendment_id") == "1999/1326"
            and pathology.detail.get("reason_code")
            == "landed_exact_payload_not_canonical_source"
        ]
        section = result.materialized_state.find_section("9", None, None)
        assert section is not None
        assert "Upphörandet med jordbruksproduktionen" in irnode_to_text(section)
    finally:
        store.close()


def test_real_fi_sv_replay_keeps_paired_johd_payload_facet() -> None:
    """A Swedish paired payload must realize its typed johtolause intro op.

    2004/1317 carries a Finnish ``5 mom johd`` operation alongside a sparse
    item operation for 4 luku 22 §.  The Swedish source body owns the exact
    intro text; treating that facet as a language-variant shadow leaves the
    stale singular base wording in the replay.
    """
    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    try:
        try:
            lane.source_pair(store, "2004/1317")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 2004/1317 expression pair")

        replay = replay_xml(
            request=ReplayXmlRequest(
                parent_id="2000/1259",
                mode="official_consolidation",
                as_of="2026-08-10",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=lane,
            )
        )
        section = replay.materialized_state.find_section("22", "4")
        assert section is not None
        subsection = next(
            child
            for child in section.children
            if child.kind is IRNodeKind.SUBSECTION and child.label == "5"
        )
        intro = next(child for child in subsection.children if child.kind is IRNodeKind.INTRO)
        assert irnode_to_text(intro) == (
            "Upplysningar som avses i 1 mom. behöver inte lämnas, om"
        )
        assert not any(
            finding.kind == "ELAB.STRICT_REJECTED_OPERATION"
            and finding.source_statute == "2004/1317"
            and "4 luku 22 § johd" in str(finding.detail.get("description", ""))
            for finding in replay.findings
        )
    finally:
        store.close()


def test_real_replay_records_base_structure_witness_for_sv_2006_1052() -> None:
    """The missing Swedish section-2 unit stays an owned source residual."""

    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    try:
        try:
            pair = lane.source_pair(store, "2006/1052")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 2006/1052 expression pair")
        assert pair.divergent_structure_section_labels == ("2",)

        result = replay_xml(
            request=ReplayXmlRequest(
                parent_id="2006/1052",
                mode="legal_pit",
                quiet=True,
                build_full_products=False,
                expression_lane=lane,
            )
        )
        witnesses = [
            finding
            for finding in result.findings
            if finding.kind == "SOURCE.EXPRESSION_BASE_STRUCTURE_DIVERGENCE"
        ]
        assert any(
            finding.detail.get("target_path") == (("section", "2"),)
            for finding in witnesses
        )
    finally:
        store.close()


def test_real_fi_sv_replay_bridges_compound_named_row_pair() -> None:
    """The FI leading clause and SV body share the structural row seam.

    The 2001/1172 amendment says ``tornion`` in Finnish, while the paired
    Swedish payload publishes the replacement row as ``kemi-torneå``.  The
    bridge must come from the exact paired compound payload row and the unique
    live table tail; it must not be a language-specific address lookup.
    """
    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    try:
        try:
            lane.source_pair(store, "1993/821")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 1993/821 expression pair")

        compiled_ops = []
        failed_ops = []
        replay = replay_xml(
            request=ReplayXmlRequest(
                parent_id="1993/821",
                mode="legal_pit",
                stop_before="2002/01",
                corpus=store,
                quiet=True,
                build_full_products=False,
                expression_lane=lane,
            ),
            sinks=ReplayXmlSinks(
                compiled_ops_out=compiled_ops,
                failed_ops_out=failed_ops,
            ),
        )

        amendment_ops = [
            op for op in compiled_ops if op.get("source_statute") == "2001/1172"
        ]
        assert {op.get("action") for op in amendment_ops} == {"replace", "repeal"}
        assert {op.get("target_item") for op in amendment_ops} == {"25", "58"}
        assert not [
            failed
            for failed in failed_ops
            if "2001/1172" in str(getattr(failed, "amendment_id", ""))
        ]
        assert any(
            finding.kind == "ELAB.NAMED_ROW_COMPOUND_EXPRESSION_BRIDGE"
            and finding.source_statute == "2001/1172"
            for finding in replay.findings
        )
    finally:
        store.close()


def test_real_fi_sv_replay_keeps_unresolved_named_row_as_typed_receipt() -> None:
    """An unproved FI/SV row name cannot widen into a section replacement.

    In 2000/1040 the Finnish johtolause names ``Iisalmen`` while the paired
    Swedish body publishes ``Idensalmi``.  The structural seam has no typed
    cross-language alias for that pair, so the named-row operation must remain
    rejected evidence and the Swedish table must stay intact.
    """
    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    try:
        try:
            lane.source_pair(store, "2000/1040")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 2000/1040 expression pair")

        compiled_ops = []
        replay = replay_xml(
            request=ReplayXmlRequest(
                parent_id="1993/821",
                mode="official_consolidation",
                corpus=store,
                quiet=True,
                build_full_products=False,
                expression_lane=lane,
            ),
            sinks=ReplayXmlSinks(compiled_ops_out=compiled_ops),
        )

        assert not [
            op for op in compiled_ops if op.get("source_statute") == "2000/1040"
        ]
        row_receipts = [
            finding
            for finding in replay.findings
            if finding.source_statute == "2000/1040"
            and finding.detail.get("amendment_id") == "2000/1040"
            and finding.detail.get("reason_code") == "UNRESOLVED_NAMED_ROW_REPLACE"
        ]
        assert {finding.kind for finding in row_receipts} >= {
            "ELAB.REJECTED_OPERATION",
            "ELAB.STRICT_REJECTED_OPERATION",
        }
        assert {finding.role for finding in row_receipts} >= {
            "observation",
            "obligation",
        }

        section_one = next(
            node
            for node in replay.materialized_state.ir.children
            if node.kind is IRNodeKind.SECTION and node.label == "1"
        )
        section_text = irnode_to_text(section_one)
        assert "Idensalmi" in section_text
        assert "Alavus" in section_text
        assert len(section_text) > 2000
    finally:
        store.close()


def test_real_fi_sv_replay_bridges_coordinated_translated_named_rows() -> None:
    """The FI row names ``Kauhava/Oulu`` bind to the SV payload rows."""
    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    try:
        try:
            lane.source_pair(store, "2004/1133")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 2004/1133 expression pair")

        compiled_ops = []
        failed_ops = []
        replay = replay_xml(
            request=ReplayXmlRequest(
                parent_id="1993/821",
                mode="legal_pit",
                stop_before="2005/01",
                corpus=store,
                quiet=True,
                build_full_products=False,
                expression_lane=lane,
            ),
            sinks=ReplayXmlSinks(
                compiled_ops_out=compiled_ops,
                failed_ops_out=failed_ops,
            ),
        )

        amendment_ops = [
            op for op in compiled_ops if op.get("source_statute") == "2004/1133"
        ]
        assert {op.get("target_item") for op in amendment_ops} == {"24", "60"}
        assert not [
            failed
            for failed in failed_ops
            if "2004/1133" in str(getattr(failed, "amendment_id", ""))
        ]
        bridge_findings = [
            finding
            for finding in replay.findings
            if finding.kind == "ELAB.NAMED_ROW_EXPRESSION_PAIR_BRIDGE"
            and finding.source_statute == "2004/1133"
        ]
        assert bridge_findings
        aliases = bridge_findings[0].detail["detail"]["aliases"]
        assert any(
            alias["operation_anchor"] == "oulu"
            and alias["payload_anchor"] == "uleåborg"
            for alias in aliases
        )
    finally:
        store.close()


def test_real_fi_sv_replay_accounts_paired_citation_typo() -> None:
    """A FI citation typo is admitted only from the exact paired SV citation.

    2005/633 publishes ``821/1933`` in the Finnish johtolause while the
    paired Swedish expression carries the parent citation ``821/1993``.  The
    source bytes stay immutable; routing uses the typed pair witness and the
    ordinary named-row replay seam then compiles all four intended effects.
    """
    archive_path = _FINLEX_ARCHIVE
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    try:
        try:
            lane.source_pair(store, "2005/633")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the FI/SV 2005/633 expression pair")

        compiled_ops = []
        failed_ops = []
        replay = replay_xml(
            request=ReplayXmlRequest(
                parent_id="1993/821",
                mode="legal_pit",
                stop_before="2006/01",
                corpus=store,
                quiet=True,
                build_full_products=False,
                expression_lane=lane,
            ),
            sinks=ReplayXmlSinks(
                compiled_ops_out=compiled_ops,
                failed_ops_out=failed_ops,
            ),
        )

        amendment_ops = [
            op for op in compiled_ops if op.get("source_statute") == "2005/633"
        ]
        assert {op.get("action") for op in amendment_ops} == {"replace", "repeal"}
        assert {op.get("target_item") for op in amendment_ops} == {"7", "31", "37", "41"}
        assert not [
            failed
            for failed in failed_ops
            if "2005/633" in str(getattr(failed, "amendment_id", ""))
        ]
        assert any(
            finding.kind == "SOURCE.EXPRESSION_PAIR_CITATION_CORRECTION"
            and finding.source_statute == "2005/633"
            for finding in replay.findings
        )
    finally:
        store.close()
