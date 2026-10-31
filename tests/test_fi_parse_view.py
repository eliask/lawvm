"""Tests for the `lawvm fi-parse` visualization renderers.

The bulk of the assertions run on pure-text inputs (johtolause + morph), which
need no corpus. One forest test is corpus-gated and skips when the archive is
unavailable.
"""

import pytest

from lawvm.core.legal_surface_tokens import ProvisionIndex, ProvisionSpan
from lawvm.corpus_store import get_corpus_store
from lawvm.finland.legal_surface.bundle import decode_body_text
from lawvm.finland.legal_surface.provision_index import build_provision_index
from lawvm.tools import fi_parse_view

def _corpus_available() -> bool:
    try:
        return get_corpus_store().read_source("1987/1250") is not None
    except Exception:
        return False


# ---------------------------------------------------------------------------
# JOHTOLAUSE view (pure text)
# ---------------------------------------------------------------------------


def test_johtolause_range_expands_to_four_section_targets() -> None:
    text = (
        "Muutetaan ulkomaalaislain (301/2004) 69 d– 69 g §, "
        "sellaisina kuin ne ovat laissa 1218/2013, seuraavasti:"
    )
    view = fi_parse_view.build_johtolause_view(text)
    assert view["section_target_count"] == 4
    labels = [
        nd["label"]
        for vg in view["verb_groups"]
        for nd in vg["nodes"]
        if nd["node_type"] == "SurfaceTargetRef"
    ]
    assert labels == ["69d", "69e", "69f", "69g"]
    # Every expanded target is a SECTION.
    kinds = {
        nd["kind"]
        for vg in view["verb_groups"]
        for nd in vg["nodes"]
        if nd["node_type"] == "SurfaceTargetRef"
    }
    assert kinds == {"SECTION"}


def test_johtolause_repeal_renders_targets_and_ops() -> None:
    view = fi_parse_view.build_johtolause_view(
        "Kumotaan lain 5 §:n 2 momentti ja 7 §."
    )
    assert view["parse_error"] is None
    assert len(view["parsed_ops"]) == 2
    rendered = fi_parse_view.render_johtolause_view(view)
    assert "VERB GROUP: KUMOTA" in rendered
    assert "SECTION '5'" in rendered
    assert "mom=2" in rendered
    assert "SECTION targets: 2" in rendered


# ---------------------------------------------------------------------------
# MORPH view (pure text)
# ---------------------------------------------------------------------------


def test_morph_generates_inessive_of_laki() -> None:
    view = fi_parse_view.build_morph_view("laki")
    surfaces = {
        (f["case"], f["number"]): f["surface"]
        for para in view["paradigms"]
        for f in para["forms"]
    }
    assert surfaces[("inessive", "singular")] == "laissa"


def test_morph_analysis_inverts_laissa_to_laki() -> None:
    view = fi_parse_view.build_morph_view("laissa")
    assert view["analysis"] == ["laki"]
    assert view["analysis_status"] == "unique"
    # Because laissa inverts to laki, the laki paradigm is generated and
    # contains laissa as its inessive.
    surfaces = {
        f["surface"] for para in view["paradigms"] for f in para["forms"]
    }
    assert "laissa" in surfaces


def test_morph_analysis_seam_inverts_directly() -> None:
    assert fi_parse_view.analyze_surface("laissa") == ("laki",)


def test_morph_unknown_word_is_honest_unknown() -> None:
    view = fi_parse_view.build_morph_view("zzqqxx")
    assert view["analysis"] == []
    assert view["analysis_status"] == "unknown"
    rendered = fi_parse_view.render_morph_view(view)
    assert "unknown" in rendered.lower()


# ---------------------------------------------------------------------------
# CLAUSES view (pure text)
# ---------------------------------------------------------------------------


def test_clause_view_segments_raw_text() -> None:
    text = "Tämä on ensimmäinen virke. Tämä on toinen virke."
    view = fi_parse_view.build_clause_view("text#inline", text, 0, len(text))
    assert len(view["sentences"]) == 2
    rendered = fi_parse_view.render_clause_view(view)
    assert "sentence(s)" in rendered


def _provision_index() -> ProvisionIndex:
    """Chapter 1 sections 12, 120, and 12a, then chapter 2 and another part."""
    return ProvisionIndex(
        source_unit_id="1999/1#body",
        text_hash="t",
        spans=(
            ProvisionSpan(
                0, 10, eid="chp_1__sec_12", chapter_label="1", section_label="12"
            ),
            ProvisionSpan(
                11,
                25,
                eid="chp_1__sec_12__subsec_1",
                chapter_label="1",
                section_label="12",
                subsection_num=1,
            ),
            ProvisionSpan(
                26, 40, eid="chp_1__sec_120", chapter_label="1", section_label="120"
            ),
            ProvisionSpan(
                41, 50, eid="chp_1__sec_12a", chapter_label="1", section_label="12a"
            ),
            ProvisionSpan(
                51, 70, eid="chp_2__sec_12", chapter_label="2", section_label="12"
            ),
            ProvisionSpan(
                71,
                90,
                eid="chp_2__sec_12__subsec_2__para_4",
                chapter_label="2",
                section_label="12",
                subsection_num=2,
                item_label="4",
            ),
            ProvisionSpan(
                91, 100, eid="chp_9__sec_1", chapter_label="9", section_label="1"
            ),
            ProvisionSpan(
                101,
                130,
                eid="part_2__chp_2__sec_12v20240001",
                chapter_label="2",
                section_label="12",
            ),
        ),
    )


def test_provision_window_reads_spans_and_keeps_the_named_section() -> None:
    index = _provision_index()
    assert fi_parse_view._provision_span(index, "section:12") == (0, 25)
    assert fi_parse_view._provision_span(index, "12") == (0, 25)
    assert fi_parse_view._provision_span(index, "sec_12") == (0, 25)
    assert fi_parse_view._provision_span(index, "section:120") == (26, 40)
    assert fi_parse_view._provision_span(index, "section:12a") == (41, 50)
    assert fi_parse_view._provision_span(index, "sec_120") == (26, 40)
    assert fi_parse_view._provision_span(index, "sec_12a") == (41, 50)


def test_provision_window_keeps_the_named_chapter_and_part() -> None:
    index = _provision_index()
    assert fi_parse_view._provision_span(index, "chapter:1/section:12") == (0, 25)
    assert fi_parse_view._provision_span(index, "chapter:2/section:12") == (51, 90)
    assert fi_parse_view._provision_span(index, "chp_2__sec_12") == (51, 90)
    assert fi_parse_view._provision_span(index, "chapter:2") == (51, 90)
    assert fi_parse_view._provision_span(
        index, "part:2/chapter:2/section:12"
    ) == (101, 130)
    assert fi_parse_view._provision_span(index, "chp_2__sec_12v20240001") == (
        101,
        130,
    )
    assert fi_parse_view._provision_span(
        index, "chapter:2/section:12/subsection:2"
    ) == (71, 90)
    assert fi_parse_view._provision_span(
        index, "chapter:2/section:12/subsection:2/paragraph:4"
    ) == (71, 90)
    assert fi_parse_view._provision_span(index, "12/1") == (11, 25)
    assert fi_parse_view._provision_span(index, "12/2") == (71, 90)
    assert fi_parse_view._provision_span(index, "sec_1") == (91, 100)
    assert fi_parse_view._provision_span(index, "chapter:2/section:120") is None
    assert fi_parse_view._provision_span(index, "chapter:12") is None
    assert fi_parse_view._provision_span(index, "sec_10") is None


def test_provision_window_does_not_merge_adjacent_occurrences() -> None:
    """Adjacent paragraphs are not one occurrence.

    Chapter 1 §12 keeps its subsection and does not absorb the next chapter's
    §12. That chapter does not absorb the next part's repeated labels. A
    paragraph keeps a nested point whose own label is not the paragraph's.
    """
    index = ProvisionIndex(
        source_unit_id="1999/1#body",
        text_hash="t",
        spans=(
            ProvisionSpan(
                0, 10, eid="chp_1__sec_12", chapter_label="1", section_label="12"
            ),
            ProvisionSpan(
                11,
                25,
                eid="chp_1__sec_12__subsec_1",
                chapter_label="1",
                section_label="12",
                subsection_num=1,
            ),
            ProvisionSpan(
                26, 40, eid="chp_2__sec_12", chapter_label="2", section_label="12"
            ),
            ProvisionSpan(
                41,
                55,
                eid="chp_2__sec_12__subsec_1",
                chapter_label="2",
                section_label="12",
                subsection_num=1,
            ),
            ProvisionSpan(
                56,
                70,
                eid="part_2__chp_2__sec_12",
                chapter_label="2",
                section_label="12",
            ),
            ProvisionSpan(
                71,
                85,
                eid="part_2__chp_2__sec_12__subsec_1__para_1",
                chapter_label="2",
                section_label="12",
                subsection_num=1,
                item_label="1",
            ),
            ProvisionSpan(
                86,
                100,
                eid="part_2__chp_2__sec_12__subsec_1__para_1__point_a",
                chapter_label="2",
                section_label="12",
                subsection_num=1,
                item_label="a",
            ),
            ProvisionSpan(
                101,
                115,
                eid="part_2__chp_2__sec_3",
                chapter_label="2",
                section_label="3",
            ),
        ),
    )
    assert fi_parse_view._provision_span(index, "section:12") == (0, 25)
    assert fi_parse_view._provision_span(index, "12") == (0, 25)
    assert fi_parse_view._provision_span(index, "sec_12") == (0, 25)
    assert fi_parse_view._provision_span(index, "chapter:1/section:12") == (0, 25)
    assert fi_parse_view._provision_span(index, "chapter:2/section:12") == (26, 55)
    assert fi_parse_view._provision_span(index, "chp_2__sec_12") == (26, 55)
    assert fi_parse_view._provision_span(index, "chapter:2") == (26, 55)
    assert fi_parse_view._provision_span(index, "part:2/chapter:2") == (56, 115)
    assert fi_parse_view._provision_span(index, "part:2/chapter:2/section:12") == (
        56,
        100,
    )
    assert fi_parse_view._provision_span(
        index, "part:2/chapter:2/section:12/subsection:1/paragraph:1"
    ) == (71, 100)

    class _Unit:
        work_id = "1999/1"
        metadata = {"provision_index": index}

    assert fi_parse_view._resolve_span(
        "x" * 115, grep=None, provision="sec_12", unit=_Unit()
    ) == (0, 25)
    assert fi_parse_view._resolve_span(
        "x" * 115, grep=None, provision="chapter:2/section:12", unit=_Unit()
    ) == (26, 55)


def test_provision_window_keeps_descendants_of_one_occurrence() -> None:
    chapter = ProvisionIndex(
        source_unit_id="1999/1#body",
        text_hash="t",
        spans=(
            ProvisionSpan(
                0, 10, eid="chp_2__sec_12", chapter_label="2", section_label="12"
            ),
            ProvisionSpan(
                11, 25, eid="chp_2__sec_13", chapter_label="2", section_label="13"
            ),
            ProvisionSpan(
                26,
                40,
                eid="part_2__chp_2__sec_12",
                chapter_label="2",
                section_label="12",
            ),
        ),
    )
    assert fi_parse_view._provision_span(chapter, "chapter:2") == (0, 25)
    assert fi_parse_view._provision_span(chapter, "sec_13") == (11, 25)

    subsection = ProvisionIndex(
        source_unit_id="1999/1#body",
        text_hash="t",
        spans=(
            ProvisionSpan(
                0,
                10,
                eid="chp_1__sec_12__subsec_1",
                chapter_label="1",
                section_label="12",
                subsection_num=1,
            ),
            ProvisionSpan(
                11,
                20,
                eid="chp_1__sec_12__subsec_1__para_2",
                chapter_label="1",
                section_label="12",
                subsection_num=1,
                item_label="2",
            ),
            ProvisionSpan(
                21,
                30,
                eid="chp_2__sec_12__subsec_1",
                chapter_label="2",
                section_label="12",
                subsection_num=1,
            ),
        ),
    )
    assert fi_parse_view._provision_span(subsection, "12/1") == (0, 20)
    assert fi_parse_view._provision_span(subsection, "chapter:2/section:12/subsection:1") == (
        21,
        30,
    )


def test_provision_window_label_occurrence_without_eid_keeps_one_section() -> None:
    index = ProvisionIndex(
        source_unit_id="1999/1#body",
        text_hash="t",
        spans=(
            ProvisionSpan(0, 10, eid="", chapter_label="1", section_label="12"),
            ProvisionSpan(
                11,
                20,
                eid="",
                chapter_label="1",
                section_label="12",
                subsection_num=1,
            ),
            ProvisionSpan(21, 30, eid="", chapter_label="2", section_label="12"),
        ),
    )
    assert fi_parse_view._provision_span(index, "section:12") == (0, 20)
    assert fi_parse_view._provision_span(index, "chapter:2/section:12") == (21, 30)


def test_provision_window_point_excludes_sibling_and_keeps_paragraph() -> None:
    """A point query is that point; the paragraph query keeps both points.

    The body is the decoded operative paragraphs, the index is the provision
    index over that text, and the slice is the CLI window. The paragraph has
    no text of its own in the second kohta, so the first matched span is a
    point: the window still includes the sibling point. Section 12 stays on
    the first occurrence and does not take the next chapter or part.
    """
    xml = """<?xml version="1.0" encoding="UTF-8"?>
<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
  <act><body>
    <chapter eId="chp_1"><num>1 luku</num>
      <section eId="chp_1__sec_12"><num>12 §</num>
        <subsection eId="chp_1__sec_12__subsec_1">
          <content><p>Sec twelve sub one.</p></content>
          <paragraph eId="chp_1__sec_12__subsec_1__para_1"><num>1)</num>
            <intro><p>Paragraph one lead.</p></intro>
            <point eId="chp_1__sec_12__subsec_1__para_1__point_a"><num>a)</num>
              <content><p>Point alpha body.</p></content>
            </point>
            <point eId="chp_1__sec_12__subsec_1__para_1__point_b"><num>b)</num>
              <content><p>Point beta body.</p></content>
            </point>
          </paragraph>
          <paragraph eId="chp_1__sec_12__subsec_1__para_2"><num>2)</num>
            <point eId="chp_1__sec_12__subsec_1__para_2__point_a"><num>a)</num>
              <content><p>Point alpha later.</p></content>
            </point>
            <point eId="chp_1__sec_12__subsec_1__para_2__point_b"><num>b)</num>
              <content><p>Point beta later.</p></content>
            </point>
          </paragraph>
        </subsection>
        <subsection eId="chp_1__sec_12__subsec_2">
          <content><p>Sec twelve sub two.</p></content>
        </subsection>
      </section>
    </chapter>
    <chapter eId="chp_2"><num>2 luku</num>
      <section eId="chp_2__sec_12"><num>12 §</num>
        <subsection eId="chp_2__sec_12__subsec_1">
          <content><p>Chapter two section twelve.</p></content>
        </subsection>
      </section>
    </chapter>
    <part eId="part_2">
      <chapter eId="part_2__chp_2"><num>2 luku</num>
        <section eId="part_2__chp_2__sec_12"><num>12 §</num>
          <content><p>Part two section twelve.</p></content>
        </section>
      </chapter>
    </part>
  </body></act>
</akomaNtoso>"""
    paragraphs = (
        "Sec twelve sub one.",
        "Paragraph one lead.",
        "Point alpha body.",
        "Point beta body.",
        "Point alpha later.",
        "Point beta later.",
        "Sec twelve sub two.",
        "Chapter two section twelve.",
        "Part two section twelve.",
    )
    xml_bytes = xml.encode("utf-8")
    body = decode_body_text(xml_bytes)
    assert body == "\n".join(paragraphs)
    index = build_provision_index(
        xml_bytes, "1999/1#body", body_text=body, text_hash="t"
    )

    class _Unit:
        work_id = "1999/1"
        metadata = {"provision_index": index}

    def window(provision: str) -> str:
        lo, hi = fi_parse_view._resolve_span(
            body, grep=None, provision=provision, unit=_Unit()
        )
        return body[lo:hi]

    point_a = "chp_1__sec_12__subsec_1__para_1__point_a"
    assert window("point_a") == "Point alpha body."
    assert window(point_a) == "Point alpha body."
    assert window("chp_1__sec_12__subsec_1__para_1") == "\n".join(paragraphs[1:4])
    assert window("chapter:1/section:12/subsection:1/paragraph:1") == "\n".join(
        paragraphs[1:4]
    )
    assert window("chp_1__sec_12__subsec_1__para_2") == "\n".join(paragraphs[4:6])
    assert window("section:12") == "\n".join(paragraphs[0:7])
    assert window("sec_12") == "\n".join(paragraphs[0:7])
    assert window("12/1") == "\n".join(paragraphs[0:6])
    assert window("chapter:2/section:12") == paragraphs[7]
    assert window("part:2/chapter:2/section:12") == paragraphs[8]


def test_provision_window_ignores_an_entries_attribute() -> None:
    class _EntriesOnly:
        entries = (
            type(
                "Row",
                (),
                {"eid": "chp_1__sec_12", "char_start": 0, "char_end": 5},
            )(),
        )

    assert fi_parse_view._provision_span(_EntriesOnly(), "sec_12") is None


# ---------------------------------------------------------------------------
# FOREST view (corpus-gated)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not _corpus_available(), reason="corpus archive not available")
def test_forest_reference_np_and_modal_leaves() -> None:
    bundle, unit = fi_parse_view._load_statute_body("2004/301")
    body = unit.raw_text
    forest = fi_parse_view._build_forest(bundle, unit)
    lo, hi = fi_parse_view._resolve_span(
        body, grep="Palvelumaksua alentavana", provision=None, unit=unit
    )
    view = fi_parse_view.build_forest_view(forest, body, lo, hi)

    def _leaves(trees: list[dict]) -> list[dict]:
        out: list[dict] = []
        for node in trees:
            out.append(node)
            out.extend(_leaves(node["children"]))
        return out

    leaves = _leaves(view["trees"])
    ref_texts = [n["text"].strip() for n in leaves if n["kind"] == "reference_np"]
    modal_texts = [n["text"].strip() for n in leaves if n["kind"] == "modal_predicate"]
    # The 69 d–69 g range reference is whole (post-fix), not truncated.
    assert any("69 d–69 g §:ssä" == t for t in ref_texts)
    assert "säädetään" in modal_texts
    assert view["coverage"]["is_partition"] is True
