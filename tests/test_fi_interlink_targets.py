import json

from lawvm.finland.interlink_targets import (
    build_fi_interlink_target_row,
    resolve_fi_interlink_target_row,
)
from lawvm.substrate.transition_graph_interlinks import (
    InterlinkTargetPreviewCache,
    InterlinkTargetPreviewContext,
)
from lawvm.tools.transition_graph_interlinks import LawvmInterlinkTargetRef

class _Corpus:
    def read_oracle(self, statute_id: str) -> bytes | None:
        assert statute_id == "2023/9"
        return """<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
  <act>
    <meta><identification>
      <FRBRWork><FRBRsubtype value="statute-consolidated"/></FRBRWork>
      <FRBRExpression>
        <FRBRdate date="2026-05-29" name="dateConsolidated"/>
        <FRBRversionNumber value="20260415"/>
      </FRBRExpression>
    </identification></meta>
    <preface><docTitle>Luonnonsuojelulaki</docTitle></preface>
    <body>
      <chapter eId="chp_4">
        <num>4 luku</num>
        <heading>Luonnonsuojelun menettelyt</heading>
        <section eId="chp_4__sec_35">
          <num>35 §</num>
          <heading>Hankkeiden ja suunnitelmien arviointi</heading>
          <subsection eId="chp_4__sec_35__subsec_1">Arviointi tehdään asianmukaisella tavalla.</subsection>
        </section>
      </chapter>
    </body>
  </act>
</akomaNtoso>""".encode()

    def read_source(self, _statute_id: str) -> bytes | None:
        return None


def test_fi_interlink_target_row_has_urls_and_oracle_preview() -> None:
    ref = LawvmInterlinkTargetRef(
        key="fi|normative_act|9/2023|section:35",
        jurisdiction="fi",
        work_kind="normative_act",
        local_id="9/2023",
        work_id="fi:normative_act:9/2023",
        locator="section:35",
    )

    row = build_fi_interlink_target_row(ref, corpus=_Corpus())

    assert row.target_url == "https://www.finlex.fi/fi/lainsaadanto/2023/9#chp_4__sec_35"
    assert json.loads(row.target_links_json) == [
        {
            "label": "Finlex",
            "rel": "canonical",
            "url": "https://www.finlex.fi/fi/lainsaadanto/2023/9#chp_4__sec_35",
        },
        {
            "label": "Säädöskokoelma",
            "rel": "source_publication",
            "url": "https://www.finlex.fi/fi/lainsaadanto/saadoskokoelma/2023/9",
        },
    ]
    assert row.preview_status == "resolved_latest_local_oracle_preview"
    assert row.title == "Luonnonsuojelulaki"
    assert row.locator_label == "35 §"
    assert "Arviointi tehdään" in row.preview_text
    detail = json.loads(row.detail_json)
    assert detail["preview_date_consolidated"] == "2026-05-29"
    assert detail["preview_version_tag"] == "20260415"
    assert detail["target_fragment"] == "chp_4__sec_35"
    hierarchy = json.loads(row.hierarchy_json)
    assert hierarchy == [
        {"kind": "chapter", "label": "4", "title": "Luonnonsuojelun menettelyt"},
        {"kind": "section", "label": "35 §", "title": "Hankkeiden ja suunnitelmien arviointi"},
    ]


class _TitleOnlyCorpus:
    def read_oracle(self, statute_id: str) -> bytes | None:
        assert statute_id == "2023/9"
        return b"""<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
  <act>
    <preface><docTitle>Luonnonsuojelulaki</docTitle></preface>
    <body/>
  </act>
</akomaNtoso>"""

    def read_source(self, _statute_id: str) -> bytes | None:
        return None


def test_fi_interlink_target_row_does_not_deeplink_bare_section_without_oracle_match() -> None:
    ref = LawvmInterlinkTargetRef(
        key="fi|normative_act|9/2023|section:2",
        jurisdiction="fi",
        work_kind="normative_act",
        local_id="9/2023",
        work_id="fi:normative_act:9/2023",
        locator="section:2",
    )

    row = build_fi_interlink_target_row(ref, corpus=_TitleOnlyCorpus())

    assert row.target_url == "https://www.finlex.fi/fi/lainsaadanto/2023/9"
    assert json.loads(row.detail_json)["target_fragment"] == ""


def test_fi_interlink_target_row_rejects_unstatute_target_id() -> None:
    ref = LawvmInterlinkTargetRef(
        key="fi|normative_act|unknown|",
        jurisdiction="fi",
        work_kind="normative_act",
        local_id="unknown",
        work_id="fi:normative_act:unknown",
        locator=None,
    )

    row = build_fi_interlink_target_row(ref, corpus=_Corpus())

    assert row.preview_status == "unsupported_fi_target_id"
    assert row.target_url is None
    assert row.target_links_json == "[]"


def _section_35_ref(locator: str | None) -> LawvmInterlinkTargetRef:
    return LawvmInterlinkTargetRef(
        key=f"fi|normative_act|9/2023|{locator or ''}",
        jurisdiction="fi",
        work_kind="normative_act",
        local_id="9/2023",
        work_id="fi:normative_act:9/2023",
        locator=locator,
    )


def _preview_context() -> InterlinkTargetPreviewContext:
    return InterlinkTargetPreviewContext(source_statute_id="1/2000", corpus=_Corpus())


def test_interlink_target_preview_cache_cold_warm_parity() -> None:
    """A warm preview equals the cold one and a fresh cache's answer."""
    context = _preview_context()
    cache = InterlinkTargetPreviewCache()
    ref = _section_35_ref("section:35")

    cold = resolve_fi_interlink_target_row(ref, context, cache)
    assert cache.entry_cache
    warm = resolve_fi_interlink_target_row(ref, context, cache)
    fresh = resolve_fi_interlink_target_row(ref, context, InterlinkTargetPreviewCache())
    assert cold == warm == fresh
    assert warm.preview_text == "Arviointi tehdään asianmukaisella tavalla."


def test_interlink_target_preview_cache_changed_locator_recomputes() -> None:
    """Changed premise: a warm statute entry never leaks into another locator."""
    context = _preview_context()
    cache = InterlinkTargetPreviewCache()
    section = resolve_fi_interlink_target_row(_section_35_ref("section:35"), context, cache)
    whole_law = resolve_fi_interlink_target_row(_section_35_ref(None), context, cache)

    assert whole_law == resolve_fi_interlink_target_row(
        _section_35_ref(None), context, InterlinkTargetPreviewCache()
    )
    assert whole_law.preview_text != section.preview_text

    cache.clear()
    assert cache.entry_cache == {}
    assert resolve_fi_interlink_target_row(_section_35_ref("section:35"), context, cache) == section
