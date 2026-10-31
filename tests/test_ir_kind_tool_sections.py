"""Section collectors must consume the typed IR kind vocabulary."""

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

    assert set(sections) == {"section:1"}
    assert sections["section:1"] == "Section one. Nested detail."


def test_measure_drift_keeps_the_named_chapter() -> None:
    from scripts.measure_drift import collect_sections

    tree = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=(IRNode(kind=IRNodeKind.SECTION, label="12", text="WRONGCHAPTER"),),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2",
                children=(
                    IRNode(kind=IRNodeKind.SECTION, label="12", text="NAMEDCHAPTER"),
                    IRNode(kind=IRNodeKind.SECTION, label="120", text="HUNDREDSECTION"),
                    IRNode(kind=IRNodeKind.SECTION, label="12a", text="LETTERSECTION"),
                ),
            ),
            IRNode(
                kind=IRNodeKind.PART,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="2",
                        children=(
                            IRNode(kind=IRNodeKind.SECTION, label="12", text="PARTONE"),
                        ),
                    ),
                ),
            ),
            IRNode(
                kind=IRNodeKind.PART,
                label="2",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="2",
                        children=(
                            IRNode(kind=IRNodeKind.SECTION, label="12", text="PARTTWO"),
                        ),
                    ),
                ),
            ),
        ),
    )

    sections = collect_sections(tree)

    assert sections["chapter:2/section:12"] == "NAMEDCHAPTER"
    assert sections["chapter:1/section:12"] == "WRONGCHAPTER"
    assert sections["chapter:2/section:120"] == "HUNDREDSECTION"
    assert sections["chapter:2/section:12a"] == "LETTERSECTION"
    assert sections["part:1/chapter:2/section:12"] == "PARTONE"
    assert sections["part:2/chapter:2/section:12"] == "PARTTWO"
    assert "12" not in sections


def test_html_bench_section_collector_uses_irnode_kind(monkeypatch) -> None:
    import lawvm.finland.replay_entrypoint as replay_entrypoint
    from scripts import html_oracle_bench

    monkeypatch.setattr(
        replay_entrypoint,
        "replay_xml",
        lambda request: SimpleNamespace(ir=_tree()),
    )

    assert html_oracle_bench._replay_section_labels("2020/1") == ["1"]
