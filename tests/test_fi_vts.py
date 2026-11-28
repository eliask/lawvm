"""Unit tests for lawvm.finland.vts — voimaantulosäännös repeal extraction."""
import re

import lawvm.finland.vts as vts
from lawvm.corpus_store import get_corpus_store
from lawvm.core.observation_registry import get_finding_spec
from lawvm.core.semantic_types import StructuralAction
from lawvm.finland.vts import (
    VTS_PARAGRAPHIZED_FRAGMENT_UNPARSED_RULE_ID,
    VTS_SOURCE_DIAGNOSTIC_RULE_ID,
    VTS_SKIPPED_TARGET_RULE_ID,
    VtsSkippedTarget,
    VtsSourceDiagnostic,
    _expand_section_range_vts,
    _parent_title_variants,
    _vts_extract_after_citation,
    _vts_parent_citation_re,
    _vts_target_path,
    extract_voimaantulo_repeals,
    extract_voimaantulo_repeals_partition,
    extract_vts_repeals_fallback,
)
from lawvm.finland.ops import AmendmentOp


def _target_section(op: AmendmentOp) -> str:
    return op.target_selector.relative_path[0].label


def _target_unit_kind(op: AmendmentOp) -> str:
    return op.target_selector.relative_path[0].kind


def _target_chapter(op: AmendmentOp) -> str | None:
    return next(
        (
            segment.label
            for segment in op.target_selector.scope.path
            if segment.kind == "chapter"
        ),
        None,
    )


def _target_paragraph(op: AmendmentOp) -> int | None:
    return next(
        (
            int(segment.label)
            for segment in op.target_selector.relative_path
            if segment.kind == "subsection"
        ),
        None,
    )


def _target_item(op: AmendmentOp) -> str | None:
    return next(
        (
            segment.label
            for segment in op.target_selector.relative_path
            if segment.kind == "item"
        ),
        None,
    )

# ---------------------------------------------------------------------------
# _expand_section_range_vts
# ---------------------------------------------------------------------------


def test_expand_section_range_numeric_range() -> None:
    assert _expand_section_range_vts("12", "14") == ["12", "13", "14"]


def test_expand_section_range_single_item_when_start_equals_end() -> None:
    assert _expand_section_range_vts("5", "5") == ["5"]


def test_expand_section_range_returns_start_when_reversed() -> None:
    # start > end for numeric case → return just start (not expanded)
    result = _expand_section_range_vts("10", "7")
    assert result == ["10"]


def test_expand_section_range_letter_suffix_same_base() -> None:
    # "33a"–"33c" → ["33a", "33b", "33c"]
    result = _expand_section_range_vts("33a", "33c")
    assert result == ["33a", "33b", "33c"]


def test_expand_section_range_letter_suffix_single() -> None:
    result = _expand_section_range_vts("7b", "7b")
    assert result == ["7b"]


def test_expand_section_range_mixed_bases_returns_start() -> None:
    # Different numeric bases — not a valid range
    result = _expand_section_range_vts("3a", "4c")
    assert result == ["3a"]


def test_expand_section_range_non_numeric_returns_start() -> None:
    result = _expand_section_range_vts("abc", "def")
    assert result == ["abc"]


# ---------------------------------------------------------------------------
# _vts_extract_after_citation
# ---------------------------------------------------------------------------


def _cit_re(num: int, year: str) -> "re.Pattern[str]":
    return re.compile(
        r'\(\s*' + re.escape(str(num)) + r'\s*/\s*(?:'
        + re.escape(year) + r'|' + re.escape(year[-2:]) + r')\s*\)',
        re.IGNORECASE,
    )


def test_vts_extract_after_citation_basic() -> None:
    text = "Tällä lailla kumotaan laki (925/1979) 3, 4 ja 5 §."
    cit = _cit_re(925, "1979")
    result = _vts_extract_after_citation(text, cit)
    assert "3" in result
    assert "§" in result


def test_vts_extract_after_citation_truncates_at_sellaisena_kuin() -> None:
    text = "kumotaan (100/2000) 3 § sellaisena kuin se on laissa 500/2001."
    cit = _cit_re(100, "2000")
    result = _vts_extract_after_citation(text, cit)
    assert "sellaisena" not in result
    assert "3 §" in result


def test_vts_extract_after_citation_truncates_at_semicolon() -> None:
    text = "kumotaan (100/2000) 3 §; ja muita säädöksiä"
    cit = _cit_re(100, "2000")
    result = _vts_extract_after_citation(text, cit)
    assert ";" not in result


def test_vts_extract_after_citation_truncates_at_next_citation() -> None:
    text = "kumotaan (100/2000) 3 § (200/2001) toisen lain 5 §"
    cit = _cit_re(100, "2000")
    result = _vts_extract_after_citation(text, cit)
    # Should not reach (200/2001)
    assert "(200/2001)" not in result


def test_vts_extract_after_citation_returns_empty_when_no_match() -> None:
    text = "kumotaan (999/2000) 3 §"
    cit = _cit_re(100, "2020")
    result = _vts_extract_after_citation(text, cit)
    assert result == ""


def test_vts_parent_citation_accepts_suffixed_finnish_canonical_id() -> None:
    cit = _vts_parent_citation_re("1901/15-001")
    assert cit is not None
    assert cit.search("(15/1901)")
    assert cit.search("(15/01)")


def test_vts_repeal_accepts_suffixed_parent_id_with_title_reference() -> None:
    xml = """
    <body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
      <hcontainer name="entryIntoForce" eId="entryIntoForce">
        <content>
          <p>2. Kumottavat säännökset. Tällä lailla kumotaan avioliittolain
          voimaanpanosta 13 päivänä kesäkuuta 1929 annetun lain (235/29) 10,
          11 ja 15§, rikoslain 19 luvun 6 § sekä kuolleeksi julistamisesta
          23 päivänä huhtikuuta 1901 annetun lain 15 §, sellaisena kuin se on
          23 päivänä toukokuuta 1975 annetussa laissa (351/75).</p>
        </content>
      </hcontainer>
    </body>
    """.encode()

    ops = extract_voimaantulo_repeals(
        xml,
        "1901/15-001",
        parent_title="Laki kuolleeksi julistamisesta",
    )

    assert [op.description() for op in ops] == ["REPEAL 15 §"]


def test_vts_extract_after_citation_truncates_at_comma_statute_transition() -> None:
    """Comma-based transition: ", sosiaalihuollon... annetun lain" cuts."""
    text = (
        "kumotaan (785/1992) 11 §, "
        "sosiaalihuollon asiakkaan asemasta ja oikeuksista annetun lain 24 ja 24 a §"
    )
    cit = _cit_re(785, "1992")
    result = _vts_extract_after_citation(text, cit)
    assert "11 §" in result
    assert "24" not in result


def test_vts_extract_after_citation_truncates_at_ja_statute_transition() -> None:
    """Regression: 2023/739 repeals 1992/785 §11 AND 812/2000 §24,24a.

    Text: "...annetun lain 11 § ja sosiaalihuollon ... annetun lain 24 ja 24 a §"
    The "ja" before the second statute name must act as a boundary.
    """
    text = (
        "kumotaan (785/1992) 11 § "
        "ja sosiaalihuollon asiakkaan asemasta ja oikeuksista annetun lain 24 ja 24 a §"
    )
    cit = _cit_re(785, "1992")
    result = _vts_extract_after_citation(text, cit)
    assert "11 §" in result
    # Must NOT include sections from the other statute
    assert "24" not in result, f"Cross-statute bleed: {result!r}"


def test_vts_extract_after_citation_ja_in_title_not_false_boundary() -> None:
    """'ja' inside a statute title (e.g. 'asemasta ja oikeuksista') must NOT cut."""
    text = "kumotaan (785/1992) 11 ja 13 §"
    cit = _cit_re(785, "1992")
    result = _vts_extract_after_citation(text, cit)
    assert "11" in result
    assert "13" in result


def test_vts_extract_after_citation_numeric_list_ja_not_false_statute_transition() -> None:
    """'43 ja 45–47 kohta' must not be cut at 'ja' even though a statute follows later.

    Regression: the old pattern r'\\s+ja\\s+[a-zäöå0-9]...' matched '43 ja 45–47'
    because '4' (digit) is in [0-9], sending the fragment boundary to before 'ja'.
    The fix requires the first char after 'ja ' to be a letter so numeric-list
    continuations are not treated as statute-name transitions.
    """
    text = (
        "(1115/1993) 2 §:n 1 momentin 34, 35, 37, 38, 40, 42, 43 ja 45–47 kohta "
        "sekä eräiden valtion omistamien alueiden muodostamisesta soidensuojelualueiksi "
        "annetun asetuksen (801/1985) 1 §:n 28 kohta."
    )
    cit = _cit_re(1115, "1993")
    result = _vts_extract_after_citation(text, cit)
    # Must include both sides of "ja" in the item list
    assert "43" in result
    assert "45" in result
    # Must stop before the next citation (801/1985) — the next statute is excluded
    assert "801" not in result


# ---------------------------------------------------------------------------
# extract_voimaantulo_repeals — section (§) repeals
# ---------------------------------------------------------------------------

_AKN_NS = "http://docs.oasis-open.org/legaldocml/ns/akn/3.0"


def _vts_xml(repeal_text: str, parent_num: int = 925, parent_year: str = "1979") -> bytes:
    """Build minimal amendment XML with a voimaantulo kumotaan clause."""
    return (
        f'<act xmlns="{_AKN_NS}">'
        f'  <preamble>'
        f'    <formula name="enactingClause">säädetään seuraavasti:</formula>'
        f'  </preamble>'
        f'  <body>'
        f'    <section eId="sec_1"><num>1 §</num>'
        f'      <subsection><content>Main provision text.</content></subsection>'
        f'    </section>'
        f'    <section eId="sec_2"><num>2 §</num>'
        f'      <subsection><content>'
        f'        Tällä lailla kumotaan ({parent_num}/{parent_year}) {repeal_text}'
        f'      </content></subsection>'
        f'    </section>'
        f'  </body>'
        f'</act>'
    ).encode()


def test_extract_voimaantulo_repeals_single_section() -> None:
    xml = _vts_xml("28 §.")
    ops = extract_voimaantulo_repeals(xml, "1979/925")
    labels = {_target_section(op) for op in ops}
    assert "28" in labels
    op = next(o for o in ops if _target_section(o) == "28")
    assert op.op_type == "REPEAL"
    assert op.target_kind == "P"
    assert op.voimaantulo_repeal is True
    assert op.scope_confidence is not None
    assert op.scope_confidence.tag == "target_scope_from_vts_citation"
    assert op.scope_confidence.rung_id == "explicit_source"
    assert op.scope_confidence.is_explicit is True


def test_vts_target_path_uses_typed_selector_without_legacy_projection(
    monkeypatch,
) -> None:
    op = extract_voimaantulo_repeals(_vts_xml("28 §."), "1979/925")[0]

    def _forbidden_projection(_selector):
        raise AssertionError("VTS target-path projection must not read target_cols")

    monkeypatch.setattr(
        "lawvm.finland.target_selector_codec.TargetSelectorCodecV1.to_legacy",
        staticmethod(_forbidden_projection),
    )

    assert _vts_target_path(op) == (("section", "28"),)


def test_extract_voimaantulo_repeals_active_voice_inline_clause() -> None:
    """Older Finlex body clauses use active ``kumoaa`` rather than ``kumotaan``."""
    xml = _vts_xml("28 §.").replace(
        b"T\xc3\xa4ll\xc3\xa4 lailla kumotaan",
        b"T\xc3\xa4m\xc3\xa4 laki kumoaa",
    )

    ops = extract_voimaantulo_repeals(xml, "1979/925")

    assert [(_target_section(op), op.op_type) for op in ops] == [
        ("28", "REPEAL")
    ]


def test_extract_voimaantulo_repeals_active_voice_sibling_marker_list() -> None:
    """The historical marker-subsection/list-subsection shape stays structural."""
    xml = (
        f'<act xmlns="{_AKN_NS}">'
        f"  <body>"
        f'    <section eId="sec_14"><num>14 §.</num>'
        f'      <subsection eId="sec_14__subsec_3"><content>'
        f"        <p>Tämä laki kumoaa:</p>"
        f"      </content></subsection>"
        f'      <subsection eId="sec_14__subsec_4">'
        f'        <paragraph eId="sec_14__subsec_4__para_1"><num>1)</num><content>'
        f"          <p>valtioneuvoston jäsenten palkkiosta annetun lain (229/55) 2 §:n;</p>"
        f"        </content></paragraph>"
        f"      </subsection>"
        f"    </section>"
        f"  </body>"
        f"</act>"
    ).encode()

    ops = extract_voimaantulo_repeals(xml, "1955/229")

    assert [(_target_section(op), _target_paragraph(op)) for op in ops] == [
        ("2", None)
    ]


def test_extract_voimaantulo_repeals_active_subordinate_clause_is_not_a_repeal() -> None:
    """A parent citation before active ``kumoaa`` remains non-authorizing prose."""
    xml = (
        f'<act xmlns="{_AKN_NS}">'
        f"  <body>"
        f'    <section eId="sec_52"><num>52 §</num>'
        f'      <subsection eId="sec_52__subsec_1">'
        f'        <paragraph eId="sec_52__subsec_1__para_1"><num>1)</num><content>'
        f"          <p>lain (201/1994) 2 §:ää sovelletaan, jos tuomioistuin kumoaa päätöksen.</p>"
        f"        </content></paragraph>"
        f"      </subsection>"
        f"    </section>"
        f"  </body>"
        f"</act>"
    ).encode()

    assert extract_voimaantulo_repeals(xml, "1994/201") == []


def test_extract_voimaantulo_repeals_active_voice_real_corpus_1958_170() -> None:
    """1958/170 §14's explicit list repeals 1955/229 §2."""
    xml = get_corpus_store().read_source("1958/170")
    if xml is None:
        return

    ops = extract_voimaantulo_repeals(xml, "1955/229")

    assert any(
        _target_section(op) == "2"
        and _target_paragraph(op) is None
        and op.voimaantulo_repeal
        for op in ops
    )


def test_extract_voimaantulo_repeals_comma_list_of_sections() -> None:
    xml = _vts_xml("64, 66, 68 ja 69 §.")
    ops = extract_voimaantulo_repeals(xml, "1979/925")
    labels = {_target_section(op) for op in ops}
    assert {"64", "66", "68", "69"} == labels


def test_extract_voimaantulo_repeals_section_range() -> None:
    xml = _vts_xml("12–14 §.")
    ops = extract_voimaantulo_repeals(xml, "1979/925")
    labels = {_target_section(op) for op in ops}
    assert labels == {"12", "13", "14"}


def test_extract_voimaantulo_repeals_keeps_trailing_section_range_after_genitive_subsections_real_corpus() -> None:
    cs = get_corpus_store()
    xml = cs.read_source("2023/741")
    if xml is None:
        return
    ops = extract_voimaantulo_repeals(
        xml,
        "1987/322",
        parent_title="Laki terveydenhuollon järjestämisestä puolustusvoimissa",
    )
    labels = {_target_section(op) for op in ops if op.target_kind == "P" and _target_section(op)}
    assert {"10a", "10b", "10c", "10d", "10e", "10f"} <= labels


def test_extract_voimaantulo_repeals_keeps_mixed_later_targets_after_genitive_refs_real_corpus() -> None:
    cs = get_corpus_store()
    xml = cs.read_source("1995/386")
    if xml is None:
        return
    ops = extract_voimaantulo_repeals(
        xml,
        "1979/319",
        parent_title="Sähkölaki",
    )

    section_ops = {
        (_target_section(op), _target_paragraph(op), _target_item(op))
        for op in ops
        if op.target_kind == "P"
    }
    chapter_labels = {_target_section(op) for op in ops if op.target_kind == "L"}

    assert ("1", 2, None) in section_ops
    assert ("2", 1, "5") in section_ops
    assert ("3", None, None) in section_ops
    assert ("30", 2, None) in section_ops
    assert ("60", 3, None) in section_ops
    assert {("64", None, None), ("66", None, None), ("68", None, None), ("69", None, None)} <= section_ops
    assert {"2", "3", "4", "5"} <= chapter_labels


def test_extract_voimaantulo_repeals_matches_parent_title_with_citation_parenthetical_real_corpus() -> None:
    cs = get_corpus_store()
    xml = cs.read_source("1993/1005")
    if xml is None:
        return
    ops = extract_voimaantulo_repeals(
        xml,
        "1987/275",
        parent_title="Työllisyyslaki (275/87)",
    )

    got = {
        (_target_section(op), _target_paragraph(op))
        for op in ops
        if op.target_kind == "P"
    }

    assert {("7", None), ("8", None), ("26", 2)} <= got


def test_extract_voimaantulo_repeals_chapter_repeal() -> None:
    xml = _vts_xml("3 luku.")
    ops = extract_voimaantulo_repeals(xml, "1979/925")
    chapter_ops = [o for o in ops if o.target_kind == "L"]
    assert any(_target_section(o) == "3" for o in chapter_ops)
    assert chapter_ops[0].scope_confidence is not None
    # A chapter target has no enclosing chapter segment; the explicit witness
    # still records the parsed target without inventing a parent scope.
    assert chapter_ops[0].scope_confidence.resolved_chapter is None
    assert chapter_ops[0].scope_confidence.rung_id == "explicit_source"


def test_extract_voimaantulo_repeals_returns_empty_when_no_match() -> None:
    xml = _vts_xml("7 §.", parent_num=999, parent_year="2000")
    # Parent is 1979/925 but amendment cites 999/2000
    ops = extract_voimaantulo_repeals(xml, "1979/925")
    assert ops == []


def test_extract_voimaantulo_repeals_skips_fragment_extraction_without_repeal_trigger(monkeypatch) -> None:
    def _fail_fragment_extraction(*_args, **_kwargs):
        raise AssertionError("VTS fragment extraction should be skipped without repeal trigger text")

    monkeypatch.setattr(vts, "_voimaantulo_repeal_fragment_for_parent", _fail_fragment_extraction)
    monkeypatch.setattr(vts, "_force_except_fragments_from_clause", _fail_fragment_extraction)
    diagnostics: list[VtsSourceDiagnostic] = []
    xml = (
        f'<act xmlns="{_AKN_NS}">'
        f'  <body>'
        f'    <section eId="sec_1"><num>1 §</num>'
        f'      <content><p>Tämä laki tulee voimaan 1 päivänä tammikuuta 2025.</p></content>'
        f'    </section>'
        f'  </body>'
        f'</act>'
    ).encode()

    ops = extract_voimaantulo_repeals(xml, "1979/925", source_diagnostics_out=diagnostics)

    assert ops == []
    assert diagnostics == []


def test_extract_voimaantulo_repeals_does_not_mix_parent_citation_from_one_paragraph_with_kumotaan_in_sibling() -> None:
    xml = (
        f'<act xmlns="{_AKN_NS}">'
        f'  <preamble><formula name="enactingClause">säädetään seuraavasti:</formula></preamble>'
        f'  <body>'
        f'    <section eId="sec_52"><num>52 §</num>'
        f'      <subsection eId="sec_52__subsec_1">'
        f'        <paragraph eId="sec_52__subsec_1__para_1"><num>1)</num><content>'
        f'          <p>sovellettaessa kotikuntalain (201/1994) 2 ja 6 a §:ää lapsen synnyttäneeseen äitiin sovelletaan, '
        f'          mitä mainituissa pykälissä säädetään äidistä, ja tämän lain 3 §:n 1 momentissa tarkoitettuun äitiin '
        f'          sovelletaan, mitä mainituissa pykälissä säädetään isästä;</p>'
        f'        </content></paragraph>'
        f'        <paragraph eId="sec_52__subsec_1__para_2"><num>2)</num><content>'
        f'          <p>etu- ja sukunimilain (946/2017) 28 §:n 2 momentin 4 kohtaa sovelletaan myös, jos äitiys kumotaan tämän lain nojalla.</p>'
        f'        </content></paragraph>'
        f'      </subsection>'
        f'    </section>'
        f'  </body>'
        f'</act>'
    ).encode()
    ops = extract_voimaantulo_repeals(xml, "1994/201", parent_title="Kotikuntalaki")
    assert ops == []


def test_extract_voimaantulo_repeals_paragraph_under_kumotaan_intro() -> None:
    xml = (
        f'<act xmlns="{_AKN_NS}">'
        f'  <body>'
        f'    <section eId="sec_25"><num>25 §</num><heading>Voimaantulo</heading>'
        f'      <subsection eId="sec_25__subsec_2">'
        f'        <intro><p>Tällä lailla kumotaan:</p></intro>'
        f'        <paragraph eId="sec_25__subsec_2__para_1"><num>1)</num><content>'
        f'          <p>veronkantolain (611/1978) 2 a ja 3 luku ja 30 §:n 2 ja 3 momentti;</p>'
        f'        </content></paragraph>'
        f'        <paragraph eId="sec_25__subsec_2__para_2"><num>2)</num><content>'
        f'          <p>muun lain (654/1992) 30 ja 32 §.</p>'
        f'        </content></paragraph>'
        f'      </subsection>'
        f'    </section>'
        f'  </body>'
        f'</act>'
    ).encode()

    ops = extract_voimaantulo_repeals(xml, "1978/611", parent_title="Veronkantolaki")

    chapter_labels = {_target_section(op) for op in ops if _target_unit_kind(op) == "chapter"}
    subsection_targets = {
        (_target_section(op), _target_paragraph(op))
        for op in ops
        if _target_unit_kind(op) == "section"
    }
    assert chapter_labels == {"2a", "3"}
    assert subsection_targets == {("30", 2), ("30", 3)}
    assert all(op.voimaantulo_repeal for op in ops)


def test_extract_voimaantulo_repeals_records_paragraphized_unparsed_source() -> None:
    diagnostics: list[VtsSourceDiagnostic] = []
    xml = (
        f'<act xmlns="{_AKN_NS}">'
        f'  <body>'
        f'    <section eId="sec_52"><num>52 §</num>'
        f'      <subsection eId="sec_52__subsec_1">'
        f'        <paragraph eId="sec_52__subsec_1__para_1"><num>1)</num><content>'
        f'          <p>sovellettaessa kotikuntalain (201/1994) 2 ja 6 a §:ää lapsen synnyttäneeseen äitiin sovelletaan.</p>'
        f'        </content></paragraph>'
        f'        <paragraph eId="sec_52__subsec_1__para_2"><num>2)</num><content>'
        f'          <p>etu- ja sukunimilain (946/2017) 28 §:n 2 momentin 4 kohtaa sovelletaan myös, jos äitiys kumotaan.</p>'
        f'        </content></paragraph>'
        f'      </subsection>'
        f'    </section>'
        f'  </body>'
        f'</act>'
    ).encode()

    ops = extract_voimaantulo_repeals(
        xml,
        "1994/201",
        parent_title="Kotikuntalaki",
        source_diagnostics_out=diagnostics,
    )

    assert ops == []
    assert len(diagnostics) == 1
    record = diagnostics[0]
    assert record.rule_id == VTS_PARAGRAPHIZED_FRAGMENT_UNPARSED_RULE_ID
    assert record.reason_code == "paragraphized_repeal_fragment_unparsed"
    assert record.source_statute == "1994/201"
    assert record.phase == "frontend_extraction"
    assert record.family == "source_pathology"
    assert record.strict_disposition == "record"
    assert "whole-container fallback was suppressed" in record.source_reason
    assert record.as_detail()["rule_id"] == VTS_PARAGRAPHIZED_FRAGMENT_UNPARSED_RULE_ID


def test_extract_voimaantulo_repeals_keeps_same_paragraph_citation_repeal_after_cross_paragraph_fix() -> None:
    xml = (
        f'<act xmlns="{_AKN_NS}">'
        f'  <preamble><formula name="enactingClause">säädetään seuraavasti:</formula></preamble>'
        f'  <body>'
        f'    <section eId="sec_52"><num>52 §</num>'
        f'      <subsection eId="sec_52__subsec_1">'
        f'        <paragraph eId="sec_52__subsec_1__para_1"><num>1)</num><content>'
        f'          <p>Tällä lailla kumotaan kotikuntalain (201/1994) 3 §.</p>'
        f'        </content></paragraph>'
        f'        <paragraph eId="sec_52__subsec_1__para_2"><num>2)</num><content>'
        f'          <p>Tämän lain 3 §:n 1 momentissa tarkoitettuun äitiin sovelletaan, mitä mainituissa pykälissä säädetään isästä.</p>'
        f'        </content></paragraph>'
        f'      </subsection>'
        f'    </section>'
        f'  </body>'
        f'</act>'
    ).encode()
    ops = extract_voimaantulo_repeals(xml, "1994/201", parent_title="Kotikuntalaki")
    assert [(_target_section(op), _target_paragraph(op), _target_item(op)) for op in ops] == [("3", None, None)]


def test_extract_voimaantulo_repeals_matches_bare_parent_title() -> None:
    xml = (
        f'<act xmlns="{_AKN_NS}">'
        f'  <preamble><formula name="enactingClause">säädetään seuraavasti:</formula></preamble>'
        f'  <body>'
        f'    <section eId="sec_13"><num>13 §</num>'
        f'      <heading>Voimaantulo</heading>'
        f'      <subsection><content>'
        f'        Tällä lailla kumotaan sosiaalihuoltolain 27 a―27 c §.'
        f'      </content></subsection>'
        f'    </section>'
        f'  </body>'
        f'</act>'
    ).encode()
    ops = extract_voimaantulo_repeals(xml, "1982/710", parent_title="Sosiaalihuoltolaki")
    labels = {_target_section(op) for op in ops}
    assert labels == {"27a", "27b", "27c"}


def test_extract_voimaantulo_repeals_real_corpus_2018_253_does_not_false_repeal_kotikuntalaki_section_3() -> None:
    cs = get_corpus_store()
    xml = cs.read_source("2018/253")
    if xml is None:
        return
    ops = extract_voimaantulo_repeals(xml, "1994/201", parent_title="Kotikuntalaki")
    assert not any(_target_section(op) == "3" and _target_chapter(op) is None for op in ops)


def test_extract_voimaantulo_repeals_real_corpus_1998_532_governed_numbered_list() -> None:
    cs = get_corpus_store()
    xml = cs.read_source("1998/532")
    if xml is None:
        return

    ops = extract_voimaantulo_repeals(xml, "1978/611", parent_title="Veronkantolaki")

    chapter_labels = {_target_section(op) for op in ops if _target_unit_kind(op) == "chapter"}
    subsection_targets = {
        (_target_section(op), _target_paragraph(op))
        for op in ops
        if _target_unit_kind(op) == "section"
    }
    assert chapter_labels == {"2a", "3"}
    assert subsection_targets == {("30", 2), ("30", 3)}


def test_extract_voimaantulo_repeals_application_clause_with_same_paragraph_kumotaan_is_not_a_repeal() -> None:
    """An application clause is not a repeal even when its OWN paragraph carries 'kumotaan'.

    2018/253 (äitiyslaki) §52 "Lain soveltaminen eräissä tapauksissa" reads
    "etu- ja sukunimilain (946/2017) 28 §:n 2 momentin 4 kohtaa sovelletaan myös,
    jos äitiys kumotaan tämän lain nojalla." Here 'kumotaan' means a maternity is
    annulled — it is a subordinate-clause verb, not a repeal enactment, and the
    parent reference is the object of 'sovelletaan'. The cross-paragraph guard
    does not catch this because the citation and 'kumotaan' share one paragraph;
    the enactment-ordering guard must reject it. Accepting it injects a phantom
    REPEAL of 946/2017 §28 mom 2 that strips its kohta from the fold-state IR.
    """
    xml = (
        f'<act xmlns="{_AKN_NS}">'
        f'  <preamble><formula name="enactingClause">säädetään seuraavasti:</formula></preamble>'
        f'  <body>'
        f'    <section eId="sec_52"><num>52 §</num>'
        f'      <heading>Lain soveltaminen eräissä tapauksissa</heading>'
        f'      <subsection eId="sec_52__subsec_1">'
        f'        <intro><p>Jos lapsella tämän lain nojalla on kaksi äitiä:</p></intro>'
        f'        <paragraph eId="sec_52__subsec_1__para_2"><num>2)</num><content>'
        f'          <p>etu- ja sukunimilain (946/2017) 28 §:n 2 momentin 4 kohtaa sovelletaan myös, jos äitiys kumotaan tämän lain nojalla.</p>'
        f'        </content></paragraph>'
        f'      </subsection>'
        f'    </section>'
        f'  </body>'
        f'</act>'
    ).encode()
    ops = extract_voimaantulo_repeals(xml, "2017/946", parent_title="etu- ja sukunimilaki")
    assert ops == []


def test_extract_voimaantulo_repeals_real_corpus_2018_253_does_not_false_repeal_etusukunimilaki() -> None:
    cs = get_corpus_store()
    xml = cs.read_source("2018/253")
    if xml is None:
        return
    ops = extract_voimaantulo_repeals(xml, "2017/946", parent_title="etu- ja sukunimilaki")
    assert ops == []


def test_extract_voimaantulo_repeals_force_except_clause_marks_excluded_section() -> None:
    xml = (
        f'<act xmlns="{_AKN_NS}">'
        f'  <preamble><formula name="enactingClause">muutetaan haastemieslain (505/1986) 7 §.</formula></preamble>'
        f'  <body>'
        f'    <hcontainer eId="entryIntoForce" name="entryIntoForce">'
        f'      <content>'
        f'        <p>Tämä laki tulee voimaan 1 päivänä tammikuuta 2025.</p>'
        f'        <p>Haastemiesasetus (506/1986) jää sen 2 §:ää lukuun ottamatta voimaan tämän lain tullessa voimaan.</p>'
        f'      </content>'
        f'    </hcontainer>'
        f'  </body>'
        f'</act>'
    ).encode()
    ops = extract_voimaantulo_repeals(xml, "1986/506", parent_title="Haastemiesasetus")
    assert len(ops) == 1
    op = ops[0]
    assert op.op_type == "REPEAL"
    assert op.target_kind == "P"
    assert _target_section(op) == "2"
    assert _target_paragraph(op) is None
    assert op.voimaantulo_repeal is True


def test_extract_voimaantulo_repeals_matches_conclusions_paragraph_repeal_clause() -> None:
    xml = (
        f'<act xmlns="{_AKN_NS}">'
        f'  <preamble><formula name="enactingClause">säädetään seuraavasti:</formula></preamble>'
        f'  <body>'
        f'    <section eId="sec_1"><num>1 §</num><subsection><content><p>Pääsisältö.</p></content></subsection></section>'
        f'  </body>'
        f'  <conclusions>'
        f'    <p>Tämä laki tulee voimaan 1 päivänä maaliskuuta 1946. '
        f'    Sillä kumotaan eräistä naapuruussuhteista 13 päivänä helmikuuta 1920 annetun lain 6 §.</p>'
        f'  </conclusions>'
        f'</act>'
    ).encode()
    ops = extract_voimaantulo_repeals(
        xml,
        "1920/26",
        parent_title="Laki eräistä naapuruussuhteista",
    )
    assert len(ops) == 1
    op = ops[0]
    assert _target_section(op) == "6"
    assert op.target_kind == "P"
    assert op.voimaantulo_repeal is True


def test_extract_voimaantulo_repeals_matches_parent_title_with_trailing_period() -> None:
    xml = (
        f'<act xmlns="{_AKN_NS}">'
        f'  <preamble><formula name="enactingClause">säädetään seuraavasti:</formula></preamble>'
        f'  <conclusions>'
        f'    <p>Sillä kumotaan eräistä naapuruussuhteista 13 päivänä helmikuuta 1920 annetun lain 6 §.</p>'
        f'  </conclusions>'
        f'</act>'
    ).encode()
    ops = extract_voimaantulo_repeals(
        xml,
        "1920/26",
        parent_title="Laki eräistä naapuruussuhteista.",
    )
    assert len(ops) == 1
    assert _target_section(ops[0]) == "6"


def test_extract_voimaantulo_repeals_does_not_bleed_into_dated_other_statute_after_parent_title() -> None:
    xml = (
        f'<act xmlns="{_AKN_NS}">'
        f'  <preamble><formula name="enactingClause">säädetään seuraavasti:</formula></preamble>'
        f'  <conclusions>'
        f'    <p>Sillä kumotaan eräistä naapuruussuhteista 13 päivänä helmikuuta 1920 annetun lain 6 § '
        f'    ja 3 päivänä toukokuuta 1927 annetun tielain 9 §:n 1 momentti.</p>'
        f'  </conclusions>'
        f'</act>'
    ).encode()
    ops = extract_voimaantulo_repeals(
        xml,
        "1920/26",
        parent_title="Laki eräistä naapuruussuhteista.",
    )
    got = {(_target_section(op), _target_paragraph(op)) for op in ops}
    assert got == {("6", None)}


def test_extract_voimaantulo_repeals_returns_empty_for_bad_xml() -> None:
    ops = extract_voimaantulo_repeals(b"<not valid xml", "1979/925")
    assert ops == []


def test_extract_voimaantulo_repeals_records_bad_xml_source_diagnostic() -> None:
    diagnostics: list[VtsSourceDiagnostic] = []
    ops = extract_voimaantulo_repeals(
        b"<not valid xml",
        "1979/925",
        source_diagnostics_out=diagnostics,
    )

    assert ops == []
    assert len(diagnostics) == 1
    record = diagnostics[0]
    assert record.rule_id == VTS_SOURCE_DIAGNOSTIC_RULE_ID
    assert record.reason_code == "xml_syntax_error"
    assert record.source_statute == "1979/925"
    assert record.phase == "frontend_extraction"
    assert record.family == "source_pathology"
    assert record.strict_disposition == "record"
    assert record.as_detail()["reason_code"] == "xml_syntax_error"
    assert record.as_detail()["source_statute"] == "1979/925"


def test_extract_voimaantulo_repeals_records_empty_vts_source_diagnostic() -> None:
    diagnostics: list[VtsSourceDiagnostic] = []
    ops = extract_voimaantulo_repeals(
        b"<akn><body><p>no legal containers here</p></body></akn>",
        "1979/925",
        source_diagnostics_out=diagnostics,
    )

    assert ops == []
    assert [record.reason_code for record in diagnostics] == ["no_candidate_containers"]


def test_extract_voimaantulo_repeals_all_ops_are_repeal_type() -> None:
    xml = _vts_xml("3, 4 ja 5 §.")
    ops = extract_voimaantulo_repeals(xml, "1979/925")
    assert all(o.op_type == "REPEAL" for o in ops)


def test_extract_voimaantulo_repeals_deduplicates_labels() -> None:
    # Construct XML where same section appears twice (e.g. range + single)
    xml = _vts_xml("3–5 § sekä 4 §.")
    ops = extract_voimaantulo_repeals(xml, "1979/925")
    labels = [_target_section(o) for o in ops if o.target_kind == "P"]
    assert len(labels) == len(set(labels)), "Duplicate labels found"


def test_extract_voimaantulo_repeals_subsection_target() -> None:
    xml = _vts_xml("6 §:n 1 momentti.")
    ops = extract_voimaantulo_repeals(xml, "1979/925")
    assert len(ops) == 1
    op = ops[0]
    assert op.target_kind == "P"
    assert _target_section(op) == "6"
    assert _target_paragraph(op) == 1
    assert _target_item(op) is None
    assert op.voimaantulo_repeal is True


def test_extract_voimaantulo_repeals_subsection_item_target() -> None:
    xml = _vts_xml("6 §:n 1 momentin 3 kohta.")
    ops = extract_voimaantulo_repeals(xml, "1979/925")
    assert len(ops) == 1
    op = ops[0]
    assert op.target_kind == "P"
    assert _target_section(op) == "6"
    assert _target_paragraph(op) == 1
    assert _target_item(op) == "3"


def test_extract_voimaantulo_repeals_records_skipped_alakohta_target() -> None:
    xml = _vts_xml("6 §:n 1 momentin 3 kohdan a alakohta.")
    skipped: list[VtsSkippedTarget] = []
    ops = extract_voimaantulo_repeals(xml, "1979/925", skipped_targets_out=skipped)

    assert ops == []
    assert len(skipped) == 1
    record = skipped[0]
    assert record.rule_id == VTS_SKIPPED_TARGET_RULE_ID
    assert record.reason_code == "unsupported_subitem_target"
    assert record.source_statute == "1979/925"
    assert record.target_section == "6"
    assert record.target_paragraph == 1
    assert record.target_item == "3"
    assert record.target_subitem == "a"
    assert record.blocking is False
    assert record.strict_disposition == "record"
    assert record.quirks_disposition == "record"
    assert get_finding_spec(record.rule_id) is not None
    assert record.as_detail()["reason_code"] == "unsupported_subitem_target"
    assert record.as_detail()["source_statute"] == "1979/925"
    assert record.as_detail()["strict_disposition"] == "record"
    assert record.as_detail()["quirks_disposition"] == "record"


def test_extract_voimaantulo_repeals_parses_kohta_without_momentin() -> None:
    # ``6 §:n 3 kohta`` (a kohta named directly under the §, with no ``momentin``)
    # is now parsed by the free-text grammar driver as section 6, kohta 3 — not
    # collapsed to an unsafe bare whole-section repeal the way the legacy
    # parallel-regex parser had to (it could not reach the kohta without a
    # ``momentin`` prefix and self-suppressed the bare section). The precise
    # kohta target is emitted, no skip record is needed.
    xml = _vts_xml("6 §:n 3 kohta.")
    skipped: list[VtsSkippedTarget] = []
    ops = extract_voimaantulo_repeals(xml, "1979/925", skipped_targets_out=skipped)

    assert skipped == []
    assert len(ops) == 1
    op = ops[0]
    assert op.target_kind == "P"
    assert _target_section(op) == "6"
    assert _target_paragraph(op) is None
    assert _target_item(op) == "3"
    assert op.voimaantulo_repeal is True


def test_extract_voimaantulo_repeals_keeps_chapter_scope_across_grouped_refs() -> None:
    xml = _vts_xml(
        "2 luvun 5 § ja 7 §:n 2 momentti, 4 luvun 4 §:n 2 momentti, 5 §:n 3 momentti, "
        "6 §:n 2 momentti ja 8 §:n 3 momentti, 5 luvun 5 §."
    )
    ops = extract_voimaantulo_repeals(xml, "1979/925")

    got = {
        (_target_section(op), _target_chapter(op), _target_paragraph(op))
        for op in ops
        if op.target_kind == "P"
    }

    assert ("5", "2", None) in got
    assert ("7", "2", 2) in got
    assert ("4", "4", 2) in got
    assert ("5", "4", 3) in got
    assert ("6", "4", 2) in got
    assert ("8", "4", 3) in got
    assert ("5", "5", None) in got
    section_ops = [op for op in ops if op.target_kind == "P"]
    assert section_ops
    for op in section_ops:
        assert op.scope_confidence is not None
        assert op.scope_confidence.rung_id == "explicit_source"


# ---------------------------------------------------------------------------
# _parent_title_variants — "laki "-prefix genitive form
# ---------------------------------------------------------------------------


def test_parent_title_variants_laki_prefix_generates_genitive_form() -> None:
    # "Laki X:stä" → also "X:stä annetun lain" (cross-statute prose form)
    variants = _parent_title_variants("Laki sosiaalihuollon asiakkaan asemasta ja oikeuksista")
    assert "laki sosiaalihuollon asiakkaan asemasta ja oikeuksista" in variants
    assert "sosiaalihuollon asiakkaan asemasta ja oikeuksista annetun lain" in variants


def test_parent_title_variants_laki_prefix_no_duplicate() -> None:
    variants = _parent_title_variants("Laki X:stä")
    assert len(variants) == len(set(variants))


def test_parent_title_variants_non_laki_prefix_unchanged() -> None:
    # A title that doesn't start with "laki " should not get the genitive form
    variants = _parent_title_variants("Sosiaalihuoltolaki")
    assert "sosiaalihuoltolaki" in variants
    # "Sosiaalihuoltolaki" ends with "laki" → also generates "sosiaalihuoltolain"
    assert "sosiaalihuoltolain" in variants
    # But NOT " annetun lain" (because it doesn't start with "laki ")
    assert not any("annetun lain" in v for v in variants)


def test_parent_title_variants_strip_trailing_statute_citation_parenthetical() -> None:
    variants = _parent_title_variants("Työllisyyslaki (275/87)")

    assert "työllisyyslaki (275/87)" in variants
    assert "työllisyyslaki" in variants
    assert "työllisyyslain" in variants


# ---------------------------------------------------------------------------
# extract_voimaantulo_repeals — title-only cross-statute repeal (2023/739 pattern)
# ---------------------------------------------------------------------------


def test_extract_voimaantulo_repeals_title_only_laki_prefix_pattern() -> None:
    """Repeal text uses '<rest> annetun lain' form without a statute citation.

    This mirrors 2023/739 which repeals 24§ and 24a§ of 2000/812 via:
      "sosiaalihuollon asiakkaan asemasta ja oikeuksista annetun lain 24 ja 24 a §"
    """
    xml = (
        f'<act xmlns="{_AKN_NS}">'
        f'  <preamble><formula name="enactingClause">säädetään:</formula></preamble>'
        f'  <body>'
        f'    <section eId="sec_15"><num>15 §</num>'
        f'      <heading>Voimaantulo ja siirtymäsäännökset</heading>'
        f'      <subsection><content>'
        f'        Tällä lailla kumotaan potilaan asemasta ja oikeuksista annetun lain 11 §'
        f'        ja sosiaalihuollon asiakkaan asemasta ja oikeuksista annetun lain'
        f'        24 ja 24 a §, sellaisina kuin ne ovat, 24 § osaksi laissa 603/2022'
        f'        ja 24 a § laissa 290/2016.'
        f'      </content></subsection>'
        f'    </section>'
        f'  </body>'
        f'</act>'
    ).encode()
    ops = extract_voimaantulo_repeals(
        xml,
        "2000/812",
        parent_title="Laki sosiaalihuollon asiakkaan asemasta ja oikeuksista",
    )
    labels = {_target_section(op) for op in ops}
    assert "24" in labels, f"24§ not in ops: {labels}"
    assert "24a" in labels, f"24a§ not in ops: {labels}"


def test_extract_voimaantulo_repeals_title_only_with_dated_annetun_lain_phrase() -> None:
    xml = (
        f'<act xmlns="{_AKN_NS}">'
        f'  <preamble><formula name="enactingClause">säädetään:</formula></preamble>'
        f'  <body>'
        f'    <section eId="sec_1"><num>1 §</num>'
        f'      <heading>Voimaantulo</heading>'
        f'      <subsection><content>'
        f'        Tällä lailla kumotaan avioliittolain voimaanpanosta 13 päivänä kesäkuuta1929 annetun lain 6 §:n 1 momentti,'
        f'        sellaisena kuin se on 15 päivänä tammikuuta 1971 annetussa laissa (21/71).'
        f'      </content></subsection>'
        f'    </section>'
        f'  </body>'
        f'</act>'
    ).encode()
    ops = extract_voimaantulo_repeals(
        xml,
        "1929/235",
        parent_title="Laki avioliittolain voimaanpanosta",
    )
    assert len(ops) == 1
    op = ops[0]
    assert _target_section(op) == "6"
    assert _target_paragraph(op) == 1


def test_extract_voimaantulo_repeals_does_not_bleed_into_following_sentence() -> None:
    xml = (
        f'<act xmlns="{_AKN_NS}">'
        f'  <preamble><formula name="enactingClause">säädetään:</formula></preamble>'
        f'  <body>'
        f'    <section eId="sec_12"><num>12 §</num>'
        f'      <heading>Voimaantulo</heading>'
        f'      <subsection><content>'
        f'        Tällä lailla kumotaan avioliittolain voimaanpanosta 13 päivänä kesäkuuta 1929 annetun lain (235/29) 6 §:n 1 ja 2 momentti.'
        f'        Sovellettaessa tätä lakia sellaisen lapsen osalta, joka on syntynyt ennen 1 päivää tammikuuta 1958, on 4 §:n 2 momentissa säädetty kolmen vuoden aika luettava sanotusta päivästä.'
        f'      </content></subsection>'
        f'    </section>'
        f'  </body>'
        f'</act>'
    ).encode()
    ops = extract_voimaantulo_repeals(
        xml,
        "1929/235",
        parent_title="Laki avioliittolain voimaanpanosta",
    )
    got = {(_target_section(op), _target_paragraph(op), _target_item(op)) for op in ops}
    assert got == {("6", 1, None), ("6", 2, None)}


def test_extract_voimaantulo_repeals_ignores_repealed_amendment_act_reference() -> None:
    xml = (
        f'<act xmlns="{_AKN_NS}">'
        f'  <preamble><formula name="enactingClause">säädetään:</formula></preamble>'
        f'  <body>'
        f'    <section eId="sec_1"><num>1 §</num>'
        f'      <heading>Voimaantulo</heading>'
        f'      <subsection><content>'
        f'        Tällä lailla kumotaan Harmaan talouden selvitysyksiköstä annetun lain'
        f'        6 §:n muuttamisesta annettu laki (923/2017).'
        f'      </content></subsection>'
        f'    </section>'
        f'  </body>'
        f'</act>'
    ).encode()

    ops = extract_voimaantulo_repeals(
        xml,
        "2010/1207",
        parent_title="Laki Harmaan talouden selvitysyksiköstä",
    )

    assert ops == []


def test_extract_voimaantulo_repeals_ignores_amending_law_title_cited_by_number() -> None:
    """A repeal of an amending law (``laki <master> N §:n muuttamisesta (XXXX/YY)``)
    must not emit a phantom ``REPEAL N §`` against the master statute.

    Mirrors 2022/939, which repeals two amending laws of 2018/53:
      "Tällä lailla kumotaan laki tulotietojärjestelmästä annetun lain 13 §:n
       muuttamisesta (679/2022) ja laki tulotietojärjestelmästä annetun lain 13 §:n
       väliaikaisesta muuttamisesta annettu laki (22/2022)."

    The ``13 §`` belongs to each amending law's *own title* (terminated by its own
    "(XXXX/YYYY)" citation), not to section 13 of the master statute. Extracting a
    ``REPEAL 13 §`` here gutted the master's §13 content.
    """
    xml = (
        f'<act xmlns="{_AKN_NS}">'
        f'  <preamble><formula name="enactingClause">säädetään:</formula></preamble>'
        f'  <body>'
        f'    <section eId="sec_1"><num>1 §</num>'
        f'      <subsection><content>'
        f'        Tällä lailla kumotaan laki tulotietojärjestelmästä annetun lain 13 §:n'
        f'        muuttamisesta (679/2022) ja laki tulotietojärjestelmästä annetun lain'
        f'        13 §:n väliaikaisesta muuttamisesta annettu laki (22/2022).'
        f'      </content></subsection>'
        f'    </section>'
        f'    <section eId="sec_2"><num>2 §</num>'
        f'      <subsection><content>Tämä laki tulee voimaan 1 päivänä tammikuuta 2023.</content></subsection>'
        f'    </section>'
        f'  </body>'
        f'</act>'
    ).encode()

    ops = extract_voimaantulo_repeals(
        xml,
        "2018/53",
        parent_title="Laki tulotietojärjestelmästä",
    )

    assert ops == [], f"phantom master repeal emitted: {[(o.op_type, _target_section(o)) for o in ops]}"


def test_extract_voimaantulo_repeals_still_extracts_genuine_master_section_repeal() -> None:
    """The amending-law guard must not suppress a genuine master-section repeal.

    ``Tällä lailla kumotaan <master title> N §`` (no "muuttamisesta" amending-law
    title around the §) still repeals section N of the master statute.
    """
    xml = (
        f'<act xmlns="{_AKN_NS}">'
        f'  <preamble><formula name="enactingClause">säädetään:</formula></preamble>'
        f'  <body>'
        f'    <section eId="sec_1"><num>1 §</num>'
        f'      <subsection><content>'
        f'        Tällä lailla kumotaan tulotietojärjestelmästä annetun lain 13 §.'
        f'      </content></subsection>'
        f'    </section>'
        f'  </body>'
        f'</act>'
    ).encode()

    ops = extract_voimaantulo_repeals(
        xml,
        "2018/53",
        parent_title="Laki tulotietojärjestelmästä",
    )

    labels = {(op.op_type, _target_section(op)) for op in ops}
    assert ("REPEAL", "13") in labels, f"genuine master §13 repeal lost: {labels}"


def test_extract_voimaantulo_repeals_parses_owned_bytes_once(monkeypatch) -> None:
    """One partition reads the same bytes in fragment search and the miss diagnostic.

    The miss path used to parse those bytes once per reader. A caller that
    already holds ``parse_corpus_xml`` of the same bytes does not parse again.
    """
    calls = {"n": 0}
    real_parse = vts.parse_corpus_xml

    def _counting_parse(xml_bytes: bytes, *args, **kwargs):
        calls["n"] += 1
        return real_parse(xml_bytes, *args, **kwargs)

    monkeypatch.setattr(vts, "parse_corpus_xml", _counting_parse)
    xml = _vts_xml("7 §.", parent_num=999, parent_year="2000")

    ops = extract_voimaantulo_repeals(xml, "1979/925")

    assert ops == []
    assert calls["n"] == 1

    calls["n"] = 0
    parsed = real_parse(xml)
    reused = extract_voimaantulo_repeals(xml, "1979/925", parsed_tree=parsed)

    assert reused == []
    assert calls["n"] == 0


def _two_clause_vts(first: str, second: str, *, parent_num: int = 925, parent_year: str = "1979") -> bytes:
    return (
        f'<act xmlns="{_AKN_NS}">'
        f"  <body>"
        f'    <section eId="sec_a"><num>8 §</num>'
        f"      <subsection><content>"
        f"        <p>{first}</p>"
        f"      </content></subsection>"
        f"    </section>"
        f'    <section eId="sec_b"><num>9 §</num>'
        f"      <subsection><content>"
        f"        <p>{second}</p>"
        f"      </content></subsection>"
        f"    </section>"
        f"  </body>"
        f"</act>"
    ).encode()


def test_extract_voimaantulo_repeals_keeps_every_operative_clause() -> None:
    cite = f"({925}/{1979})"
    forward = _two_clause_vts(
        f"Tällä lailla kumotaan {cite} 2 §.",
        f"Tällä lailla kumotaan {cite} 3 §.",
    )
    reverse = _two_clause_vts(
        f"Tällä lailla kumotaan {cite} 3 §.",
        f"Tällä lailla kumotaan {cite} 2 §.",
    )
    assert {_target_section(op) for op in extract_voimaantulo_repeals(forward, "1979/925")} == {"2", "3"}
    assert {_target_section(op) for op in extract_voimaantulo_repeals(reverse, "1979/925")} == {"2", "3"}


def test_extract_voimaantulo_repeals_accounts_for_an_unsupported_following_clause() -> None:
    cite = "(925/1979)"
    xml = _two_clause_vts(
        f"Tällä lailla kumotaan {cite} 2 §.",
        f"Tällä lailla kumotaan {cite} jotain jota ei voi jäsentää.",
    )
    diagnostics: list[VtsSourceDiagnostic] = []
    ops = extract_voimaantulo_repeals(xml, "1979/925", source_diagnostics_out=diagnostics)
    assert {_target_section(op) for op in ops} == {"2"}
    assert [record.reason_code for record in diagnostics] == ["operative_repeal_clause_unaccounted"]


def test_extract_voimaantulo_repeals_does_not_repeal_units_excluded_from_the_whole_law() -> None:
    diagnostics: list[VtsSourceDiagnostic] = []
    xml = _vts_xml("lukuun ottamatta sen 2 ja 3 §:ää.")
    ops = extract_voimaantulo_repeals(xml, "1979/925", source_diagnostics_out=diagnostics)
    assert ops == []
    assert [record.reason_code for record in diagnostics] == ["whole_law_repeal_complement_unresolved"]

    item_xml = _vts_xml("lukuun ottamatta sen 2 §:n 1 momenttia.")
    item_diagnostics: list[VtsSourceDiagnostic] = []
    item_ops = extract_voimaantulo_repeals(
        item_xml,
        "1979/925",
        source_diagnostics_out=item_diagnostics,
    )
    assert item_ops == []
    assert [record.reason_code for record in item_diagnostics] == [
        "whole_law_repeal_complement_unresolved"
    ]


def test_extract_voimaantulo_repeals_still_repeals_units_excluded_from_remaining_in_force() -> None:
    xml = (
        f'<act xmlns="{_AKN_NS}">'
        f"  <body>"
        f'    <section eId="sec_1"><num>1 §</num><subsection><content>'
        f"      <p>Haastemiesasetus (506/1986) jää sen 2 ja 3 §:ää lukuun ottamatta voimaan.</p>"
        f"    </content></subsection></section>"
        f"  </body></act>"
    ).encode()
    ops = extract_voimaantulo_repeals(xml, "1986/506", parent_title="Haastemiesasetus")
    assert {_target_section(op) for op in ops} == {"2", "3"}


def _vts_section(*subsections: str, section_id: str = "sec_14", num: str = "14 §") -> str:
    return f'<section eId="{section_id}"><num>{num}</num>{"".join(subsections)}</section>'


def _vts_act(*sections: str) -> bytes:
    return (
        f'<act xmlns="{_AKN_NS}"><body>{"".join(sections)}</body></act>'
    ).encode()


def _inline_subsection(text: str) -> str:
    return f"<subsection><content><p>{text}</p></content></subsection>"


def _repeal_list_subsection(item: str) -> str:
    return (
        "<subsection><intro><p>Tällä lailla kumotaan:</p></intro>"
        f'<paragraph><num>1)</num><content><p>{item}</p></content></paragraph>'
        "</subsection>"
    )


def _marker_list_subsections(item: str) -> str:
    return (
        "<subsection><content><p>Tämä laki kumoaa:</p></content></subsection>"
        "<subsection>"
        f'<paragraph><num>1)</num><content><p>{item}</p></content></paragraph>'
        "</subsection>"
    )


def _paragraph_subsection(text: str) -> str:
    return (
        "<subsection>"
        f'<paragraph><num>1)</num><content><p>{text}</p></content></paragraph>'
        "</subsection>"
    )


def _precompile_history_sections(
    xml: bytes,
    parent_id: str,
    parent_title: str = "",
) -> dict[str, str]:
    """Return section label to history raw text via the precompile VTS receiver."""
    ops = extract_vts_repeals_fallback(
        "säädetään seuraavasti:",
        xml,
        parent_id,
        parent_title,
        None,
    )
    assert ops is not None
    found: dict[str, str] = {}
    for op in ops:
        assert op.lo is not None
        assert op.lo.action is StructuralAction.REPEAL
        assert op.lo.source is not None
        section = next(label for kind, label in op.lo.target.path if kind == "section")
        found[section] = op.lo.source.raw_text
    return found


def test_mixed_inline_and_list_repeals_reach_precompile_history() -> None:
    """An inline repeal and a list item in one section both survive every order."""
    cite = "(925/1979)"
    inline = _inline_subsection(f"Tällä lailla kumotaan lain {cite} 2 §.")
    active = _inline_subsection(f"Tämä laki kumoaa lain {cite} 2 §.")
    listed = _repeal_list_subsection(f"saman lain {cite} 3 §.")
    marker = _marker_list_subsections(f"saman lain {cite} 3 §.")
    shapes = (
        (inline, listed),
        (listed, inline),
        (active, listed),
        (listed, active),
        (inline, marker),
        (marker, inline),
    )
    for parts in shapes:
        history = _precompile_history_sections(_vts_act(_vts_section(*parts)), "1979/925")
        assert set(history) == {"2", "3"}
        assert "3" not in history["2"]
        assert "2" not in history["3"]


def test_ordinary_repeal_does_not_suppress_retain_except_clause() -> None:
    """Retain-except stays in the clause population beside an ordinary repeal."""
    ordinary = "Tällä lailla kumotaan (506/1986) 4 §."
    retain = "Haastemiesasetus (506/1986) jää sen 2 §:ää lukuun ottamatta voimaan."
    shapes = (
        _vts_act(_vts_section(_inline_subsection(ordinary), _inline_subsection(retain))),
        _vts_act(_vts_section(_inline_subsection(retain), _inline_subsection(ordinary))),
        _vts_act(
            _vts_section(
                f"<subsection><content><p>{ordinary}</p><p>{retain}</p></content></subsection>"
            )
        ),
        _vts_act(
            _vts_section(
                f"<subsection><content><p>{retain}</p><p>{ordinary}</p></content></subsection>"
            )
        ),
        _vts_act(
            _vts_section(_inline_subsection(ordinary), section_id="sec_a"),
            _vts_section(_inline_subsection(retain), section_id="sec_b", num="15 §"),
        ),
        _vts_act(
            _vts_section(_inline_subsection(retain), section_id="sec_a"),
            _vts_section(_inline_subsection(ordinary), section_id="sec_b", num="15 §"),
        ),
        _vts_act(_vts_section(_paragraph_subsection(ordinary), _inline_subsection(retain))),
        _vts_act(_vts_section(_inline_subsection(retain), _paragraph_subsection(ordinary))),
        _vts_act(_vts_section(_paragraph_subsection(retain), _inline_subsection(ordinary))),
        _vts_act(_vts_section(_inline_subsection(ordinary), _paragraph_subsection(retain))),
    )
    for xml in shapes:
        history = _precompile_history_sections(xml, "1986/506", "Haastemiesasetus")
        assert set(history) == {"2", "4"}
        assert "4" not in history["2"]
        assert "2" not in history["4"]


def test_mixed_list_does_not_authorize_a_sibling_subordinate_clause() -> None:
    application = _inline_subsection(
        "etu- ja sukunimilain (946/2017) 28 §:n 2 momentin 4 kohtaa sovelletaan myös, "
        "jos äitiys kumotaan tämän lain nojalla."
    )
    listed = _repeal_list_subsection("saman lain (925/1979) 3 §.")
    for parts in ((application, listed), (listed, application)):
        xml = _vts_act(_vts_section(*parts))
        assert _precompile_history_sections(xml, "2017/946", "etu- ja sukunimilaki") == {}
        assert set(_precompile_history_sections(xml, "1979/925")) == {"3"}


def test_mixed_unresolved_clause_is_explicit_beside_a_list_item() -> None:
    unresolved = _inline_subsection("Tällä lailla kumotaan (925/1979) jotain jota ei voi jäsentää.")
    listed = _repeal_list_subsection("saman lain (925/1979) 3 §.")
    whole_law = _inline_subsection("Tällä lailla kumotaan (925/1979) lukuun ottamatta sen 5 §:ää.")
    for kept, dropped, reason in (
        (listed, unresolved, "operative_repeal_clause_unaccounted"),
        (unresolved, listed, "operative_repeal_clause_unaccounted"),
        (listed, whole_law, "whole_law_repeal_complement_unresolved"),
        (whole_law, listed, "whole_law_repeal_complement_unresolved"),
    ):
        xml = _vts_act(_vts_section(kept, dropped))
        history = _precompile_history_sections(xml, "1979/925")
        assert set(history) == {"3"}
        partition = extract_voimaantulo_repeals_partition(xml, "1979/925")
        assert {_target_section(op) for op in partition.accepted()} == {"3"}
        assert [record.reason_code for record in partition.source_diagnostics] == [reason]
        assert partition.skipped_targets == ()
        assert partition.residuals
