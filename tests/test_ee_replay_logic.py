from lawvm.core.ir import IRStatute
from lawvm.core.filter_result import FilterResult, filter_result_from_parts

from collections.abc import Iterator
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest

from lawvm.estonia import fetch as ee_fetch
from lawvm.estonia import replay as ee_replay_module
from lawvm.estonia.fetch import AmendmentRef
from lawvm.estonia.ee_instruction_waist import (
    encode_ee_selection_meta_note,
    make_section_selection_meta,
)
from lawvm.estonia.grafter import (
    EETextRewriteSpec,
    _ee_apply_text_replace_value,
    _ee_typo_tolerant_text_replace,
    apply_ee_ops,
    parse_ee_amendment_ops,
)
from lawvm.core.source_lane import SourceLaneSelectionEvidence
from lawvm.estonia.replay import (
    _derive_ee_temporal_expiry_events,
    _ee_filter_cancelled_pending_refs,
    _ee_filter_ops_for_ref_slice,
    _ee_precompose_pending_amendment_text_patches,
    _ee_precompose_pending_source_act_commencements,
    _ee_rt_xml_source_lane_detail,
    replay_ee_to_pit,
)
from lawvm.core.temporal import TemporalEvent, TemporalScope
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, StructuralAction
from lawvm.core.ir import OperationSource
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline_results import (
    MaterializationAccount,
    MaterializationCoverage,
    MaterializationResult,
)

class _ReadOnlyArchiveLease:
    """Per-test close calls must not close the module-owned archive."""

    def __init__(self, archive: Any) -> None:
        self._archive = archive

    def close(self) -> None:
        return None

    def __getattr__(self, name: str) -> Any:
        return getattr(self._archive, name)


@pytest.fixture(scope="module", autouse=True)
def _shared_readonly_rt_archive() -> Iterator[None]:
    original_fetch_open = ee_fetch.open_rt_archive
    archive = original_fetch_open(readonly=True)
    lease = _ReadOnlyArchiveLease(archive)
    patch = pytest.MonkeyPatch()

    def open_shared_archive(db_path: Any = None, *, readonly: bool = False) -> Any:
        if db_path is None:
            return lease
        return original_fetch_open(db_path, readonly=readonly)

    patch.setattr(ee_fetch, "open_rt_archive", open_shared_archive)
    patch.setattr(ee_replay_module, "open_rt_archive", open_shared_archive)
    try:
        yield
    finally:
        patch.undo()
        archive.close()


def _ref(akt_viide: str, passed: str, joustumine: str) -> AmendmentRef:
    return AmendmentRef(aktViide=akt_viide, passed=passed, joustumine=joustumine)


def test_ee_successful_xml_fetch_cache_reuses_successes_but_not_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def fake_fetch_rt_xml(akt_viide: str, archive: object) -> bytes:
        calls.append(akt_viide)
        if akt_viide == "fail":
            raise RuntimeError("missing")
        return f"<akt>{akt_viide}</akt>".encode()

    monkeypatch.setattr(ee_replay_module, "fetch_rt_xml", fake_fetch_rt_xml)
    cache: dict[str, bytes] = {}

    assert ee_replay_module._ee_fetch_rt_xml_cached("ok", object(), cache) == b"<akt>ok</akt>"
    assert ee_replay_module._ee_fetch_rt_xml_cached("ok", object(), cache) == b"<akt>ok</akt>"
    assert calls == ["ok"]

    for _ in range(2):
        with pytest.raises(RuntimeError):
            ee_replay_module._ee_fetch_rt_xml_cached("fail", object(), cache)

    assert calls == ["ok", "fail", "fail"]
    assert "fail" not in cache


def test_replay_ee_preambul_plain_paragraph_items_for_2012_001() -> None:
    from lawvm.estonia.fetch import open_rt_archive

    archive = open_rt_archive(readonly=True)
    try:
        result = replay_ee_to_pit(
            base_id="118112011005",
            as_of="2012-07-23",
            archive=archive,
            oracle_id="120072012004",
            verbose=False,
        )
    finally:
        close = getattr(archive, "close", None)
        if callable(close):
            close()

    assert not result.error
    assert result.n_ops >= 21
    assert result.divergences == []


def test_filter_cancelled_pending_refs_drops_future_effect_source_repealed_before_commencement(
    monkeypatch,
) -> None:
    source_xml = """
    <oigusakt xmlns="akt_1_10.06.2010">
      <aktinimi><nimi><pealkiri>Ettevõtlustulu lihtsustatud maksustamise seaduse ja tulumaksuseaduse muutmise ning julgeolekumaksu seaduse kehtetuks tunnistamise seadus</pealkiri></nimi></aktinimi>
      <sisu>
        <paragrahv>
          <paragrahvNr>1</paragrahvNr>
          <paragrahvPealkiri>Ettevõtlustulu lihtsustatud maksustamise seaduse muutmine</paragrahvPealkiri>
          <sisuTekst><tavatekst>Ettevõtlustulu lihtsustatud maksustamise seaduses tehakse järgmised muudatused.</tavatekst></sisuTekst>
        </paragrahv>
        <paragrahv>
          <paragrahvNr>4</paragrahvNr>
          <paragrahvPealkiri>Seaduse jõustumine</paragrahvPealkiri>
          <sisuTekst><tavatekst>Käesoleva seaduse §-d 1 ja 3 jõustuvad 2026. aasta 1. jaanuaril.</tavatekst></sisuTekst>
        </paragrahv>
      </sisu>
    </oigusakt>
    """.encode()
    repealer_xml = """
    <oigusakt xmlns="akt_1_10.06.2010">
      <aktinimi><nimi><pealkiri>Ettevõtlustulu lihtsustatud maksustamise seaduse ja tulumaksuseaduse muutmise ning julgeolekumaksu seaduse kehtetuks tunnistamise seaduse muutmine</pealkiri></nimi></aktinimi>
      <sisu>
        <paragrahv>
          <paragrahvNr>1</paragrahvNr>
          <paragrahvPealkiri>Ettevõtlustulu lihtsustatud maksustamise seaduse ja tulumaksuseaduse muutmise ning julgeolekumaksu seaduse kehtetuks tunnistamise seaduse muutmine</paragrahvPealkiri>
          <sisuTekst><tavatekst>Ettevõtlustulu lihtsustatud maksustamise seaduse ja tulumaksuseaduse muutmise ning julgeolekumaksu seaduse kehtetuks tunnistamise seaduse §-d 1 ja 3 ning § 4 lõige 1 jäetakse välja.</tavatekst></sisuTekst>
        </paragrahv>
      </sisu>
    </oigusakt>
    """.encode()

    xml_by_id = {
        "108072025001": source_xml,
        "118122025003": repealer_xml,
    }
    monkeypatch.setattr(
        "lawvm.estonia.replay.fetch_rt_xml",
        lambda akt_viide, archive: xml_by_id[akt_viide],
    )

    refs = [
        _ref("108072025001", "2025-06-18", "2026-01-01"),
        _ref("118122025003", "2025-12-03", "2026-01-01"),
    ]
    adjudications = []

    filtered = _ee_filter_cancelled_pending_refs(
        refs,
        target_title="Ettevõtlustulu lihtsustatud maksustamise seadus",
        archive=None,
        adjudications_out=adjudications,
    )

    assert [ref.aktViide for ref in filtered.accepted_items] == ["118122025003"]
    assert [adjudication.kind for adjudication in adjudications] == [
        "ee_cancelled_pending_amendment_ref_filtered"
    ]
    assert adjudications[0].detail["filtered_amendment"] == "108072025001"
    assert adjudications[0].detail["filtering_amendment"] == "118122025003"
    assert adjudications[0].detail["reason"] == "source_paragraphs_repealed_before_commencement"
    assert adjudications[0].detail["rule_id"] == "ee_cancelled_pending_amendment_ref_filtered"
    assert adjudications[0].detail["phase"] == "temporal"
    assert adjudications[0].detail["family"] == "pending_amendment_cancellation_filter"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["quirks_disposition"] == "record"


def test_filter_cancelled_pending_refs_drops_future_effect_source_rewritten_before_commencement(
    monkeypatch,
) -> None:
    source_xml = """
    <oigusakt xmlns="akt_1_10.06.2010">
      <aktinimi><nimi><pealkiri>Alusharidusseaduse ning Eesti Vabariigi haridusseaduse muutmise ja sellega seonduvalt teiste seaduste muutmise seadus</pealkiri></nimi></aktinimi>
      <sisu>
        <paragrahv>
          <paragrahvNr>75</paragrahvNr>
          <paragrahvPealkiri>Toiduseaduse muutmine</paragrahvPealkiri>
          <sisuTekst><tavatekst>Toiduseaduse § 8 lõike 1 punktis 1² asendatakse sõnad „koolieelne lasteasutus” sõnadega „lastehoid, lasteaed”.</tavatekst></sisuTekst>
        </paragrahv>
      </sisu>
    </oigusakt>
    """.encode()
    rewriter_xml = """
    <oigusakt xmlns="akt_1_10.06.2010">
      <aktinimi><nimi><pealkiri>Alusharidusseaduse ning Eesti Vabariigi haridusseaduse muutmise ja sellega seonduvalt teiste seaduste muutmise seaduse muutmise seadus</pealkiri></nimi></aktinimi>
      <sisu>
        <paragrahv>
          <paragrahvNr>1</paragrahvNr>
          <paragrahvPealkiri>Alusharidusseaduse ning Eesti Vabariigi haridusseaduse muutmise ja sellega seonduvalt teiste seaduste muutmise seaduse muutmine</paragrahvPealkiri>
          <sisuTekst>
            <HTMLKonteiner><![CDATA[
              <p><b>4)</b> paragrahvi 75 tekst muudetakse ja sõnastatakse järgmiselt:</p>
              <p>„Toiduseaduse § 8 lõike 1 punktis 1<sup>2</sup> asendatakse sõnad „koolieelne lasteasutus” sõnaga „lasteaed”.”.</p>
            ]]></HTMLKonteiner>
          </sisuTekst>
        </paragrahv>
      </sisu>
    </oigusakt>
    """.encode()

    xml_by_id = {
        "109012025001": source_xml,
        "101072025001": rewriter_xml,
    }
    monkeypatch.setattr(
        "lawvm.estonia.replay.fetch_rt_xml",
        lambda akt_viide, archive: xml_by_id[akt_viide],
    )

    refs = [
        _ref("109012025001", "2024-12-11", "2025-09-01"),
        _ref("101072025001", "2025-06-18", "2025-09-01"),
    ]
    adjudications = []

    filtered = _ee_filter_cancelled_pending_refs(
        refs,
        target_title="Toiduseadus",
        archive=None,
        adjudications_out=adjudications,
    )

    assert [ref.aktViide for ref in filtered.accepted_items] == ["101072025001"]
    assert [adjudication.kind for adjudication in adjudications] == [
        "ee_cancelled_pending_amendment_ref_filtered"
    ]
    assert adjudications[0].detail["filtered_amendment"] == "109012025001"
    assert adjudications[0].detail["filtering_amendment"] == "101072025001"
    assert adjudications[0].detail["reason"] == "source_paragraphs_rewritten_before_commencement"


def _ee_titled_act_xml(title: str, paragraphs: str) -> bytes:
    return f"""
    <oigusakt xmlns="akt_1_10.06.2010">
      <aktinimi><nimi><pealkiri>{title}</pealkiri></nimi></aktinimi>
      <sisu>
        {paragraphs}
      </sisu>
    </oigusakt>
    """.encode()


def test_filter_cancelled_pending_refs_does_not_widen_a_partial_repeal(
    monkeypatch,
) -> None:
    source_title = "Toiduseaduse muutmise seadus"
    source_xml = _ee_titled_act_xml(
        source_title,
        """
        <paragrahv>
          <paragrahvNr>1</paragrahvNr>
          <paragrahvPealkiri>Toiduseaduse muutmine</paragrahvPealkiri>
          <sisuTekst><tavatekst>Toiduseaduses tehakse järgmised muudatused.</tavatekst></sisuTekst>
        </paragrahv>
        <paragrahv>
          <paragrahvNr>2</paragrahvNr>
          <paragrahvPealkiri>Toiduseaduse muutmine</paragrahvPealkiri>
          <sisuTekst><tavatekst>Toiduseaduse § 4 muudetakse.</tavatekst></sisuTekst>
        </paragrahv>
        """,
    )
    partial_xml = _ee_titled_act_xml(
        source_title + "e muutmise seadus",
        """
        <paragrahv>
          <paragrahvNr>1</paragrahvNr>
          <paragrahvPealkiri>Toiduseaduse muutmise seaduse muutmine</paragrahvPealkiri>
          <sisuTekst><tavatekst>Toiduseaduse muutmise seaduse § 1 lõige 2 ja § 2 punkt 3 jäetakse välja.</tavatekst></sisuTekst>
        </paragrahv>
        """,
    )
    monkeypatch.setattr(
        "lawvm.estonia.replay.fetch_rt_xml",
        lambda akt_viide, archive: {"source": source_xml, "partial": partial_xml}[akt_viide],
    )
    refs = [
        _ref("source", "2024-01-01", "2025-01-01"),
        _ref("partial", "2024-06-01", "2025-01-01"),
    ]
    adjudications: list = []

    filtered = _ee_filter_cancelled_pending_refs(
        refs,
        target_title="Toiduseadus",
        archive=None,
        adjudications_out=adjudications,
    )

    assert [ref.aktViide for ref in filtered.accepted_items] == ["source", "partial"]
    assert filtered.rejected_items == ()
    assert adjudications == []


def test_filter_cancelled_pending_refs_does_not_widen_a_partial_rewrite(
    monkeypatch,
) -> None:
    source_title = "Toiduseaduse muutmise seadus"
    source_xml = _ee_titled_act_xml(
        source_title,
        """
        <paragrahv>
          <paragrahvNr>75</paragrahvNr>
          <paragrahvPealkiri>Toiduseaduse muutmine</paragrahvPealkiri>
          <sisuTekst><tavatekst>Toiduseaduse § 8 muudetakse.</tavatekst></sisuTekst>
        </paragrahv>
        """,
    )
    rewriter_xml = _ee_titled_act_xml(
        source_title + "e muutmise seadus",
        """
        <paragrahv>
          <paragrahvNr>1</paragrahvNr>
          <paragrahvPealkiri>Toiduseaduse muutmise seaduse muutmine</paragrahvPealkiri>
          <sisuTekst>
            <HTMLKonteiner><![CDATA[
              <p><b>4)</b> paragrahvi 75 lõike 1 tekst muudetakse ja sõnastatakse järgmiselt:</p>
              <p>„Toiduseaduse § 8 lõige 1 muudetakse.”</p>
            ]]></HTMLKonteiner>
          </sisuTekst>
        </paragrahv>
        """,
    )
    monkeypatch.setattr(
        "lawvm.estonia.replay.fetch_rt_xml",
        lambda akt_viide, archive: {"source": source_xml, "rewriter": rewriter_xml}[akt_viide],
    )
    refs = [
        _ref("source", "2024-01-01", "2025-09-01"),
        _ref("rewriter", "2024-06-01", "2025-09-01"),
    ]
    adjudications: list = []

    filtered = _ee_filter_cancelled_pending_refs(
        refs,
        target_title="Toiduseadus",
        archive=None,
        adjudications_out=adjudications,
    )

    assert [ref.aktViide for ref in filtered.accepted_items] == ["source", "rewriter"]
    assert filtered.rejected_items == ()
    assert adjudications == []


def test_filter_cancelled_pending_refs_keeps_earlier_slice_when_future_slice_is_repealed(
    monkeypatch,
) -> None:
    source_title = "Toiduseaduse muutmise seadus"
    source_xml = _ee_titled_act_xml(
        source_title,
        """
        <paragrahv>
          <paragrahvNr>1</paragrahvNr>
          <paragrahvPealkiri>Toiduseaduse muutmine</paragrahvPealkiri>
          <sisuTekst><tavatekst>Toiduseaduses tehakse järgmised muudatused.</tavatekst></sisuTekst>
        </paragrahv>
        """,
    )
    repealer_xml = _ee_titled_act_xml(
        source_title + "e muutmise seadus",
        """
        <paragrahv>
          <paragrahvNr>1</paragrahvNr>
          <paragrahvPealkiri>Toiduseaduse muutmise seaduse muutmine</paragrahvPealkiri>
          <sisuTekst><tavatekst>Toiduseaduse muutmise seaduse § 1 jäetakse välja.</tavatekst></sisuTekst>
        </paragrahv>
        """,
    )
    monkeypatch.setattr(
        "lawvm.estonia.replay.fetch_rt_xml",
        lambda akt_viide, archive: {"act": source_xml, "repealer": repealer_xml}[akt_viide],
    )
    early = _ref("act", "2010-01-01", "2012-01-01")
    future = _ref("act", "2010-01-01", "2014-01-01")
    repealer = _ref("repealer", "2013-06-01", "2014-01-01")
    adjudications: list = []

    filtered = _ee_filter_cancelled_pending_refs(
        [future, early, repealer],
        target_title="Toiduseadus",
        archive=None,
        adjudications_out=adjudications,
    )

    assert [(ref.aktViide, ref.joustumine) for ref in filtered.accepted_items] == [
        (early.aktViide, early.joustumine),
        (repealer.aktViide, repealer.joustumine),
    ]
    assert [(item.item.aktViide, item.item.joustumine) for item in filtered.rejected_items] == [
        (future.aktViide, future.joustumine),
    ]
    assert adjudications[0].detail["filtered_effective"] == "2014-01-01"
    assert adjudications[0].detail["reason"] == "source_paragraphs_repealed_before_commencement"


def test_filter_cancelled_pending_refs_incomplete_population_stays_unresolved(
    monkeypatch,
) -> None:
    source_title = "Toiduseaduse muutmise seadus"
    source_xml = _ee_titled_act_xml(
        source_title,
        """
        <paragrahv>
          <paragrahvNr>1</paragrahvNr>
          <paragrahvPealkiri>Toiduseaduse muutmine</paragrahvPealkiri>
          <sisuTekst><tavatekst>Toiduseaduse § 2 muudetakse.</tavatekst></sisuTekst>
        </paragrahv>
        <paragrahv>
          <paragrahvNr>2</paragrahvNr>
          <paragrahvPealkiri>Toiduseaduse muutmine</paragrahvPealkiri>
          <sisuTekst><tavatekst>Toiduseaduse § 3 muudetakse.</tavatekst></sisuTekst>
        </paragrahv>
        """,
    )
    repealer_xml = _ee_titled_act_xml(
        source_title + "e muutmise seadus",
        """
        <paragrahv>
          <paragrahvNr>1</paragrahvNr>
          <paragrahvPealkiri>Toiduseaduse muutmise seaduse muutmine</paragrahvPealkiri>
          <sisuTekst><tavatekst>Toiduseaduse muutmise seaduse § 1 jäetakse välja.</tavatekst></sisuTekst>
        </paragrahv>
        """,
    )
    monkeypatch.setattr(
        "lawvm.estonia.replay.fetch_rt_xml",
        lambda akt_viide, archive: {"source": source_xml, "repealer": repealer_xml}[akt_viide],
    )
    refs = [
        _ref("source", "2024-01-01", "2025-01-01"),
        _ref("repealer", "2024-06-01", "2025-01-01"),
    ]
    adjudications: list = []

    filtered = _ee_filter_cancelled_pending_refs(
        refs,
        target_title="Toiduseadus",
        archive=None,
        adjudications_out=adjudications,
    )

    assert [ref.aktViide for ref in filtered.accepted_items] == ["source", "repealer"]
    assert filtered.rejected_items == ()
    assert adjudications == []


def test_ee_rt_xml_source_lane_detail_returns_typed_selection_evidence() -> None:
    typed_selection = _ee_rt_xml_source_lane_detail(
        rule_id="ee_amendment_source_fetch_failed",
        phase="acquisition",
        reason="amendment_source_fetch_failed",
        akt_viide="108072025001",
        attempt_status="fetch_failed",
        selected_lane="no_source_lane_selected_fetch_failed",
        selected=False,
    )
    assert type(typed_selection) is SourceLaneSelectionEvidence
    wire = typed_selection.to_diagnostic_detail()
    assert wire["family"] == "source_lane_selection"
    assert wire["selected_source_lane"] == "no_source_lane_selected_fetch_failed"
    assert wire["source_lane_attempts"] == (
        {
            "lane": "riigi_teataja_xml",
            "lane_attempt_status": "fetch_failed",
            "locator": "ee/108072025001",
        },
    )


def test_filter_cancelled_pending_refs_records_source_fetch_failure_and_retains_ref(
    monkeypatch,
) -> None:
    source_xml = """
    <oigusakt xmlns="akt_1_10.06.2010">
      <aktinimi><nimi><pealkiri>Source act</pealkiri></nimi></aktinimi>
      <sisu>
        <paragrahv>
          <paragrahvNr>1</paragrahvNr>
          <paragrahvPealkiri>Ettevõtlustulu lihtsustatud maksustamise seaduse muutmine</paragrahvPealkiri>
          <sisuTekst><tavatekst>Ettevõtlustulu lihtsustatud maksustamise seaduses tehakse muudatused.</tavatekst></sisuTekst>
        </paragrahv>
      </sisu>
    </oigusakt>
    """.encode()

    def fake_fetch_rt_xml(akt_viide: str, archive) -> bytes:
        if akt_viide == "108072025001":
            raise RuntimeError("rt unavailable")
        return source_xml

    monkeypatch.setattr("lawvm.estonia.replay.fetch_rt_xml", fake_fetch_rt_xml)
    refs = [
        _ref("108072025001", "2025-06-18", "2026-01-01"),
        _ref("118122025003", "2025-12-03", "2026-01-01"),
    ]
    adjudications = []

    filtered = _ee_filter_cancelled_pending_refs(
        refs,
        target_title="Ettevõtlustulu lihtsustatud maksustamise seadus",
        archive=None,
        adjudications_out=adjudications,
    )

    assert list(filtered.accepted_items) == refs
    assert [adjudication.kind for adjudication in adjudications] == [
        "ee_cancelled_pending_ref_source_fetch_failed"
    ]
    assert adjudications[0].source_statute == "ee/108072025001"
    assert adjudications[0].detail["ref_amendment"] == "108072025001"
    assert adjudications[0].detail["reason"] == "pending_ref_source_fetch_failed"
    assert adjudications[0].detail["rule_id"] == "ee_cancelled_pending_ref_source_fetch_failed"
    assert adjudications[0].detail["phase"] == "acquisition"
    assert adjudications[0].detail["family"] == "pending_amendment_cancellation_filter"
    assert adjudications[0].detail["blocking"] is True
    assert adjudications[0].detail["strict_disposition"] == "block"
    assert adjudications[0].detail["quirks_disposition"] == "record"
    assert adjudications[0].detail["exception_type"] == "RuntimeError"
    source_lane = adjudications[0].detail["source_lane_selection"]
    assert source_lane["family"] == "source_lane_selection"
    assert source_lane["selected_source_lane"] == "no_source_lane_selected_fetch_failed"
    assert source_lane["source_lane_attempts"] == (
        {
            "lane": "riigi_teataja_xml",
            "lane_attempt_status": "fetch_failed",
            "locator": "ee/108072025001",
        },
    )


def test_filter_cancelled_pending_refs_records_metadata_parse_failure_and_retains_ref(
    monkeypatch,
) -> None:
    source_xml = """
    <oigusakt xmlns="akt_1_10.06.2010">
      <aktinimi><nimi><pealkiri>Source act</pealkiri></nimi></aktinimi>
      <sisu>
        <paragrahv>
          <paragrahvNr>1</paragrahvNr>
          <paragrahvPealkiri>Ettevõtlustulu lihtsustatud maksustamise seaduse muutmine</paragrahvPealkiri>
          <sisuTekst><tavatekst>Ettevõtlustulu lihtsustatud maksustamise seaduses tehakse muudatused.</tavatekst></sisuTekst>
        </paragrahv>
      </sisu>
    </oigusakt>
    """.encode()

    def fake_fetch_rt_xml(akt_viide: str, archive) -> bytes:
        if akt_viide == "108072025001":
            return b"<oigusakt>"
        return source_xml

    monkeypatch.setattr("lawvm.estonia.replay.fetch_rt_xml", fake_fetch_rt_xml)
    refs = [
        _ref("108072025001", "2025-06-18", "2026-01-01"),
        _ref("118122025003", "2025-12-03", "2026-01-01"),
    ]
    adjudications = []

    filtered = _ee_filter_cancelled_pending_refs(
        refs,
        target_title="Ettevõtlustulu lihtsustatud maksustamise seadus",
        archive=None,
        adjudications_out=adjudications,
    )

    assert list(filtered.accepted_items) == refs
    assert [adjudication.kind for adjudication in adjudications] == [
        "ee_cancelled_pending_ref_metadata_parse_failed"
    ]
    assert adjudications[0].source_statute == "ee/108072025001"
    assert adjudications[0].detail["ref_amendment"] == "108072025001"
    assert adjudications[0].detail["reason"] == "pending_ref_metadata_parse_failed"
    assert adjudications[0].detail["rule_id"] == "ee_cancelled_pending_ref_metadata_parse_failed"
    assert adjudications[0].detail["phase"] == "metadata_extraction"
    assert adjudications[0].detail["family"] == "pending_amendment_cancellation_filter"
    assert adjudications[0].detail["blocking"] is True
    assert adjudications[0].detail["strict_disposition"] == "block"
    assert adjudications[0].detail["quirks_disposition"] == "record"
    assert adjudications[0].detail["exception_type"] == "ParseError"


def test_filter_ops_for_ref_slice_prefers_clause_local_effective_ops_for_later_same_act_slice() -> None:
    ref = _ref("13361493", "2010-09-16", "2012-01-01")
    base_refs = (
        _ref("13361493", "2010-09-16", "2010-10-15"),
        _ref("103022011001", "2011-02-13", "2011-02-13"),
    )
    ops = [
        LegalOperation(
            op_id="earlier-slice-op",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "8_1"),)),
            payload=IRNode(kind=IRNodeKind.CONTENT, text="earlier"),
            source=OperationSource(statute_id="ee/13361493", effective="", raw_text="§ 65"),
        ),
        LegalOperation(
            op_id="later-slice-op",
            sequence=2,
            action=StructuralAction.REPEAL,
            target=LegalAddress(path=(("section", "1"),)),
            source=OperationSource(statute_id="ee/13361493", effective="2012-01-01", raw_text="§ 66"),
        ),
    ]

    adjudications = []
    filtered = _ee_filter_ops_for_ref_slice(
        ops,
        ref=ref,
        base_refs=base_refs,
        adjudications_out=adjudications,
    )

    assert [op.op_id for op in filtered.accepted_items] == ["later-slice-op"]
    assert [adjudication.kind for adjudication in adjudications] == [
        "ee_ref_slice_operation_filtered"
    ]
    assert adjudications[0].op_id == "earlier-slice-op"
    assert adjudications[0].detail["reason"] == "unsliced_op_after_earlier_same_act_slice"


def test_filter_ops_for_ref_slice_keeps_unsliced_and_current_local_ops_on_earliest_slice() -> None:
    ref = _ref("130062020007", "2020-06-15", "2020-07-01")
    ops = [
        LegalOperation(
            op_id="unsliced-op",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "2"),)),
            payload=IRNode(kind=IRNodeKind.CONTENT, text="base"),
            source=OperationSource(statute_id="ee/130062020007", effective="", raw_text="§ 1 p 3"),
        ),
        LegalOperation(
            op_id="earliest-local-op",
            sequence=2,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "111"),)),
            payload=IRNode(kind=IRNodeKind.CONTENT, text="early"),
            source=OperationSource(statute_id="ee/130062020007", effective="2020-07-01", raw_text="§ 1 p 55"),
        ),
        LegalOperation(
            op_id="later-local-op",
            sequence=3,
            action=StructuralAction.REPEAL,
            target=LegalAddress(path=(("section", "88"), ("subsection", "3"))),
            source=OperationSource(statute_id="ee/130062020007", effective="2021-01-01", raw_text="§ 1 p 56"),
        ),
    ]

    adjudications = []
    filtered = _ee_filter_ops_for_ref_slice(
        ops,
        ref=ref,
        base_refs=(),
        all_refs=(
            _ref("130062020007", "2020-06-15", "2020-07-01"),
            _ref("130062020007", "2020-06-15", "2021-01-01"),
        ),
        adjudications_out=adjudications,
    )

    assert [op.op_id for op in filtered.accepted_items] == ["unsliced-op", "earliest-local-op"]
    assert [adjudication.op_id for adjudication in adjudications] == ["later-local-op"]
    assert adjudications[0].detail["reason"] == "op_effective_belongs_to_later_same_act_slice"


def test_filter_ops_for_ref_slice_records_future_effective_rejection() -> None:
    ref = _ref("130062020007", "2020-06-15", "2020-07-01")
    ops = [
        LegalOperation(
            op_id="future-local-op",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "111"),)),
            payload=IRNode(kind=IRNodeKind.CONTENT, text="future"),
            source=OperationSource(statute_id="ee/130062020007", effective="2020-12-01", raw_text="§ 1 p 55"),
        ),
    ]
    adjudications = []

    filtered = _ee_filter_ops_for_ref_slice(
        ops,
        ref=ref,
        base_refs=(),
        all_refs=(ref,),
        as_of="2020-08-01",
        adjudications_out=adjudications,
    )

    assert list(filtered.accepted_items) == []
    assert [adjudication.kind for adjudication in adjudications] == [
        "ee_ref_slice_operation_filtered"
    ]
    assert adjudications[0].op_id == "future-local-op"
    assert adjudications[0].detail["reason"] == "op_effective_after_requested_pit"
    assert adjudications[0].detail["rule_id"] == "ee_ref_slice_operation_filtered"
    assert adjudications[0].detail["phase"] == "temporal"
    assert adjudications[0].detail["family"] == "ref_slice_filter"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["quirks_disposition"] == "record"


def test_parse_old_format_ref_slice_drop_uses_ref_slice_filtered_adjudication() -> None:
    xml = """
    <tyviseadus xmlns="tyviseadus_1_10.02.2010">
      <sisu>
        <paragrahv>
          <paragrahvNr>1</paragrahvNr>
          <paragrahvPealkiri>Esimese seaduse muutmine</paragrahvPealkiri>
          <loige>
            <sisuTekst>
              <HTMLKonteiner><![CDATA[
                <p><b>1)</b> paragrahvi 14 lõike 2 punkt 2 tunnistatakse kehtetuks;</p>
              ]]></HTMLKonteiner>
            </sisuTekst>
          </loige>
        </paragrahv>
        <paragrahv>
          <paragrahvNr>2</paragrahvNr>
          <paragrahvPealkiri>Teise seaduse muutmine</paragrahvPealkiri>
          <loige>
            <sisuTekst>
              <HTMLKonteiner><![CDATA[
                <p><b>1)</b> paragrahvi 7 lõikes 1 asendatakse arv „1” arvuga „2”;</p>
              ]]></HTMLKonteiner>
            </sisuTekst>
          </loige>
        </paragrahv>
        <paragrahv>
          <paragrahvNr>3</paragrahvNr>
          <paragrahvPealkiri>Seaduse jõustumine</paragrahvPealkiri>
          <loige>
            <sisuTekst>
              <tavatekst>Käesoleva seaduse § 2 jõustub 2014. aasta 1. juulil.</tavatekst>
            </sisuTekst>
          </loige>
        </paragrahv>
      </sisu>
    </tyviseadus>
    """.encode()
    adjudications = []

    ops = parse_ee_amendment_ops(
        xml,
        "ee/test",
        target_title="Esimese seaduse",
        ref_effective="2014-07-01",
        has_earlier_same_act_slice=True,
        adjudications_out=adjudications,
    )

    assert ops == []
    assert [adjudication.kind for adjudication in adjudications] == [
        "ee_ref_slice_operation_filtered"
    ]
    assert adjudications[0].detail["reason"] == "old_format_ref_slice_target_not_owned"
    assert adjudications[0].detail["target_section_labels"] == ("1",)
    assert adjudications[0].detail["ref_effective"] == "2014-07-01"


def test_filter_ops_for_ref_slice_keeps_retroactive_local_ops_on_earliest_slice() -> None:
    ref = _ref("121042020001", "2020-04-15", "2020-04-22")
    ops = [
        LegalOperation(
            op_id="retroactive-local-op",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("section", "25_2"),)),
            payload=IRNode(kind=IRNodeKind.CONTENT, text="retroactive"),
            source=OperationSource(
                statute_id="ee/121042020001",
                effective="2020-01-01",
                raw_text="§ 10 p 2",
            ),
        ),
    ]

    filtered = _ee_filter_ops_for_ref_slice(
        ops,
        ref=ref,
        base_refs=(),
        all_refs=(ref,),
        as_of="2021-04-01",
    )

    assert [op.op_id for op in filtered.accepted_items] == ["retroactive-local-op"]


def test_filter_ops_for_ref_slice_keeps_later_local_ops_when_no_later_ref_slice_exists() -> None:
    ref = _ref("127122016002", "2016-12-27", "2018-01-01")
    base_refs = (
        _ref("127122016002", "2016-12-27", "2017-01-06"),
        _ref("127122016002", "2016-12-27", "2018-01-01"),
    )
    ops = [
        LegalOperation(
            op_id="earliest-local-op",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "26_1"), ("subsection", "4_4"))),
            source=OperationSource(statute_id="ee/127122016002", effective="2018-01-01", raw_text="§ 1 p 3"),
        ),
        LegalOperation(
            op_id="later-local-op",
            sequence=2,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "26_1"), ("subsection", "4_15"))),
            payload=IRNode(kind=IRNodeKind.CONTENT, text="later"),
            source=OperationSource(statute_id="ee/127122016002", effective="2018-12-01", raw_text="§ 1 p 7"),
        ),
        LegalOperation(
            op_id="latest-local-op",
            sequence=3,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "26_1"), ("subsection", "14"))),
            source=OperationSource(statute_id="ee/127122016002", effective="2019-01-01", raw_text="§ 1 p 12"),
        ),
    ]

    filtered = _ee_filter_ops_for_ref_slice(
        ops,
        ref=ref,
        base_refs=base_refs,
        all_refs=(ref,),
        as_of="2019-01-01",
    )

    assert [op.op_id for op in filtered.accepted_items] == [
        "earliest-local-op",
        "later-local-op",
        "latest-local-op",
    ]


def test_replay_ee_to_pit_keeps_payload_embedded_alates_phrase_inside_replacement_text() -> None:
    result = replay_ee_to_pit(
        "117042021005",
        as_of="2021-12-04",
        oracle_id="103122021023",
    )

    assert result.error is None
    assert result.n_ops == 2


def test_replay_ee_to_pit_does_not_reapply_unsliced_insert_on_later_same_act_slice() -> None:
    result = replay_ee_to_pit(
        "110112022009",
        as_of="2025-01-01",
        oracle_id="104122024022",
    )

    assert result.error is None
    assert result.divergences == []
    assert result.n_mismatch == 0
    assert result.n_ops_missing == 0
    assert result.n_con_missing == 0
    assert result.divergences == []
    assert all(
        type(kind) is str
        for snapshot in result.applied_snapshot_ops
        for kind, _label in snapshot.target.path
    )


def test_replay_ee_to_pit_closes_spordiseadus_insert_after_duplication_family() -> None:
    result = replay_ee_to_pit(
        "110072025004",
        as_of="2026-01-01",
        oracle_id="110072025005",
    )

    assert result.error is None
    assert result.divergences == []


def test_replay_ee_to_pit_renumbers_old_sections_before_inserting_new_section_one() -> None:
    result = replay_ee_to_pit(
        "126112020002",
        as_of="2023-07-03",
        oracle_id="129062023002",
    )

    assert result.error is None
    assert result.n_ops == 10
    assert result.n_mismatch == 0
    assert result.n_ops_missing == 0
    assert result.n_con_missing == 0
    assert result.divergences == []


@pytest.mark.slow
def test_replay_ee_to_pit_respects_old_format_commencement_range_after_item_gap() -> None:
    result = replay_ee_to_pit(
        "119032013007",
        as_of="2015-01-01",
        oracle_id="112072014164",
    )

    assert result.error is None
    assert [str(div.address) for div in result.divergences] == [
        "chapter:10",
        "chapter:10/section:53_5",
        "chapter:10/section:53_5/subsection:2",
    ]


def test_replay_ee_to_pit_respects_multiple_partial_commencement_dates_in_one_note() -> None:
    result = replay_ee_to_pit(
        "128122011069",
        as_of="2014-07-01",
        oracle_id="129062014128",
    )

    assert result.error is None
    assert result.n_mismatch == 0
    assert result.n_ops_missing == 0
    assert result.n_con_missing == 0
    assert result.divergences == []


def test_replay_ee_to_pit_keeps_retroactive_local_insertions_from_earliest_slice() -> None:
    result = replay_ee_to_pit(
        "127022019013",
        as_of="2021-04-01",
        oracle_id="122032021011",
    )

    assert result.error is None
    assert result.n_mismatch == 0
    assert result.n_ops_missing == 0
    assert result.n_con_missing == 0
    assert result.divergences == []


def test_replay_ee_to_pit_ignores_sentence_note_phrases_inside_replacement_payload() -> None:
    result = replay_ee_to_pit(
        "121122016033",
        as_of="2017-01-01",
        oracle_id="121122016034",
    )

    assert result.error is None
    assert result.n_mismatch == 0
    assert result.n_ops_missing == 0
    assert result.n_con_missing == 0
    assert result.divergences == []


def test_replay_ee_to_pit_respects_new_format_html_commencement_item_slices() -> None:
    result = replay_ee_to_pit(
        "131032022006",
        as_of="2025-01-01",
        oracle_id="129062024012",
    )

    assert result.error is None
    assert result.n_mismatch == 0
    assert result.n_ops_missing == 0
    assert result.n_con_missing == 0
    assert result.divergences == []


def test_replay_ee_to_pit_keeps_mixed_delete_and_replace_sentence_targets_distinct() -> None:
    result = replay_ee_to_pit(
        "130122025021",
        as_of="2027-01-01",
        oracle_id="130122025022",
    )

    assert result.error is None
    assert result.n_mismatch == 0
    assert result.n_ops_missing == 0
    assert result.n_con_missing == 0
    assert result.divergences == []


def test_replay_ee_to_pit_superscript_subsection_repeals_do_not_clear_plain_base_subsection() -> None:
    result = replay_ee_to_pit(
        "127092024014",
        as_of="2025-10-01",
        oracle_id="107052025002",
    )

    assert result.error is None
    assert result.n_mismatch == 0
    assert result.n_ops_missing == 0
    assert result.n_con_missing == 0
    assert result.divergences == []


def test_case_inflected_delete_matches_plural_used_phrase_forms() -> None:
    text = "Keskkonnaministeerium kaasab töösse maavalitsusi ja kohalikke omavalitsusi."

    updated = _ee_apply_text_replace_value(
        text,
        "maavalitsused ja",
        "",
        case_inflected=True,
    )

    assert updated == "Keskkonnaministeerium kaasab töösse kohalikke omavalitsusi."


def test_case_inflected_delete_matches_trailing_punctuation_forms() -> None:
    text = (
        "Keskkonnaamet kaasab tegevuskava koostamisse vesikonna territooriumil "
        "asuvaid maavalitsusi, kohalikke omavalitsusi ning teisi asjast huvitatud isikuid."
    )

    updated = _ee_apply_text_replace_value(
        text,
        "maavalitsus,",
        "",
        case_inflected=True,
    )

    assert (
        updated
        == "Keskkonnaamet kaasab tegevuskava koostamisse vesikonna territooriumil "
        "asuvaid kohalikke omavalitsusi ning teisi asjast huvitatud isikuid."
    )


def test_case_inflected_replace_matches_mang_and_korraldaja_forms() -> None:
    text = (
        "Õnnemängu mängimise piirangutega isikute nimekiri edastab "
        "andmed õnnemängu korraldajale ja õnnemängukorraldajatele."
    )

    updated = _ee_apply_text_replace_value(
        text,
        "õnnemäng",
        "hasartmäng",
        case_inflected=True,
        all_occurrences=True,
    )
    updated = _ee_apply_text_replace_value(
        updated or "",
        "õnnemängukorraldaja",
        "hasartmängukorraldaja",
        case_inflected=True,
        all_occurrences=True,
    )

    assert (
        updated
        == "Hasartmängu mängimise piirangutega isikute nimekiri edastab "
        "andmed hasartmängu korraldajale ja hasartmängukorraldajatele."
    )


def test_case_inflected_noop_does_not_mutate_replacement_like_prefix() -> None:
    text = "teavitama Veterinaar- ja Toiduameti kohalikku asutust."

    skipped = _ee_apply_text_replace_value(
        text,
        "Veterinaar- ja Toiduameti kohaliku asutuse juht",
        "Veterinaar- ja Toiduamet",
        case_inflected=True,
        all_occurrences=True,
    )
    updated = _ee_apply_text_replace_value(
        skipped or "",
        "Veterinaar- ja Toiduameti kohalik asutus",
        "Veterinaar- ja Toiduamet",
        case_inflected=True,
        all_occurrences=True,
    )

    assert skipped == text
    assert updated == "teavitama Veterinaar- ja Toiduametit."


def test_case_inflected_replace_matches_loom_to_tsintsilja_forms() -> None:
    cases = {
        "Karuslooma pidamise ruum.": "Tšintšilja pidamise ruum.",
        "Karusloomale peab olema tagatud vesi.": "Tšintšiljal peab olema tagatud vesi.",
        "Karusloomaga kokkupuutuv vahend.": "Tšintšiljaga kokkupuutuv vahend.",
        "Karuslooma peab olema võimalik välja viia.": "Tšintšiljat peab olema võimalik välja viia.",
        "Karuslooma ei tohi pidada alaliselt pimedas.": "Tšintšiljat ei tohi pidada alaliselt pimedas.",
        "Võõrutatud karuslooma peetakse emast kaugemal.": "Võõrutatud tšintšiljat peetakse emast kaugemal.",
        "Karuslooma harjutatakse inimese lähedusega.": "Tšintšiljat harjutatakse inimese lähedusega.",
        "põgenenud karuslooma püüdmiseks kasutatakse lõksu.": "põgenenud tšintšilja püüdmiseks kasutatakse lõksu.",
    }

    for source, expected in cases.items():
        assert (
            _ee_apply_text_replace_value(
                source,
                "karusloom",
                "tšintšilja",
                case_inflected=True,
                all_occurrences=True,
            )
            == expected
        )


def test_case_inflected_replace_keeps_us_parenthetical_nom_and_illative() -> None:
    updated = _ee_apply_text_replace_value(
        (
            "kus peetakse tšintšiljasid (edaspidi tšintšiljakasvandus), "
            "rajatakse karusloomakasvandusse."
        ),
        "karusloomakasvandus",
        "tšintšiljakasvandus",
        case_inflected=True,
    )

    assert (
        updated
        == (
            "kus peetakse tšintšiljasid (edaspidi tšintšiljakasvandus), "
            "rajatakse tšintšiljakasvandusse."
        )
    )


def test_case_inflected_replace_keeps_nominative_before_kava_noun() -> None:
    updated = _ee_apply_text_replace_value(
        "uuendab Siseministeerium kava täiendamise menetluse.",
        "Siseministeerium",
        "Rahandusministeerium",
        case_inflected=True,
    )

    assert updated == "uuendab Rahandusministeerium kava täiendamise menetluse."


def test_insert_after_accepts_genitive_plural_modifier_surface_variant() -> None:
    updated = _ee_apply_text_replace_value(
        "koostab hindamistulemuste alusel projektitaotluste paremusjärjestuse.",
        "projektitaotluse paremusjärjestuse",
        "projektitaotluse paremusjärjestuse ettepaneku",
        mode="insert_after",
        case_inflected=False,
    )

    assert updated == "koostab hindamistulemuste alusel projektitaotluste paremusjärjestuse ettepaneku."


def test_case_inflected_numeric_suffix_rewrite_matches_suffix_forms() -> None:
    assert (
        _ee_apply_text_replace_value(
            "vastavalt määruse lisale.",
            "lisa",
            "lisa 1",
            case_inflected=True,
        )
        == "vastavalt määruse lisale 1."
    )
    assert (
        _ee_apply_text_replace_value(
            "Määruse lisas toodud tabel.",
            "lisa",
            "lisa 1",
            case_inflected=True,
        )
        == "Määruse lisas 1 toodud tabel."
    )


def test_apply_ee_ops_resolves_section_item_replace_to_unique_descendant_item() -> None:
    statute = IRStatute(
        statute_id="ee/test",
        title="Test",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="2",
                    text="Chapter",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SECTION,
                            label="7",
                            text="Section",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.SUBSECTION,
                                    label="1",
                                    text="Intro",
                                    children=(
                                        IRNode(kind=IRNodeKind.ITEM, label="7_1", text="old item;"),
                                    ),
                                ),
                                IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="Other subsection."),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    op = LegalOperation(
        op_id="ee-test-op",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "7"), ("item", "7_1"))),
        payload=IRNode(kind=IRNodeKind.CONTENT, text="7 1) new item;"),
    )
    adjudications = []
    snapshots = []

    replayed = apply_ee_ops(statute, [op], lo_ops_out=snapshots, adjudications_out=adjudications)

    section = replayed.body.children[0].children[0]
    item = section.children[0].children[0]
    assert item.text == "new item."
    assert any(adj.kind == "ee_section_item_replace_unique_descendant_item" for adj in adjudications)
    assert [(snap.action, snap.target.path) for snap in snapshots] == [
        (StructuralAction.REPLACE, (("chapter", "2"), ("section", "7"))),
    ]


def test_apply_ee_ops_preserves_explicit_item_replacement_terminal() -> None:
    base = IRStatute(
        statute_id="ee/test",
        title="Test",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="31",
                    text="Taotlus",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="3",
                            text="Taotlusele lisatakse:",
                            children=(
                                IRNode(kind=IRNodeKind.ITEM, label="5", text="eelmine punkt;"),
                                IRNode(kind=IRNodeKind.ITEM, label="6", text="vana punkt;"),
                                IRNode(kind=IRNodeKind.ITEM, label="16", text="hilisem punkt."),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    op = LegalOperation(
        op_id="ee/test/item-terminal",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "31"), ("subsection", "3"), ("item", "6"))),
        payload=IRNode(kind=IRNodeKind.CONTENT, text="6) uus punkt."),
        source=OperationSource(statute_id="ee/test", raw_text="punkt 6 sõnastatakse järgmiselt"),
    )

    replayed = apply_ee_ops(base, [op])
    section = replayed.body.children[0]
    subsection = section.children[0]
    item_6 = next(child for child in subsection.children if child.label == "6")

    assert item_6.text == "uus punkt."
    assert item_6.attrs["source_family"] == "ee_explicit_item_replacement_terminal_preserved"


def test_apply_ee_ops_expands_plain_section_repeal_ranges_over_live_superscript_sections() -> None:
    base = IRStatute(
        statute_id="ee/test",
        title="Test",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="2",
                    text="Chapter",
                    children=(
                        IRNode(kind=IRNodeKind.SECTION, label="8", text="base 8"),
                        IRNode(kind=IRNodeKind.SECTION, label="8_1", text="base 8_1"),
                        IRNode(kind=IRNodeKind.SECTION, label="9", text="base 9"),
                        IRNode(kind=IRNodeKind.SECTION, label="10", text="base 10"),
                    ),
                ),
            ),
        ),
    )
    op = LegalOperation(
        op_id="plain-range-repeal",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("section", "8"),)),
        payload=None,
        provenance_tags=(
            encode_ee_selection_meta_note(
                make_section_selection_meta(
                    explicit_labels=("8", "9"),
                    plain_numeric_ranges=(("8", "9"),),
                )
            ),
        ),
        source=OperationSource(
            statute_id="ee/test-amendment",
            raw_text="§-d 8–9 tunnistatakse kehtetuks",
        ),
    )

    replayed = apply_ee_ops(base, [op])
    chapter = replayed.body.children[0]
    sections = {child.label: child for child in chapter.children}

    assert sections["8"].attrs.get("kehtetu") is True
    assert sections["8_1"].attrs.get("kehtetu") is True
    assert sections["9"].attrs.get("kehtetu") is True
    assert sections["10"].attrs.get("kehtetu") is None


def test_apply_ee_ops_subsection_insert_is_noop_when_identical_slot_already_exists() -> None:
    base = IRStatute(
        statute_id="ee/test",
        title="Test",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="5",
                    text="Chapter",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SECTION,
                            label="26_6",
                            text="Title",
                            children=(
                                IRNode(kind=IRNodeKind.SUBSECTION, label="4", text="Existing"),
                                IRNode(
                                    kind=IRNodeKind.SUBSECTION,
                                    label="4_1",
                                    text="Riigipiiri uletava pohjaveekogumi korral kooskolastatakse.",
                                ),
                                IRNode(kind=IRNodeKind.SUBSECTION, label="5", text="After"),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    op = LegalOperation(
        op_id="subsection-insert-same-slot",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "26_6"), ("subsection", "4_1"))),
        payload=IRNode(
            kind=IRNodeKind.CONTENT,
            text="(4 1) Riigipiiri uletava pohjaveekogumi korral kooskolastatakse.",
        ),
        source=OperationSource(statute_id="ee/test-amendment", raw_text="§ 1 p 3"),
    )

    replayed = apply_ee_ops(base, [op])
    chapter = replayed.body.children[0]
    section = chapter.children[0]
    subsection = next(
        child for child in section.children if child.kind == IRNodeKind.SUBSECTION and child.label == "4_1"
    )

    assert subsection.text == "Riigipiiri uletava pohjaveekogumi korral kooskolastatakse."


def test_replay_ee_to_pit_covers_live_superscript_section_inside_plain_repeal_range() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "103022011005",
        "2012-01-01",
        archive=archive,
        oracle_id="103022011007",
    )

    assert result.error is None
    assert result.oracle_id == "103022011007"
    assert not any(
        str(div.address).startswith("chapter:2/section:8_1")
        for div in result.divergences
    )


@pytest.mark.slow
def test_replay_ee_to_pit_recovers_same_section_companion_item_repeal() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "119032013003",
        "2025-12-31",
        archive=archive,
        oracle_id="131122025003",
    )

    assert result.error is None
    divergence_addresses = {str(div.address) for div in result.divergences}
    assert "chapter:2/section:8_1/subsection:8/item:5" not in divergence_addresses
    assert not any(
        address.startswith("chapter:2/section:8_1")
        for address in divergence_addresses
    )
    assert "chapter:2/section:7/subsection:7_1/item:1" in divergence_addresses


def test_replay_ee_to_pit_treats_kehtetu_child_section_heading_as_empty_in_parent_comparison() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "116062020010",
        "2025-09-01",
        archive=archive,
        oracle_id="102012025043",
    )

    assert result.error is None
    assert result.oracle_id == "102012025043"
    assert result.divergences == []


@pytest.mark.slow
def test_replay_ee_to_pit_does_not_reapply_whole_mixed_commencement_act_on_later_slice() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "106052020038",
        "2023-07-01",
        archive=archive,
        oracle_id="127092023012",
    )

    assert result.error is None
    assert result.oracle_id == "127092023012"
    assert result.divergences == []


@pytest.mark.slow
def test_replay_ee_to_pit_honors_mixed_global_replace_exclusions_in_mahepollumajandus() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "124112016002",
        "2023-07-01",
        archive=archive,
        oracle_id="127092023006",
    )

    assert result.error is None
    assert result.oracle_id == "127092023006"
    assert result.divergences == []


def test_replay_ee_to_pit_honors_generic_ministry_reorganization_exception_for_kalapuugiseadus() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "111112022002",
        "2023-07-01",
        archive=archive,
        oracle_id="130062023023",
    )

    assert result.error is None
    assert result.replayed is not None
    assert not any(
        str(div.address) == "chapter:7/section:90_2/subsection:2"
        for div in result.divergences
    )
    chapter = next(
        child for child in result.replayed.body.children if child.kind == IRNodeKind.CHAPTER and child.label == "7"
    )
    section = next(child for child in chapter.children if child.kind == IRNodeKind.SECTION and child.label == "90_2")
    subsection = next(child for child in section.children if child.kind == IRNodeKind.SUBSECTION and child.label == "2")
    assert "Maaeluministeeriumile" in subsection.text
    assert "Regionaal-ja Põllumajandusministeeriumile" not in subsection.text


def test_replay_ee_to_pit_handles_elukaaslane_comma_insert_after_family_in_perekonnaseadus() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "111012023012",
        "2025-01-01",
        archive=archive,
        oracle_id="107052025017",
    )

    assert result.error is None
    assert result.oracle_id == "107052025017"
    assert result.divergences == []


def test_replay_ee_to_pit_handles_insert_after_sonu_once_in_ohvriabi() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "104112016005",
        "2019-01-14",
        archive=archive,
        oracle_id="104012019016",
    )

    assert result.error is None
    assert result.oracle_id == "104012019016"
    assert result.divergences == []


def test_replay_ee_to_pit_preserves_semicolon_before_empty_item_stubs_in_huvikooli() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "103052017009",
        "2025-09-01",
        archive=archive,
        oracle_id="109012025004",
    )

    assert result.error is None
    assert result.oracle_id == "109012025004"
    assert result.divergences == []


def test_replay_ee_to_pit_applies_labivalt_insert_after_to_all_matches_in_fims() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "123122022027",
        "2025-01-01",
        archive=archive,
        oracle_id="114032025014",
    )

    assert result.error is None
    assert result.oracle_id == "114032025014"
    assert result.divergences == []
    assert result.materialization_account is not None
    assert result.materialization_account.is_degraded is False


def test_replay_ee_to_pit_refuses_duplicate_top_level_parts_in_laevaregistrid() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "114032025021",
        "2025-05-01",
        archive=archive,
        oracle_id="117042025031",
    )

    assert result.error is not None
    assert "Failed to materialize PIT" in result.error
    assert result.replayed is None
    assert result.oracle_id == "117042025031"
    account = result.materialization_account
    assert isinstance(account, MaterializationAccount)
    assert account.materialization_status == "degraded_timeline_issues"
    assert account.blocking_rule_ids == (
        "timeline.duplicate_same_label_child_carried_continuity",
    )
    assert tuple(str(issue.address) for issue in account.issues if issue.blocking) == (
        "part:2",
    )
    assert account.certificate is not None


def test_replay_ee_to_pit_fans_out_shared_heading_rename_in_meretoo() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "118032022002",
        "2026-02-07",
        archive=archive,
        oracle_id="128012026006",
    )

    assert result.error is None
    assert result.oracle_id == "128012026006"
    assert result.divergences == []


def test_replay_ee_to_pit_carries_s_inflected_wrapper_intro_context_in_lahetatud_tootajad() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "105102022003",
        "2026-01-01",
        archive=archive,
        oracle_id="117042025018",
    )

    assert result.error is None
    assert result.oracle_id == "117042025018"
    assert result.divergences == []


@pytest.mark.slow
def test_replay_ee_to_pit_collapses_generic_minister_tail_in_rahuaja_riigikaitse() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "120032013023",
        "2015-09-01",
        archive=archive,
        oracle_id="101092015026",
    )

    assert result.error is None
    assert result.oracle_id == "101092015026"
    assert result.divergences == []


@pytest.mark.slow
def test_replay_ee_to_pit_applies_maavalitsus_delete_rewrites_in_veeseadus() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "127122016006",
        "2019-01-01",
        archive=archive,
        oracle_id="112122018081",
    )

    assert result.error is None
    assert result.oracle_id == "112122018081"
    assert result.divergences == []


def test_replay_ee_to_pit_closes_advokatuur_chapter4_and_leaves_only_oracle_drift_tail() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "122122020038",
        "2025-01-01",
        archive=archive,
        oracle_id="114032025004",
    )

    assert result.error is None
    assert result.oracle_id == "114032025004"
    assert {str(div.address) for div in result.divergences} == {
        "chapter:7",
        "chapter:7/section:82_5",
        "chapter:7/section:82_5/subsection:1",
    }


@pytest.mark.slow
def test_replay_ee_to_pit_keeps_nominative_ministry_in_vaarteomenetlus_coordination() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "122032024011",
        "2025-07-06",
        archive=archive,
        oracle_id="105072025019",
    )

    assert result.error is None
    assert result.oracle_id == "105072025019"
    assert result.divergences == []


@pytest.mark.slow
def test_replay_ee_to_pit_preserves_duplicate_loige_numbers_in_raudteeseadus_section_20() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "129112018003",
        "2019-11-30",
        archive=archive,
        oracle_id="129112019003",
    )

    assert result.error is None
    assert result.oracle_id == "129112019003"
    assert result.divergences == []


def test_replay_ee_to_pit_respects_old_format_partial_commencement_in_riigipiiri() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "107062024013",
        "2025-10-12",
        archive=archive,
        oracle_id="107062024014",
    )

    assert result.error is None
    assert result.oracle_id == "107062024014"
    assert result.divergences == []


def test_replay_ee_to_pit_respects_old_format_rakendamine_point_commencement() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "108012013017",
        "2013-04-01",
        archive=archive,
        oracle_id="108012013018",
    )

    assert result.error is None
    assert result.oracle_id == "108012013018"
    assert result.divergences == []


def test_replay_ee_to_pit_preserves_nested_quoted_act_title_in_text_insert() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "105092014003",
        "2017-08-12",
        archive=archive,
        oracle_id="109082017006",
    )

    assert result.error is None
    assert not any(
        str(div.address).startswith("chapter:4/section:21")
        for div in result.divergences
    )
    assert not any(
        str(div.address).startswith("chapter:8/section:35")
        for div in result.divergences
    )


def test_replay_ee_to_pit_repeals_flat_part_section_run_and_applies_nik_plural_case_inflection() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    def find_item(node: IRNode, section_label: str, item_label: str) -> IRNode | None:
        if node.kind == IRNodeKind.SECTION and node.label == section_label:
            for subsection in node.children:
                for item in subsection.children:
                    if item.kind == IRNodeKind.ITEM and item.label == item_label:
                        return item
        for child in node.children:
            found = find_item(child, section_label, item_label)
            if found is not None:
                return found
        return None

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "129052012009",
        "2013-04-01",
        archive=archive,
        oracle_id="128032013017",
    )

    assert result.error is None
    assert not any(str(div.address).startswith("section:15") for div in result.divergences)
    assert any(adjudication.kind == "ee_flat_part_repeal_span" for adjudication in result.adjudications)

    assert result.replayed is not None
    section_16_item_2 = find_item(result.replayed.body, "16", "2")
    section_18_item_19 = find_item(result.replayed.body, "18", "19")
    assert section_16_item_2 is not None
    assert section_18_item_19 is not None
    assert "ametnike ja töötajate koolitusstrateegia" in (section_16_item_2.text or "")
    assert "ametnikke ja töötajaid vajalike töövahenditega" in (section_18_item_19.text or "")


@pytest.mark.slow
def test_replay_ee_to_pit_replays_riigikogu_term_start_slice_in_erakonnaseadus() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "105022014005",
        "2023-02-01",
        archive=archive,
        oracle_id="105052022008",
    )

    assert result.error is None
    assert result.oracle_id == "105052022008"
    assert result.divergences == []


@pytest.mark.slow
def test_replay_ee_to_pit_does_not_reapply_earlier_old_format_target_on_later_omnibus_slice() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "121052014030",
        "2014-07-01",
        archive=archive,
        oracle_id="121052014031",
    )

    assert result.error is None
    assert result.oracle_id == "121052014031"
    assert {
        str(div.address)
        for div in result.divergences
    } == {
        "chapter:5",
        "chapter:5/division:3",
        "chapter:5/division:3/section:31",
        "chapter:5/division:3/section:31/subsection:1",
        "chapter:16",
        "chapter:16/section:95",
        "chapter:16/section:95/subsection:3",
    }


def test_replay_ee_to_pit_handles_year_prefixed_target_title_in_riigieelarve_amendment() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "126062024004",
        "2024-12-12",
        archive=archive,
        oracle_id="111122024014",
    )

    assert result.error is None
    assert result.oracle_id == "111122024014"
    assert result.divergences == []


@pytest.mark.slow
def test_replay_ee_to_pit_repeals_companion_subsection_tail_in_planeerimisseadus() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "111062024012",
        "2025-01-01",
        archive=archive,
        oracle_id="130122024014",
    )

    assert result.error is None
    assert result.oracle_id == "130122024014"
    assert result.divergences == []


def test_replay_ee_to_pit_handles_section_scoped_target_paragraph_title_in_asjaoigus() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "111112025002",
        "2026-02-07",
        archive=archive,
        oracle_id="128012026007",
    )

    assert result.error is None
    assert result.oracle_id == "128012026007"
    assert result.divergences == []


@pytest.mark.slow
def test_replay_ee_to_pit_finalizes_last_live_item_before_short_repeal_tail_in_fkes() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "111102024005",
        "2025-11-21",
        archive=archive,
        oracle_id="111112025017",
    )

    assert result.error is None
    assert result.oracle_id == "111112025017"
    assert result.divergences == []


@pytest.mark.slow
def test_replay_ee_to_pit_keeps_subsection_intro_text_replace_local_in_maagaasiseadus() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "109082022022",
        "2024-10-18",
        archive=archive,
        oracle_id="108102024012",
    )

    assert result.error is None
    assert result.oracle_id == "108102024012"
    divergence_addresses = {str(div.address) for div in result.divergences}
    assert "chapter:3/section:23_3" not in divergence_addresses
    assert "chapter:3/section:26_7/subsection:2/item:1" not in divergence_addresses
    assert "chapter:3/section:26_7/subsection:2/item:3" not in divergence_addresses
    assert {
        "chapter:3/section:26_7/subsection:1",
        "chapter:3/section:26_7/subsection:2",
        "chapter:3/section:26_7/subsection:2/item:6",
    }.issubset(divergence_addresses)
    ambiguity = [
        record for record in result.adjudications if record.kind == "ee_ambiguous_single_occurrence_text_replace"
    ]
    assert len(ambiguity) == 1
    assert ambiguity[0].detail["target"] == "section:26_7/subsection:1"
    assert ambiguity[0].detail["match_count"] == "2"


def test_replay_ee_to_pit_applies_case_inflected_protocol_compound_rewrite_and_classifies_oracle_drift() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "112032019073",
        "2023-07-18",
        archive=archive,
        oracle_id="115072023052",
    )

    assert result.error is None
    divergence_by_address = {str(div.address): div for div in result.divergences}
    divergence_addresses = tuple(divergence_by_address)
    assert "chapter:2/section:7" not in divergence_by_address
    assert "chapter:3/section:10/subsection:2" not in divergence_by_address
    assert "chapter:3/section:10/subsection:4" not in divergence_by_address
    assert "chapter:3/section:10/subsection:5" not in divergence_by_address
    subsection_1 = divergence_by_address["chapter:3/section:10/subsection:1"]
    assert "transfusiooniprotokollis" in (subsection_1.ops_text or "")
    assert "transfusiooniprotokolliks" in (subsection_1.consolidated_text or "")
    assert "chapter:3/section:10/subsection:1" in divergence_addresses
    residual_summary = build_ee_residual_summary(
        base_id="112032019073",
        oracle_id="115072023052",
        divergence_addresses=divergence_addresses,
    )
    assert residual_summary is not None
    assert residual_summary.unknown_current_divergence_count == 0
    assert residual_summary.matched_current_divergence_count == len(divergence_addresses)
    assert residual_summary.matched_current_bucket_counts == {"source_oracle_drift": len(divergence_addresses)}


def test_replay_ee_to_pit_applies_old_format_typographic_quote_text_replace() -> None:
    from lawvm.estonia.fetch import open_rt_archive

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "129122014074",
        "2016-02-21",
        archive=archive,
        oracle_id="118022016007",
    )

    assert result.error is None
    assert result.divergences == []


def test_replay_ee_to_pit_applies_104112020001_agency_rename_for_mahe_pair() -> None:
    from lawvm.estonia.fetch import open_rt_archive

    archive = open_rt_archive(readonly=True)
    try:
        result = replay_ee_to_pit(
            "112102018008",
            "2023-05-08",
            archive=archive,
            oracle_id="105052023004",
        )
    finally:
        close = getattr(archive, "close", None)
        if callable(close):
            close()

    assert result.error is None
    assert "104112020001" in result.amendments_applied
    replayed_texts: list[str] = []

    def collect_text(node: IRNode) -> None:
        if node.text:
            replayed_texts.append(node.text)
        for child in node.children:
            collect_text(child)

    assert result.replayed is not None
    collect_text(result.replayed.body)
    replayed_text = "\n".join(replayed_texts)
    assert "Põllumajandusamet" not in replayed_text
    assert "Veterinaar- ja Toiduamet" not in replayed_text
    assert "Põllumajandus- ja Toiduamet" in replayed_text


def test_replay_ee_to_pit_applies_title_and_text_rewrite_without_rewriting_later_payloads() -> None:
    from lawvm.estonia.fetch import open_rt_archive

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "126062012022",
        "2016-01-01",
        archive=archive,
        oracle_id="108072015019",
    )

    assert result.error is None
    assert result.divergences == []


def test_replay_ee_to_pit_preserves_quoted_title_in_later_payload_composition() -> None:
    from lawvm.estonia.fetch import open_rt_archive

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "124112010012",
        "2015-05-01",
        archive=archive,
        oracle_id="128042015015",
    )

    assert result.error is None
    divergence_addresses = {str(div.address) for div in result.divergences}
    assert "chapter:1/section:2/subsection:2" not in divergence_addresses


def test_parse_ee_amendment_ops_skips_global_rename_in_self_authored_rewrite_payload() -> None:
    """A same-act statute-wide rename must not re-edit a provision the same act rewrites.

    ``120112024001`` item 1 renames ``Terviseamet`` → ``Ravimiamet`` throughout
    the statute (except §41¹); item 11 rewrites §33 in full, deliberately keeping
    supervision split: subsection (1) → Ravimiamet, subsection (2) → Terviseamet.
    Composing the rename into the §33 payload would collapse that distinction and
    diverge from the official consolidation, which keeps Terviseamet in §33(2).
    """
    from lawvm.estonia.fetch import fetch_rt_xml, open_rt_archive

    archive = open_rt_archive(readonly=True)
    ops = parse_ee_amendment_ops(
        fetch_rt_xml("120112024001", archive),
        "ee/120112024001",
        target_title="Meditsiiniseadme seadus",
    )

    section_33 = next(
        op for op in ops if op.target.path and op.target.path[-1] == ("section", "33")
    )
    assert section_33.payload is not None
    payload_text = section_33.payload.text or ""
    # Subsection (1) keeps the renamed agency; subsection (2) keeps the original.
    assert "haldusjärelevalvet Ravimiamet." in payload_text
    assert "tervishoiuteenuse osutamisel teeb riiklikku ja haldusjärelevalvet Terviseamet." in payload_text
    assert (
        "ee_source_local_global_text_replace_payload_authors_rename_target_surface_skipped"
        in section_33.provenance_tags
    )


def test_replay_ee_to_pit_keeps_self_authored_agency_in_replaced_section() -> None:
    """End-to-end: §33/subsection:2 keeps Terviseamet and the pair is consistent."""
    from lawvm.estonia.fetch import open_rt_archive

    archive = open_rt_archive(readonly=True)
    result = replay_ee_to_pit(
        "122122022020",
        "2025-01-01",
        archive=archive,
        oracle_id="120112024002",
    )

    assert result.error is None
    divergence_addresses = {str(div.address) for div in result.divergences}
    assert "chapter:4/section:33/subsection:2" not in divergence_addresses
    assert "chapter:4/section:33" not in divergence_addresses
    assert "chapter:4" not in divergence_addresses


def test_replay_ee_to_pit_recovers_marutaudi_old_format_regulation_items() -> None:
    from lawvm.estonia.fetch import open_rt_archive

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "107072011007",
        "2019-12-14",
        archive=archive,
        oracle_id="111122019011",
    )

    assert result.error is None
    assert result.n_ops == 40
    assert {str(div.address) for div in result.divergences} == {
        "chapter:4",
        "chapter:4/division:3",
        "chapter:4/division:3/section:15",
        "chapter:4/division:3/section:15/subsection:5",
    }


def test_replay_ee_to_pit_recovers_newcastle_single_clause_and_nested_quote_families() -> None:
    from lawvm.estonia.fetch import open_rt_archive

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "131052011009",
        "2019-12-14",
        archive=archive,
        oracle_id="111122019012",
    )

    assert result.error is None
    assert result.n_ops == 73
    divergence_addresses = {str(div.address) for div in result.divergences}
    assert "chapter:2/section:4/subsection:3/item:7" not in divergence_addresses
    assert "chapter:2/section:4_1/subsection:8" not in divergence_addresses
    assert "chapter:3/division:1/section:8/subsection:1/item:8" not in divergence_addresses
    assert "chapter:3/division:3/section:16/subsection:3/item:3" not in divergence_addresses


def test_replay_ee_to_pit_adjudicates_spent_repeal_clause_presentation_drift() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "129122011237",
        "2013-04-01",
        archive=archive,
        oracle_id="129032013014",
    )

    assert result.error is None
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    assert "chapter:5/section:33" in divergence_addresses
    assert "chapter:5/section:33/subsection:1" in divergence_addresses
    residual_summary = build_ee_residual_summary(
        base_id="129122011237",
        oracle_id="129032013014",
        divergence_addresses=divergence_addresses,
    )
    assert residual_summary is not None
    assert residual_summary.unknown_current_divergence_count == 0
    assert residual_summary.matched_current_divergence_count == len(divergence_addresses)
    assert residual_summary.matched_current_bucket_counts == {"source_oracle_drift": len(divergence_addresses)}


def test_replay_ee_to_pit_adjudicates_source_oracle_inflection_surface_drift() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "104022011014",
        "2012-02-18",
        archive=archive,
        oracle_id="115022012004",
    )

    assert result.error is None
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    assert divergence_addresses == ("section:12_1", "section:12_1/subsection:1")
    assert "sätestatu." in (result.divergences[1].ops_text or "")
    assert "sätestatut." in (result.divergences[1].consolidated_text or "")
    residual_summary = build_ee_residual_summary(
        base_id="104022011014",
        oracle_id="115022012004",
        divergence_addresses=divergence_addresses,
    )
    assert residual_summary is not None
    assert residual_summary.unknown_current_divergence_count == 0
    assert residual_summary.matched_current_divergence_count == len(divergence_addresses)
    assert residual_summary.matched_current_bucket_counts == {"source_oracle_drift": len(divergence_addresses)}


def test_replay_ee_to_pit_adjudicates_source_oracle_case_form_payload_drift() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "101042022020",
        "2024-07-16",
        archive=archive,
        oracle_id="113072024004",
    )

    assert result.error is None
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    assert "chapter:3/section:6/subsection:3" in divergence_addresses
    subsection_divergence = next(
        div for div in result.divergences if str(div.address) == "chapter:3/section:6/subsection:3"
    )
    assert "§1 lõikes 6" in (subsection_divergence.ops_text or "")
    assert "§1 lõike 6" in (subsection_divergence.consolidated_text or "")
    residual_summary = build_ee_residual_summary(
        base_id="101042022020",
        oracle_id="113072024004",
        divergence_addresses=divergence_addresses,
    )
    assert residual_summary is not None
    assert residual_summary.unknown_current_divergence_count == 0
    assert residual_summary.matched_current_divergence_count == len(divergence_addresses)
    assert residual_summary.matched_current_bucket_counts == {"source_oracle_drift": len(divergence_addresses)}


def test_replay_ee_to_pit_closes_new_format_xml_alampunkt_omnibus_items() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "105012016010",
        "2016-07-01",
        archive=archive,
        oracle_id="119052016017",
    )

    assert result.error is None
    assert result.n_ops == 10
    assert result.replayed is not None
    assert result.oracle is not None
    assert result.replayed.title == "Püsiva töövõimetuse ekspertiisiks vajalike dokumentide loetelu ja vormid"
    assert result.replayed.title == result.oracle.title
    assert result.divergences == []


def test_replay_ee_to_pit_applies_case_only_source_text_recovery_for_2025_109122025001() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "128012025005",
        "2026-01-01",
        archive=archive,
        oracle_id="109122025004",
    )

    assert result.error is None
    assert result.divergences == []
    assert any(adj.kind == "ee_source_case_only_text_replace" for adj in result.adjudications)


def test_replay_ee_to_pit_adjudicates_jahitunnistus_label_offset_surface_drift() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "106012015009",
        "2017-09-16",
        archive=archive,
        oracle_id="113092017002",
    )

    assert result.error is None
    assert result.n_ops == 1
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    assert "chapter:2/section:6" in divergence_addresses
    assert "chapter:4/section:25/subsection:4" in divergence_addresses
    residual_summary = build_ee_residual_summary(
        base_id="106012015009",
        oracle_id="113092017002",
        divergence_addresses=divergence_addresses,
    )
    assert residual_summary is not None
    assert residual_summary.unknown_current_divergence_count == 0
    assert residual_summary.matched_current_divergence_count == len(divergence_addresses)
    assert residual_summary.matched_current_bucket_counts == {"source_oracle_drift": len(divergence_addresses)}


def test_replay_ee_to_pit_carries_wrapper_section_to_geological_survey_items() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "127062022032",
        "2025-01-01",
        archive=archive,
        oracle_id="129122024056",
    )

    assert result.error is None
    assert result.n_ops == 5
    assert result.divergences == []


def test_replay_ee_to_pit_applies_direct_target_chapter_repeals_in_oigusnoustamine() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "111062020002",
        "2021-02-20",
        archive=archive,
        oracle_id="117022021005",
    )

    assert result.error is None
    assert result.n_ops == 3
    assert result.divergences == []


def test_replay_ee_to_pit_places_postposed_chapter_insert_in_metsanduse_oppekava() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "130042020014",
        "2021-06-07",
        archive=archive,
        oracle_id="104062021003",
    )

    assert result.error is None
    assert result.n_ops == 4
    assert result.divergences == []


def test_replay_ee_to_pit_adjudicates_linnalised_piirkonnad_ministry_tail() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "104082015013",
        "2015-09-01",
        archive=archive,
        oracle_id="119082015009",
    )

    assert result.error is None
    assert result.n_ops == 34
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    assert "chapter:3/section:12/subsection:9" in divergence_addresses
    assert "chapter:3/section:13_2/subsection:1" in divergence_addresses
    residual_summary = build_ee_residual_summary(
        base_id="104082015013",
        oracle_id="119082015009",
        divergence_addresses=divergence_addresses,
    )
    assert residual_summary is not None
    assert residual_summary.unknown_current_divergence_count == 0
    assert residual_summary.matched_current_divergence_count == len(divergence_addresses)
    assert residual_summary.matched_current_bucket_counts == {"source_oracle_drift": len(divergence_addresses)}


@pytest.mark.slow
def test_replay_ee_to_pit_handles_finite_verb_taotlusel_genitive_in_riigisaladus() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "106052020036",
        "2026-02-04",
        archive=archive,
        oracle_id="103022026013",
    )

    assert result.error is None
    assert result.oracle_id == "103022026013"
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    assert "chapter:2/division:3/section:23/subsection:2/item:3" not in divergence_addresses
    residual_summary = build_ee_residual_summary(
        base_id="106052020036",
        oracle_id="103022026013",
        divergence_addresses=divergence_addresses,
    )
    assert residual_summary is not None
    assert residual_summary.unknown_current_divergence_count == 0


def test_replay_ee_to_pit_replays_later_same_act_default_slice_in_perehuvitised() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "108042025003",
        "2026-10-01",
        archive=archive,
        oracle_id="108042025004",
    )

    assert result.error is None
    assert result.oracle_id == "108042025004"
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    assert "section:63_11" not in divergence_addresses
    assert "section:4/subsection:1" not in divergence_addresses
    assert result.n_mismatch == 0
    assert result.n_ops_missing == 0
    assert result.n_con_missing == 0
    residual_summary = build_ee_residual_summary(
        base_id="108042025003",
        oracle_id="108042025004",
        divergence_addresses=divergence_addresses,
    )
    if residual_summary is not None:
        assert residual_summary.unknown_current_divergence_count == 0
        assert residual_summary.matched_current_divergence_count == 0


def test_replay_ee_to_pit_closes_vaarismetalltoodete_same_chain_target_block() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "130042024013",
        "2025-07-01",
        archive=archive,
        oracle_id="130042024014",
    )

    assert result.error is None
    assert result.oracle_id == "130042024014"
    assert result.n_mismatch == 0
    assert result.n_ops_missing == 0
    assert result.n_con_missing == 0
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    residual_summary = build_ee_residual_summary(
        base_id="130042024013",
        oracle_id="130042024014",
        divergence_addresses=divergence_addresses,
    )
    if residual_summary is not None:
        assert residual_summary.unknown_current_divergence_count == 0
        assert residual_summary.matched_current_divergence_count == 0


def test_replay_ee_to_pit_closes_kasuliku_mudeli_2023_patendiamet_cleanup() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "130032023005",
        "2023-08-31",
        archive=archive,
        oracle_id="130032023006",
    )

    assert result.error is None
    assert result.oracle_id == "130032023006"
    assert result.n_mismatch == 0
    assert result.n_ops_missing == 0
    assert result.n_con_missing == 0
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    residual_summary = build_ee_residual_summary(
        base_id="130032023005",
        oracle_id="130032023006",
        divergence_addresses=divergence_addresses,
    )
    if residual_summary is not None:
        assert residual_summary.unknown_current_divergence_count == 0
        assert residual_summary.matched_current_divergence_count == 0


def test_replay_ee_to_pit_adjudicates_mikrolulituse_topoloogia_same_chain_tail() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "106012023046",
        "2023-08-31",
        archive=archive,
        oracle_id="106012023047",
    )

    assert result.error is None
    assert result.oracle_id == "106012023047"
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    assert set(divergence_addresses) == {
        "chapter:6",
        "chapter:6/section:43",
        "chapter:6/section:43/subsection:4",
    }
    residual_summary = build_ee_residual_summary(
        base_id="106012023046",
        oracle_id="106012023047",
        divergence_addresses=divergence_addresses,
    )
    assert residual_summary is not None
    assert residual_summary.unknown_current_divergence_count == 0
    assert residual_summary.matched_current_divergence_count == len(divergence_addresses)


def test_replay_ee_to_pit_adjudicates_tarbijakaitseseadus_same_chain_punctuation_tail() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "131122013007",
        "2014-06-13",
        archive=archive,
        oracle_id="131122013008",
    )

    assert result.error is None
    assert result.oracle_id == "131122013008"
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    assert set(divergence_addresses) == {
        "chapter:6",
        "chapter:6/section:41_1",
        "chapter:6/section:41_1/subsection:1",
    }
    residual_summary = build_ee_residual_summary(
        base_id="131122013007",
        oracle_id="131122013008",
        divergence_addresses=divergence_addresses,
    )
    assert residual_summary is not None
    assert residual_summary.unknown_current_divergence_count == 0
    assert residual_summary.matched_current_divergence_count == len(divergence_addresses)


def test_replay_ee_to_pit_adjudicates_asjaoigusseaduse_rakendamise_forward_looking_slice() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "115032013034",
        "2017-03-01",
        archive=archive,
        oracle_id="125012017006",
    )

    assert result.error is None
    assert result.oracle_id == "125012017006"
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    assert set(divergence_addresses) == {
        "section:12",
        "section:12/subsection:5",
    }
    residual_summary = build_ee_residual_summary(
        base_id="115032013034",
        oracle_id="125012017006",
        divergence_addresses=divergence_addresses,
    )
    assert residual_summary is not None
    assert residual_summary.unknown_current_divergence_count == 0
    assert residual_summary.matched_current_divergence_count == len(divergence_addresses)


@pytest.mark.slow
def test_replay_ee_to_pit_adjudicates_vanemahuvitise_forward_looking_oracle() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "110012014014",
        "2016-07-18",
        archive=archive,
        oracle_id="108072016042",
    )

    assert result.error is None
    assert result.oracle_id == "108072016042"
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    assert set(divergence_addresses) == {
        "section:3",
        "section:3/subsection:7_2",
        "section:5",
        "section:5/subsection:2",
    }
    residual_summary = build_ee_residual_summary(
        base_id="110012014014",
        oracle_id="108072016042",
        divergence_addresses=divergence_addresses,
    )
    assert residual_summary is not None
    assert residual_summary.unknown_current_divergence_count == 0
    assert residual_summary.matched_current_divergence_count == len(divergence_addresses)


def test_replay_ee_to_pit_adjudicates_autoveoseaduse_forward_looking_oracle() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "104072017126",
        "2018-01-21",
        archive=archive,
        oracle_id="111012018009",
    )

    assert result.error is None
    assert result.oracle_id == "111012018009"
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    assert set(divergence_addresses) == {
        "chapter:6",
        "chapter:6/section:23_1",
        "chapter:6/section:23_1/subsection:1",
        "chapter:7_1",
        "chapter:7_1/section:31_12",
        "chapter:7_1/section:31_12/subsection:1",
        "chapter:7_1/section:31_13",
        "chapter:7_1/section:31_13/subsection:1",
        "chapter:7_1/section:31_13/subsection:2",
        "chapter:7_1/section:31_14",
        "chapter:7_1/section:31_14/subsection:1",
    }
    residual_summary = build_ee_residual_summary(
        base_id="104072017126",
        oracle_id="111012018009",
        divergence_addresses=divergence_addresses,
    )
    assert residual_summary is not None
    assert residual_summary.unknown_current_divergence_count == 0
    assert residual_summary.matched_current_divergence_count == len(divergence_addresses)


def test_replay_ee_to_pit_adjudicates_taiskasvanute_koolituse_mixed_noncore_row() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "118032011008",
        "2013-09-01",
        archive=archive,
        oracle_id="111072013019",
    )

    assert result.error is None
    assert result.oracle_id == "111072013019"
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    assert set(divergence_addresses) == {
        "chapter:2",
        "chapter:2/section:6",
        "chapter:2/section:6/subsection:1",
        "chapter:2/section:6/subsection:1/item:3",
        "chapter:2/section:6_1",
        "chapter:2/section:6_1/subsection:2",
        "chapter:5",
        "chapter:5/section:16_1",
        "chapter:5/section:16_1/subsection:4",
    }
    residual_summary = build_ee_residual_summary(
        base_id="118032011008",
        oracle_id="111072013019",
        divergence_addresses=divergence_addresses,
    )
    assert residual_summary is not None
    assert residual_summary.unknown_current_divergence_count == 0
    assert residual_summary.matched_current_divergence_count == len(divergence_addresses)


def test_replay_ee_to_pit_adjudicates_prokuratuuri_forward_looking_ministry_rename() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "102062020008",
        "2024-03-15",
        archive=archive,
        oracle_id="114032025020",
    )

    assert result.error is None
    assert result.oracle_id == "114032025020"
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    assert set(divergence_addresses) == {
        "chapter:1",
        "chapter:1/section:1",
        "chapter:1/section:1/subsection:1",
        "chapter:2",
        "chapter:2/section:9",
        "chapter:2/section:9/subsection:1",
        "chapter:4",
        "chapter:4/division:6",
        "chapter:4/division:6/section:43",
        "chapter:4/division:6/section:43/subsection:2",
        "chapter:4/division:8",
        "chapter:4/division:8/section:52",
        "chapter:4/division:8/section:52/subsection:2",
        "chapter:4/division:8/section:52/subsection:3",
        "chapter:4/division:8/section:52/subsection:4",
        "chapter:4/division:8/section:52/subsection:5",
    }
    residual_summary = build_ee_residual_summary(
        base_id="102062020008",
        oracle_id="114032025020",
        divergence_addresses=divergence_addresses,
    )
    assert residual_summary is not None
    assert residual_summary.unknown_current_divergence_count == 0
    assert residual_summary.matched_current_divergence_count == len(divergence_addresses)


def test_replay_ee_to_pit_adjudicates_ettevotlustulu_julgeolekumaks_forward_looking_oracle() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "119122024003",
        "2026-01-01",
        archive=archive,
        oracle_id="118122025016",
    )

    assert result.error is None
    assert result.oracle_id == "118122025016"
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    assert set(divergence_addresses) == {
        "section:4",
        "section:4/subsection:3",
        "section:8",
        "section:8/subsection:1",
        "section:8/subsection:3_1",
    }
    residual_summary = build_ee_residual_summary(
        base_id="119122024003",
        oracle_id="118122025016",
        divergence_addresses=divergence_addresses,
    )
    assert residual_summary is not None
    assert residual_summary.unknown_current_divergence_count == 0
    assert residual_summary.matched_current_divergence_count == len(divergence_addresses)


def test_replay_ee_to_pit_adjudicates_korteriomandiseaduse_forward_looking_oracle() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "125052012018",
        "2014-05-22",
        archive=archive,
        oracle_id="121052014019",
    )

    assert result.error is None
    assert result.oracle_id == "121052014019"
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    assert set(divergence_addresses) == {
        "chapter:2",
        "chapter:2/section:8",
        "chapter:2/section:8/subsection:1_1",
        "chapter:2/section:13",
        "chapter:2/section:13/subsection:4",
        "chapter:2/section:13/subsection:5",
        "chapter:2/section:16_1",
        "chapter:2/section:16_1/subsection:1",
        "chapter:2/section:16_1/subsection:1/item:1",
        "chapter:2/section:16_1/subsection:1/item:2",
        "chapter:2/section:16_1/subsection:2",
    }
    residual_summary = build_ee_residual_summary(
        base_id="125052012018",
        oracle_id="121052014019",
        divergence_addresses=divergence_addresses,
    )
    assert residual_summary is not None
    assert residual_summary.unknown_current_divergence_count == 0
    assert residual_summary.matched_current_divergence_count == len(divergence_addresses)


@pytest.mark.slow
def test_replay_ee_to_pit_adjudicates_sotsiaalhoolekande_forward_looking_oracle() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "130122011047",
        "2013-12-23",
        archive=archive,
        oracle_id="113122013023",
    )

    assert result.error is None
    assert result.oracle_id == "113122013023"
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    assert set(divergence_addresses) == {
        "chapter:3_1",
        "chapter:3_1/section:21_3",
        "chapter:3_1/section:21_3/subsection:2",
        "chapter:3_1/section:21_3/subsection:2/item:7",
        "chapter:4",
        "chapter:4/section:23_1",
        "chapter:4/section:23_1/subsection:5",
        "chapter:4/section:23_1/subsection:5/item:1",
    }
    residual_summary = build_ee_residual_summary(
        base_id="130122011047",
        oracle_id="113122013023",
        divergence_addresses=divergence_addresses,
    )
    assert residual_summary is not None
    assert residual_summary.unknown_current_divergence_count == 0
    assert residual_summary.matched_current_divergence_count == len(divergence_addresses)


def test_replay_ee_to_pit_adjudicates_alkoholiseadus_forward_looking_oracle() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "120022015005",
        "2018-01-19",
        archive=archive,
        oracle_id="109012018006",
    )

    assert result.error is None
    assert result.oracle_id == "109012018006"
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    assert set(divergence_addresses) == {
        "chapter:2",
        "chapter:2/division:6",
        "chapter:2/division:6/section:40",
        "chapter:2/division:6/section:40/subsection:1_2",
        "chapter:2/division:6/section:40/subsection:1_3",
        "chapter:2/division:6/section:40/subsection:2_1",
        "chapter:2/division:6/section:40/subsection:4",
        "chapter:2/division:6/section:42",
        "chapter:2/division:6/section:42/subsection:1",
        "chapter:2/division:6/section:42/subsection:1/item:1",
        "chapter:2/division:6/section:42/subsection:1/item:3",
    }
    residual_summary = build_ee_residual_summary(
        base_id="120022015005",
        oracle_id="109012018006",
        divergence_addresses=divergence_addresses,
    )
    assert residual_summary is not None
    assert residual_summary.unknown_current_divergence_count == 0
    assert residual_summary.matched_current_divergence_count == len(divergence_addresses)


@pytest.mark.slow
def test_replay_ee_to_pit_adjudicates_riigiloivuseadus_forward_looking_oracle() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "127122013026",
        "2014-12-01",
        archive=archive,
        oracle_id="129102014007",
    )

    assert result.error is None
    assert result.oracle_id == "129102014007"
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    residual_summary = build_ee_residual_summary(
        base_id="127122013026",
        oracle_id="129102014007",
        divergence_addresses=divergence_addresses,
    )
    assert residual_summary is not None
    assert residual_summary.matched_current_divergence_count > 0
    assert residual_summary.unknown_current_divergence_count == 0
    assert residual_summary.matched_current_divergence_count == len(divergence_addresses)
    assert residual_summary.matched_current_bucket_counts == {
        "appendix_display_pathology": 5,
        "source_oracle_drift": 34,
    }
    assert "part:2/chapter:3/section:22/subsection:1/item:2" not in (
        residual_summary.unknown_current_divergence_addresses
    )
    assert "part:3/chapter:5/division:2/section:73/subsection:6" not in (
        residual_summary.unknown_current_divergence_addresses
    )


@pytest.mark.slow
def test_replay_ee_to_pit_elektrituruseadus_now_replays_cleanly() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "118032026018",
        "2026-08-01",
        archive=archive,
        oracle_id="118032026019",
    )

    assert result.error is None
    assert result.oracle_id == "118032026019"
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    assert divergence_addresses == ()
    residual_summary = build_ee_residual_summary(
        base_id="118032026018",
        oracle_id="118032026019",
        divergence_addresses=divergence_addresses,
    )
    assert residual_summary is not None
    assert residual_summary.unknown_current_divergence_count == 0
    assert residual_summary.matched_current_divergence_count == 0


def test_replay_ee_to_pit_energiamajandus_now_replays_cleanly() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "118032026031",
        "2030-01-01",
        archive=archive,
        oracle_id="118032026032",
    )

    assert result.error is None
    assert result.oracle_id == "118032026032"
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    assert divergence_addresses == ()
    residual_summary = build_ee_residual_summary(
        base_id="118032026031",
        oracle_id="118032026032",
        divergence_addresses=divergence_addresses,
    )
    assert residual_summary is not None
    assert residual_summary.unknown_current_divergence_count == 0
    assert residual_summary.matched_current_divergence_count == 0


@pytest.mark.slow
def test_replay_ee_to_pit_keeps_plain_range_endpoint_superscript_subsection() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "102102025017",
        "2026-01-01",
        archive=archive,
        oracle_id="102102025018",
    )

    assert result.error is None
    assert result.oracle_id == "102102025018"
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    assert divergence_addresses == ()
    residual_summary = build_ee_residual_summary(
        base_id="102102025017",
        oracle_id="102102025018",
        divergence_addresses=divergence_addresses,
    )
    assert residual_summary is not None
    assert residual_summary.unknown_current_divergence_count == 0
    assert residual_summary.matched_current_divergence_count == 0


def test_replay_ee_to_pit_closes_volgade_umberkujundamise_kohtujurist_case_family() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "104012021044",
        "2021-02-01",
        archive=archive,
        oracle_id="104012021045",
    )

    assert result.error is None
    assert result.oracle_id == "104012021045"
    assert result.n_mismatch == 0
    assert result.n_ops_missing == 0
    assert result.n_con_missing == 0
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    residual_summary = build_ee_residual_summary(
        base_id="104012021044",
        oracle_id="104012021045",
        divergence_addresses=divergence_addresses,
    )
    if residual_summary is not None:
        assert residual_summary.unknown_current_divergence_count == 0
        assert residual_summary.matched_current_divergence_count == 0


def test_replay_ee_to_pit_applies_section_and_chapter_compound_repeal() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "112062025015",
        "2026-01-01",
        archive=archive,
        oracle_id="112062025016",
    )

    assert result.error is None
    assert result.oracle_id == "112062025016"
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    assert divergence_addresses == ()
    residual_summary = build_ee_residual_summary(
        base_id="112062025015",
        oracle_id="112062025016",
        divergence_addresses=divergence_addresses,
    )
    assert residual_summary is not None
    assert residual_summary.unknown_current_divergence_count == 0
    assert residual_summary.matched_current_divergence_count == 0


@pytest.mark.slow
def test_replay_ee_to_pit_adjudicates_riikliku_pensionikindlustuse_same_chain_editorial_drift() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "112062025011",
        "2037-01-01",
        archive=archive,
        oracle_id="112062025012",
    )

    assert result.error is None
    assert result.oracle_id == "112062025012"
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    residual_summary = build_ee_residual_summary(
        base_id="112062025011",
        oracle_id="112062025012",
        divergence_addresses=divergence_addresses,
    )
    assert residual_summary is not None
    assert residual_summary.unknown_current_divergence_count == 0
    assert residual_summary.matched_current_divergence_count == len(divergence_addresses)


@pytest.mark.slow
def test_replay_ee_to_pit_adjudicates_kov_valimise_seadus_same_chain_editorial_drift() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "120052025002",
        "2025-07-09",
        archive=archive,
        oracle_id="120052025003",
    )

    assert result.error is None
    assert result.oracle_id == "120052025003"
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    residual_summary = build_ee_residual_summary(
        base_id="120052025002",
        oracle_id="120052025003",
        divergence_addresses=divergence_addresses,
    )
    assert residual_summary is not None
    assert residual_summary.unknown_current_divergence_count == 0
    assert residual_summary.matched_current_divergence_count == len(divergence_addresses)


@pytest.mark.slow
def test_replay_ee_to_pit_adjudicates_krediidiandjate_seadus_same_chain_editorial_drift() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "113022026005",
        "2029-04-01",
        archive=archive,
        oracle_id="113022026006",
    )

    assert result.error is None
    assert result.oracle_id == "113022026006"
    assert result.divergences == []
    assert len(result.temporal_events) == 1
    event = result.temporal_events[0]
    assert event.kind == "expire"
    assert event.expires == "2029-04-01"
    assert event.scope.address_prefixes == (
        LegalAddress(path=(("chapter", "1"), ("section", "2"), ("subsection", "6"))),
    )


def test_replay_ee_to_pit_closes_rahvastikuregister_duplicate_head_after_delete() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "118102024004",
        "2025-12-02",
        archive=archive,
        oracle_id="121112025007",
    )

    assert result.error is None
    assert result.oracle_id == "121112025007"
    assert result.n_mismatch == 0
    assert result.n_ops_missing == 0
    assert result.n_con_missing == 0
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    residual_summary = build_ee_residual_summary(
        base_id="118102024004",
        oracle_id="121112025007",
        divergence_addresses=divergence_addresses,
    )
    if residual_summary is not None:
        assert residual_summary.unknown_current_divergence_count == 0
        assert residual_summary.matched_current_divergence_count == 0


def test_replay_ee_to_pit_replays_same_chain_whole_act_default_slice_in_maamaksuseadus() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "130062024004",
        "2026-01-01",
        archive=archive,
        oracle_id="130062024005",
    )

    assert result.error is None
    assert result.oracle_id == "130062024005"
    assert result.n_mismatch == 0
    assert result.n_ops_missing == 0
    assert result.n_con_missing == 0
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    residual_summary = build_ee_residual_summary(
        base_id="130062024004",
        oracle_id="130062024005",
        divergence_addresses=divergence_addresses,
    )
    if residual_summary is not None:
        assert residual_summary.unknown_current_divergence_count == 0
        assert residual_summary.matched_current_divergence_count == 0


def test_replay_ee_to_pit_ignores_quoted_commencement_payloads_in_mittetulundusuhingute_seadus() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "120122018007",
        "2020-05-24",
        archive=archive,
        oracle_id="123052020006",
    )

    assert result.error is None
    assert result.oracle_id == "123052020006"
    assert result.n_mismatch == 0
    assert result.n_ops_missing == 0
    assert result.n_con_missing == 0
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    residual_summary = build_ee_residual_summary(
        base_id="120122018007",
        oracle_id="123052020006",
        divergence_addresses=divergence_addresses,
    )
    if residual_summary is not None:
        assert residual_summary.unknown_current_divergence_count == 0
        assert residual_summary.matched_current_divergence_count == 0


def test_replay_ee_to_pit_replays_headerless_old_format_omnibus_paragraph_for_ettevotluse_toetamine() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "129112010006",
        "2011-01-01",
        archive=archive,
        oracle_id="129112010007",
    )

    assert result.error is None
    assert result.oracle_id == "129112010007"
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    assert "chapter:3/section:18/subsection:2" not in divergence_addresses
    assert "chapter:3/section:18/subsection:3" not in divergence_addresses
    assert "chapter:3/section:18/subsection:7/item:2" not in divergence_addresses
    assert "chapter:3/section:19/subsection:1" not in divergence_addresses
    assert any(
        adjudication.kind == "ee_pending_amendment_text_precompose"
        and adjudication.detail["earlier_amendment"] == "13310847"
        and adjudication.detail["later_amendment"] == "129112010003"
        and adjudication.detail["target"] == "section:19/subsection:1"
        and adjudication.detail["match_text"] == "2 miljardit krooni"
        and adjudication.detail["replacement"] == "128 miljonit eurot"
        and adjudication.detail["mode"] == "added_final_target_op"
        for adjudication in result.adjudications
    )
    residual_summary = build_ee_residual_summary(
        base_id="129112010006",
        oracle_id="129112010007",
        divergence_addresses=divergence_addresses,
    )
    assert residual_summary is not None
    assert residual_summary.unknown_current_divergence_count == 0
    assert residual_summary.matched_current_divergence_count == len(divergence_addresses)


@pytest.mark.slow
def test_replay_ee_to_pit_adjudicates_politsei_ja_piirivalve_same_chain_insertions() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "123102025002",
        "2025-10-23",
        archive=archive,
        oracle_id="123102025003",
    )

    assert result.error is None
    assert result.oracle_id == "123102025003"
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    residual_summary = build_ee_residual_summary(
        base_id="123102025002",
        oracle_id="123102025003",
        divergence_addresses=divergence_addresses,
    )
    assert residual_summary is not None
    assert residual_summary.unknown_current_divergence_count == 0
    assert residual_summary.matched_current_divergence_count == len(divergence_addresses)


@pytest.mark.slow
def test_replay_ee_to_pit_adjudicates_kutseoppeasutuse_seadus_same_chain_editorial_drift() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "107012026014",
        "2026-06-01",
        archive=archive,
        oracle_id="107012026015",
    )

    assert result.error is None
    assert result.oracle_id == "107012026015"
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    residual_summary = build_ee_residual_summary(
        base_id="107012026014",
        oracle_id="107012026015",
        divergence_addresses=divergence_addresses,
    )
    assert residual_summary is not None
    assert residual_summary.unknown_current_divergence_count == 0
    assert residual_summary.matched_current_divergence_count == len(divergence_addresses)


def test_replay_ee_to_pit_adjudicates_vangistusseadus_same_chain_editorial_drift() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "126062025020",
        "2027-01-01",
        archive=archive,
        oracle_id="126062025021",
    )

    assert result.error is None
    assert result.oracle_id == "126062025021"
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    residual_summary = build_ee_residual_summary(
        base_id="126062025020",
        oracle_id="126062025021",
        divergence_addresses=divergence_addresses,
    )
    assert residual_summary is not None
    assert residual_summary.unknown_current_divergence_count == 0
    assert residual_summary.matched_current_divergence_count == len(divergence_addresses)


def test_replay_ee_to_pit_closes_valjateenitud_aastate_pensionide_same_chain_targeting() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "122022023015",
        "2027-01-01",
        archive=archive,
        oracle_id="122022023016",
    )

    assert result.error is None
    assert result.oracle_id == "122022023016"
    assert result.n_mismatch == 0
    assert result.n_ops_missing == 0
    assert result.n_con_missing == 0
    divergence_addresses = tuple(str(div.address) for div in result.divergences)
    residual_summary = build_ee_residual_summary(
        base_id="122022023015",
        oracle_id="122022023016",
        divergence_addresses=divergence_addresses,
    )
    if residual_summary is not None:
        assert residual_summary.unknown_current_divergence_count == 0
        assert residual_summary.matched_current_divergence_count == 0


def test_replay_ee_to_pit_closes_sihtasutuste_register_cleanup_and_leaves_only_oracle_drift() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "120062022025",
        "2023-02-01",
        archive=archive,
        oracle_id="123122022031",
    )

    assert result.error is None
    assert result.oracle_id == "123122022031"
    assert {str(div.address) for div in result.divergences} == {
        "chapter:2",
        "chapter:2/section:14",
        "chapter:2/section:14/subsection:1",
        "chapter:2/section:14/subsection:1/item:10_1",
    }
    assert any(
        adjudication.kind == "ee_pending_amendment_text_precompose"
        and adjudication.detail["earlier_amendment"] == "105052022001"
        and adjudication.detail["later_amendment"] == "123122022002"
        and adjudication.detail["amendment_section"] == "97"
        and adjudication.detail["amendment_item"] == "18"
        for adjudication in result.adjudications
    )


@pytest.mark.slow
def test_replay_ee_to_pit_keeps_kalapuugiseadus_minister_subject_nominative_before_kaskkirjaga() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "108112012002",
        "2014-07-13",
        archive=archive,
        oracle_id="103072014023",
    )

    assert result.error is None
    divergence_addresses = {str(div.address) for div in result.divergences}
    assert "chapter:3/section:19/subsection:6_3" not in divergence_addresses
    assert all("valdkonna eest vastutava ministri käskkirjaga" not in div.ops_text for div in result.divergences)


def test_replay_ee_to_pit_records_jalitustegevus_pending_source_act_commencement_override() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "13247639",
        "2012-02-01",
        archive=archive,
        oracle_id="131012012006",
    )

    assert result.error is None
    assert "121032011002" not in result.amendments_applied
    assert result.n_ops == 2
    assert any(
        adjudication.kind == "ee_pending_source_act_commencement_precompose"
        and adjudication.detail["earlier_amendment"] == "121032011002"
        and adjudication.detail["later_amendment"] == "122122011003"
        and adjudication.detail["old_effective"] == "2012-01-01"
        and adjudication.detail["new_effective"] == "2013-01-01"
        and adjudication.detail["rule_id"] == "ee_pending_source_act_commencement_precompose"
        and adjudication.detail["phase"] == "temporal"
        and adjudication.detail["family"] == "pending_source_act_precomposition"
        for adjudication in result.adjudications
    )


def test_replay_ee_to_pit_preserves_tee_section_body_for_heading_and_sentence_mix() -> None:
    from lawvm.estonia.fetch import open_rt_archive

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "120112020003",
        "2024-11-29",
        archive=archive,
        oracle_id="126112024003",
    )

    assert result.error is None
    divergence_addresses = {
        "/".join(f"{kind}:{label}" for kind, label in divergence.address.path)
        for divergence in result.divergences
    }
    assert "chapter:2/section:6" not in divergence_addresses
    assert "chapter:2/section:6/subsection:7" not in divergence_addresses
    assert "chapter:2/section:5/subsection:2/item:4" not in divergence_addresses
    assert "chapter:3/section:12/subsection:10" not in divergence_addresses
    assert "chapter:3/section:13/subsection:12/item:7" not in divergence_addresses
    assert "chapter:3/section:23/subsection:4" not in divergence_addresses

    def find_section(node: IRNode, label: str) -> IRNode | None:
        if node.kind == IRNodeKind.SECTION and node.label == label:
            return node
        for child in node.children:
            found = find_section(child, label)
            if found is not None:
                return found
        return None

    assert result.replayed is not None
    section = find_section(result.replayed.body, "6")
    assert section is not None
    subsection_7 = next(
        child for child in section.children if child.kind == IRNodeKind.SUBSECTION and child.label == "7"
    )
    assert "±1,0%" in (subsection_7.text or "")
    assert "Ühelgi juhul ei tohi teepeenra põikkalle olla väiksem" in (subsection_7.text or "")

    section_12 = find_section(result.replayed.body, "12")
    assert section_12 is not None
    subsection_10 = next(
        child for child in section_12.children if child.kind == IRNodeKind.SUBSECTION and child.label == "10"
    )
    assert "LOADMAN-või INSPECTOR-tüüpi" in (subsection_10.text or "")
    assert "teisendatud võrreldavaks" in (subsection_10.text or "")


def test_replay_ee_to_pit_preserves_insert_after_sentence_start_capitalization() -> None:
    from lawvm.estonia.fetch import open_rt_archive

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "102122014005",
        "2015-01-01",
        archive=archive,
        oracle_id="102122014006",
    )

    assert result.error is None
    assert not result.divergences


def test_replay_ee_to_pit_applies_kaitsevagi_case_inflected_global_rewrite() -> None:
    from lawvm.estonia.fetch import open_rt_archive

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "119072011012",
        "2014-08-01",
        archive=archive,
        oracle_id="129072014013",
    )

    assert result.error is None
    divergence_addresses = {
        "/".join(f"{kind}:{label}" for kind, label in divergence.address.path)
        for divergence in result.divergences
    }
    assert "chapter:1/section:1/subsection:2" not in divergence_addresses
    assert "chapter:1/section:1/subsection:3" not in divergence_addresses
    assert "chapter:1/section:6/subsection:1/item:1" not in divergence_addresses
    assert "chapter:3/section:17/subsection:2" not in divergence_addresses
    assert "chapter:5/section:26/subsection:2/item:3" not in divergence_addresses
    assert divergence_addresses == {
        "chapter:6",
        "chapter:6/section:27",
        "chapter:6/section:27/subsection:1",
    }


def test_replay_ee_to_pit_recovers_exact_target_source_typo_for_matusetoetus() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "106122012015",
        "2015-01-01",
        archive=archive,
        oracle_id="104122014005",
    )

    assert result.error is None
    assert result.divergences == []
    assert any(
        adjudication.kind == "ee_source_typo_text_replace_near_match"
        and adjudication.detail["target"] == "section:13/subsection:3"
        and adjudication.detail["source_old_text"] == "pensioniamet"
        and adjudication.detail["matched_live_text"] == "pensionamet"
        for adjudication in result.adjudications
    )


def test_typo_tolerant_text_replace_refuses_multiple_near_matches() -> None:
    node = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        text="pensionamet ja pensionamet võivad tegutseda.",
    )

    replaced, changed, actual_old, rule_id = _ee_typo_tolerant_text_replace(
        node,
        EETextRewriteSpec(
            old_text="pensioniamet",
            new_text="Sotsiaalkindlustusamet",
        ),
    )

    assert replaced is node
    assert changed is False
    assert actual_old == ""
    assert rule_id == ""


def test_precompose_pending_amendment_text_patch_requires_exact_old_format_item() -> None:
    from lawvm.estonia.fetch import fetch_rt_xml, open_rt_archive

    archive = open_rt_archive(readonly=True)
    amendment_xml_by_ref = {
        "105052022001": fetch_rt_xml("105052022001", archive),
        "123122022002": fetch_rt_xml("123122022002", archive),
    }
    source = OperationSource(statute_id="ee/105052022001")
    matching = LegalOperation(
        op_id="pending-insert",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "57_1"),)),
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="57_1",
            text="Sihtasutus võib otsustada äriregistri seaduse § 59 või 60 alusel.",
        ),
        source=source,
        provenance_tags=("old_format_amendment_section:97", "old_format_amendment_item:18"),
    )
    wrong_item = replace(
        matching,
        op_id="wrong-item",
        provenance_tags=("old_format_amendment_section:97", "old_format_amendment_item:19"),
    )
    refs = (
        _ref("105052022001", "2022-04-13", "2023-02-01"),
        _ref("123122022002", "2022-12-07", "2023-02-01"),
    )

    patched, adjudications = _ee_precompose_pending_amendment_text_patches(
        [matching, wrong_item],
        refs=refs,
        amendment_xml_by_ref=amendment_xml_by_ref,
    )

    assert patched[0].payload is not None
    assert "§ 61 või 62" in patched[0].payload.text
    assert patched[0].witness_rule_id == "ee_pending_amendment_text_precompose"
    assert patched[1].payload is not None
    assert "§ 59 või 60" in patched[1].payload.text
    assert sum(
        1
        for adjudication in adjudications
        if adjudication.detail.get("amendment_section") == "97"
        and adjudication.detail.get("amendment_item") == "18"
    ) == 1


def test_precompose_pending_amendment_prefilter_skips_unrelated_later_source(
    monkeypatch,
) -> None:
    earlier_xml = b"""
    <oigusakt xmlns="akt_1_10.06.2010">
      <aktinimi><nimi><pealkiri>Esimese seaduse muutmise seadus</pealkiri></nimi></aktinimi>
      <sisu>
        <paragrahv>
          <paragrahvNr>1</paragrahvNr>
          <paragrahvPealkiri>Esimese seaduse muutmine</paragrahvPealkiri>
        </paragrahv>
      </sisu>
    </oigusakt>
    """
    unrelated_later_xml = b"""
    <oigusakt xmlns="akt_1_10.06.2010">
      <aktinimi><nimi><pealkiri>Teise seaduse muutmise seadus</pealkiri></nimi></aktinimi>
      <sisu>
        <paragrahv>
          <paragrahvNr>1</paragrahvNr>
          <paragrahvPealkiri>Teise seaduse muutmine</paragrahvPealkiri>
        </paragrahv>
      </sisu>
    </oigusakt>
    """

    def fail_parse(*_args: object, **_kwargs: object) -> list[LegalOperation]:
        raise AssertionError("unrelated later source should not be reparsed")

    monkeypatch.setattr(ee_replay_module, "parse_ee_amendment_ops", fail_parse)

    patched, adjudications = _ee_precompose_pending_amendment_text_patches(
        [],
        refs=(
            _ref("earlier", "2022-01-01", "2023-01-01"),
            _ref("later", "2022-02-01", "2023-01-01"),
        ),
        amendment_xml_by_ref={
            "earlier": earlier_xml,
            "later": unrelated_later_xml,
        },
    )

    assert patched == []
    assert adjudications == ()


def test_precompose_pending_amendment_applies_final_target_meta_euro_conversions() -> None:
    from lawvm.estonia.fetch import fetch_rt_xml, open_rt_archive
    from lawvm.estonia.grafter import parse_ee_amendment_ops

    archive = open_rt_archive(readonly=True)
    refs = (
        _ref("13310847", "2010-04-22", "2011-01-01"),
        _ref("129112010003", "2010-11-11", "2011-01-01"),
    )
    amendment_xml_by_ref = {ref.aktViide: fetch_rt_xml(ref.aktViide, archive) for ref in refs}
    ops = parse_ee_amendment_ops(
        amendment_xml_by_ref["13310847"],
        "ee/13310847",
        target_title="Ettevõtluse toetamise ja laenude riikliku tagamise seadus",
        ref_effective="2011-01-01",
    )

    patched, adjudications = _ee_precompose_pending_amendment_text_patches(
        ops,
        refs=refs,
        amendment_xml_by_ref=amendment_xml_by_ref,
    )

    section_18_sub2 = next(op for op in patched if str(op.target) == "section:18/subsection:2")
    assert section_18_sub2.text_patch is not None
    assert section_18_sub2.payload is not None
    assert section_18_sub2.text_patch.replacement == "2 miljonit eurot"
    assert section_18_sub2.payload.text == "2 miljonit eurot"
    assert section_18_sub2.witness_rule_id == "ee_pending_amendment_text_precompose"

    section_18_item_2 = next(op for op in patched if str(op.target) == "section:18/subsection:7/item:2")
    assert section_18_item_2.payload is not None
    assert section_18_item_2.payload.text == "2) 2 300 000 eurot."

    added_section_19 = [
        op
        for op in patched
        if str(op.target) == "section:19/subsection:1"
        and op.text_patch is not None
        and op.text_patch.selector.match_text == "2 miljardit krooni"
    ]
    assert len(added_section_19) == 1
    assert added_section_19[0].source is not None
    assert added_section_19[0].source.statute_id == "ee/129112010003"
    assert added_section_19[0].text_patch is not None
    assert added_section_19[0].text_patch.replacement == "128 miljonit eurot"
    assert any(
        adjudication.kind == "ee_pending_amendment_text_precompose"
        and adjudication.detail["target"] == "section:19/subsection:1"
        and adjudication.detail["mode"] == "added_final_target_op"
        and adjudication.detail["rule_id"] == "ee_pending_amendment_text_precompose"
        and adjudication.detail["phase"] == "payload"
        and adjudication.detail["family"] == "pending_amendment_precomposition"
        for adjudication in adjudications
    )


def test_precompose_pending_source_act_commencement_defers_future_effective_act(monkeypatch) -> None:
    earlier_xml = """
    <oigusakt xmlns="akt_1_10.06.2010">
      <aktinimi><nimi><pealkiri>Testseaduse ja teiste seaduste muutmise seadus</pealkiri></nimi></aktinimi>
      <sisu>
        <sisuTekst><HTMLKonteiner><![CDATA[
          <p><b>§ 20. Seaduse jõustumine</b></p>
          <p>Käesolev seadus jõustub 2012. aasta 1. jaanuaril.</p>
        ]]></HTMLKonteiner></sisuTekst>
      </sisu>
    </oigusakt>
    """.encode()
    later_xml = """
    <oigusakt xmlns="akt_1_10.06.2010">
      <aktinimi><nimi><pealkiri>Testseaduse ja teiste seaduste muutmise seaduse muutmise seadus</pealkiri></nimi></aktinimi>
      <sisu>
        <sisuTekst><HTMLKonteiner><![CDATA[
          <p><b>1)</b> paragrahv 20 muudetakse ja sõnastatakse järgmiselt:</p>
          <p>„<b>§ 20. Seaduse jõustumine</b></p>
          <p>Käesolev seadus jõustub 2013. aasta 1. jaanuaril.”</p>
        ]]></HTMLKonteiner></sisuTekst>
      </sisu>
    </oigusakt>
    """.encode()
    xml_by_id = {
        "earlier": earlier_xml,
        "later": later_xml,
    }
    monkeypatch.setattr(
        "lawvm.estonia.replay.fetch_rt_xml",
        lambda akt_viide, archive: xml_by_id[akt_viide],
    )

    _adjs: list = []
    _pcompose = _ee_precompose_pending_source_act_commencements(
        (
            _ref("later", "2011-12-08", "2011-12-23"),
            _ref("earlier", "2011-02-17", "2012-01-01"),
        ),
        as_of="2012-02-01",
        archive=None,
        adjudications_out=_adjs,
    )
    adjudications = _adjs
    refs = _pcompose.accepted_items

    assert [ref.aktViide for ref in refs] == ["later"]
    assert len(adjudications) == 1
    assert adjudications[0].kind == "ee_pending_source_act_commencement_precompose"
    assert adjudications[0].detail["earlier_amendment"] == "earlier"
    assert adjudications[0].detail["later_amendment"] == "later"
    assert adjudications[0].detail["old_effective"] == "2012-01-01"
    assert adjudications[0].detail["new_effective"] == "2013-01-01"


def test_precompose_pending_source_act_commencement_records_fetch_failure(monkeypatch) -> None:
    later_xml = """
    <oigusakt xmlns="akt_1_10.06.2010">
      <aktinimi><nimi><pealkiri>Testseaduse muutmise seadus</pealkiri></nimi></aktinimi>
      <sisu><sisuTekst><HTMLKonteiner><![CDATA[
        <p><b>§ 9. Seaduse jõustumine</b></p>
        <p>Käesolev seadus jõustub 2012. aasta 1. jaanuaril.</p>
      ]]></HTMLKonteiner></sisuTekst></sisu>
    </oigusakt>
    """.encode()

    def fake_fetch(akt_viide: str, _archive) -> bytes:
        if akt_viide == "missing":
            raise RuntimeError("source unavailable")
        return later_xml

    monkeypatch.setattr("lawvm.estonia.replay.fetch_rt_xml", fake_fetch)

    _adjs: list = []
    _pcompose = _ee_precompose_pending_source_act_commencements(
        (
            _ref("missing", "2011-02-17", "2012-01-01"),
            _ref("later", "2011-12-08", "2011-12-23"),
        ),
        as_of="2012-02-01",
        archive=None,
        adjudications_out=_adjs,
    )
    adjudications = _adjs
    refs = _pcompose.accepted_items

    assert [ref.aktViide for ref in refs] == ["later", "missing"]
    assert len(adjudications) == 1
    adjudication = adjudications[0]
    assert adjudication.kind == "ee_pending_source_act_commencement_source_fetch_failed"
    assert adjudication.source_statute == "ee/missing"
    assert adjudication.detail["rule_id"] == "ee_pending_source_act_commencement_source_fetch_failed"
    assert adjudication.detail["phase"] == "acquisition"
    assert adjudication.detail["family"] == "source_pathology"
    assert adjudication.detail["blocking"] is True
    assert adjudication.detail["strict_disposition"] == "block"
    assert adjudication.detail["quirks_disposition"] == "record"
    assert adjudication.detail["error"] == "source unavailable"
    source_lane = adjudication.detail["source_lane_selection"]
    assert source_lane["family"] == "source_lane_selection"
    assert source_lane["selected_source_lane"] == "no_source_lane_selected_fetch_failed"
    assert source_lane["source_lane_attempts"] == (
        {
            "lane": "riigi_teataja_xml",
            "lane_attempt_status": "fetch_failed",
            "locator": "ee/missing",
        },
    )


def test_precompose_pending_source_act_commencement_keeps_now_effective_override(monkeypatch) -> None:
    earlier_xml = """
    <oigusakt xmlns="akt_1_10.06.2010">
      <aktinimi><nimi><pealkiri>Testseaduse muutmise seadus</pealkiri></nimi></aktinimi>
      <sisu><sisuTekst><HTMLKonteiner><![CDATA[
        <p><b>§ 9. Seaduse jõustumine</b></p>
        <p>Käesolev seadus jõustub 2012. aasta 1. jaanuaril.</p>
      ]]></HTMLKonteiner></sisuTekst></sisu>
    </oigusakt>
    """.encode()
    later_xml = """
    <oigusakt xmlns="akt_1_10.06.2010">
      <aktinimi><nimi><pealkiri>Testseaduse muutmise seaduse muutmise seadus</pealkiri></nimi></aktinimi>
      <sisu><sisuTekst><HTMLKonteiner><![CDATA[
        <p><b>1)</b> paragrahv 9 muudetakse ja sõnastatakse järgmiselt:</p>
        <p>„<b>§ 9. Seaduse jõustumine</b></p>
        <p>Käesolev seadus jõustub 2012. aasta 1. juulil.”</p>
      ]]></HTMLKonteiner></sisuTekst></sisu>
    </oigusakt>
    """.encode()
    monkeypatch.setattr(
        "lawvm.estonia.replay.fetch_rt_xml",
        lambda akt_viide, archive: {"earlier": earlier_xml, "later": later_xml}[akt_viide],
    )

    _adjs: list = []
    _pcompose = _ee_precompose_pending_source_act_commencements(
        (
            _ref("later", "2011-12-08", "2011-12-23"),
            _ref("earlier", "2011-02-17", "2012-01-01"),
        ),
        as_of="2012-08-01",
        archive=None,
        adjudications_out=_adjs,
    )
    adjudications = _adjs
    refs = _pcompose.accepted_items

    assert [(ref.aktViide, ref.joustumine) for ref in refs] == [
        ("later", "2011-12-23"),
        ("earlier", "2012-07-01"),
    ]
    assert len(adjudications) == 1


_EE_BASE_ACT_TITLE = "Testseaduse ja teiste seaduste muutmise seadus"


def _ee_commencement_act_xml(title: str, *replacements: tuple[str, str]) -> bytes:
    items = []
    for index, (section, sentence) in enumerate(replacements, start=1):
        items.append(
            f"<p><b>{index})</b> paragrahv {section} muudetakse ja sõnastatakse järgmiselt:</p>"
            f"<p>„<b>§ {section}. Seaduse jõustumine</b></p>"
            f"<p>{sentence}</p>"
        )
    body = ""
    if items:
        body = "<sisuTekst><HTMLKonteiner><![CDATA[" + "".join(items) + "]]></HTMLKonteiner></sisuTekst>"
    return (
        "<oigusakt xmlns=\"akt_1_10.06.2010\">"
        f"<aktinimi><nimi><pealkiri>{title}</pealkiri></nimi></aktinimi>"
        f"<sisu>{body}</sisu></oigusakt>"
    ).encode()


def _ee_commencement_sentence(year: int, day: int, month: str) -> str:
    return f"Käesolev seadus jõustub {year}. aasta {day}. {month}."


def _ee_run_commencement_precompose(
    monkeypatch: pytest.MonkeyPatch,
    xml_by_id: dict[str, bytes],
    refs: tuple[AmendmentRef, ...],
    as_of: str,
    *,
    record_adjudications: bool = True,
) -> tuple[FilterResult[AmendmentRef], list]:
    monkeypatch.setattr(
        "lawvm.estonia.replay.fetch_rt_xml",
        lambda akt_viide, archive: xml_by_id[akt_viide],
    )
    adjudications: list = []
    result = _ee_precompose_pending_source_act_commencements(
        refs,
        as_of=as_of,
        archive=None,
        adjudications_out=adjudications if record_adjudications else None,
    )
    return result, adjudications


def test_precompose_pending_source_act_commencement_composes_successive_replacements(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = _EE_BASE_ACT_TITLE
    moved_2013 = base + "e muutmise seadus"
    moved_2014 = moved_2013 + "e muutmise seadus"
    xml_by_id = {
        "act": _ee_commencement_act_xml(base),
        "to-2013": _ee_commencement_act_xml(
            moved_2013,
            ("20", _ee_commencement_sentence(2013, 1, "jaanuaril")),
        ),
        "to-2014": _ee_commencement_act_xml(
            moved_2014,
            ("20", _ee_commencement_sentence(2014, 1, "jaanuaril")),
        ),
    }
    # List order is the reverse of effective order. The 2014 instrument is not first.
    refs = (
        _ref("to-2014", "2012-11-01", "2013-02-01"),
        _ref("act", "2011-02-17", "2012-01-01"),
        _ref("to-2013", "2012-03-01", "2012-06-01"),
    )

    during_2013_result, during_adjudications = _ee_run_commencement_precompose(
        monkeypatch,
        xml_by_id,
        refs,
        "2013-06-01",
    )
    during_2013 = during_2013_result.accepted_items
    assert "act" not in [ref.aktViide for ref in during_2013]
    act_steps = [
        item for item in during_adjudications if item.detail["earlier_amendment"] == "act"
    ]
    assert [item.detail["new_effective"] for item in act_steps] == [
        "2013-01-01",
        "2014-01-01",
    ]
    assert [item.detail["later_amendment"] for item in act_steps] == ["to-2013", "to-2014"]
    assert act_steps[1].detail["old_effective"] == "2013-01-01"

    after_2014_result, _after_adjudications = _ee_run_commencement_precompose(
        monkeypatch,
        xml_by_id,
        refs,
        "2014-06-01",
    )
    after_2014 = after_2014_result.accepted_items
    assert [(ref.aktViide, ref.joustumine) for ref in after_2014 if ref.aktViide == "act"] == [
        ("act", "2014-01-01"),
    ]


def test_precompose_pending_source_act_commencement_advances_after_deferral(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = _EE_BASE_ACT_TITLE
    deferral = base + "e muutmise seadus"
    advancement = deferral + "e muutmise seadus"
    xml_by_id = {
        "act": _ee_commencement_act_xml(base),
        "defer": _ee_commencement_act_xml(
            deferral,
            ("9", _ee_commencement_sentence(2014, 1, "jaanuaril")),
        ),
        "advance": _ee_commencement_act_xml(
            advancement,
            ("9", _ee_commencement_sentence(2013, 1, "juunil")),
        ),
    }
    refs = (
        _ref("advance", "2012-12-01", "2013-01-15"),
        _ref("defer", "2012-02-01", "2012-03-01"),
        _ref("act", "2011-02-17", "2012-01-01"),
    )

    before_advancement_result, before_adjudications = _ee_run_commencement_precompose(
        monkeypatch,
        xml_by_id,
        refs,
        "2013-01-01",
    )
    before_advancement = before_advancement_result.accepted_items
    assert "act" not in [ref.aktViide for ref in before_advancement]
    assert [
        item.detail.get("new_effective")
        for item in before_adjudications
        if item.detail["earlier_amendment"] == "act"
    ] == ["2014-01-01"]

    after_advancement_result, after_adjudications = _ee_run_commencement_precompose(
        monkeypatch,
        xml_by_id,
        refs,
        "2013-06-01",
    )
    after_advancement = after_advancement_result.accepted_items
    assert [(ref.aktViide, ref.joustumine) for ref in after_advancement if ref.aktViide == "act"] == [
        ("act", "2013-06-01"),
    ]
    assert [
        item.detail["new_effective"]
        for item in after_adjudications
        if item.detail["earlier_amendment"] == "act"
    ] == ["2014-01-01", "2013-06-01"]


def test_precompose_pending_source_act_commencement_ignores_replacement_not_yet_effective(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = _EE_BASE_ACT_TITLE
    first = base + "e muutmise seadus"
    later = first + "e muutmise seadus"
    xml_by_id = {
        "act": _ee_commencement_act_xml(base),
        "to-2013": _ee_commencement_act_xml(
            first,
            ("20", _ee_commencement_sentence(2013, 1, "jaanuaril")),
        ),
        "to-2015": _ee_commencement_act_xml(
            later,
            ("20", _ee_commencement_sentence(2015, 1, "jaanuaril")),
        ),
    }
    refs = (
        _ref("to-2015", "2014-05-01", "2014-06-01"),
        _ref("act", "2011-02-17", "2012-01-01"),
        _ref("to-2013", "2012-05-01", "2012-06-01"),
    )

    accepted_result, adjudications = _ee_run_commencement_precompose(
        monkeypatch,
        xml_by_id,
        refs,
        "2013-08-01",
    )
    accepted = accepted_result.accepted_items

    assert [(ref.aktViide, ref.joustumine) for ref in accepted] == [
        ("to-2013", "2012-06-01"),
        ("act", "2013-01-01"),
        ("to-2015", "2014-06-01"),
    ]
    assert [item.detail.get("later_amendment") for item in adjudications] == ["to-2013"]
    assert "2015-01-01" not in [item.detail.get("new_effective") for item in adjudications]


def test_precompose_pending_source_act_commencement_same_date_conflict_stays_unresolved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = _EE_BASE_ACT_TITLE
    first = base + "e muutmise seadus"
    second = first + "e muutmise seadus"
    third = second + "e muutmise seadus"
    xml_by_id = {
        "act": _ee_commencement_act_xml(base),
        "to-2013": _ee_commencement_act_xml(
            first,
            ("20", _ee_commencement_sentence(2013, 1, "jaanuaril")),
        ),
        "to-2014": _ee_commencement_act_xml(
            second,
            ("20", _ee_commencement_sentence(2014, 1, "jaanuaril")),
        ),
        "to-2016": _ee_commencement_act_xml(
            third,
            ("20", _ee_commencement_sentence(2016, 1, "jaanuaril")),
        ),
    }
    # Passed order would walk 2012 → 2013 → 2014. Both replacements share one
    # effective date, so that walk is refused. The later 2016 instrument is
    # also not applied through the unresolved wave.
    refs = (
        _ref("to-2014", "2012-05-02", "2012-06-01"),
        _ref("to-2016", "2012-12-01", "2013-01-01"),
        _ref("act", "2011-02-17", "2012-01-01"),
        _ref("to-2013", "2012-05-01", "2012-06-01"),
    )

    result, adjudications = _ee_run_commencement_precompose(
        monkeypatch,
        xml_by_id,
        refs,
        "2016-06-01",
    )
    accepted = result.accepted_items

    assert [ref.aktViide for ref in accepted if ref.aktViide == "act"] == []
    assert [
        (item.item.aktViide, item.item.joustumine, item.reason_code, item.blocking)
        for item in result.rejected_items
    ] == [("act", "2012-01-01", "same_date_commencement_replacement_unresolved", True)]
    act_steps = [item for item in adjudications if item.detail["earlier_amendment"] == "act"]
    assert len(act_steps) == 1
    assert act_steps[0].detail["reason"] == "same_date_commencement_replacement_unresolved"
    assert act_steps[0].detail["stated_dates"] == ("2013-01-01", "2014-01-01")
    assert act_steps[0].detail["instrument_amendments"] == ("to-2013", "to-2014")
    assert "2016-01-01" not in [
        item.detail.get("new_effective")
        for item in act_steps
    ]


def test_precompose_pending_source_act_commencement_one_instrument_two_dates_stays_unresolved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = _EE_BASE_ACT_TITLE
    replacer = base + "e muutmise seadus"
    xml_by_id = {
        "act": _ee_commencement_act_xml(base),
        "both": _ee_commencement_act_xml(
            replacer,
            ("20", _ee_commencement_sentence(2013, 1, "jaanuaril")),
            ("21", _ee_commencement_sentence(2014, 1, "jaanuaril")),
        ),
    }
    refs = (
        _ref("both", "2012-05-01", "2012-06-01"),
        _ref("act", "2011-02-17", "2012-01-01"),
    )

    result, adjudications = _ee_run_commencement_precompose(
        monkeypatch,
        xml_by_id,
        refs,
        "2014-06-01",
    )

    assert [ref.aktViide for ref in result.accepted_items if ref.aktViide == "act"] == []
    assert [(item.item.aktViide, item.reason_code) for item in result.rejected_items] == [
        ("act", "same_date_commencement_replacement_unresolved"),
    ]
    assert adjudications[0].detail["reason"] == "same_date_commencement_replacement_unresolved"
    assert adjudications[0].detail["stated_dates"] == ("2013-01-01", "2014-01-01")


def test_precompose_pending_source_act_commencement_conflict_after_query_refuses_old_date(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both replacement dates are after the query. The old date must not stay eligible.

    List order is reversed on the second call. Neither order may select a date.
    The refusal is the rejected lane, so it holds when the adjudication sink is absent.
    """
    base = _EE_BASE_ACT_TITLE
    first = base + "e muutmise seadus"
    second = first + "e muutmise seadus"
    xml_by_id = {
        "act": _ee_commencement_act_xml(base),
        "to-2013": _ee_commencement_act_xml(
            first,
            ("20", _ee_commencement_sentence(2013, 1, "jaanuaril")),
        ),
        "to-2014": _ee_commencement_act_xml(
            second,
            ("20", _ee_commencement_sentence(2014, 1, "jaanuaril")),
        ),
    }
    forward = (
        _ref("act", "2011-02-17", "2012-01-01"),
        _ref("to-2013", "2012-05-01", "2012-06-01"),
        _ref("to-2014", "2012-05-02", "2012-06-01"),
    )
    reverse = tuple(reversed(forward))

    for refs in (forward, reverse):
        result, adjudications = _ee_run_commencement_precompose(
            monkeypatch,
            xml_by_id,
            refs,
            "2012-08-01",
            record_adjudications=False,
        )
        assert "act" not in [ref.aktViide for ref in result.accepted_items]
        assert "2012-01-01" not in [ref.joustumine for ref in result.accepted_items]
        assert [
            (item.item.aktViide, item.item.joustumine, item.reason_code, item.blocking)
            for item in result.rejected_items
            if item.item.aktViide == "act"
        ] == [("act", "2012-01-01", "same_date_commencement_replacement_unresolved", True)]
        assert adjudications == []

    witnessed, witnessed_adjudications = _ee_run_commencement_precompose(
        monkeypatch,
        xml_by_id,
        forward,
        "2012-08-01",
    )
    assert "act" not in [ref.aktViide for ref in witnessed.accepted_items]
    act_steps = [
        item for item in witnessed_adjudications if item.detail.get("earlier_amendment") == "act"
    ]
    assert act_steps[0].detail["reason"] == "same_date_commencement_replacement_unresolved"
    assert act_steps[0].detail["stated_dates"] == ("2013-01-01", "2014-01-01")
    assert act_steps[0].blocking is False


def test_precompose_pending_source_act_commencement_conflict_after_resolved_wave_refuses_act(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A later same-date conflict does not keep the date chosen by an earlier wave."""
    base = _EE_BASE_ACT_TITLE
    deferral = base + "e muutmise seadus"
    conflict_left = deferral + "e muutmise seadus"
    conflict_right = conflict_left + "e muutmise seadus"
    xml_by_id = {
        "act": _ee_commencement_act_xml(base),
        "defer": _ee_commencement_act_xml(
            deferral,
            ("9", _ee_commencement_sentence(2012, 1, "juunil")),
        ),
        "left": _ee_commencement_act_xml(
            conflict_left,
            ("9", _ee_commencement_sentence(2014, 1, "jaanuaril")),
        ),
        "right": _ee_commencement_act_xml(
            conflict_right,
            ("9", _ee_commencement_sentence(2015, 1, "jaanuaril")),
        ),
    }
    refs = (
        _ref("right", "2012-06-02", "2012-07-01"),
        _ref("act", "2011-02-17", "2012-01-01"),
        _ref("defer", "2012-02-01", "2012-03-01"),
        _ref("left", "2012-06-01", "2012-07-01"),
    )

    result, adjudications = _ee_run_commencement_precompose(
        monkeypatch,
        xml_by_id,
        refs,
        "2013-01-01",
        record_adjudications=False,
    )

    assert "act" not in [ref.aktViide for ref in result.accepted_items]
    assert [item.item.joustumine for item in result.rejected_items if item.item.aktViide == "act"] == [
        "2012-01-01",
    ]
    assert "2012-06-01" not in [ref.joustumine for ref in result.accepted_items if ref.aktViide == "act"]
    assert adjudications == []


def test_replay_ee_to_pit_threads_temporal_events_into_compile_timelines(
    monkeypatch,
    tmp_path,
) -> None:
    from lawvm.estonia import replay as ee_replay

    event = TemporalEvent(
        event_id="ee-event",
        kind="commence",
        scope=TemporalScope(),
        effective="2025-01-01",
        source=OperationSource(statute_id="ee/BASE", effective="2025-01-01"),
        group_id="g:ee",
    )
    seen: dict[str, object] = {}
    base = IRStatute(
        statute_id="ee/BASE",
        title="Test",
        body=IRNode(kind=IRNodeKind.BODY),
    )

    monkeypatch.setattr(ee_replay, "open_rt_archive", lambda: object())
    monkeypatch.setattr(ee_replay, "fetch_rt_xml", lambda akt_viide, archive: b"<xml/>")
    monkeypatch.setattr(ee_replay, "parse_ee_statute", lambda xml, statute_id: base)
    monkeypatch.setattr(
        ee_replay,
        "plan_ee_oracle_pair",
        lambda **kwargs: SimpleNamespace(
            plan=SimpleNamespace(
                grupi_id="g1",
                oracle_id=None,
                source_basis=SimpleNamespace(value="oracle"),
                comparison_class="oracle",
                source_adjudication=None,
                oracle_is_base=True,
                oracle_refs=[],
                amendments_to_apply=[],
                base_is_consolidated=False,
                base_refs=[SimpleNamespace(aktViide="1991/1", joustumine="2025-01-01", passed="2024-01-01")],
            ),
            oracle_xml=None,
        ),
    )
    monkeypatch.setattr(
        ee_replay,
        "_ee_filter_cancelled_pending_refs",
        lambda refs, **kwargs: filter_result_from_parts(accepted_items=tuple(refs)),
    )
    monkeypatch.setattr(ee_replay, "parse_ee_amendment_ops", lambda xml, statute_id, target_title=None: [])
    monkeypatch.setattr(ee_replay, "apply_ee_ops", lambda statute, ops, **kwargs: statute)

    def fake_compile_timelines(
        base_ir, lo_ops_out, temporal_events=(), checked_transition_history_input=None
    ):
        seen["temporal_events"] = temporal_events
        return SimpleNamespace(
            timelines={"seen": True},
            absence_admission_context=None,
            required_effect_influence_account=None,
        )

    monkeypatch.setattr(ee_replay, "compile_timelines_ex", fake_compile_timelines)
    monkeypatch.setattr(
        ee_replay,
        "materialize_pit_ex",
        lambda timelines, as_of, base, **kwargs: MaterializationResult(
            materialization_status="materialized",
            statute=base,
            certificate=MaterializationCoverage(as_of=as_of, query_type="governing"),
        ),
    )
    monkeypatch.setattr(ee_replay, "ingest_consolidated", lambda oracle, as_of: oracle)
    monkeypatch.setattr(ee_replay, "verify_consistency", lambda *args, **kwargs: [])

    result = ee_replay.replay_ee_to_pit(
        "1991_1",
        "2025-01-01",
        temporal_events=(event,),
    )

    assert seen["temporal_events"] == (event,)
    assert result.temporal_events == (event,)


def _patch_minimal_ee_replay_pipeline(monkeypatch, ee_replay, *, pair_plan, fetch_rt_xml, parse_amendment_ops):
    base = IRStatute(
        statute_id="ee/base",
        title="Test",
        body=IRNode(kind=IRNodeKind.BODY),
    )

    monkeypatch.setattr(ee_replay, "open_rt_archive", lambda: object())
    monkeypatch.setattr(ee_replay, "fetch_rt_xml", fetch_rt_xml)
    monkeypatch.setattr(ee_replay, "parse_ee_statute", lambda xml, statute_id: base)
    monkeypatch.setattr(
        ee_replay,
        "plan_ee_oracle_pair",
        lambda **kwargs: SimpleNamespace(plan=pair_plan, oracle_xml=None),
    )
    monkeypatch.setattr(
        ee_replay,
        "_ee_filter_cancelled_pending_refs",
        lambda refs, **kwargs: filter_result_from_parts(accepted_items=tuple(refs)),
    )
    monkeypatch.setattr(
        ee_replay,
        "_ee_precompose_pending_source_act_commencements",
        lambda refs, **kwargs: filter_result_from_parts(accepted_items=tuple(refs)),
    )
    monkeypatch.setattr(ee_replay, "parse_ee_amendment_ops", parse_amendment_ops)
    monkeypatch.setattr(ee_replay, "apply_ee_ops", lambda statute, ops, **kwargs: statute)
    monkeypatch.setattr(
        ee_replay,
        "compile_timelines_ex",
        lambda base_ir, lo_ops_out, temporal_events=(), checked_transition_history_input=None: SimpleNamespace(
            timelines={},
            absence_admission_context=None,
            required_effect_influence_account=None,
        ),
    )
    monkeypatch.setattr(
        ee_replay,
        "materialize_pit_ex",
        lambda timelines, as_of, base, **kwargs: MaterializationResult(
            materialization_status="materialized",
            statute=base,
            certificate=MaterializationCoverage(as_of=as_of, query_type="governing"),
        ),
    )
    monkeypatch.setattr(ee_replay, "ingest_consolidated", lambda oracle, as_of: oracle)
    monkeypatch.setattr(ee_replay, "verify_consistency", lambda *args, **kwargs: [])
    return base


def _ee_pair_plan(
    *,
    base_refs,
    amendments_to_apply,
    base_is_consolidated=False,
    oracle_refs=(),
) -> SimpleNamespace:
    return SimpleNamespace(
        grupi_id="g1",
        oracle_id=None,
        source_basis=SimpleNamespace(value="oracle"),
        comparison_class="oracle",
        source_adjudication=None,
        oracle_is_base=True,
        oracle_refs=list(oracle_refs),
        amendments_to_apply=list(amendments_to_apply),
        base_is_consolidated=base_is_consolidated,
        base_refs=list(base_refs),
    )


def test_replay_ee_to_pit_adjudicates_amendment_fetch_failure(monkeypatch) -> None:
    from lawvm.estonia import replay as ee_replay

    ref = _ref("amend-fetch-fails", "2024-01-01", "2025-01-01")
    pair_plan = _ee_pair_plan(base_refs=[ref], amendments_to_apply=[ref])

    def fake_fetch(akt_viide, archive):
        if akt_viide == "base":
            return b"<xml/>"
        raise RuntimeError("network unavailable")

    _patch_minimal_ee_replay_pipeline(
        monkeypatch,
        ee_replay,
        pair_plan=pair_plan,
        fetch_rt_xml=fake_fetch,
        parse_amendment_ops=lambda *args, **kwargs: [],
    )

    result = ee_replay.replay_ee_to_pit("base", "2025-01-01")

    assert result.amendments_failed == ["amend-fetch-fails"]
    adjudications = [adj for adj in result.adjudications if adj.kind == "ee_amendment_source_fetch_failed"]
    assert len(adjudications) == 1
    assert adjudications[0].source_statute == "ee/amend-fetch-fails"
    assert adjudications[0].detail["reason"] == "amendment_source_fetch_failed"
    assert adjudications[0].detail["phase"] == "acquisition"
    assert adjudications[0].detail["family"] == "source_lane_failure"
    assert adjudications[0].detail["blocking"] is True
    assert adjudications[0].detail["strict_disposition"] == "block"
    assert adjudications[0].detail["exception_type"] == "RuntimeError"
    source_lane = adjudications[0].detail["source_lane_selection"]
    assert source_lane["family"] == "source_lane_selection"
    assert source_lane["selected_source_lane"] == "no_source_lane_selected_fetch_failed"
    assert source_lane["source_lane_attempts"] == (
        {
            "lane": "riigi_teataja_xml",
            "lane_attempt_status": "fetch_failed",
            "locator": "ee/amend-fetch-fails",
        },
    )


def test_replay_ee_to_pit_adjudicates_amendment_parse_failure(monkeypatch) -> None:
    from lawvm.estonia import replay as ee_replay

    ref = _ref("amend-parse-fails", "2024-01-01", "2025-01-01")
    pair_plan = _ee_pair_plan(base_refs=[ref], amendments_to_apply=[ref])

    def fake_parse(*args, **kwargs):
        raise ValueError("unsupported XML shape")

    _patch_minimal_ee_replay_pipeline(
        monkeypatch,
        ee_replay,
        pair_plan=pair_plan,
        fetch_rt_xml=lambda akt_viide, archive: b"<xml/>",
        parse_amendment_ops=fake_parse,
    )

    result = ee_replay.replay_ee_to_pit("base", "2025-01-01")

    assert result.amendments_failed == ["amend-parse-fails"]
    adjudications = [adj for adj in result.adjudications if adj.kind == "ee_amendment_parse_failed"]
    assert len(adjudications) == 1
    assert adjudications[0].source_statute == "ee/amend-parse-fails"
    assert adjudications[0].detail["reason"] == "amendment_parse_failed"
    assert adjudications[0].detail["phase"] == "parse"
    assert adjudications[0].detail["blocking"] is True
    assert adjudications[0].detail["exception_type"] == "ValueError"
    source_lane = adjudications[0].detail["source_lane_selection"]
    assert source_lane["family"] == "source_lane_selection"
    assert source_lane["selected_source_lane"] == "riigi_teataja_xml"
    assert source_lane["selected_source_locator"] == "ee/amend-parse-fails"
    assert source_lane["source_lane_attempts"] == (
        {
            "lane": "riigi_teataja_xml",
            "lane_attempt_status": "selected_parse_failed",
            "locator": "ee/amend-parse-fails",
        },
    )


def test_replay_ee_to_pit_adjudicates_temporal_source_scan_failure(monkeypatch) -> None:
    from lawvm.estonia import replay as ee_replay

    ref = _ref("temporal-scan-fails", "2024-01-01", "2025-01-01")
    pair_plan = _ee_pair_plan(
        base_refs=[ref],
        oracle_refs=[ref],
        amendments_to_apply=[],
        base_is_consolidated=True,
    )

    def fake_parse(*args, **kwargs):
        raise ValueError("temporal parse failed")

    _patch_minimal_ee_replay_pipeline(
        monkeypatch,
        ee_replay,
        pair_plan=pair_plan,
        fetch_rt_xml=lambda akt_viide, archive: b"<xml/>",
        parse_amendment_ops=fake_parse,
    )

    result = ee_replay.replay_ee_to_pit("base", "2025-01-01")

    assert result.amendments_failed == []
    adjudications = [adj for adj in result.adjudications if adj.kind == "ee_temporal_source_scan_failed"]
    assert len(adjudications) == 1
    assert adjudications[0].source_statute == "ee/temporal-scan-fails"
    assert adjudications[0].detail["reason"] == "temporal_source_scan_failed"
    assert adjudications[0].detail["phase"] == "temporal"
    assert adjudications[0].detail["family"] == "source_lane_failure"
    assert adjudications[0].detail["blocking"] is True
    assert adjudications[0].detail["exception_type"] == "ValueError"
    source_lane = adjudications[0].detail["source_lane_selection"]
    assert source_lane["family"] == "source_lane_selection"
    assert source_lane["selected_source_lane"] == "riigi_teataja_xml"
    assert source_lane["selected_source_locator"] == "ee/temporal-scan-fails"
    assert source_lane["source_lane_attempts"] == (
        {
            "lane": "riigi_teataja_xml",
            "lane_attempt_status": "selected_scan_failed",
            "locator": "ee/temporal-scan-fails",
        },
    )


def test_derive_ee_temporal_expiry_events_from_kehtib_kuni_clause() -> None:
    op = LegalOperation(
        op_id="ee-test-expiry",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "114"), ("subsection", "2"))),
        payload=IRNode(
            kind=IRNodeKind.CONTENT,
            text="(2) Käesoleva seaduse § 2 lõige 6 kehtib kuni 2029. aasta 31. märtsini.",
        ),
        source=OperationSource(statute_id="ee/113022026001", effective="2026-02-23"),
    )

    events = _derive_ee_temporal_expiry_events([op], target_statute="ee/113022026005")

    assert len(events) == 1
    event = events[0]
    assert event.kind == "expire"
    assert event.expires == "2029-04-01"
    assert event.scope.target_statute == "ee/113022026005"
    assert event.scope.address_prefixes == (
        LegalAddress(path=(("section", "2"), ("subsection", "6"))),
    )
    assert event.source is not None
    assert event.source.expires == "2029-04-01"


def test_dated_ee_pension_item_20_starts_after_the_formula_payload() -> None:
    from contextlib import closing

    import lawvm.estonia.acquisition.rt_defaults  # noqa: F401
    from lawvm.estonia.fetch import _DEFAULT_RT_DB, fetch_rt_xml, open_rt_archive

    if not _DEFAULT_RT_DB.exists():
        pytest.skip("Riigi Teataja Farchive absent")
    with closing(open_rt_archive(readonly=True)) as archive:
        compiled = parse_ee_amendment_ops(
            fetch_rt_xml("103012019001", archive), "ee/103012019001",
            target_title="Riikliku pensionikindlustuse seadus",
        )
        result = replay_ee_to_pit(
            "119122020002", "2021-01-01", archive=archive, oracle_id="119122020003",
        )

    assert result.error is None
    assert result.replayed is not None
    assert result.oracle is not None
    assert "103012019001" in result.amendments_applied
    ops = [
        op for op in result.compiled_ops
        if op.source is not None and op.source.statute_id == "ee/103012019001"
    ]
    item_20 = {
        str(op.target): op.text_patch
        for op in ops if "old_format_amendment_item:20" in op.provenance_tags
    }
    assert item_20.keys() == {"chapter:7/heading", "section:39"}
    assert all(
        patch is not None and patch.replacement == "ümberarvutamine, maksmise peatamine"
        for patch in item_20.values()
    )
    assert not any(str(op.target) == "section:9_1/subsection:6" for op in ops)
    file_items = [
        tag for op in compiled if op.witness_rule_id == "ee_new_format_html_file_payload_unread"
        for tag in op.provenance_tags if tag.startswith("old_format_amendment_item:")
    ]
    assert file_items == ["old_format_amendment_item:4", "old_format_amendment_item:5"]

    def titled_nodes(node):
        if (node.kind.value, node.label) in {("chapter", "7"), ("section", "39")}:
            yield node.text.casefold()
        for child in node.children:
            yield from titled_nodes(child)

    assert tuple(titled_nodes(result.replayed.body)) == tuple(titled_nodes(result.oracle.body))


def test_replay_ee_to_pit_handles_statute_and_annex_institution_rename_in_veesoidukid() -> None:
    from lawvm.estonia.fetch import open_rt_archive

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "112022019010",
        "2025-12-20",
        archive=archive,
        oracle_id="117122025007",
    )

    assert result.error is None
    assert result.oracle_id == "117122025007"
    assert result.n_ops == 4
    assert result.divergences == []


def test_replay_ee_to_pit_converges_curriculum_burooassistent_vastavas_käändes_rename() -> None:
    """Corpus regression: the Sekretäri- ja kontoritöö erialade riiklikppekava
    rename ``bürootöö -> bürooassistent vastavas käändes`` MUST converge to
    zero open divergences at the consolidated oracle.

    Pre-fix to ``_ee_replace_ambiguous_genitive_phrase`` (committed
    d22c44d0): 14 open MISMATCH divergences at 44.4% sentence match because
    the case-aware rewrite produced ``bürooassistent eriala`` (nominative)
    instead of ``bürooassistendi eriala`` (genitive modifier) before every
    plain noun head. Post-fix: 0 open divergences at 100% match.

    Source witness: amendment ``120092023001`` §1 item 1 over base
    ``130042020016``. Pinned to detect any regression in the
    ``ee_case_inflected_vastavas_käändes`` family that re-introduces
    nominative-default in a plain-noun-head modifier slot.
    """
    from lawvm.estonia.fetch import open_rt_archive

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "130042020016",
        "2023-09-23",
        archive=archive,
        oracle_id="120092023003",
    )

    assert result.error is None
    assert result.oracle_id == "120092023003"
    assert result.divergences == []


def test_replay_ee_to_pit_handles_old_format_direct_header_target_section() -> None:
    from lawvm.estonia.fetch import open_rt_archive

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "120012011021",
        "2012-08-01",
        archive=archive,
        oracle_id="125072012007",
    )

    assert result.error is None
    assert result.oracle_id == "125072012007"
    assert result.n_ops == 1
    assert result.divergences == []


def test_replay_ee_to_pit_handles_plaintext_preamble_and_repeal_range() -> None:
    from lawvm.estonia.fetch import open_rt_archive

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "128112014016",
        "2017-01-31",
        archive=archive,
        oracle_id="128012017003",
    )

    assert result.error is None
    assert result.oracle_id == "128012017003"
    assert result.n_ops == 6
    assert result.divergences == []


def test_replay_ee_to_pit_filters_untitled_omnibus_regulation_sections_by_intro_title() -> None:
    from lawvm.estonia.fetch import open_rt_archive
    from lawvm.estonia.residual_reporting import build_ee_residual_summary

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "103052013007",
        "2015-05-03",
        archive=archive,
        oracle_id="130042015007",
    )

    assert result.error is None
    assert result.oracle_id == "130042015007"
    assert result.n_ops < 40
    assert len(result.divergences) == 4

    residual_summary = build_ee_residual_summary(
        base_id="103052013007",
        oracle_id="130042015007",
        divergence_addresses=(
            "/".join(f"{kind}:{label}" for kind, label in divergence.address.path)
            for divergence in result.divergences
        ),
    )

    assert residual_summary is not None
    assert residual_summary.unknown_current_divergence_count == 0
    assert residual_summary.matched_current_bucket_counts == {"source_oracle_drift": 4}


def test_replay_ee_to_pit_handles_imperative_section_insert_in_paasteteenistujad() -> None:
    from lawvm.estonia.fetch import open_rt_archive

    archive = open_rt_archive(readonly=True)

    result = replay_ee_to_pit(
        "122062024007",
        "2025-04-13",
        archive=archive,
        oracle_id="110042025009",
    )

    assert result.error is None
    assert result.oracle_id == "110042025009"
    assert result.divergences == []


def test_ee_precompose_pending_amendment_text_patches_emits_adjudication_when_parse_crashes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Guard-liveness for ``_ee_precompose_pending_amendment_text_patches``:
    a parser crash during the metapass must surface as a typed adjudication
    (``ee_pending_amendment_metapass_parse_failed``), not as an empty list.

    Pre-fix the broad ``except Exception: parsed = []`` swallowed real
    ``LegalOperation`` construction crashes (e.g. the META-relabel-with-
    text_patch violation corpus-fixed together with this guard), and there
    was no way to distinguish a parse failure from a benign empty result.
    """
    earlier_xml = """
    <oigusakt xmlns="muutmismaarus_1_10.02.2010">
      <aktinimi><nimi><pealkiri>Varasema seaduse muutmine</pealkiri></nimi></aktinimi>
      <sisu>
        <sisuTekst>
          <tavatekst>Varasema seaduse muutmise määrus muudetakse järgmiselt.</tavatekst>
        </sisuTekst>
        <sisuTekst>
          <HTMLKonteiner><![CDATA[
            <p><b>1)</b> paragrahvi 1 lõige 1 sõnastatakse järgmiselt:</p>
            <p>„(1) Test.</p>
          ]]></HTMLKonteiner>
        </sisuTekst>
      </sisu>
    </oigusakt>
    """.strip().encode("utf-8")
    later_xml = """
    <oigusakt xmlns="muutmismaarus_1_10.02.2010">
      <aktinimi><nimi><pealkiri>Hilisema seaduse muutmine</pealkiri></nimi></aktinimi>
      <sisu>
        <sisuTekst>
          <tavatekst>Varasema seaduse muutmise määruses asendatakse sõna „X” sõnaga „Y”.</tavatekst>
        </sisuTekst>
      </sisu>
    </oigusakt>
    """.strip().encode("utf-8")

    refs = (
        _ref("109012025001", "2025-06-18", "2025-09-01"),
        _ref("101072025001", "2025-12-03", "2026-01-01"),
    )
    amendment_xml_by_ref = {
        "109012025001": earlier_xml,
        "101072025001": later_xml,
    }

    real_parse = ee_replay_module.parse_ee_amendment_ops

    def fake_parse(xml_bytes, source_id="", target_title="", ref_effective="", **kw):
        if source_id == "ee/101072025001":
            raise ValueError("simulated LegalOperation invariant violation")
        return real_parse(xml_bytes, source_id=source_id, target_title=target_title, ref_effective=ref_effective)

    monkeypatch.setattr(ee_replay_module, "parse_ee_amendment_ops", fake_parse)
    # Force the surface-may-target prefilter to admit the later_xml against
    # the earlier_title so the metapass reaches ``parse_ee_amendment_ops``.
    monkeypatch.setattr(
        ee_replay_module, "_ee_source_surface_may_target_title", lambda *a, **kw: True
    )

    updated_ops, adjudications = _ee_precompose_pending_amendment_text_patches(
        ops=[],
        refs=refs,
        amendment_xml_by_ref=amendment_xml_by_ref,
    )
    kinds = [adjudication.kind for adjudication in adjudications]
    assert "ee_pending_amendment_metapass_parse_failed" in kinds
    failure = next(a for a in adjudications if a.kind == "ee_pending_amendment_metapass_parse_failed")
    assert failure.detail["ref_amendment"] == "101072025001"
    assert failure.detail["reason"] == "metapass_parse_failed"
    assert failure.detail["exception_type"] == "ValueError"
    assert "simulated LegalOperation invariant violation" in failure.detail["exception"]
    assert failure.detail["phase"] == "parse"
    assert failure.detail["blocking"] is False


def _force_et_fromstring_to_raise(monkeypatch: pytest.MonkeyPatch, exc: Exception) -> None:
    """Monkeypatch ``ET.fromstring`` as seen by ``lawvm.estonia.replay``.

    The replay module imports ``xml.etree.ElementTree as ET`` at module
    scope, so patching ``ee_replay_module.ET.fromstring`` is sufficient
    to drive the broad ``except Exception`` clause in any prefilter helper
    that opens with ``ET.fromstring(xml_bytes)``.
    """
    monkeypatch.setattr(ee_replay_module.ET, "fromstring", lambda data: (_ for _ in ()).throw(exc))


def test_ee_extract_act_title_emits_adjudication_when_xml_parse_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Guard-liveness for ``_ee_extract_act_title``: a malformed XML body must
    surface as a typed ``ee_extract_act_title_parse_failed`` adjudication,
    not silently return an empty string (AGENTS.md §1.10).
    """
    adjudications: list = []
    _force_et_fromstring_to_raise(monkeypatch, xml.etree.ElementTree.ParseError("simulated malformed xml"))
    title = ee_replay_module._ee_extract_act_title(
        b"<oigusakt></oigusakt",
        akt_viide="1234567890123",
        adjudications_out=adjudications,
    )
    assert title == ""
    kinds = [a.kind for a in adjudications]
    assert "ee_extract_act_title_parse_failed" in kinds
    failure = next(a for a in adjudications if a.kind == "ee_extract_act_title_parse_failed")
    assert failure.detail["ref_amendment"] == "1234567890123"
    assert failure.detail["reason"] == "act_title_source_xml_parse_failed"
    assert failure.detail["exception_type"] == "ParseError"
    assert failure.detail["phase"] == "parse"
    assert failure.detail["blocking"] is False


def test_ee_extract_target_matching_paragraph_numbers_emits_adjudication_when_xml_parse_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Guard-liveness for ``_ee_extract_target_matching_paragraph_numbers``."""
    import xml.etree.ElementTree as _et
    adjudications: list = []
    monkeypatch.setattr(ee_replay_module.ET, "fromstring", lambda data: (_ for _ in ()).throw(_et.ParseError("simulated malformed xml")))
    result = ee_replay_module._ee_extract_target_matching_paragraph_numbers(
        b"<oigusakt></oigusakt",
        "Sihtseadus",
        akt_viide="1234567890123",
        adjudications_out=adjudications,
    )
    assert result == set()
    kinds = [a.kind for a in adjudications]
    assert "ee_extract_target_matching_paragraphs_parse_failed" in kinds
    failure = next(a for a in adjudications if a.kind == "ee_extract_target_matching_paragraphs_parse_failed")
    assert failure.detail["ref_amendment"] == "1234567890123"
    assert failure.detail["reason"] == "target_matching_paragraphs_source_xml_parse_failed"
    assert failure.detail["blocking"] is False


def test_ee_extract_repealed_source_paragraph_numbers_emits_adjudication_when_xml_parse_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Guard-liveness for ``_ee_extract_repealed_source_paragraph_numbers``."""
    import xml.etree.ElementTree as _et
    adjudications: list = []
    monkeypatch.setattr(ee_replay_module.ET, "fromstring", lambda data: (_ for _ in ()).throw(_et.ParseError("simulated malformed xml")))
    result = ee_replay_module._ee_extract_repealed_source_paragraph_numbers(
        b"<oigusakt></oigusakt",
        "Sihtseadus",
        akt_viide="1234567890123",
        adjudications_out=adjudications,
    )
    assert result == set()
    kinds = [a.kind for a in adjudications]
    assert "ee_extract_repealed_source_paragraphs_parse_failed" in kinds
    failure = next(a for a in adjudications if a.kind == "ee_extract_repealed_source_paragraphs_parse_failed")
    assert failure.detail["ref_amendment"] == "1234567890123"
    assert failure.detail["reason"] == "repealed_source_paragraphs_source_xml_parse_failed"
    assert failure.detail["blocking"] is False


def test_ee_extract_rewritten_source_paragraph_numbers_emits_adjudication_when_xml_parse_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Guard-liveness for ``_ee_extract_rewritten_source_paragraph_numbers``."""
    import xml.etree.ElementTree as _et
    adjudications: list = []
    monkeypatch.setattr(ee_replay_module.ET, "fromstring", lambda data: (_ for _ in ()).throw(_et.ParseError("simulated malformed xml")))
    result = ee_replay_module._ee_extract_rewritten_source_paragraph_numbers(
        b"<oigusakt></oigusakt",
        "Sihtseadus",
        akt_viide="1234567890123",
        adjudications_out=adjudications,
    )
    assert result == set()
    kinds = [a.kind for a in adjudications]
    assert "ee_extract_rewritten_source_paragraphs_parse_failed" in kinds
    failure = next(a for a in adjudications if a.kind == "ee_extract_rewritten_source_paragraphs_parse_failed")
    assert failure.detail["ref_amendment"] == "1234567890123"
    assert failure.detail["reason"] == "rewritten_source_paragraphs_source_xml_parse_failed"
    assert failure.detail["blocking"] is False


def test_ee_extract_act_title_adjudication_none_out_does_not_raise(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When ``adjudications_out`` is None (legacy callers), the helper still
    raises neither on the parse failure nor on the missing list — the
    conservative-empty-return behavior is preserved exactly."""
    import xml.etree.ElementTree as _et
    monkeypatch.setattr(ee_replay_module.ET, "fromstring", lambda data: (_ for _ in ()).throw(_et.ParseError("simulated malformed xml")))
    title = ee_replay_module._ee_extract_act_title(b"<oigusakt></oigusakt")
    assert title == ""


def test_ee_precompose_pending_amendment_text_patches_propagates_act_title_parse_adjudication(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Guard-liveness through the full production path: when the metapass
    title-lookup calls ``_ee_extract_act_title`` and the XML fails to parse,
    the resulting ``ee_extract_act_title_parse_failed`` adjudication must
    propagate to the caller's adjudications tuple (AGENTS.md §1.10).
    """
    import xml.etree.ElementTree as _et
    earlier_xml = (
        '<oigusakt xmlns="muutmismaarus_1_10.02.2010">'
        "<aktinimi><nimi><pealkiri>Varasema seaduse muutmine</pealkiri></nimi></aktinimi>"
        "<sisu><sisuTekst><tavatekst>Varasema seaduse muutmise määrus muudetakse järgmiselt.</tavatekst></sisuTekst></sisu>"
        "</oigusakt>"
    ).encode()
    refs = (_ref("109012025001", "2025-06-18", "2025-09-01"),)
    monkeypatch.setattr(ee_replay_module.ET, "fromstring", lambda data: (_ for _ in ()).throw(_et.ParseError("simulated malformed xml")))
    _, adjudications = _ee_precompose_pending_amendment_text_patches(
        ops=[],
        refs=refs,
        amendment_xml_by_ref={"109012025001": earlier_xml},
    )
    kinds = [a.kind for a in adjudications]
    assert "ee_extract_act_title_parse_failed" in kinds
    failure = next(a for a in adjudications if a.kind == "ee_extract_act_title_parse_failed")
    assert failure.detail["ref_amendment"] == "109012025001"
    assert failure.detail["phase"] == "parse"
    assert failure.detail["blocking"] is False


import xml.etree.ElementTree  # noqa: E402  (used by the force-raise helpers above)
