"""Norway unstructured leads amend the act the source names for them.

A lead's payload ends where another act's changes open; the opening is the
next lead, never payload. An act opening no lowering reads withholds the leads
that follow it until a readable opening, and a lead whose payload ends at such
an opening is withheld too. A named act that conflicts with the sole listed changed act is withheld.
"""

from pathlib import Path

import pytest

from lawvm.norway.grafter import iter_no_document_change_ops
from lawvm.norway.sources import is_no_farchive_path, load_no_amendment_bytes, resolve_no_source_path
from lawvm.replay_adjudication import CompileAdjudication


def _doc(*children: str, changed: tuple[str, ...] = ()) -> bytes:
    changed_block = ""
    if changed:
        items = "".join(f"<li>{ref}</li>" for ref in changed)
        changed_block = f'<dd class="changesToDocuments"><ul>{items}</ul></dd>'
    return (
        '<?xml version="1.0" encoding="utf-8"?><html lang="nb"><body>'
        f'{changed_block}<main><section data-name="kapI">{"".join(children)}</section></main></body></html>'
    ).encode()


def _compile(xml: bytes, source_id: str = "no/lovtid/2014-06-20-24"):
    adjudications: list[CompileAdjudication] = []
    grouped = iter_no_document_change_ops(xml, source_id, adjudications_out=adjudications)
    return {base: ops for base, ops in grouped}, adjudications


def _payload_text(op) -> str:
    node = op.payload
    parts: list[str] = []

    def walk(current) -> None:
        if current.text:
            parts.append(current.text)
        for child in current.children:
            walk(child)

    if node is not None:
        walk(node)
    return " ".join(parts)


def test_next_act_intro_ends_the_payload_and_routes_the_following_leads() -> None:
    xml = _doc(
        '<article class="legalP">I lov 29. april 2005 nr. 21 om supplerande stønad gjøres følgende endringer:</article>',
        '<article class="defaultP">§ 6 skal lyde:</article>',
        '<article class="legalP">Full supplerande stønad skal setjast ned med inntekt.</article>',
        '<article class="legalP">I lov 19. februar 2010 nr. 5 om statstilskott gjøres følgende endringer:</article>',
        '<article class="defaultP">§ 14 første ledd første punktum skal lyde:</article>',
        '<article class="legalP">For å gi rett til tilskott må pensjonen bestå av grunnpensjon.</article>',
    )

    by_base, _adjudications = _compile(xml)

    [section_six] = by_base["no/lov/2005-04-29-21"]
    assert section_six.target.path == (("section", "6"),)
    assert "statstilskott" not in _payload_text(section_six)
    [section_fourteen] = by_base["no/lov/2010-02-19-5"]
    assert section_fourteen.target.path == (("section", "14"), ("subsection", "1"), ("sentence", "1"))


def test_unread_act_opening_withholds_the_following_leads() -> None:
    xml = _doc(
        '<article class="legalP">I lov 31. mai 1918 nr. 4 om avslutning av avtaler gjøres følgende endringer:</article>',
        '<article class="defaultP">§ 17 oppheves.</article>',
        '<article class="legalP">I lov 4. februar 1960 nr. 1 om boligbyggelag skal det gjerast desse endringane:</article>',
        '<article class="defaultP">§ 61 første ledd skal lyde:</article>',
        '<article class="legalP">Beslutningen om oppløsning skal avviklingsstyret straks anmelde.</article>',
    )

    by_base, adjudications = _compile(xml)

    assert list(by_base) == ["no/lov/1918-05-31-4"]
    withheld = [row for row in adjudications if row.kind == "no_parse_unstructured_lead_routing_withheld"]
    assert [row.detail["source_excerpt"] for row in withheld][:2] == [
        "I lov 4. februar 1960 nr. 1 om boligbyggelag skal det gjerast desse endringane:",
        "§ 61 første ledd skal lyde:",
    ]
    assert all(row.blocking for row in withheld)
    assert all(row.detail["strict_disposition"] == "block" for row in withheld)


def test_payload_ending_at_an_unread_opening_withholds_the_lead() -> None:
    xml = _doc(
        '<article class="legalP">I lov 31. mai 1918 nr. 4 om avslutning av avtaler gjøres følgende endringer:</article>',
        '<article class="defaultP">§ 17 skal lyde:</article>',
        '<article class="legalP">Fuldmagten er magtesløs.</article>',
        '<article class="legalP">I straffeprosessloven gjøres følgende endringer:</article>',
        '<article class="defaultP">§ 210 skal lyde:</article>',
    )

    by_base, adjudications = _compile(xml)

    assert by_base == {}
    [boundary] = [row for row in adjudications if row.kind == "no_parse_unstructured_span_boundary_unresolved"]
    assert boundary.detail["source_excerpt"] == "§ 17 skal lyde:"
    assert boundary.detail["boundary_excerpt"] == "I straffeprosessloven gjøres følgende endringer:"
    assert boundary.blocking is True
    assert "no_parse_unstructured_lead_routing_withheld" in {row.kind for row in adjudications}


def test_named_act_intro_conflict_with_changed_documents_withholds_following_leads() -> None:
    xml = _doc(
        '<article class="defaultP">§ 3 skal lyde:</article>',
        '<article class="legalP">Første lov.</article>',
        '<article class="defaultP">5. I lov 22. mai 1981 nr. 25 om rettergangsmåten i straffesaker gjøres følgende endringer:</article>',
        '<article class="defaultP">§ 40 skal lyde:</article>',
        '<article class="legalP">Andre lov.</article>',
        changed=("lov/2005-05-20-28",),
    )

    by_base, adjudications = _compile(xml, "no/lovtid/2008-03-07-4")

    assert list(by_base) == ["no/lov/2005-05-20-28"]
    assert [op.target.path for op in by_base["no/lov/2005-05-20-28"]] == [(("section", "3"),)]
    [finding] = [
        row for row in adjudications
        if row.kind == "no_parse_unstructured_lead_act_conflict" and row.detail["source_excerpt"] == "§ 40 skal lyde:"
    ]
    assert finding.blocking
    assert finding.detail["strict_disposition"] == "block"
    assert finding.detail["base_id"] == "no/lov/1981-05-22-25"
    assert finding.detail["listed_base_ids"] == ("no/lov/2005-05-20-28",)
    assert finding.detail["opening_excerpt"].startswith("5. I lov 22. mai 1981 nr. 25")


def _no_archive() -> Path | None:
    candidate = resolve_no_source_path()
    return candidate if candidate.exists() and is_no_farchive_path(candidate) else None


_ARCHIVE = _no_archive()
_needs_archive = pytest.mark.skipif(_ARCHIVE is None, reason="norway.farchive not available")


def _compile_real(source_id: str):
    assert _ARCHIVE is not None
    xml = load_no_amendment_bytes(source_id, _ARCHIVE)
    assert xml is not None
    return _compile(xml, source_id)


@_needs_archive
def test_real_section_fourteen_amends_the_act_its_intro_names() -> None:
    # Lovtidend 2014-06-20-24: "I lov 19. februar 2010 nr. 5 om statstilskott …
    # gjøres følgende endringer:" then "§ 14 første ledd første og andre
    # punktum skal lyde:". The intro used to be swallowed into § 6's payload.
    by_base, _adjudications = _compile_real("no/lovtid/2014-06-20-24")

    fourteen = [op for op in by_base["no/lov/2010-02-19-5"] if op.target.path[0] == ("section", "14")]
    assert [op.target.path for op in fourteen] == [
        (("section", "14"), ("subsection", "1"), ("sentence", "1")),
        (("section", "14"), ("subsection", "1"), ("sentence", "2")),
    ]
    assert _payload_text(fourteen[0]).startswith("For å gi rett til tilskott må pensjonen bestå av grunnpensjon")
    assert "skal erstattes" not in _payload_text(fourteen[1])
    assert not any(op.target.path[0] == ("section", "14") for op in by_base.get("no/lov/2005-04-29-21", []))
    [section_six] = [op for op in by_base["no/lov/2005-04-29-21"] if op.target.path == (("section", "6"),)]
    assert "statstilskott" not in _payload_text(section_six)


@_needs_archive
def test_real_nynorsk_opening_withholds_its_leads() -> None:
    # Lovtidend 2003-09-05-92: "I lov 4. februar 1960 nr. 1 om boligbyggelag skal
    # det gjerast desse endringane:" then "§ 61 første ledd skal lyde:".
    by_base, adjudications = _compile_real("no/lovtid/2003-09-05-92")

    assert not any(op.target.path[0] == ("section", "61") for op in by_base.get("no/lov/1918-05-31-4", []))
    assert "§ 61 første ledd skal lyde:" in {
        row.detail["source_excerpt"]
        for row in adjudications
        if row.kind == "no_parse_unstructured_lead_routing_withheld"
    }


@_needs_archive
def test_real_intro_conflicting_with_changed_documents_stays_unresolved() -> None:
    # Lovtidend 2008-03-07-4 lists only the 2005 Straffelov as changed.
    # The separate introduction names the 1981 Straffeprosesslov before § 40.
    by_base, adjudications = _compile_real("no/lovtid/2008-03-07-4")

    [finding] = [
        row for row in adjudications
        if row.kind == "no_parse_unstructured_lead_act_conflict"
        and row.detail["source_excerpt"] == "§ 40 annet ledd nytt tredje punktum skal lyde:"
    ]
    assert finding.detail["listed_base_ids"] == ("no/lov/2005-05-20-28",)
    assert finding.detail["base_id"] == "no/lov/1981-05-22-25"
    assert finding.detail["opening_excerpt"].startswith("5. I lov 22. mai 1981 nr. 25")
    assert all(
        op.target.path[0] != ("section", "40")
        for base in ("no/lov/2005-05-20-28", "no/lov/1981-05-22-25")
        for op in by_base.get(base, ())
    )
