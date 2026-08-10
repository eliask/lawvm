"""Utility scripts must preserve the typed IR kind boundary."""

from __future__ import annotations

from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from scripts.capture_gold import _collect_body_sections
from scripts.eu_corpus_fmx4_test import (
    _count_sections as _count_fmx4_sections,
    _has_preamble,
)
from scripts.eu_corpus_test import _count_sections as _count_eu_sections
from scripts.llm_extract_bench import _extract_amendment_body_sections


def _tree() -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=(
                    IRNode(kind=IRNodeKind.SECTION, label="1", text="Article one."),
                    IRNode(
                        kind=IRNodeKind.HCONTAINER,
                        label="nested",
                        children=(IRNode(kind=IRNodeKind.SECTION, label="2", text="Article two."),),
                    ),
                ),
            ),
            IRNode(kind=IRNodeKind.PREAMBLE, text="Preamble."),
            IRNode(kind=IRNodeKind.SUBSECTION, label="not-an-article"),
        ),
    )


def test_capture_gold_collects_only_typed_sections_in_containers() -> None:
    sections = _collect_body_sections(_tree())

    assert set(sections) == {"1", "2"}


def test_eu_section_counters_use_typed_kind() -> None:
    assert _count_eu_sections(_tree()) == 2
    assert _count_fmx4_sections(_tree()) == 2
    assert _has_preamble(_tree()) is True


def test_llm_body_section_extractor_uses_typed_kind(monkeypatch) -> None:
    import scripts.llm_extract_bench as llm_bench

    monkeypatch.setattr(llm_bench, "xml_to_ir_node", lambda _body, _post: _tree())

    sections = _extract_amendment_body_sections(b"<root><body /></root>")

    assert set(sections) == {"1", "2"}


def test_eu_grafter_emits_enum_kinds_for_coverage_tools(tmp_path) -> None:
    from lawvm.eu.grafter import parse_eu_regulation_ir

    source = tmp_path / "act.xml"
    source.write_text(
        """<ACT><TITLE><TI>Example</TI></TITLE><ENACTING.TERMS>
        <ARTICLE><TI.ART>Article 1</TI.ART><P>Article text.</P>
          <PARAG><NO.PARAG>1.</NO.PARAG><ALINEA><P>Paragraph text.</P></ALINEA></PARAG>
        </ARTICLE>
        </ENACTING.TERMS><ANNEX IDENTIFIER=\"I\"><TITLE><TI>ANNEX I</TI></TITLE><P>Annex text.</P></ANNEX>
        </ACT>""",
        encoding="utf-8",
    )

    statute = parse_eu_regulation_ir(source, celex="example")
    nodes = []

    def visit(node: IRNode) -> None:
        nodes.append(node)
        for child in node.children:
            visit(child)

    visit(statute.body)
    nodes.extend(statute.supplements)

    assert nodes
    assert all(isinstance(node.kind, IRNodeKind) for node in nodes)
    assert _count_eu_sections(statute.body) == 1
    assert statute.supplements[0].kind is IRNodeKind.ANNEX
