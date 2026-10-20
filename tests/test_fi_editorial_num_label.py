"""Structural address labels must not absorb Finlex corrigendum notes.

The operative-text filter already drops ``Merkitty kohta oikaistu`` from
paragraphs. ``<num>`` still concatenates that note into the address label.
These tests expose that leak. They do not rewrite the label.
"""

from pathlib import Path

import lxml.etree as etree
import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.finland.editorial_num_label import (
    EDITORIAL_NUM_LABEL_CODE,
    editorial_num_label_findings,
    label_contains_editorial_num_prose,
)
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.xml_ir import fi_xml_to_ir_node

_AKN = "http://docs.oasis-open.org/legaldocml/ns/akn/3.0"


def _section(num_inner: str) -> etree._Element:
    """Return the body element, the same node ``XMLStatute`` parses."""

    xml = f"""<akomaNtoso xmlns="{_AKN}"><act><body>
      <section eId="sec_10">{num_inner}
        <content><p>Operatiivinen teksti.</p></content>
      </section>
    </body></act></akomaNtoso>"""
    root = etree.fromstring(xml.encode())
    body = root.find(".//{*}body")
    assert body is not None
    return body


def test_editorial_note_inside_num_is_not_a_structural_label() -> None:
    """The census witness: section 10b plus the 1991 corrigendum note."""

    tree = fi_xml_to_ir_node(
        _section(
            "<num>10 b §<authorialNote><p>Merkitty kohta oikaistu (v. 1991), "
            "alkuperäinen sanamuoto kuului: 10 a</p></authorialNote></num>"
        ),
        _fi_label_postprocessor,
    )
    findings = editorial_num_label_findings("1990/1347", "fin", tree)
    assert len(findings) == 1
    finding = findings[0]
    assert finding.code == EDITORIAL_NUM_LABEL_CODE
    assert finding.kind == "section"
    assert "merkittykohtaoikaistu" in finding.label.casefold()
    assert "10b" in finding.label
    assert finding.work_id == "1990/1347"
    assert finding.label[:400] in finding.detail()


def test_plain_lettered_section_numbers_are_not_editorial() -> None:
    for num in ("10 b §", "10 a §", "124 a §"):
        tree = fi_xml_to_ir_node(_section(f"<num>{num}</num>"), _fi_label_postprocessor)
        assert editorial_num_label_findings("1990/1", "fin", tree) == ()


def test_note_in_paragraph_does_not_contaminate_the_section_label() -> None:
    rooted = etree.fromstring(
        f"""<section xmlns="{_AKN}"><num>10 b §</num><content>
          <p>Teksti.<authorialNote><p>Merkitty kohta oikaistu (v. 1991).</p></authorialNote></p>
        </content></section>""".encode()
    )
    tree = fi_xml_to_ir_node(rooted, _fi_label_postprocessor)
    assert editorial_num_label_findings("1990/1", "fin", tree) == ()
    assert not label_contains_editorial_num_prose("10b")


def _finlex_archive() -> Path:
    return resolve_farchive_path("finlex.farchive")[0]


@pytest.mark.skipif(
    not _finlex_archive().exists(),
    reason="data/finlex.farchive not present; skipping real FI editorial-label witness",
)
def test_finlex_1990_1347_section_label_is_flagged() -> None:
    """Corpus witness from the canonical address census, not a guessed label."""

    from farchive import Farchive

    from lawvm.finland.xml_statute import XMLStatute

    locator = "finlex://sd/1990/1347/fin/main.xml"
    archive = Farchive(str(_finlex_archive()), readonly=True)
    try:
        raw = archive.get(locator)
    finally:
        archive.close()
    assert isinstance(raw, (bytes, bytearray))
    statute = XMLStatute(bytes(raw))
    findings = editorial_num_label_findings("1990/1347", "fin", statute.ir)
    assert findings
    assert any("merkittykohtaoikaistu" in finding.label.casefold() for finding in findings)
