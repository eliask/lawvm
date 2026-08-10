"""Section collectors must consume the typed IR kind vocabulary."""

from __future__ import annotations

from types import SimpleNamespace

from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.tools.consistency import _sections_from_ir
from lawvm.tools.verify_chain import _extract_sections_from_ir


def _tree() -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                text="Section one.",
                children=(
                    IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Nested detail."),
                ),
            ),
            IRNode(kind=IRNodeKind.SUBSECTION, label="orphan", text="Not a section."),
        ),
    )


def test_verify_chain_section_collector_uses_irnode_kind() -> None:
    sections = _extract_sections_from_ir(_tree())

    assert set(sections) == {"sec_1"}
    assert "Section one." in sections["sec_1"]


def test_consistency_section_collector_uses_irnode_kind() -> None:
    sections = _sections_from_ir(_tree())

    assert set(sections) == {"section:1"}


def test_measure_drift_section_collector_uses_irnode_kind() -> None:
    from scripts.measure_drift import collect_sections

    sections = collect_sections(_tree())

    assert set(sections) == {"1"}
    assert sections["1"] == "Section one. Nested detail."


def test_html_bench_section_collector_uses_irnode_kind(monkeypatch) -> None:
    import lawvm.finland.replay_entrypoint as replay_entrypoint
    from scripts import html_oracle_bench

    monkeypatch.setattr(
        replay_entrypoint,
        "replay_xml",
        lambda request: SimpleNamespace(ir=_tree()),
    )

    assert html_oracle_bench._replay_section_labels("2020/1") == ["1"]
