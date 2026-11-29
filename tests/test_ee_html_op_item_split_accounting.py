"""Accounting of the HTMLKonteiner blocks that the EE item split leaves out.

``split_html_op_items`` returns the numbered op texts together with every
non-empty block that does not start with an item marker. A bold number inside
a quoted payload (``<b>37.</b>``) starts such a block, so part of the payload
is cut from its item; the cut text is returned instead of disappearing.
"""

import xml.etree.ElementTree as ET

import pytest

from lawvm.estonia.fetch import _DEFAULT_RT_DB, open_rt_archive
from lawvm.estonia.peg import (
    EEHtmlDiscardedBlock,
    EEHtmlOpItemSplit,
    parse_html_op_items,
    split_html_op_items,
)

_HTML = (
    "<p>Seaduses tehakse järgmised muudatused:</p>"
    "<p><b>1)</b> punkt 37 sõnastatakse järgmiselt:</p>"
    "<p>«<b>37.</b> Kompensatsioon makstakse välja ühekordse maksena.»;</p>"
    "<p><b>2)</b> paragrahv 6 tunnistatakse kehtetuks.</p>"
)


def test_bold_split_returns_cut_payload_and_preamble_as_discarded_blocks() -> None:
    split = split_html_op_items(_HTML)

    assert split == EEHtmlOpItemSplit(
        items=(
            "1) punkt 37 sõnastatakse järgmiselt: «",
            "2) paragrahv 6 tunnistatakse kehtetuks.",
        ),
        discarded=(
            EEHtmlDiscardedBlock(text="Seaduses tehakse järgmised muudatused:", after_item=None),
            EEHtmlDiscardedBlock(
                text="37. Kompensatsioon makstakse välja ühekordse maksena.»;",
                after_item=0,
            ),
        ),
    )
    assert parse_html_op_items(_HTML) == list(split.items)


def test_plain_paragraph_split_returns_paragraphs_before_the_first_item() -> None:
    html = (
        "<p>Määruses tehakse järgmised muudatused:</p>"
        "<p>1) paragrahvi 2 lõige 1 tunnistatakse kehtetuks;</p>"
        "<p>2) paragrahvi 3 lõige 2 tunnistatakse kehtetuks.</p>"
    )

    split = split_html_op_items(html, allow_plain_paragraph_items=True)

    assert split.items == (
        "1) paragrahvi 2 lõige 1 tunnistatakse kehtetuks;",
        "2) paragrahvi 3 lõige 2 tunnistatakse kehtetuks.",
    )
    assert split.discarded == (
        EEHtmlDiscardedBlock(text="Määruses tehakse järgmised muudatused:", after_item=None),
    )


def test_fully_itemised_block_has_no_discarded_text() -> None:
    split = split_html_op_items(
        "<p><b>1)</b> paragrahv 5 tunnistatakse kehtetuks;</p><p><b>2)</b> paragrahv 6 tunnistatakse kehtetuks.</p>"
    )

    assert len(split.items) == 2
    assert split.discarded == ()


def _archived_html_containers(akt_viide: str) -> list[str]:
    archive = open_rt_archive(_DEFAULT_RT_DB, readonly=True)
    xml = archive.get(f"https://www.riigiteataja.ee/akt/{akt_viide}.xml")
    assert xml, f"archived source missing for {akt_viide}"
    return [
        element.text
        for element in ET.fromstring(xml).iter()
        if element.tag.rsplit("}", 1)[-1] == "HTMLKonteiner" and element.text
    ]


@pytest.mark.skipif(not _DEFAULT_RT_DB.exists(), reason="Riigi Teataja Farchive absent")
@pytest.mark.parametrize(
    ("akt_viide", "after_item", "prefix"),
    [
        # Old-format omnibus act 73017 (Äriseadustiku amendments): a later
        # instruction whose number is bold ("1 .") sits after item 1.
        ("73017", 1, "1 . Paragrahvi 29 lõige 1 muudetakse ja sõnastatakse järgmiselt"),
        # Old-format omnibus act 75662 ("Äriseadustikus tehtavad muudatused"):
        # a "4." numbered instruction before the first bold item.
        ("75662", None, "4. Paragrahvi 12 lõige 3 muudetakse ja sõnastatakse järgmiselt"),
    ],
)
def test_real_operative_blocks_outside_items_are_returned(
    akt_viide: str, after_item: int | None, prefix: str
) -> None:
    discarded = [
        block
        for html in _archived_html_containers(akt_viide)
        for block in split_html_op_items(html).discarded
    ]

    assert [block for block in discarded if block.text.startswith(prefix)] != []
    assert any(block.after_item == after_item for block in discarded if block.text.startswith(prefix))


def test_discarded_block_keeps_its_full_text() -> None:
    long_payload = "37. " + "Pikk lause. " * 60
    split = split_html_op_items(
        f"<p><b>1)</b> punkt 37 sõnastatakse järgmiselt:</p><p>«<b>37.</b> {long_payload[4:]}»</p>"
    )

    (block,) = split.discarded
    assert len(block.text) > 400
    assert block.snippet == block.text[:400]
