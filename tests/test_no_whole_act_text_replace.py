"""Norway quoted text substitution in an unstructured amendment lead.

A lead lowers to one whole-act text patch only when it opens with the citation
of the act it amends, carries exactly one ``«old» erstattes med «new»`` pair,
and names no unit below the act. Acts cited in payload text, or elsewhere in
the lead, are never targets. Every refused lead is a blocking residual that
strict mode refuses.
"""

from pathlib import Path

import pytest

from lawvm.core.semantic_types import StructuralAction
from lawvm.norway.grafter import iter_no_document_change_ops
from lawvm.norway.sources import is_no_farchive_path, load_no_amendment_bytes, resolve_no_source_path
from lawvm.replay_adjudication import CompileAdjudication


def _doc(*children: str, changed: tuple[str, ...] = ()) -> bytes:
    changed_block = ""
    if changed:
        items = "".join(f"<li>{ref}</li>" for ref in changed)
        changed_block = f'<dd class="changesToDocuments"><ul>{items}</ul></dd>'
    body = "".join(children)
    return (
        '<?xml version="1.0" encoding="utf-8"?><html lang="nb"><body>'
        f'{changed_block}<main><section data-name="kapI">{body}</section></main></body></html>'
    ).encode()


def _compile(xml: bytes, source_id: str = "no/lovtid/2020-01-01-1"):
    adjudications: list[CompileAdjudication] = []
    grouped = iter_no_document_change_ops(xml, source_id, adjudications_out=adjudications)
    return grouped, adjudications


def _text_replace_refusals(adjudications: list[CompileAdjudication]) -> list[CompileAdjudication]:
    return [
        item
        for item in adjudications
        if item.kind == "no_parse_unstructured_lead_unmatched" and item.detail.get("payload_family") == "text_replace"
    ]


def test_lead_with_own_act_citation_and_one_pair_is_one_whole_act_patch() -> None:
    xml = _doc(
        '<article class="defaultP">I lov 11. juni 1993 nr. 65 '
        "skal ordet «mønster» erstattes med «en registrert design».</article>"
    )

    grouped, adjudications = _compile(xml)

    assert [(base, [op.action for op in ops]) for base, ops in grouped] == [
        ("no/lov/1993-06-11-65", [StructuralAction.TEXT_PATCH])
    ]
    op = grouped[0][1][0]
    assert op.target.path == ()
    assert op.text_patch is not None
    assert op.text_patch.selector is not None
    assert op.text_patch.selector.match_text == "mønster"
    assert op.text_patch.replacement == "en registrert design"
    assert _text_replace_refusals(adjudications) == []


def test_quoted_substitution_with_a_conflicting_sole_changed_act_is_withheld() -> None:
    xml = _doc(
        '<article class="defaultP">I lov 11. juni 1993 nr. 65 '
        "skal ordet «mønster» erstattes med «en registrert design».</article>",
        changed=("lov/2005-04-29-21",),
    )

    grouped, adjudications = _compile(xml)

    assert grouped == []
    [conflict] = adjudications
    assert conflict.kind == "no_parse_unstructured_lead_act_conflict"
    assert conflict.detail["listed_base_ids"] == ("no/lov/2005-04-29-21",)
    assert conflict.detail["base_id"] == "no/lov/1993-06-11-65"
    assert conflict.detail["strict_disposition"] == "block"


def test_acts_cited_in_payload_are_not_targets() -> None:
    xml = _doc(
        '<article class="legalP">I følgende lover skal «friskolelova» erstattes med «privatskolelova»:</article>'
        '<ul><li><article class="listArticle"><article class="legalP">'
        "lov 4. juli 2003 nr. 84 om frittståande skolar.</article></article></li>"
        '<li><article class="listArticle"><article class="legalP">'
        "lov 12. desember 2003 nr. 108 om kompensasjon av merverdiavgift for kommuner.</article></article></li></ul>",
        changed=("lov/2003-07-04-84", "lov/2003-12-12-108"),
    )

    grouped, adjudications = _compile(xml, "no/lovtid/2022-06-10-39")

    assert [op for _base, ops in grouped for op in ops if op.action is StructuralAction.TEXT_PATCH] == []
    [refusal] = _text_replace_refusals(adjudications)
    assert refusal.blocking is True
    assert refusal.detail["strict_disposition"] == "block"
    assert refusal.detail["refusal"] == "lead_does_not_open_with_act_citation"
    assert "«friskolelova» erstattes med «privatskolelova»" in refusal.detail["source_excerpt"]


@pytest.mark.parametrize(
    ("lead", "refusal"),
    [
        (
            "I lov 11. juni 1993 nr. 65 om konkurranse i ervervsvirksomhet § 3-7 skal ordet "
            "«mønster» erstattes med «en registrert design».",
            "unit_locator_scopes_substitution",
        ),
        (
            "I lov 11. juni 1993 nr. 65 om konkurranse skal «tre månader» erstattes med «90 dagar» "
            "og «eit kalenderår» med «ein stønadsperiode».",
            "not_exactly_one_quoted_pair",
        ),
        (
            "I § 40 nr. 2, som endret ved lov 20. januar 2012 nr. 6, skal «tvunget» erstattes med «tvungent».",
            "lead_does_not_open_with_act_citation",
        ),
        (
            'I lov 29. april 2005 nr. 21 skal «før" erstattes med "etter».',
            "pair_shape_unrecognized",
        ),
    ],
)
def test_refused_substitution_lead_is_a_blocking_residual(lead: str, refusal: str) -> None:
    xml = _doc(f'<article class="defaultP">{lead}</article>', changed=("lov/2005-04-29-21",))

    grouped, adjudications = _compile(xml)

    assert [op for _base, ops in grouped for op in ops if op.action is StructuralAction.TEXT_PATCH] == []
    [row] = _text_replace_refusals(adjudications)
    assert row.detail["refusal"] == refusal
    assert row.blocking is True
    assert row.detail["strict_disposition"] == "block"


def test_quoted_pair_without_erstattes_is_not_a_substitution() -> None:
    xml = _doc(
        '<article class="defaultP">I lov 11. juni 1993 nr. 65 om konkurranse skal «mønster» med «design» '
        "leses i sammenheng.</article>",
        changed=("lov/1993-06-11-65",),
    )

    grouped, adjudications = _compile(xml)

    assert [op for _base, ops in grouped for op in ops] == []
    assert _text_replace_refusals(adjudications) == []
    assert [item.kind for item in adjudications] == ["no_parse_unstructured_lead_unmatched"]


@pytest.mark.parametrize(("scope", "trailing"), [
    ("når Kongen bestemmer ", ""),
    ("", " unntatt i Oslo"),
    ("", " fra 1. januar 2030"),
    ("om konkurranse i ervervsvirksomhet ", ""),
])
def test_unaccounted_substitution_context_cannot_change_an_entire_act(scope: str, trailing: str) -> None:
    lead = f"I lov 11. juni 1993 nr. 65 {scope}skal ordet «før» erstattes med «etter»{trailing}."
    grouped, adjudications = _compile(_doc(f'<article class="defaultP">{lead}</article>'))

    assert grouped == []
    [refusal] = _text_replace_refusals(adjudications)
    assert refusal.blocking
    assert refusal.detail["strict_disposition"] == "block"
    assert refusal.detail["source_excerpt"] == lead
    assert refusal.detail["refusal"] == "unqualified_whole_act_substitution_not_established"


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
def test_real_section_scoped_substitution_is_not_a_whole_act_patch() -> None:
    # Lovtidend 2003-03-14-15: "I lov 11. juni 1993 nr. 65 om konkurranse i
    # ervervsvirksomhet § 3-7 skal ordet «mønster» erstattes med «en registrert
    # design»." The substitution is scoped to § 3-7, not the whole act.
    grouped, adjudications = _compile_real("no/lovtid/2003-03-14-15")

    assert [
        (base, op.op_id) for base, ops in grouped for op in ops if op.action is StructuralAction.TEXT_PATCH
    ] == []
    [refusal] = [
        row
        for row in _text_replace_refusals(adjudications)
        if "§ 3-7 skal ordet «mønster»" in str(row.detail["source_excerpt"])
    ]
    assert refusal.detail["refusal"] == "unit_locator_scopes_substitution"
    assert refusal.blocking is True


@_needs_archive
def test_real_following_act_intro_keeps_its_routing() -> None:
    # Lovtidend 2018-12-20-113: after "I § 19 andre ledd andre punktum erstattes
    # benevnelsen «Statens strålevern» med «Direktoratet»." the next article opens
    # "I lov 2. juli 2004 nr. 64 om ordning med lokaler for injeksjon av narkotika
    # gjøres følgende endringer:" and then "§ 1 første og andre ledd skal lyde:".
    # Those ledd belong to the 2004 act, not to an act cited in any payload.
    grouped, _adjudications = _compile_real("no/lovtid/2018-12-20-113")
    by_base = {base: ops for base, ops in grouped}

    assert not any(op.action is StructuralAction.TEXT_PATCH for ops in by_base.values() for op in ops)
    brukerrom_ops = by_base["no/lov/2004-07-02-64"]
    first_ledd = next(
        op for op in brukerrom_ops if op.target.path == (("section", "1"), ("subsection", "1"))
    )
    assert first_ledd.action is StructuralAction.REPLACE
    assert first_ledd.payload is not None
    payload_text = " ".join(
        text for text in (first_ledd.payload.text, *(child.text for child in first_ledd.payload.children)) if text
    )
    assert payload_text.startswith("Lovens formål er å legge til rette for etablering av ordning med brukerrom")
