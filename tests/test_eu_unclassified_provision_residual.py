"""An EU instruction ARTICLE with no verb the grammar lowers is a blocking residual.

Absence of a known amendment verb does not show that an article leaves the base
act untouched: "Annex I to Regulation (EU) No 965/2012 is corrected in accordance
with Annex II" (32021R1296) and "Annex 7 ... shall be supplemented with the
volumes" (32005R2175) amend their base acts without any verb from the lowering
grammar. Such an article is ``eu_fmx4_grammar_unclassified_provision``: blocking,
strict ``block``, carrying its clause text, so a replay that cannot lower it is
refused instead of silently omitting the amendment.
"""

from pathlib import Path

import pytest
from farchive import Farchive

from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.temporal import TemporalEvent, TemporalOperationSelector, TemporalScope
from lawvm.eu.fmx4_amendment_grammar import lower_amending_act
from lawvm.eu.pipeline import EUReplayPipeline
from lawvm.tools import eu_replay
from lawvm.tools.eu_anchor_manifest import _default_db, _fetch_fmx4_bytes

_UNCLASSIFIED = "eu_fmx4_grammar_unclassified_provision"
_BASE = "32016R0044"

_SUPPLEMENTED = b"""<?xml version="1.0"?>
<ACT><ENACTING.TERMS>
  <ARTICLE><TI.ART>Article 1</TI.ART>
    <ALINEA>Article 5 of Regulation (EU) 2016/44 is supplemented by the following sentence: the Council shall report annually.</ALINEA>
  </ARTICLE>
</ENACTING.TERMS></ACT>"""

_REPLACED = b"""<?xml version="1.0"?>
<ACT><ENACTING.TERMS>
  <ARTICLE><TI.ART>Article 1</TI.ART>
    <ALINEA><P>Article 5 of Regulation (EU) 2016/44 is replaced by the following:</P>
      <QUOT.S><ARTICLE><TI.ART><QUOT.START/>Article 5</TI.ART>
        <ALINEA>The Council shall report.<QUOT.END/></ALINEA></ARTICLE></QUOT.S>
    </ALINEA>
  </ARTICLE>
</ENACTING.TERMS></ACT>"""

_FOREIGN = b"""<?xml version="1.0"?>
<ACT><ENACTING.TERMS>
  <ARTICLE><TI.ART>Article 1</TI.ART>
    <ALINEA>In Council Regulation (EU) No 356/2010, Article 4 is replaced by the following:</ALINEA>
    <QUOT.S><ARTICLE><TI.ART>Article 4</TI.ART><ALINEA>Foreign body.</ALINEA></ARTICLE></QUOT.S>
  </ARTICLE>
</ENACTING.TERMS></ACT>"""

requires_eu_archive = pytest.mark.skipif(
    not _default_db().exists(), reason="EU Cellar Farchive absent"
)


def _baseline() -> IRStatute:
    return IRStatute(
        statute_id=_BASE,
        title="baseline",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="5", text="Article 5 stands."),
                IRNode(kind=IRNodeKind.SECTION, label="6", text="Article 6 stands."),
            ),
        ),
    )


def _replay(
    monkeypatch, tmp_path: Path, acts: dict[str, bytes], *, base: str = _BASE,
    temporal_events: tuple[TemporalEvent, ...] = (),
):
    (tmp_path / f"{base}_baseline.xhtml").write_text("<dummy/>")
    monkeypatch.setattr(
        EUReplayPipeline, "discover_affecting_acts", lambda _self, _celex: sorted(acts)
    )

    def fetch(_self, celex: str, role: str):
        path = tmp_path / f"{celex}.fmx4"
        path.write_bytes(acts[celex])
        return path

    monkeypatch.setattr(EUReplayPipeline, "_fetch_source", fetch)
    monkeypatch.setattr(
        "lawvm.eu.pipeline.parse_eu_regulation_ir", lambda _path, celex: _baseline()
    )
    return EUReplayPipeline(cache_dir=tmp_path).replay_statute(
        base,
        cutoff_date="2020-02-01" if temporal_events else None,
        temporal_events=temporal_events,
    )


def _unclassified_rows(result):
    return [row for row in result.adjudications if row.kind == _UNCLASSIFIED]


def test_out_of_grammar_verb_refuses_the_replay_with_the_clause(monkeypatch, tmp_path) -> None:
    result = _replay(
        monkeypatch,
        tmp_path,
        {"32020R0001": _REPLACED, "32020R0002": _SUPPLEMENTED},
    )

    assert result.replayed is None
    assert result.error and _UNCLASSIFIED in result.error
    (row,) = _unclassified_rows(result)
    assert row.blocking is True
    assert row.phase == "extraction"
    assert row.source_statute == "32020R0002"
    assert row.detail["strict_disposition"] == "block"
    assert "is supplemented by the following sentence" in row.detail["detail"]["source_excerpt"]
    # The lowered replace op is conserved on the refused result, not applied.
    assert [str(op.target) for op in result.ops] == ["article:5"]
    assert eu_replay._success_refusal(result)


def test_lowered_verb_and_foreign_target_are_not_unclassified() -> None:
    replaced = lower_amending_act(_REPLACED, "32020R0001", base_celex=_BASE)
    foreign = lower_amending_act(_FOREIGN, "32020R0003", base_celex=_BASE)

    assert [op.witness_rule_id for op in replaced.ops] == ["EU_FMX4.WHOLE_ARTICLE_REPLACE"]
    assert replaced.diagnostics == []
    assert [d.family for d in foreign.diagnostics] == ["foreign_target"]


def test_foreign_target_skip_stays_non_blocking(tmp_path) -> None:
    pipeline = EUReplayPipeline(cache_dir=tmp_path)

    assert pipeline._compile_formex(_FOREIGN, "32020R0003", _BASE).ops == []
    assert pipeline._compile_formex(_SUPPLEMENTED, "32020R0002", _BASE).ops == []

    by_rule = {d.rule_id: d for d in pipeline.diagnostics}
    assert by_rule["eu_fmx4_grammar_foreign_target_instruction"].blocking is False
    assert by_rule[_UNCLASSIFIED].blocking is True
    assert by_rule[_UNCLASSIFIED].strict_disposition == "block"


_PUBLICATION_CLAUSE = (
    b"This Regulation shall enter into force on the third day following that of its publication in the "
    b'<HT TYPE="ITALIC">Official Journal of the European Union</HT>.'
)
_APPLICATION_CLAUSE = (
    b"<P>This Regulation shall apply from "
    b'<DATE ISO="20240201">1 February 2024</DATE>.</P>'
)
_PUBLICATION_AND_APPLICATION = (
    b"<P>" + _PUBLICATION_CLAUSE.replace(b"the third day following that of", b"the day of") + b"</P>"
    + _APPLICATION_CLAUSE
)
_FINAL_ARTICLE = (
    b'<ARTICLE IDENTIFIER="002"><TI.ART>Article 2</TI.ART><ALINEA>'
    + _PUBLICATION_CLAUSE
    + b"</ALINEA></ARTICLE>"
)


def _dated_repeal_probe(monkeypatch, tmp_path: Path, article: bytes):
    amender = "32020R0001"
    data = _REPLACED.replace(b"</ENACTING.TERMS>", article + b"</ENACTING.TERMS>")
    events = tuple(
        TemporalEvent(
            event_id=f"event-{suffix}", kind="commence", effective="2020-02-01",
            scope=TemporalScope(target_statute=_BASE),
            target_operation=TemporalOperationSelector(
                source_statute=amender, operation_id=f"{amender}-{suffix}",
            ),
        )
        for suffix in ("1", "2", "2.1")
    )
    return _replay(monkeypatch, tmp_path, {amender: data}, temporal_events=events)


@pytest.mark.parametrize("clause", [
    _PUBLICATION_CLAUSE + b"<EXTRA><P>If Article 6 is repealed, the Commission shall report that fact.</P></EXTRA>",
    _PUBLICATION_CLAUSE + b" The Commission shall report whether Article 6 is repealed.",
    _PUBLICATION_AND_APPLICATION + b"<P>The Commission shall report whether Article 6 is repealed.</P>",
    b"If the Commission approves, Article 6 is repealed.",
    b"Article 6 is repealed if the Commission approves.",
    b"In Article 6 of Regulation (EU) 2016/44 if the Commission approves, point (a) is deleted.",
    b"<EXTRA><P>Article 6 is repealed.</P></EXTRA>",
    b"<QUOT.START/>Article 6 is repealed.<QUOT.END/>",
    b"<P>Regulation (EU) 2016/44 is amended as follows:</P>"
    b"<LIST><ITEM><NP><NO.P>(1)</NO.P><TXT>Article 6 is repealed if approved.</TXT></NP></ITEM></LIST>",
    b"<P>If approved, Regulation (EU) 2016/44 is amended as follows:</P>"
    b"<LIST><ITEM><NP><NO.P>(1)</NO.P><TXT>Article 6 is repealed.</TXT></NP></ITEM></LIST>",
    b"<P>Regulation (EU) 2016/44 is amended as follows:</P>"
    b"<EXTRA><NP><NO.P>(1)</NO.P><TXT>Article 6 is repealed.</TXT></NP></EXTRA>",
    b"<P>Regulation (EU) 2016/44 is amended as follows:</P>"
    b"<LIST><ITEM><NP><NO.P>(1)</NO.P><TXT>Article 6 is amended as follows:</TXT>"
    b"<EXTRA><NP><NO.P>(a)</NO.P><TXT>point (a) is deleted.</TXT></NP></EXTRA></NP></ITEM></LIST>",
])
def test_reporting_or_qualified_repeal_cannot_mutate_dated_replay(monkeypatch, tmp_path, clause) -> None:
    article = _FINAL_ARTICLE.replace(_PUBLICATION_CLAUSE, clause)
    result = _dated_repeal_probe(monkeypatch, tmp_path, article)

    assert result.error and result.replayed is None and result.timelines is None
    assert [str(op.target) for op in result.ops] == ["article:5"]
    assert any(
        a.blocking and a.source_statute == "32020R0001" and a.phase == "extraction"
        for a in result.adjudications
    )


@pytest.mark.parametrize(("clause", "op_id"), [
    (b"<P>Article 6 of Regulation (EU) 2016/44 is repealed.</P>", "2"),
    (b"<P>Regulation (EU) 2016/44 is amended as follows:</P>"
     b"<LIST><ITEM><NP><NO.P>(1)</NO.P><TXT>Article 6 is repealed.</TXT></NP></ITEM></LIST>", "2.1"),
])
def test_affirmative_repeal_reaches_dated_replay(monkeypatch, tmp_path, clause, op_id) -> None:
    article = _FINAL_ARTICLE.replace(_PUBLICATION_CLAUSE, clause)
    result = _dated_repeal_probe(monkeypatch, tmp_path, article)

    assert result.error is None and result.replayed is not None
    assert [(op.op_id, str(op.target)) for op in result.ops][-1] == (f"32020R0001-{op_id}", "article:6")
    assert "Article 6 stands." not in irnode_to_text(result.replayed.body)


def test_repeal_article_under_an_unowned_wrapper_cannot_mutate(monkeypatch, tmp_path) -> None:
    article = _FINAL_ARTICLE.replace(_PUBLICATION_CLAUSE, b"<P>Article 6 is repealed.</P>")
    result = _dated_repeal_probe(monkeypatch, tmp_path, b"<EXTRA>" + article + b"</EXTRA>")

    assert result.error and result.replayed is None
    assert all(str(op.target) != "article:6" for op in result.ops)
    assert any(
        a.blocking and "Article 6 is repealed" in a.detail.get("detail", {}).get("source_excerpt", "")
        for a in result.adjudications
    )


@pytest.mark.parametrize("before,after", [
    (b"<CHAPTER><P>If the Commission approves, the following amendment shall apply.</P>", b"</CHAPTER>"),
    (b"<CHAPTER><TITLE><P>If the Commission approves, the amendment applies.</P></TITLE>", b"</CHAPTER>"),
    (b"<DIVISION>If the Commission approves, the following amendment shall apply.", b"</DIVISION>"),
    (b"", b" This repeal applies only if the Commission approves."),
])
def test_repeal_keeps_unresolved_condition_in_the_enclosing_source(monkeypatch, tmp_path, before, after) -> None:
    article = _FINAL_ARTICLE.replace(_PUBLICATION_CLAUSE, b"<P>Article 6 is repealed.</P>")
    result = _dated_repeal_probe(monkeypatch, tmp_path, before + article + after)

    assert result.error and result.replayed is None
    assert all(str(op.target) != "article:6" for op in result.ops)
    assert any(
        a.blocking and "the Commission approves" in a.detail.get("detail", {}).get("source_excerpt", "")
        for a in result.adjudications
    )


@pytest.mark.parametrize("prose", [
    b"<P>If the Commission approves, Article 6 is replaced by the following:</P>",
    b"<P>Article 6 of Regulation (EU) 2016/44 if the Commission approves is replaced by the following:</P>",
    b"<P>The Commission shall send its report.</P>" + _PUBLICATION_CLAUSE
    + b"<EXTRA><P>If Article 6 is replaced by the following, the Commission shall report that fact.</P></EXTRA>",
])
def test_condition_cannot_authorize_a_quoted_whole_article_replacement(monkeypatch, tmp_path, prose) -> None:
    quote = b"<QUOT><QUOT.START/>Unauthorized replacement.<QUOT.END/></QUOT>"
    article = _FINAL_ARTICLE.replace(_PUBLICATION_CLAUSE, prose + quote)
    result = _dated_repeal_probe(monkeypatch, tmp_path, article)

    assert result.error and result.replayed is None
    assert [str(op.target) for op in result.ops] == ["article:5"]
    assert any(a.blocking and a.phase == "extraction" for a in result.adjudications)


@pytest.mark.parametrize("clause,quote", [
    (b"<EXTRA><P>Article 6 is replaced by the following:</P></EXTRA>",
     b"<QUOT>Unauthorized replacement.</QUOT>"),
    (b"<P><EXTRA>Article 6 is replaced by the following:</EXTRA></P>",
     b"<QUOT>Unauthorized replacement.</QUOT>"),
    (b"<P>Article 6 is replaced by the following:</P>",
     b"<EXTRA><QUOT>Unauthorized replacement.</QUOT></EXTRA>"),
    (b"<P>Article 6 is replaced by the following:</P>",
     b"<QUOT.S><ARTICLE><TI.ART><QUOT.START/>Article 5</TI.ART>"
     b"<ALINEA>Unrelated article.<QUOT.END/></ALINEA></ARTICLE></QUOT.S>"),
])
def test_replacement_has_to_own_its_instruction_and_quoted_target(monkeypatch, tmp_path, clause, quote) -> None:
    article = _FINAL_ARTICLE.replace(_PUBLICATION_CLAUSE, clause + quote)
    result = _dated_repeal_probe(monkeypatch, tmp_path, article)

    assert result.error and result.replayed is None
    assert [str(op.target) for op in result.ops] == ["article:5"]
    assert any(a.blocking and a.phase == "extraction" for a in result.adjudications)


_TYPED_ARTICLE_QUOTE = (
    b'<QUOT.S><ARTICLE><TI.ART><QUOT.START ID="outer" REF.END="close"/>Article 6</TI.ART>'
    b'<ALINEA>Six contains <QUOT.START ID="inner" REF.END="inner-end"/>a nested quotation'
    b'<QUOT.END ID="inner-end" REF.START="inner"/> and continues.'
    b'<QUOT.END ID="close" REF.START="outer"/>.</ALINEA></ARTICLE></QUOT.S>'
)


def _replacement_instruction(quote: bytes, numbered: bool) -> bytes:
    clause = b"Article 6 is replaced by the following:"
    if numbered:
        return (
            b"<P>Regulation (EU) 2016/44 is amended as follows:</P><LIST><ITEM><NP><NO.P>(1)</NO.P>"
            b"<TXT>" + clause + b"</TXT><P>" + quote + b"</P></NP></ITEM></LIST>"
        )
    return b"<P>" + clause + b"</P>" + quote


@pytest.mark.parametrize("numbered", [False, True])
@pytest.mark.parametrize("malformation", [
    None, "after_marker", "after_article", "inside_wrapper", "crossed_pair", "partial_pair", "plain_wrong_heading",
])
def test_complete_quote_frame_controls_the_whole_article_write(monkeypatch, tmp_path, numbered, malformation) -> None:
    quote = _TYPED_ARTICLE_QUOTE
    condition = b" Only if the Commission approves."
    if malformation == "after_marker":
        quote = quote.replace(b'REF.START="outer"/>.', b'REF.START="outer"/>' + condition)
    elif malformation == "after_article":
        quote = quote.replace(b"</ARTICLE>", b"</ARTICLE>" + condition)
    elif malformation == "inside_wrapper":
        quote = quote.replace(b"<QUOT.S>", b"<QUOT.S>" + condition)
    elif malformation == "crossed_pair":
        quote = quote.replace(b'ID="close" REF.START="outer"', b'ID="mismatch" REF.START="outer"')
    elif malformation == "partial_pair":
        quote = quote.replace(b' REF.END="close"', b"").replace(b'ID="close" ', b"")
    elif malformation == "plain_wrong_heading":
        quote = "<QUOT>Article 7 — The body belongs to Article 7.</QUOT>".encode()
    article = _FINAL_ARTICLE.replace(_PUBLICATION_CLAUSE, _replacement_instruction(quote, numbered))
    result = _dated_repeal_probe(monkeypatch, tmp_path, article)

    if malformation is None:
        assert result.error is None and result.replayed is not None
        assert "Six contains a nested quotation and continues." in irnode_to_text(result.replayed.body)
    else:
        assert result.error and result.replayed is None
        assert [str(op.target) for op in result.ops] == ["article:5"]
        assert any(a.blocking and a.phase == "extraction" for a in result.adjudications)


@pytest.mark.parametrize(("old", "injected"), [
    (b"<LIST>", b"<LIST><QUOT>Only if the Commission approves.</QUOT>"),
    (b"<NO.P>(1)", b"<NO.P>(1) Only if the Commission approves."),
    (b"</TI.ART>", b"</TI.ART><STI.ART>Amendments applicable from 1 February 2027</STI.ART>"),
])
def test_numbered_article_requires_complete_governing_law(monkeypatch, tmp_path, old, injected) -> None:
    article = _FINAL_ARTICLE.replace(_PUBLICATION_CLAUSE, _replacement_instruction(_TYPED_ARTICLE_QUOTE, True))
    assert old in article
    result = _dated_repeal_probe(monkeypatch, tmp_path, article.replace(old, injected, 1))

    assert result.error and result.replayed is None
    assert [str(op.target) for op in result.ops] == ["article:5"]
    assert any(a.blocking and a.phase == "extraction" for a in result.adjudications)


@pytest.mark.parametrize("numbered", [False, True])
@pytest.mark.parametrize("subtitle", [
    b"Amendments to Directives 82/891/EEC and 2001/24/EC",
    b"The amendments in this chapter shall apply only if the Commission approves.",
])
def test_division_subtitle_qualifies_article_edits(monkeypatch, tmp_path, numbered, subtitle) -> None:
    article = _FINAL_ARTICLE.replace(_PUBLICATION_CLAUSE, _replacement_instruction(_TYPED_ARTICLE_QUOTE, numbered))
    division = (
        b"<DIVISION><TITLE><TI><P>CHAPTER I</P></TI><STI><P><HT>"
        + subtitle + b"</HT></P></STI></TITLE>" + article + b"</DIVISION>"
    )
    result = _dated_repeal_probe(monkeypatch, tmp_path, division)

    if subtitle.startswith(b"Amendments to Directives"):
        assert result.error is None and result.replayed is not None
        assert "Six contains a nested quotation and continues." in irnode_to_text(result.replayed.body)
    else:
        assert result.error and result.replayed is None
        assert [str(op.target) for op in result.ops] == ["article:5"]
        assert any(a.blocking and "only if the Commission approves" in a.detail["detail"]["source_excerpt"]
                   for a in result.adjudications)


@requires_eu_archive
def test_real_quote_closer_inside_note_blocks_a_truncated_article() -> None:
    with Farchive(_default_db(), readonly=True) as archive:
        data = _fetch_fmx4_bytes(archive, "32024R1803")
    assert data
    assert b'REF.START="QS0003"' in data and b'IDENTIFIER="002.002"' in data

    result = lower_amending_act(data, "32024R1803", base_celex="32022R2309")

    assert not any(str(op.target) == "article:2" for op in result.ops)
    assert any(d.rule_id == "eu_fmx4_grammar_replace_missing_quoted_block" for d in result.diagnostics)


@pytest.mark.parametrize("article", [
    _FINAL_ARTICLE.replace(b"This Regulation", b"Regulation (EU) 2016/44"),
    _FINAL_ARTICLE.replace(b"its publication", b"its publication unless the Council objects"),
    _FINAL_ARTICLE.replace(b"</ALINEA>", b" Annex I to Regulation (EU) 2016/44 is corrected.</ALINEA>"),
    _FINAL_ARTICLE.replace(b"</ALINEA>", b"<NP><TXT>Annex I shall be supplemented.</TXT></NP></ALINEA>"),
    _FINAL_ARTICLE.replace(b"<ALINEA>", b"<ALINEA><QUOT.S>").replace(
        b"</ALINEA>", b"</QUOT.S></ALINEA>",
    ),
    _FINAL_ARTICLE.replace(b"</TI.ART>", b"</TI.ART>Unless otherwise provided."),
    b"<CHAPTER>" + _FINAL_ARTICLE + b"</CHAPTER>",
    b"Annex I shall be supplemented." + _FINAL_ARTICLE,
    b"<ALINEA>Annex I shall be supplemented.</ALINEA>" + _FINAL_ARTICLE,
    _FINAL_ARTICLE.replace(b"002", b"003"),
    _FINAL_ARTICLE.replace(_PUBLICATION_CLAUSE, _PUBLICATION_AND_APPLICATION).replace(
        b"1 February 2024", b"2 February 2024",
    ),
    _FINAL_ARTICLE.replace(_PUBLICATION_CLAUSE, _PUBLICATION_AND_APPLICATION).replace(
        b"</DATE>.</P>", b"</DATE> except for Article 5.</P>",
    ),
])
def test_unproved_final_provision_blocks_replay(monkeypatch, tmp_path, article: bytes) -> None:
    data = _REPLACED.replace(b"</ENACTING.TERMS>", article + b"</ENACTING.TERMS>")
    result = _replay(monkeypatch, tmp_path, {"32020R0001": data})

    assert result.replayed is None and result.timelines is None
    assert all(str(op.target) == "article:5" for op in result.ops)
    (refusal,) = _unclassified_rows(result)
    assert refusal.blocking and refusal.detail["strict_disposition"] == "block"
    assert not any(a.kind == "eu_fmx4_grammar_own_final_provision" for a in result.adjudications)


@requires_eu_archive
@pytest.mark.parametrize(
    ("act", "base", "clause"),
    [
        (
            "32021R1296",
            "32012R0965",
            "Annex I to Regulation (EU) No 965/2012 is corrected in accordance with Annex II",
        ),
        (
            "32005R2175",
            "31987R2658",
            "shall be supplemented with the volumes as shown in the Annex to this Regulation",
        ),
    ],
)
def test_real_amending_article_outside_the_grammar_is_unclassified(
    monkeypatch, tmp_path, act: str, base: str, clause: str
) -> None:
    with Farchive(_default_db(), readonly=True) as archive:
        data = _fetch_fmx4_bytes(archive, act)
    assert data, f"{act} FMX4 is not stored"

    result = _replay(monkeypatch, tmp_path, {act: data}, base=base)

    assert result.replayed is None
    assert result.error and _UNCLASSIFIED in result.error
    rows = [
        row
        for row in _unclassified_rows(result)
        if clause in row.detail["detail"]["source_excerpt"]
    ]
    assert len(rows) == 1
    assert rows[0].blocking is True
    assert rows[0].detail["strict_disposition"] == "block"
