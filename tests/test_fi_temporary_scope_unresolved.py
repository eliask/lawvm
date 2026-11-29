"""A temporariness mention with no readable target is a blocking residual, not a whole-amendment tag.

``väliaikaisesti`` makes the whole amendment temporary only when it modifies
every operative verb: ``muutetaan väliaikaisesti …`` for each verb, or a single
verb clause closed by ``… väliaikaisesti seuraavasti:`` / ``näin kuuluvaksi:``.
Otherwise a mention that yields no section or chapter target (a back-reference
``sellaisena kuin se on väliaikaisesti muutettuna``, a cited title
``… väliaikaisesta muuttamisesta annettu laki``) tags nothing and emits
``TIME.TEMPORARY_SCOPE_UNRESOLVED``.
"""

import pytest
from lxml import etree

from lawvm.core.compile_result import (
    StrictProfile,
    compute_verdict_from_registry,
    strict_fail_reasons_from_finding_ledger,
)
from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.finland.acquisition import build_amendment_acquisition_result
from lawvm.finland.frontend_compile import (
    TEMPORARY_SCOPE_UNRESOLVED_FINDING_KIND,
    normalize_and_compile_ops,
)
from lawvm.finland.ops import temporary_signal_for_op
from lawvm.finland.statute import ReplayState

_AKN_NS = "http://docs.oasis-open.org/legaldocml/ns/akn/3.0"
_MASTER = ReplayState(
    ir=IRNode(
        kind=IRNodeKind.BODY,
        children=tuple(IRNode(kind=IRNodeKind.SECTION, label=str(i)) for i in range(1, 200)),
    )
)


def _amendment_tree(johto: str, sections: tuple[str, ...]) -> etree._Element:
    body = "".join(
        f'<section eId="sec_{label}"><num>{label} §</num><subsection><content>'
        f"<p>Uusi teksti {label}.</p></content></subsection></section>"
        for label in sections
    )
    return etree.fromstring(
        (
            f'<akomaNtoso xmlns="{_AKN_NS}"><act><preamble><formula name="enactingClause">'
            f"<p>{johto}</p></formula></preamble><body>{body}</body></act></akomaNtoso>"
        ).encode()
    )


def _compile(johto: str, tree: etree._Element, amendment_id: str = "2001/9", parent_id: str = "2000/1"):
    result = normalize_and_compile_ops(johto, tree, _MASTER, amendment_id, "", False, parent_id=parent_id)
    temporary = {
        op.target_selector.relative_path[0].label: bool(temporary_signal_for_op(op))
        for op in result.output
    }
    unresolved = [f for f in result.findings() if f.kind == TEMPORARY_SCOPE_UNRESOLVED_FINDING_KIND]
    return result, temporary, unresolved


def _strict_barrier_codes(findings) -> tuple[str, ...]:
    profile = StrictProfile(name="temporary_scope_strict")
    reasons = strict_fail_reasons_from_finding_ledger(
        profile, compiled_ops=[], canonical_ops=[], failures=[], findings=list(findings)
    )
    return compute_verdict_from_registry(profile, reasons).barrier_codes


def test_back_reference_adverb_tags_nothing_and_blocks() -> None:
    johto = (
        "muutetaan testilain (1/2000) 5 ja 6 §, sellaisina kuin ne ovat väliaikaisesti "
        "muutettuina laissa 2/2000, seuraavasti:"
    )
    result, temporary, unresolved = _compile(johto, _amendment_tree(johto, ("5", "6")))

    assert temporary == {"5": False, "6": False}
    [finding] = unresolved
    assert finding.role == "obligation"
    assert finding.blocking is True
    assert "väliaikaisesti muutettuina" in str(finding.detail["johto_excerpt"])
    assert len(str(finding.detail["johto_excerpt"])) <= 400
    assert result.has_blocking
    assert TEMPORARY_SCOPE_UNRESOLVED_FINDING_KIND in _strict_barrier_codes(result.findings())


def test_cited_temporary_title_without_the_adverb_tags_nothing_and_blocks() -> None:
    johto = (
        "muutetaan testilain 5 §:n väliaikaisesta muuttamisesta annetun lain (2/2000) "
        "5 § seuraavasti:"
    )
    result, temporary, unresolved = _compile(johto, _amendment_tree(johto, ("5",)), parent_id="2000/2")

    assert temporary == {"5": False}
    assert len(unresolved) == 1
    assert "väliaikaisesta muuttamisesta" in str(unresolved[0].detail["johto_excerpt"])
    assert result.has_blocking


def test_postposed_adverb_in_a_multi_verb_johtolause_does_not_widen_to_every_verb() -> None:
    johto = (
        "kumotaan testilain (1/2000) 9 §:n 4 momentti, muutetaan 2 luvun 3 § väliaikaisesti, "
        "5 luvun 8 §:n 1 momentti seuraavasti:"
    )
    _result, temporary, unresolved = _compile(johto, _amendment_tree(johto, ("3", "8")))

    assert not any(temporary.values())
    assert len(unresolved) == 1


@pytest.mark.parametrize(
    "johto",
    (
        "muutetaan väliaikaisesti testilain (1/2000) 5 § ja 6 § seuraavasti:",
        "muutetaan väliaikaisesti testilain (1/2000) 5 § ja muutetaan väliaikaisesti testilain 6 § seuraavasti:",
        "muutetaan testilain (1/2000) 5 ja 6 § väliaikaisesti näin kuuluvaksi:",
    ),
)
def test_adverb_modifying_every_verb_keeps_the_whole_amendment_temporary(johto: str) -> None:
    result, temporary, unresolved = _compile(johto, _amendment_tree(johto, ("5", "6")))

    assert temporary == {"5": True, "6": True}
    assert unresolved == []
    assert not any(f.kind == TEMPORARY_SCOPE_UNRESOLVED_FINDING_KIND for f in result.findings())


def test_unread_occurrence_beside_a_read_one_is_recorded_not_widened() -> None:
    """The second adverb names 6 §, so the scope stays {6}; the first one names no label.

    ``muutetaan väliaikaisesti testilain 5 §`` would be temporary if the adverb
    were read from the grammar. Here it is not read, so 5 § stays untagged
    and the mention is a blocking residual instead of a silent omission.
    """
    johto = (
        "muutetaan väliaikaisesti testilain (1/2000) 5 § ja lisätään lakiin "
        "väliaikaisesti uusi 6 § seuraavasti:"
    )
    _result, temporary, unresolved = _compile(johto, _amendment_tree(johto, ("5", "6")))

    assert temporary == {"5": False, "6": True}
    assert len(unresolved) == 1
    assert "testilain (1/2000) 5 §" in str(unresolved[0].detail["johto_excerpt"])


def test_resolved_occurrence_keeps_its_scope_and_the_unread_one_blocks() -> None:
    johto = (
        "muutetaan testilain (1/2000) 5 §, sellaisena kuin se on väliaikaisesti muutettuna "
        "laissa 2/2000, ja lisätään lakiin väliaikaisesti uusi 6 § seuraavasti:"
    )
    _result, temporary, unresolved = _compile(johto, _amendment_tree(johto, ("5", "6")))

    assert temporary == {"5": False, "6": True}
    assert len(unresolved) == 1
    assert "muutettuna" in str(unresolved[0].detail["johto_excerpt"])


@pytest.fixture(scope="module")
def corpus_store():
    from lawvm.corpus_store import get_corpus_store

    try:
        store = get_corpus_store(readonly=True)
    except Exception as exc:  # archive absence is reported as a skip, never a pass
        pytest.skip(f"Finlex archive unavailable: {exc}")
    yield store
    store.close()


def _compile_real(store, amendment_id: str, parent_id: str):
    xml = store.read_source(amendment_id)
    assert xml is not None
    tree = parse_corpus_xml(xml)
    acquisition = build_amendment_acquisition_result(
        xml_bytes=xml,
        muutos_tree=tree,
        parent_id=parent_id,
        amendment_id=amendment_id,
        source_title="",
        parent_title="",
    )
    return _compile(acquisition.decision.chosen_normalized_text, tree, amendment_id, parent_id)


def test_real_permanent_amendment_with_back_reference_is_not_temporary(corpus_store) -> None:
    """1992/378 amends 1988/1240 permanently; its own commencement has no end date.

    Johtolause: ``kumotaan … tulo- ja varallisuusverolain (1240/88) 59 §:n 1 momentti,
    sellaisena kuin se on väliaikaisesti muutettuna 5 päivänä joulukuuta 1991
    annetulla lailla (1394/91), muutetaan 59 §:n 1 momentti, 120 §:n 15 kohta ja
    163 §:n …``. The adverb describes the earlier act, so no operation is temporary.
    """
    _result, temporary, unresolved = _compile_real(corpus_store, "1992/378", "1988/1240")

    assert {"59", "120", "163"} <= set(temporary)
    assert not any(temporary.values())
    assert len(unresolved) == 1


def test_real_decree_with_back_reference_is_not_temporary(corpus_store) -> None:
    """1988/1152: ``kumotaan … oppisopimusasetuksen (563/67) 5§ ja lisätään 8§:ään,
    sellaisena kuin se on väliaikaisesti muutettuna … (648/83), uusi 2 a kohta ja
    asetukseen uusi 19 a§``; it enters into force 1.1.1989 with no end date."""
    _result, temporary, unresolved = _compile_real(corpus_store, "1988/1152", "1967/563")

    assert {"5", "8", "19a"} <= set(temporary)
    assert not any(temporary.values())
    assert len(unresolved) == 1


def test_real_whole_temporary_amendment_stays_temporary(corpus_store) -> None:
    """2021/411: ``muutetaan väliaikaisesti vaalilain (714/1998) 9 §:n 1 momentti ja
    46 §:n 2 momentti``: the adverb follows the only verb."""
    _result, temporary, unresolved = _compile_real(corpus_store, "2021/411", "1998/714")

    assert temporary == {"9": True, "46": True}
    assert unresolved == []


def test_real_postposed_single_verb_amendment_stays_temporary(corpus_store) -> None:
    """1944/258: ``muutetaan Suomen hallitusmuodon 54 § väliaikaisesti näin kuuluvaksi:``."""
    _result, temporary, unresolved = _compile_real(corpus_store, "1944/258", "1919/94")

    assert temporary == {"54": True}
    assert unresolved == []


def test_labels_lexed_from_a_postposed_adverb_do_not_widen_the_next_target() -> None:
    """``18 § väliaikaisesti, 29 §``: the label after the adverb is the next, permanent target."""
    johto = (
        "muutetaan testilain (1/2000) 8 §:n 1 kohta, 18 §:n 4 kohta väliaikaisesti, "
        "29 § ja 47 §:n 1 momentti seuraavasti:"
    )
    _result, temporary, unresolved = _compile(johto, _amendment_tree(johto, ("8", "18", "29", "47")))

    assert not any(temporary.values())
    assert len(unresolved) == 1


def test_labels_after_a_statute_name_are_not_a_label_list() -> None:
    """``väliaikaisesti … lain (797/92) 1 ja 2 §, 8 §:n 1 momentti``: only ``2`` would lex."""
    johto = (
        "muutetaan väliaikaisesti lasten kotihoidon tuesta annetun lain (797/92) 1 ja 2 §, "
        "8 §:n 1 momentti seuraavasti:"
    )
    _result, temporary, unresolved = _compile(johto, _amendment_tree(johto, ("1", "2", "8")), parent_id="1992/797")

    assert not any(temporary.values())
    assert len(unresolved) == 1


def test_label_list_that_continues_past_its_section_sign_is_recorded() -> None:
    """``väliaikaisesti 14 §, 20 §:n 1 momentti``: 14 stays temporary, the rest is a residual."""
    johto = "muutetaan väliaikaisesti 14 §, 20 §:n 1 momentti ja 25 § seuraavasti:"
    _result, temporary, unresolved = _compile(johto, _amendment_tree(johto, ("14", "20", "25")))

    assert temporary["14"] is True
    assert temporary["25"] is False
    assert len(unresolved) == 1


def test_chapter_read_after_the_next_adverb_does_not_resolve_this_one() -> None:
    johto = (
        "muutetaan väliaikaisesti testiasetuksen (128/2006) 7 luvun otsikko, ja lisätään "
        "asetukseen väliaikaisesti uusi 7 a luku seuraavasti:"
    )
    from lawvm.finland.frontend_compile import _extract_temporary_targets_from_johtolause

    scopes = _extract_temporary_targets_from_johtolause(johto)

    assert scopes is not None
    assert scopes.chapters == frozenset({"7a"})
    assert len(scopes.unresolved) == 1


def test_real_postposed_adverb_does_not_tag_the_following_section(corpus_store) -> None:
    """1977/1001: ``… 18 §:n 4 kohta väliaikaisesti, 29 §, 47 §:n 1 momentti …``.

    The adverb follows 18 §; the old reading tagged 29 § temporary instead.
    """
    _result, temporary, unresolved = _compile_real(corpus_store, "1977/1001", "1968/360")

    assert "29" in temporary
    assert temporary["29"] is False
    assert len(unresolved) >= 1
