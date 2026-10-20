"""Synthetic and corpus witnesses for Swedish Finlex editorial projection."""


import pytest
from lxml import etree

from lawvm.corpus_store import resolve_farchive_path
import lawvm.sweden.inline_repeal_stub as sv_stubs
from lawvm.semantic.projection import semantic_structure_from_oracle

def _paragraph_stub(
    text: str = "6-punkten har upphävts genom L 16.6.2004/516 .",
    *,
    eid: str = "sec_3__subsec_1__para_6v20040516",
    numbered: bool = False,
) -> etree._Element:
    paragraph = etree.Element("paragraph", eId=eid)
    if numbered:
        etree.SubElement(paragraph, "num").text = "6)"
    content = etree.SubElement(paragraph, "content")
    etree.SubElement(content, "p").text = text
    return paragraph


def test_swedish_editorial_detector_owns_coordinate_variants() -> None:
    assert sv_stubs.is_swedish_editorial_repeal_text(
        "6-punkten har upphävts genom L 16.6.2004/516 .", "item"
    )
    assert sv_stubs.is_swedish_editorial_repeal_text(
        "9 § 9 § har upphävts genom F 9.6.2004/466 .", "section"
    )
    assert sv_stubs.is_swedish_editorial_repeal_text(
        "9 a § har upphävts genom F 9.6.2004/466 .", "section"
    )
    assert sv_stubs.is_swedish_editorial_repeal_text(
        "Punkten 3.3.2. har upphävts genom B 15.2.2007/180 .", "item"
    )
    assert sv_stubs.extract_swedish_repeal_target_range(
        "2 punkten har upphävts genom F 17.12.2003/1112 ."
    ) == [2]
    assert sv_stubs.extract_swedish_repeal_target_range(
        "Punkten 3.3.2. har upphävts genom B 15.2.2007/180 ."
    ) == [2]
    assert sv_stubs.extract_swedish_repeal_amendment_id(
        "6-punkten har upphävts genom L 16.6.2004/516 ."
    ) == "2004/516"


@pytest.mark.parametrize(
    "text",
    [
        "6-punkten har upphävts utan någon källhänvisning.",
        "Denna paragraf har upphävts genom L 16.6.2004/516 men fortsätter att gälla.",
        "6-punkten ska tillämpas genom L 16.6.2004/516.",
    ],
)
def test_swedish_editorial_detector_rejects_nearby_valid_text(text: str) -> None:
    assert not sv_stubs.is_swedish_editorial_repeal_text(text, "item")
    assert not sv_stubs.is_swedish_editorial_repeal_text(text, "heading")


def test_swedish_inline_stub_is_projection_only_and_requires_explicit_lane() -> None:
    subsection = etree.Element("subsection", eId="sec_3__subsec_1")
    subsection.append(_paragraph_stub())
    live = etree.SubElement(subsection, "paragraph", eId="sec_3__subsec_1__para_7")
    etree.SubElement(live, "num").text = "7)"
    etree.SubElement(etree.SubElement(live, "content"), "p").text = "levande text"

    observations: list[dict[str, object]] = []
    projected = semantic_structure_from_oracle(
        subsection,
        jurisdiction="sv",
        _observations_out=observations,
    )

    assert projected is not None
    # The Swedish notice owns the printed ordinal (6), so projection must not
    # fall back to the first-child position merely because the AKN stub lacks
    # a <num> element.
    assert [child.label for child in projected.children] == ["6", "7"]
    assert projected.children[0].label_basis == "editorial_repeal_notice"
    assert "upphävts" in (projected.children[0].text or "")
    assert observations == []

    # The parser remains available as an observation-only source witness, but
    # its Swedish placeholder is deliberately not registered with the stripping
    # detector: removing it would turn an editorial shell into a missing unit.
    stub_observation = sv_stubs._detect_sv_inline_repeal_stub(subsection[0])
    assert stub_observation is not None
    assert stub_observation["target_range"] == [6]

    # The Finnish default cannot silently acquire Swedish presentation rules.
    fi_projected = semantic_structure_from_oracle(subsection)
    assert fi_projected is not None
    assert len(fi_projected.children) == 2


def test_numbered_paragraph_is_not_silently_removed() -> None:
    subsection = etree.Element("subsection", eId="sec_3__subsec_1")
    subsection.append(_paragraph_stub(numbered=True))
    projected = semantic_structure_from_oracle(subsection, jurisdiction="sv")
    assert projected is not None
    assert len(projected.children) == 1
    assert "upphävts" in (projected.children[0].text or "")


@pytest.mark.skipif(
    not resolve_farchive_path("finlex.farchive")[0].exists(),
    reason="canonical finlex.farchive not present",
)
def test_real_2002_1126_swedish_inline_repeal_witness() -> None:
    from lawvm.finland.consolidated_artifacts import ConsolidatedArtifactSelector
    from lawvm.finland.corpus import get_ground_truth_tree

    root = get_ground_truth_tree(
        "2002/1126",
        selector=ConsolidatedArtifactSelector.bench_comparable(),
        lang="sv",
    )
    assert root is not None
    witness = next(
        (
            node
            for node in root.iter()
            if node.get("eId") == "sec_3__subsec_1__para_6v20040516"
        ),
        None,
    )
    assert witness is not None, "the known Swedish paragraph witness disappeared"
    projected = semantic_structure_from_oracle(
        witness.getparent(),
        jurisdiction="sv",
    )
    assert projected is not None
    assert any(
        child.label_basis == "editorial_repeal_notice"
        and "upphävts" in (child.text or "")
        for child in projected.children
    )
