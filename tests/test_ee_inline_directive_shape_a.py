"""Estonian item directives in a regulation without a numbered section."""
from pathlib import Path

import pytest

from lawvm.core.tree_ops import resolve_required
from lawvm.estonia.fetch import _DEFAULT_RT_DB, open_rt_archive
from lawvm.estonia.grafter import parse_ee_amendment_ops
from lawvm.core.semantic_types import StructuralAction
from lawvm.estonia.replay import replay_ee_to_pit
from lawvm.replay_adjudication import CompileAdjudication


def _inline_directive_xml(*, target_title: str = "Test Target Määrus") -> bytes:
    """Build a minimal EE muutmismaärus amendment whose directive lives in
    a ``<sisuTekst>`` block directly under ``<sisu>``, no ``<paragrahv>``
    wrapper. Carries a ``täiendatakse punktiga 12 järgmises sõnastuses:``
    directive."""
    return (
        '<oigusakt xmlns="muutmismaarus_1_10.02.2010" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        "<metaandmed><globaalID>EE_INLINE_TEST</globaalID>"
        "<dokumentLiik>muutmismaarus</dokumentLiik></metaandmed>"
        "<aktinimi><nimi><pealkiri>Test amendment</pealkiri></nimi></aktinimi>"
        "<sisu>"
        "<preambul><tavatekst>Määrus kehtestatakse seaduse § 1 alusel."
        "</tavatekst></preambul>"
        '<sisuTekst><tavatekst>'
        f"Test Target Ministri määrust nr 1 „{target_title}” täiendatakse"
        " punktiga 12 järgmises sõnastuses:"
        '«12) meede 3.1 „Ühistegevused” tegevus „Ühisinvesteeringud”.»'
        "</tavatekst></sisuTekst>"
        "</sisu>"
        "</oigusakt>"
    ).encode()


def test_inline_item_without_the_cited_original_retains_the_directive() -> None:
    (op,) = parse_ee_amendment_ops(
        _inline_directive_xml(),
        source_id="ee/test-inline-directive",
        target_title="Test Target Määrus",
    )
    assert (op.action, op.target.path, op.witness_rule_id) == (
        StructuralAction.META, (), "ee_target_section_missing",
    )
    assert 'punktiga 12' in op.raw_text
    assert '„Ühisinvesteeringud”' in op.raw_text


def test_inline_directive_handler_not_fires_for_empty_sisu() -> None:
    """Negative: an amendment with empty ``<sisu>`` should NOT trigger
    the inline-directive handler — the old-format options should
    continue to handle or reject it without interference."""
    xml = (
        b'<oigusakt xmlns="muutmismaarus_1_10.02.2010">'
        b"<metaandmed><globaalID>EMPTY</globaalID></metaandmed>"
        b"<aktinimi><nimi><pealkiri>Empty</pealkiri></nimi></aktinimi>"
        b"<sisu></sisu></oigusakt>"
    )
    adj: list[CompileAdjudication] = []
    ops = parse_ee_amendment_ops(
        xml,
        source_id="ee/empty-test",
        target_title="Test Target Määrus",
        adjudications_out=adj,
    )
    # Handler must not have produced any ops for empty sisu.
    assert ops == [], (
        f"Expected no ops from empty sisu; got {len(ops)} ops"
    )


@pytest.mark.parametrize(("act", "title", "section", "subsection", "old", "expected", "effective"), [
    ("109112010001", "Perioodi 2007–2013 struktuuritoetuse väljamaksmise tingimused ja kord",
     "3", "1", "Eesti kroon", "euro", "2011-01-01"),
    ("109112010001", "Töö- ja puhkeaja seadus", "19", "3", "Eesti krooni", "Eesti krooni", "2011-01-01"),
    ("114012011006", "Töö- ja puhkeaja seadus", "5", "6", "kuni 15 aastaks", "kuni 15 aastaks", "2011-01-17"),
])
@pytest.mark.skipif(not _DEFAULT_RT_DB.is_file(), reason="Riigi Teataja archive unavailable")
def test_dated_replay_uses_the_work_named_by_the_archived_amendment(
    tmp_path: Path, act: str, title: str, section: str, subsection: str,
    old: str, expected: str, effective: str,
) -> None:
    base = tmp_path / "original.xml"
    base.write_text(f'''<oigusakt xmlns="maarus_1_10.02.2010">
      <metaandmed><tekstiliik>algtekst</tekstiliik>
        <kehtivus><kehtivuseAlgus>2008-01-01</kehtivuseAlgus></kehtivus>
      </metaandmed>
      <aktinimi><nimi><pealkiri>{title}</pealkiri></nimi></aktinimi>
      <muutmismarge><avaldamismarge><aktViide>{act}</aktViide></avaldamismarge>
        <joustumine>{effective}</joustumine>
      </muutmismarge>
      <sisu><paragrahv><paragrahvNr>{section}</paragrahvNr>
        <loige><loigeNr>{subsection}</loigeNr><sisuTekst><tavatekst>Sätte sõnastus on {old}.</tavatekst></sisuTekst></loige>
        <loige><loigeNr>4</loigeNr><sisuTekst><tavatekst>Sätte sõnastus on {old}.</tavatekst></sisuTekst></loige>
      </paragrahv></sisu></oigusakt>''', encoding="utf-8")
    with open_rt_archive(readonly=True) as archive:
        result = replay_ee_to_pit(str(base), effective, archive=archive)
    assert result.error is None and result.replayed is not None
    assert result.amendments_total == [act]
    node = resolve_required(result.replayed.body, (("section", section),))
    assert [(child.label, child.text) for child in node.children] == [
        (subsection, f"Sätte sõnastus on {expected}."), ("4", f"Sätte sõnastus on {old}."),
    ]
    refusals = [finding for finding in result.adjudications if finding.blocking]
    if expected == old:
        assert not result.compiled_ops
        assert any(finding.kind == "ee_parse_preambul_single_target_rejected" for finding in refusals)
    else:
        assert not refusals
        assert result.n_ops == 1
