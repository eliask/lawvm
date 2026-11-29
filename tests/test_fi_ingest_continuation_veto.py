"""The Finnish sentencing-clause veto on the numbered-item continuation merge.

``xml_ingest`` folds a content-only paragraph into the preceding numbered item
when that item lacks terminal punctuation.  In a Finnish penal provision the
paragraph after the list that opens "on tuomittava …" is the subsection's
closing clause, so Finland vetoes the merge.  The veto now lives in
``lawvm.finland.ingest_continuation_veto`` and every firing is witnessed as
``SCAN.XML_INGEST_CONTINUATION_MERGE_VETO`` through the real FI ingest
(``StatuteContext.from_xml`` -> ``fi_xml_to_ir_node``) into replay findings.
"""


import pytest
from lxml import etree

from lawvm.core.observation_registry import get_finding_spec
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.ingest_continuation_veto import (
    SENTENCING_CLAUSE_VETO_RULE_ID,
    fi_numbered_item_continuation_veto,
)
from lawvm.finland.replay_base_evidence import (
    ReplayBaseEvidenceSeedRequest,
    seed_replay_base_evidence_signals,
)
from lawvm.finland.replay_pipeline import ReplaySignalBuffers
from lawvm.finland.statute import StatuteContext
from lawvm.finland.xml_ir import fi_xml_to_ir_node
from lawvm.xml_ingest import (
    INGEST_CONTINUATION_MERGE_VETO,
    INGEST_STRUCTURAL_REPAIR,
    _IngestSink,
    xml_to_ir_node,
)

_SUBSECTION = """
<subsection>
  <intro><p>Joka tahallaan tai huolimattomuudesta</p></intro>
  <paragraph><num>1)</num><content><p>rikkoo 1 §:n säännöksiä,</p></content></paragraph>
  <paragraph><num>2)</num><content><p>rikkoo 2 §:n säännöksiä</p></content></paragraph>
  <paragraph><content><p>{tail}</p></content></paragraph>
</subsection>
"""

_SENTENCING_TAIL = "on tuomittava eläinsuojelurikkomuksesta sakkoon."


def _act(tail: str) -> bytes:
    return (
        '<?xml version="1.0"?><act xmlns="urn:test"><docNumber>9/9998</docNumber>'
        "<docTitle>Veto Probe Act</docTitle><body><section><num>1 §</num>"
        + _SUBSECTION.format(tail=tail)
        + "</section></body></act>"
    ).encode()


def _paragraph_count(node) -> int:
    return sum(1 for child in node.children if child.kind == IRNodeKind.PARAGRAPH)


def test_fi_veto_recognizes_only_the_sentencing_opening() -> None:
    assert fi_numbered_item_continuation_veto(_SENTENCING_TAIL) == SENTENCING_CLAUSE_VETO_RULE_ID
    assert fi_numbered_item_continuation_veto("  On tuomittava sakkoon.") == SENTENCING_CLAUSE_VETO_RULE_ID
    assert fi_numbered_item_continuation_veto("joka on tuomittava") is None
    assert fi_numbered_item_continuation_veto("on tuomittavana") is None
    assert fi_numbered_item_continuation_veto("sekä muut asiat.") is None


def test_production_ingest_keeps_sentencing_clause_and_witnesses_the_veto() -> None:
    ctx = StatuteContext.from_xml(_act(_SENTENCING_TAIL), _fi_label_postprocessor)
    observations = ctx.ingest_metadata["xml_ingest_observations"]
    vetoes = [o for o in observations if o["kind"] == INGEST_CONTINUATION_MERGE_VETO]
    assert len(vetoes) == 1
    veto = vetoes[0]
    assert veto["rule_id"] == SENTENCING_CLAUSE_VETO_RULE_ID
    assert veto["snippet"] == _SENTENCING_TAIL
    assert veto["after_label"] == "2"
    assert veto["declined_repair"] == "merge_split_numbered_paragraph_continuation"
    assert not any(
        o["kind"] == INGEST_STRUCTURAL_REPAIR
        and o.get("repair") == "merge_split_numbered_paragraph_continuation"
        for o in observations
    )

    signals = ReplaySignalBuffers.empty()
    seed_replay_base_evidence_signals(
        ReplayBaseEvidenceSeedRequest(parent_id="9/9998", ctx=ctx),
        signals=signals,
    )
    findings = [f for f in signals.findings if f.kind == INGEST_CONTINUATION_MERGE_VETO]
    assert len(findings) == 1
    assert findings[0].detail["rule_id"] == SENTENCING_CLAUSE_VETO_RULE_ID
    assert findings[0].detail["snippet"] == _SENTENCING_TAIL
    assert findings[0].blocking is False


def test_veto_code_is_a_registered_observation() -> None:
    spec = get_finding_spec(INGEST_CONTINUATION_MERGE_VETO)
    assert spec is not None
    assert spec.role == "observation"


def test_production_ingest_still_merges_an_ordinary_continuation() -> None:
    ctx = StatuteContext.from_xml(_act("sekä muut asiat"), _fi_label_postprocessor)
    observations = ctx.ingest_metadata["xml_ingest_observations"]
    assert not any(o["kind"] == INGEST_CONTINUATION_MERGE_VETO for o in observations)
    assert any(
        o["kind"] == INGEST_STRUCTURAL_REPAIR
        and o["repair"] == "merge_split_numbered_paragraph_continuation"
        and o["merged_snippet"] == "sekä muut asiat"
        for o in observations
    )


def test_fi_parse_separates_sentencing_clause_from_last_item() -> None:
    el = etree.fromstring(_SUBSECTION.format(tail=_SENTENCING_TAIL))
    sink = _IngestSink()
    fi = fi_xml_to_ir_node(el, _fi_label_postprocessor, sink)
    # The clause stays out of item 2 (it is hoisted to the subsection wrapUp).
    assert fi.children[-1].kind == IRNodeKind.WRAP_UP
    assert fi.children[-1].text == _SENTENCING_TAIL
    assert [o.code for o in sink.observations].count(INGEST_CONTINUATION_MERGE_VETO) == 1


def test_generic_ingest_without_a_frontend_veto_merges() -> None:
    el = etree.fromstring(_SUBSECTION.format(tail=_SENTENCING_TAIL))
    sink = _IngestSink()
    neutral = xml_to_ir_node(el, _fi_label_postprocessor, sink)
    assert _paragraph_count(neutral) == 2
    assert INGEST_CONTINUATION_MERGE_VETO not in {o.code for o in sink.observations}

    sink = _IngestSink()
    vetoed = xml_to_ir_node(
        el,
        _fi_label_postprocessor,
        sink,
        continuation_veto=fi_numbered_item_continuation_veto,
    )
    assert _paragraph_count(vetoed) == 3
    assert [o.code for o in sink.observations].count(INGEST_CONTINUATION_MERGE_VETO) == 1


# ---------------------------------------------------------------------------
# Real enactment: the Rikoslaki consolidation carries many list-closing
# sentencing clauses.  Skips (not green) when the Finlex archive is absent.
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def _finlex_corpus():
    from lawvm.corpus_store import CorpusArchiveMissingError, get_corpus_store

    try:
        return get_corpus_store(readonly=True)
    except CorpusArchiveMissingError:
        pytest.skip("data/finlex.farchive absent: real-enactment witness not exercised")


def test_real_rikoslaki_consolidation_vetoes_are_witnessed(_finlex_corpus) -> None:
    xml = _finlex_corpus.read_oracle("1889/39-001")
    if xml is None:
        pytest.skip("1889/39-001 consolidation absent from the archive")
    tree = etree.fromstring(xml)
    body = tree.find(".//{*}body")
    sink = _IngestSink()
    fi_xml_to_ir_node(body if body is not None else tree, _fi_label_postprocessor, sink)
    vetoes = [o for o in sink.observations if o.code == INGEST_CONTINUATION_MERGE_VETO]
    assert len(vetoes) >= 40
    for veto in vetoes:
        detail = dict(veto.detail)
        assert detail["rule_id"] == SENTENCING_CLAUSE_VETO_RULE_ID
        assert detail["snippet"].lower().lstrip().startswith("on tuomittava")
    assert any(
        "maanpetoksesta vankeuteen" in dict(v.detail)["snippet"] for v in vetoes
    )


# ---------------------------------------------------------------------------
# Chapter seeding parses amendment chapters through the generic ingest; a veto
# there must reach replay findings too (attributed to the seeding amendment).
# ---------------------------------------------------------------------------

_AKN = "http://docs.oasis-open.org/legaldocml/ns/akn/3.0"


class _Corpus:
    def __init__(self, payloads: dict[str, bytes]) -> None:
        self._payloads = payloads

    def read_source(self, statute_id: str) -> bytes | None:
        return self._payloads.get(statute_id)


def _seed_chapter_xml(tail: str) -> bytes:
    return (
        f'<akomaNtoso xmlns="{_AKN}"><act><body><chapter eId="chp_7"><num>7 luku</num>'
        '<section eId="chp_7__sec_33"><num>33 §</num>'
        + _SUBSECTION.format(tail=tail)
        + "</section></chapter></body></act></akomaNtoso>"
    ).encode()


def _base_with_gap():
    from lawvm.core.ir import IRNode

    return IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(kind=IRNodeKind.CHAPTER, label="6", children=(IRNode(kind=IRNodeKind.SECTION, label="32"),)),
            IRNode(kind=IRNodeKind.OMISSION),
            IRNode(kind=IRNodeKind.CHAPTER, label="8", children=(IRNode(kind=IRNodeKind.SECTION, label="40"),)),
        ),
    )


def test_seeded_chapter_veto_reaches_ingest_findings() -> None:
    from typing import Any, cast

    from lawvm.core.phase_result import Finding
    from lawvm.finland.chapter_seed import seed_missing_chapters

    findings: list[Finding] = []
    _updated, seeded = seed_missing_chapters(
        _base_with_gap(),
        ["1993/700"],
        cast(Any, _Corpus({"1993/700": _seed_chapter_xml(_SENTENCING_TAIL)})),
        diagnostics_out=[],
        ingest_findings_out=findings,
    )
    assert {skip.chapter_label for skip in seeded} == {"7"}
    assert [f.kind for f in findings] == [INGEST_CONTINUATION_MERGE_VETO]
    assert findings[0].source_statute == "1993/700"
    assert findings[0].detail["rule_id"] == SENTENCING_CLAUSE_VETO_RULE_ID
    assert findings[0].detail["snippet"] == _SENTENCING_TAIL


def test_unseeded_chapter_veto_is_not_reported() -> None:
    from typing import Any, cast

    from lawvm.core.phase_result import Finding
    from lawvm.finland.chapter_seed import seed_missing_chapters

    findings: list[Finding] = []
    base = _base_with_gap()
    # Chapter 7 is not missing here, so nothing is seeded and its parse is discarded.
    from lawvm.core.ir import IRNode

    base = IRNode(
        kind=IRNodeKind.BODY,
        children=(*base.children[:1], IRNode(kind=IRNodeKind.CHAPTER, label="7"), *base.children[2:]),
    )
    _updated, seeded = seed_missing_chapters(
        base,
        ["1993/700"],
        cast(Any, _Corpus({"1993/700": _seed_chapter_xml(_SENTENCING_TAIL)})),
        diagnostics_out=[],
        ingest_findings_out=findings,
    )
    assert seeded == set()
    assert findings == []
