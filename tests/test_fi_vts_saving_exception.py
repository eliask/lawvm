"""A voimaantulosäännös repeal whose saving or exception qualifier is not parsed is withheld.

Repealing the listed units while a saving is unread would repeal the saved
units too (over-repeal). The parser reads two exception shapes: ``jää …
lukuun ottamatta voimaan`` (retain-except, its excluded units are repealed)
and a cut fragment that carries the exception (withheld as an unresolved
complement). Any other qualifier in a governing sentence (``lukuun
ottamatta``, ``kuitenkin siten, että``, ``jää voimaan``, ``kumoaminen tulee
voimaan`` …), or a following sentence that keeps a named provision in force,
withholds every target of that clause and records a blocking residual.
"""

import pytest

from lawvm.core.semantic_types import StructuralAction
from lawvm.finland.vts import (
    VTS_SAVING_EXCEPTION_UNPARSED_RULE_ID,
    extract_voimaantulo_repeals_partition,
    extract_vts_repeals_fallback,
)

_AKN_NS = "http://docs.oasis-open.org/legaldocml/ns/akn/3.0"


def _vts_xml(text: str) -> bytes:
    return (
        f'<act xmlns="{_AKN_NS}"><body><section eId="sec_2"><num>2 §</num>'
        f"<subsection><content><p>{text}</p></content></subsection>"
        "</section></body></act>"
    ).encode()


def _precompile_targets(xml: bytes, parent_id: str, parent_title: str = "") -> set[str]:
    """Target labels (``kind:label`` of the last path segment) the precompile VTS receiver repeals."""
    ops = extract_vts_repeals_fallback("säädetään seuraavasti:", xml, parent_id, parent_title, None)
    assert ops is not None
    found: set[str] = set()
    for op in ops:
        assert op.lo is not None
        assert op.lo.action is StructuralAction.REPEAL
        kind, label = op.lo.target.path[-1]
        found.add(f"{kind}:{label}")
    return found


_UNPARSED_SAVING_SHAPES = (
    # exception after a ``sellaisena kuin`` cut
    "Tällä lailla kumotaan lain (925/1979) 5–10 §, sellaisina kuin ne ovat laissa (456/2005), "
    "lukuun ottamatta 7 §:ää.",
    # exception before the citation
    "Tällä lailla kumotaan, 7 §:ää lukuun ottamatta, lain (925/1979) 5–10 §.",
    # exception after an item boundary
    "Tällä lailla kumotaan lain (925/1979) 5–10 §; 7 §:ää lukuun ottamatta.",
    # one-word spelling
    "Tällä lailla kumotaan lain (925/1979) 5–10 §, sellaisina kuin ne ovat laissa (456/2005), "
    "lukuunottamatta 7 §:ää.",
    # saving in the following sentence
    "Tällä lailla kumotaan lain (925/1979) 5–10 §. Sen 7 § jää kuitenkin voimaan.",
    # deferred repeal of some units
    "Tällä lailla kumotaan laki (925/1979) kuitenkin niin, että sen 7 §:n kumoaminen tulee "
    "voimaan 1 päivänä tammikuuta 2025.",
)


@pytest.mark.parametrize("text", _UNPARSED_SAVING_SHAPES)
def test_unparsed_saving_exception_withholds_the_repeal(text: str) -> None:
    xml = _vts_xml(text)

    assert _precompile_targets(xml, "1979/925") == set()

    partition = extract_voimaantulo_repeals_partition(xml, "1979/925")
    assert list(partition.accepted()) == []
    assert partition.skipped_targets == ()
    [diagnostic] = partition.source_diagnostics
    assert diagnostic.rule_id == VTS_SAVING_EXCEPTION_UNPARSED_RULE_ID
    assert diagnostic.reason_code == "saving_exception_unparsed"
    assert diagnostic.blocking is True
    assert diagnostic.strict_disposition == "block"
    assert "(925/1979)" in diagnostic.source_excerpt
    assert len(diagnostic.source_excerpt) <= 400
    assert partition.residuals


def test_unparsed_exception_beside_a_parsed_retain_except_withholds_the_clause() -> None:
    """A second, unread exception in the same sentence withholds the parsed one too."""
    xml = _vts_xml(
        "Lain (925/1979) 2 luku jää 7 §:ää lukuun ottamatta voimaan, "
        "ja kumotaan sen 9 § lukuun ottamatta 2 momenttia."
    )

    assert _precompile_targets(xml, "1979/925") == set()
    partition = extract_voimaantulo_repeals_partition(xml, "1979/925")
    assert [d.reason_code for d in partition.source_diagnostics] == ["saving_exception_unparsed"]


def test_parsed_retain_except_still_repeals_the_excluded_units() -> None:
    xml = _vts_xml("Haastemiesasetus (506/1986) jää sen 2 ja 3 §:ää lukuun ottamatta voimaan.")

    assert _precompile_targets(xml, "1986/506", "Haastemiesasetus") == {"section:2", "section:3"}
    partition = extract_voimaantulo_repeals_partition(xml, "1986/506", parent_title="Haastemiesasetus")
    assert partition.source_diagnostics == ()


def test_exception_in_another_sentence_does_not_withhold_the_repeal() -> None:
    """``lukuun ottamatta`` outside the governing sentence belongs to other content."""
    xml = _vts_xml(
        "Tämä asetus tulee voimaan 1.1.2006 ja sitä sovelletaan koko maassa Ahvenanmaata "
        "lukuun ottamatta. Tällä asetuksella kumotaan lain (925/1979) 5 §."
    )

    assert _precompile_targets(xml, "1979/925") == {"section:5"}
    partition = extract_voimaantulo_repeals_partition(xml, "1979/925")
    assert partition.source_diagnostics == ()


def test_exception_without_a_lowerable_target_stays_an_unaccounted_clause() -> None:
    """A whole-law repeal yields no target, so there is nothing to withhold."""
    xml = _vts_xml(
        "Tällä lailla kumotaan lain (925/1979), sellaisena kuin se on laissa (456/2005), "
        "lukuun ottamatta 7 §:ää."
    )

    partition = extract_voimaantulo_repeals_partition(xml, "1979/925")
    assert list(partition.accepted()) == []
    assert [d.reason_code for d in partition.source_diagnostics] == [
        "operative_repeal_clause_unaccounted"
    ]


@pytest.fixture(scope="module")
def corpus_store():
    from lawvm.corpus_store import get_corpus_store

    try:
        store = get_corpus_store(readonly=True)
    except Exception as exc:  # archive absence is reported as a skip, never a pass
        pytest.skip(f"Finlex archive unavailable: {exc}")
    yield store
    store.close()


def test_real_enactment_unrelated_exception_keeps_the_repeal(corpus_store) -> None:
    """2004/679 §: a numbered transitional section mentions ``lukuun ottamatta`` elsewhere.

    Its item 38 reads ``Tällä lailla kumotaan 9 päivänä joulukuuta 1966 annetun
    valtion eläkeasetuksen (611/1966) 1 §, sellaisena kuin se on asetuksessa
    987/1971.`` The repeal of 1966/611 1 § has no exception and still lowers.
    """
    xml = corpus_store.read_source("2004/679")
    assert xml is not None

    assert _precompile_targets(xml, "1966/611") == {"section:1"}
    partition = extract_voimaantulo_repeals_partition(xml, "1966/611")
    assert not any(d.reason_code == "saving_exception_unparsed" for d in partition.source_diagnostics)


def test_real_enactment_chapter_repeal_with_exception_stays_withheld(corpus_store) -> None:
    """1982/710: ``… annetun lain (270/66) 1, 2, 3 ja 5 luku lain 21 §:ää lukuun ottamatta``.

    The chapters cannot be repealed without the unread saving of 21 §, so no
    repeal of 1966/270 is lowered.
    """
    xml = corpus_store.read_source("1982/710")
    assert xml is not None

    assert _precompile_targets(xml, "1966/270") == set()
    partition = extract_voimaantulo_repeals_partition(xml, "1966/270")
    assert list(partition.accepted()) == []
    assert partition.source_diagnostics


def test_real_enactment_one_word_exception_withholds_the_saved_units(corpus_store) -> None:
    """1987/493 51 §: ``kumotaan … asetus (339/71) … lukuunottamatta 1§:n 3 momenttia, 21§:n 4 mo…``.

    The excepted units stay in force; the old reading repealed exactly them.
    This is a whole-law repeal with excluded units, so it is withheld as the
    unresolved complement.
    """
    xml = corpus_store.read_source("1987/493")
    assert xml is not None

    assert _precompile_targets(xml, "1971/339") == set()
    partition = extract_voimaantulo_repeals_partition(xml, "1971/339")
    assert "whole_law_repeal_complement_unresolved" in {
        d.reason_code for d in partition.source_diagnostics
    }


def test_real_enactment_kept_section_is_not_repealed(corpus_store) -> None:
    """1990/53: ``… asetus (299/25) …, kuitenkin siten, että asetuksen 24§ jää toistaiseksi voimaan``."""
    xml = corpus_store.read_source("1990/53")
    assert xml is not None

    assert _precompile_targets(xml, "1925/299") == set()


def test_real_enactment_deferred_repeal_years_are_not_targets(corpus_store) -> None:
    """2021/1029: ``… (518/2014) kuitenkin niin, että sen 9 §:n kumoaminen tulee voimaan 1 päivänä heinäkuuta 2023 …``."""
    xml = corpus_store.read_source("2021/1029")
    assert xml is not None

    assert _precompile_targets(xml, "2014/518") == set()


def test_real_enactment_retained_decisions_do_not_withhold_the_repeal(corpus_store) -> None:
    """2021/1243: ``1 § Tällä lailla kumotaan ilmailulain (1194/2009) 68 ja 69 §.``

    Its 2 § keeps decisions issued under the old provisions in force; that
    names no provision of the parent, so 68 and 69 § are still repealed.
    """
    xml = corpus_store.read_source("2021/1243")
    assert xml is not None

    assert _precompile_targets(xml, "2009/1194") == {"section:68", "section:69"}
