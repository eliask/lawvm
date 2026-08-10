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
