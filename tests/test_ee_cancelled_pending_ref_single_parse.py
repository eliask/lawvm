"""Cancelled-pending Estonia refs keep the amendment root they already parsed.

``_ee_filter_cancelled_pending_refs`` used to parse each fetched amendment,
discard that tree, and parse the same bytes again for the title, the target
paragraphs, and the repeal or rewrite walk. The filter decision is unchanged;
each blob is parsed once.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from lawvm.estonia.fetch import AmendmentRef
from lawvm.estonia.replay import _ee_filter_cancelled_pending_refs

_SOURCE_XML = """
<oigusakt xmlns="akt_1_10.06.2010">
  <aktinimi><nimi><pealkiri>Ettevõtlustulu lihtsustatud maksustamise seaduse ja tulumaksuseaduse muutmise ning julgeolekumaksu seaduse kehtetuks tunnistamise seadus</pealkiri></nimi></aktinimi>
  <sisu>
    <paragrahv>
      <paragrahvNr>1</paragrahvNr>
      <paragrahvPealkiri>Ettevõtlustulu lihtsustatud maksustamise seaduse muutmine</paragrahvPealkiri>
      <sisuTekst><tavatekst>Ettevõtlustulu lihtsustatud maksustamise seaduses tehakse järgmised muudatused.</tavatekst></sisuTekst>
    </paragrahv>
  </sisu>
</oigusakt>
""".encode()

_REPEALER_XML = """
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


def _ref(akt_viide: str) -> AmendmentRef:
    return AmendmentRef(aktViide=akt_viide, passed="2025-06-18", joustumine="2026-01-01")


def _count_parses(monkeypatch: pytest.MonkeyPatch) -> list[bytes]:
    parsed: list[bytes] = []
    real_fromstring = ET.fromstring

    def _counting(xml_bytes: bytes) -> ET.Element[str]:
        parsed.append(xml_bytes)
        return real_fromstring(xml_bytes)

    monkeypatch.setattr("lawvm.estonia.replay.ET.fromstring", _counting)
    return parsed


def test_cancelled_pending_ref_filter_parses_each_amendment_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    xml_by_id = {
        "108072025001": _SOURCE_XML,
        "118122025003": _REPEALER_XML,
    }
    monkeypatch.setattr(
        "lawvm.estonia.replay.fetch_rt_xml",
        lambda akt_viide, archive: xml_by_id[akt_viide],
    )
    parsed = _count_parses(monkeypatch)
    adjudications: list[object] = []

    filtered = _ee_filter_cancelled_pending_refs(
        [_ref("108072025001"), _ref("118122025003")],
        target_title="Ettevõtlustulu lihtsustatud maksustamise seadus",
        archive=None,
        adjudications_out=adjudications,  # type: ignore[arg-type]
    )

    assert parsed == [_SOURCE_XML, _REPEALER_XML]
    assert [ref.aktViide for ref in filtered.accepted_items] == ["118122025003"]
    assert [item.item.aktViide for item in filtered.rejected_items] == ["108072025001"]
    assert [getattr(adjudication, "kind", None) for adjudication in adjudications] == [
        "ee_cancelled_pending_amendment_ref_filtered"
    ]


def test_cancelled_pending_ref_filter_does_not_reparse_a_malformed_amendment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    good = _SOURCE_XML
    monkeypatch.setattr(
        "lawvm.estonia.replay.fetch_rt_xml",
        lambda akt_viide, archive: b"<oigusakt>" if akt_viide == "bad" else good,
    )
    parsed = _count_parses(monkeypatch)
    adjudications: list[object] = []

    filtered = _ee_filter_cancelled_pending_refs(
        [_ref("bad"), _ref("good")],
        target_title="Ettevõtlustulu lihtsustatud maksustamise seadus",
        archive=None,
        adjudications_out=adjudications,  # type: ignore[arg-type]
    )

    assert parsed == [b"<oigusakt>", good]
    assert [ref.aktViide for ref in filtered.accepted_items] == ["bad", "good"]
    assert [getattr(adjudication, "kind", None) for adjudication in adjudications] == [
        "ee_cancelled_pending_ref_metadata_parse_failed"
    ]
