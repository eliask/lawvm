"""Cross-act transitional repeals that the section-list helper does not lower.

Another act's transitional provisions can repeal parts of the target act:
``… „Proovi kord” §-d 2–4 tunnistatakse kehtetuks``. The helper lowers only
act-named whole-section lists. A matched clause whose list names subsections
or items is left to the amendment-act parser. When no final repeal operation
carries the clause, it is reported as ``ee_cross_act_transitional_repeal_unlowered``
(strict disposition ``block``) with the clause snippet, and the target text is kept.
"""

import xml.etree.ElementTree as ET

import pytest

from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.estonia.fetch import _DEFAULT_RT_DB, open_rt_archive
from lawvm.estonia.grafter import apply_ee_ops_conserved, parse_ee_amendment_ops
from lawvm.replay_adjudication import CompileAdjudication

_RULE_ID = "ee_cross_act_transitional_repeal_unlowered"
_TITLE = "Proovi kord"
_TITLE_CITATION = "Vabariigi Valitsuse 1. jaanuari 2000. a määruse nr 1 „Proovi kord”"
_REPEAL_STEM = _TITLE_CITATION + " §-d 2–4 tunnistatakse kehtetuks"
_DATED_RULE = "ee_cross_act_transitional_section_repeal"


def _sections_by_label(node: IRNode) -> dict[str, IRNode]:
    if node.kind is IRNodeKind.SECTION and node.label is not None:
        return {node.label: node}
    return {label: section for child in node.children for label, section in _sections_by_label(child).items()}


def _transitional_act_xml(*paragraphs: str, section_title: str = "Rakendussätted") -> bytes:
    body = "".join(f"<tavatekst>{paragraph}</tavatekst>" for paragraph in paragraphs)
    return (
        '<oigusakt xmlns="muutmisseadus_1_10.02.2010"><sisu><paragrahv>'
        f"<paragrahvNr>1</paragrahvNr><paragrahvPealkiri>{section_title}</paragrahvPealkiri>"
        f"<sisuTekst>{body}</sisuTekst>"
        "</paragrahv></sisu></oigusakt>"
    ).encode()


def _parse(clause: str) -> tuple[list[tuple[StructuralAction, tuple[tuple[str, str], ...]]], list[CompileAdjudication]]:
    adjudications: list[CompileAdjudication] = []
    ops = parse_ee_amendment_ops(
        _transitional_act_xml(clause),
        "ee/transitional-probe",
        target_title=_TITLE,
        adjudications_out=adjudications,
    )
    return [(op.action, op.target.path) for op in ops], adjudications


def test_subsection_scoped_transitional_repeal_is_reported_not_lowered() -> None:
    clause = (
        "Vabariigi Valitsuse 1. jaanuari 2000. a määruse nr 1 „Proovi kord” "
        "§-d 5 ja 6 ning § 7 lõige 2 tunnistatakse kehtetuks."
    )
    ops, adjudications = _parse(clause)

    assert ops == []
    findings = [a for a in adjudications if a.kind == _RULE_ID]
    assert len(findings) == 1
    finding = findings[0]
    assert finding.phase == "parse"
    assert finding.blocking is False
    assert finding.source_statute == "ee/transitional-probe"
    assert finding.detail["strict_disposition"] == "block"
    assert finding.detail["reason"] == "subsection_or_item_scoped_repeal"
    assert finding.detail["target_title"] == _TITLE
    assert finding.detail["clause_snippet"] == clause
    assert finding.detail["clause_text"] == clause


def test_whole_section_transitional_repeal_still_lowers_without_finding() -> None:
    ops, adjudications = _parse(
        "Vabariigi Valitsuse 1. jaanuari 2000. a määruse nr 1 „Proovi kord” §-d 2–4 tunnistatakse kehtetuks."
    )

    assert ops == [
        (StructuralAction.REPEAL, (("section", "2"),)),
        (StructuralAction.REPEAL, (("section", "3"),)),
        (StructuralAction.REPEAL, (("section", "4"),)),
    ]
    assert not [a for a in adjudications if a.kind == _RULE_ID]


def test_clause_naming_another_act_is_neither_lowered_nor_reported() -> None:
    ops, adjudications = _parse(
        "Vabariigi Valitsuse 1. jaanuari 2000. a määruse nr 1 „Teine kord” §-d 5 ja 6 ning § 7 lõige 2 "
        "tunnistatakse kehtetuks."
    )

    assert ops == []
    assert not [a for a in adjudications if a.kind == _RULE_ID]


@pytest.mark.skipif(not _DEFAULT_RT_DB.exists(), reason="Riigi Teataja Farchive absent")
def test_real_mixed_list_lowered_by_the_amendment_parser_is_not_reported() -> None:
    # Act 113102015002 § 22: "Vabariigi Valitsuse 20. detsembri 2007. a määruse
    # nr 251 „Aadressiandmete süsteem” §-d 1–5, § 6 lõiked 1–3 ning 6–10, §-d 7–10,
    # § 11 lõiked 3, 8–11 ja 13–14 ning §-d 12–18 tunnistatakse kehtetuks".
    archive = open_rt_archive(_DEFAULT_RT_DB, readonly=True)
    xml = archive.get("https://www.riigiteataja.ee/akt/113102015002.xml")
    assert xml
    adjudications: list[CompileAdjudication] = []
    ops = parse_ee_amendment_ops(
        xml, "ee/113102015002", target_title="Aadressiandmete süsteem", adjudications_out=adjudications
    )

    repealed = {op.target.path for op in ops if op.action is StructuralAction.REPEAL}
    expected = {
        *((("section", str(n)),) for n in (*range(1, 6), *range(7, 11), *range(12, 19))),
        *((("section", "6"), ("subsection", str(n))) for n in (1, 2, 3, 6, 7, 8, 9, 10)),
        *((("section", "11"), ("subsection", str(n))) for n in (3, 8, 9, 10, 11, 13, 14)),
    }
    assert repealed == expected
    assert not [a for a in adjudications if a.kind == _RULE_ID]


@pytest.mark.skipif(not _DEFAULT_RT_DB.exists(), reason="Riigi Teataja Farchive absent")
def test_archived_statutory_repeal_uses_the_provision_date_and_preserves_the_live_remainder() -> None:
    from lawvm.estonia.replay import replay_ee_to_pit

    with open_rt_archive(_DEFAULT_RT_DB, readonly=True) as archive:
        before = replay_ee_to_pit(
            "103022011005", "2011-12-31", archive=archive, oracle_id="103022011005"
        )
        january = replay_ee_to_pit(
            "103022011005", "2012-01-01", archive=archive, oracle_id="103022011007"
        )
        june = replay_ee_to_pit(
            "103022011005", "2012-06-30", archive=archive, oracle_id="103022011007"
        )
        last_edition = archive.get("https://www.riigiteataja.ee/akt/103022011007.xml")

    named_repeals = [
        op for op in january.compiled_ops
        if op.witness_rule_id == _DATED_RULE
    ]
    assert len(named_repeals) == 26
    assert {op.target.leaf_label() for op in named_repeals} == {
        *(str(number) for number in range(1, 26)), "26_1",
    }
    assert all(op.source is not None and op.source.effective == "2012-01-01" for op in named_repeals)
    assert all("RT I 1993, 42, 615" in op.raw_text for op in named_repeals)
    assert all("26¹" in op.raw_text for op in named_repeals)
    assert before.replayed is not None
    assert all(op.witness_rule_id != _DATED_RULE for op in before.compiled_ops)
    assert january.replayed is not None
    assert january.oracle is not None
    assert june.replayed is not None
    assert last_edition is not None
    edition = ET.fromstring(last_edition)
    assert edition.findtext("{*}metaandmed/{*}kehtivus/{*}kehtivuseLopp") == "2012-06-30"
    previous = _sections_by_label(before.replayed.body)
    current = _sections_by_label(january.replayed.body)
    published = _sections_by_label(january.oracle.body)
    assert previous["8_1"].children and current["8_1"].attrs["kehtetu"] is True
    assert {key for key, row in current.items() if row.attrs.get("kehtetu")} == {
        key for key, row in published.items() if row.attrs.get("kehtetu")
    }
    assert current["26"] == previous["26"]
    assert current["26"].text == published["26"].text
    assert _sections_by_label(june.replayed.body) == current
    july = [row for row in january.adjudications if row.kind == _RULE_ID]
    assert [(row.detail["reason"], row.detail["strict_disposition"]) for row in july] == [
        ("whole_act_repeal_requires_statute_lifecycle", "block"),
    ]
    assert "2012. aasta 1. juulist" in str(july[0].detail["clause_text"])


@pytest.mark.skipif(not _DEFAULT_RT_DB.exists(), reason="Riigi Teataja Farchive absent")
@pytest.mark.parametrize(
    ("variant", "expected_reason"),
    [
        ("original publication", "statutory_repeal_publication_unproved"),
        ("same title without publication", "statutory_repeal_publication_unproved"),
        ("citation absent from source", "statutory_repeal_publication_unproved"),
        ("foreign target namespace", "statutory_repeal_publication_unproved"),
        ("different secondary publication", "statutory_repeal_publication_unproved"),
        ("future secondary publication", "statutory_repeal_publication_unproved"),
        ("competing secondary publication", "statutory_repeal_publication_unproved"),
        ("consent in citation", "statutory_repeal_publication_unproved"),
        ("earlier whole repeal", "statutory_repeal_temporal_frame_unread"),
        ("same date for both repeals", "statutory_repeal_temporal_frame_unread"),
        ("whole repeal of another work", "statutory_repeal_temporal_frame_unread"),
        ("ordinary decimal spacing", "statutory_repeal_source_frame_unproved"),
        ("detached superscript", "statutory_repeal_source_frame_unproved"),
        ("ordinary digit after superscript", "statutory_repeal_source_frame_unproved"),
        ("foreign superscript", "statutory_repeal_source_frame_unproved"),
        ("foreign source namespace", None),
        ("conditional chapter", "statutory_repeal_source_frame_unproved"),
        ("contradictory printed section number", "statutory_repeal_source_frame_unproved"),
        ("contradictory printed subsection number", "statutory_repeal_source_frame_unproved"),
        ("metadata with governing prose", "statutory_repeal_source_frame_unproved"),
        ("competing source section", "statutory_repeal_source_frame_ambiguous"),
    ],
)
def test_archived_dated_repeal_needs_its_exact_work_publication_and_separate_periods(
    variant: str, expected_reason: str | None,
) -> None:
    from copy import deepcopy

    from lawvm.estonia.grafter import parse_ee_statute

    with open_rt_archive(_DEFAULT_RT_DB, readonly=True) as archive:
        amender = archive.get("https://www.riigiteataja.ee/akt/13361493.xml")
        target = archive.get("https://www.riigiteataja.ee/akt/103022011005.xml")
        prior_publications = {
            ident: archive.get(f"https://www.riigiteataja.ee/akt/{ident}.xml")
            for ident in ("28551", "13196585")
        }
    assert amender and target
    source = ET.fromstring(amender)
    chapter = next(
        chapter for chapter in source.findall("{*}sisu/{*}peatykk")
        if any(section.findtext("{*}paragrahvNr") == "66" for section in chapter.findall("{*}paragrahv"))
    )
    section = next(
        section for section in chapter.findall("{*}paragrahv")
        if section.findtext("{*}paragrahvNr") == "66"
    )
    first, whole = section.findall("{*}loige/{*}sisuTekst/{*}tavatekst")
    assert first.text and whole.text
    original = target
    if variant == "original publication":
        first.text = first.text.replace("1993, 42, 615", "1993, 42, 616")
    elif variant == "same title without publication":
        target = None
    elif variant == "citation absent from source":
        first.text = first.text.replace(" (RT I 1993, 42, 615; 2009, 35, 232)", "")
    elif variant == "foreign target namespace":
        foreign_target = ET.fromstring(target)
        for element in foreign_target.iter():
            element.tag = "{urn:foreign}" + element.tag.rsplit("}", 1)[-1]
        target = ET.tostring(foreign_target, encoding="utf-8")
    elif variant == "different secondary publication":
        first.text = first.text.replace("2009, 35, 232", "2009, 35, 999")
    elif variant == "future secondary publication":
        target = target.replace(b">2009-07-06</joustumine>", b">2011-07-06</joustumine>")
        assert target != original
    elif variant == "competing secondary publication":
        target_root = ET.fromstring(target)
        publication = next(
            row for row in target_root.findall("{*}muutmismarge")
            if row.findtext("{*}avaldamismarge/{*}aktViide") == "13196585"
        )
        competitor = deepcopy(publication)
        date_node = competitor.find("{*}joustumine")
        assert date_node is not None
        date_node.text = "2011-07-06"
        target_root.append(competitor)
        target = ET.tostring(target_root, encoding="utf-8")
    elif variant == "consent in citation":
        first.text = first.text.replace("2009, 35, 232", "kui nõukogu annab nõusoleku")
    elif variant == "earlier whole repeal":
        whole.text = whole.text.replace("2012. aasta 1. juulist", "2011. aasta 1. juulist")
    elif variant == "same date for both repeals":
        whole.text = whole.text.replace("2012. aasta 1. juulist", "2012. aasta 1. jaanuarist")
    elif variant == "whole repeal of another work":
        whole.text = whole.text.replace("Valla- ja linnaeelarve seadus", "Riigieelarve seadus")
    elif variant == "ordinary decimal spacing":
        suffix = first[0]
        first.text += f" {suffix.text}{suffix.tail}"
        first.remove(suffix)
    elif variant == "detached superscript":
        suffix = first[0]
        first.text += f" ¹{suffix.tail}"
        first.remove(suffix)
    elif variant == "ordinary digit after superscript":
        first[0].tail = f"2{first[0].tail}"
    elif variant == "foreign superscript":
        first[0].tag = "{urn:other}sup"
    elif variant == "foreign source namespace":
        for element in source.iter():
            element.tag = "{urn:foreign}" + element.tag.rsplit("}", 1)[-1]
    elif variant == "conditional chapter":
        heading = chapter.find("{*}peatykkPealkiri")
        assert heading is not None
        heading.text = "Kui nõukogu annab nõusoleku"
    elif variant == "contradictory printed section number":
        heading = section.find("{*}kuvatavNr")
        assert heading is not None
        heading.text = "§ 68."
    elif variant == "contradictory printed subsection number":
        heading = section.find("{*}loige/{*}kuvatavNr")
        assert heading is not None
        heading.text = "(2)"
    elif variant == "metadata with governing prose":
        heading = section.find("{*}paragrahvNr")
        assert heading is not None
        heading.text = "66 Kui nõukogu annab nõusoleku"
    elif variant == "competing source section":
        chapter.append(deepcopy(section))

    base = parse_ee_statute(original, "ee/103022011005")
    findings: list[CompileAdjudication] = []
    ops = parse_ee_amendment_ops(
        ET.tostring(source, encoding="utf-8"), "ee/13361493", target_title=base.title,
        target_statute=base, target_source_xml=target, ref_effective="2012-01-01",
        has_earlier_same_act_slice=True, adjudications_out=findings,
        read_prior_publication=prior_publications.get,
    )
    assert all(op.witness_rule_id != _DATED_RULE for op in ops)
    carried = [finding for finding in findings if finding.kind == _RULE_ID]
    if expected_reason is not None:
        assert any(
            finding.detail["reason"] == expected_reason and finding.detail["strict_disposition"] == "block"
            for finding in carried
        )
    result = apply_ee_ops_conserved(base, ops)
    assert _sections_by_label(result.statute.body)["1"] == _sections_by_label(base.body)["1"]
    for op in result.filter_result.accepted_items:
        assert "1–25" not in op.raw_text and "alates 2012. aasta 1. juulist" not in op.raw_text


@pytest.mark.skipif(not _DEFAULT_RT_DB.exists(), reason="Riigi Teataja Farchive absent")
def test_dated_repeal_cannot_use_only_the_selected_target_metadata() -> None:
    with open_rt_archive(_DEFAULT_RT_DB, readonly=True) as archive:
        amender = archive.get("https://www.riigiteataja.ee/akt/13361493.xml")
        target = archive.get("https://www.riigiteataja.ee/akt/103022011005.xml")
    assert amender and target
    findings: list[CompileAdjudication] = []
    ops = parse_ee_amendment_ops(
        amender, "ee/13361493", target_title="Valla- ja linnaeelarve seadus",
        target_source_xml=target, adjudications_out=findings,
    )
    assert all(op.witness_rule_id != _DATED_RULE for op in ops)
    assert any(row.kind == _RULE_ID and row.detail["reason"] == "statutory_repeal_publication_unproved" for row in findings)


@pytest.mark.skipif(not _DEFAULT_RT_DB.exists(), reason="Riigi Teataja Farchive absent")
@pytest.mark.parametrize(("variant", "reason"), [
    ("wrong original reference", "statutory_repeal_publication_unproved"),
    ("two original references", "statutory_repeal_publication_unproved"),
    ("wrong secondary reference", "statutory_repeal_publication_unproved"),
    ("malformed competing imprint", "statutory_repeal_publication_unproved"),
    ("foreign title rival", "statutory_repeal_publication_unproved"),
    ("secondary act targets another work", "statutory_repeal_publication_unproved"),
    ("secondary act names a different original", "statutory_repeal_publication_unproved"),
    ("governing consent", "statutory_repeal_temporal_frame_unread"),
    ("governing deferral", "statutory_repeal_temporal_frame_unread"),
    ("governing application elsewhere in chapter", "statutory_repeal_temporal_frame_unread"),
    ("commencement conflicts with publisher record", "statutory_repeal_temporal_frame_unread"),
    ("source revision identifies another act", "statutory_repeal_source_frame_unproved"),
    ("unrelated consent", None),
])
def test_dated_reader_checks_independent_publications_and_final_commencement(
    variant: str, reason: str | None,
) -> None:
    from copy import deepcopy

    from lawvm.estonia.replay import replay_ee_to_pit

    with open_rt_archive(_DEFAULT_RT_DB, readonly=True) as archive:
        base_id, source_id = "103022011005", "13361493"
        keys = {
            ident: f"https://www.riigiteataja.ee/akt/{ident}.xml"
            for ident in (base_id, source_id, "13196585")
        }
        base_raw, source_raw, prior_raw = (archive.get(keys[ident]) for ident in (base_id, source_id, "13196585"))
        assert base_raw and source_raw and prior_raw
        base, source = ET.fromstring(base_raw), ET.fromstring(source_raw)
        initial_record = base.find("{*}metaandmed/{*}vastuvoetud/{*}avaldamismarge")
        assert initial_record is not None
        original_ref = initial_record.find("{*}aktViide")
        assert original_ref is not None
        note = next(
            row for row in base.findall("{*}muutmismarge")
            if row.findtext("{*}avaldamismarge/{*}aktViide") == "13196585"
        )
        if variant == "wrong original reference":
            original_ref.text = source_id
        elif variant == "two original references":
            rival = deepcopy(original_ref)
            rival.text = source_id
            initial_record.append(rival)
        elif variant == "wrong secondary reference":
            secondary = note.find("{*}avaldamismarge/{*}aktViide")
            assert secondary is not None
            secondary.text = "28551"
        elif variant == "malformed competing imprint":
            duplicate = deepcopy(note)
            publication = duplicate.find("{*}avaldamismarge")
            assert publication is not None
            article = publication.find("{*}RTartikkel")
            assert article is not None
            alternative = deepcopy(article)
            alternative.text = "1"
            publication.append(alternative)
            base.append(duplicate)
        elif variant == "foreign title rival":
            names = base.find("{*}aktinimi/{*}nimi")
            assert names is not None
            ET.SubElement(names, "{urn:other}pealkiri").text = "Kohaliku omavalitsuse üksuse finantsjuhtimise seadus"
        elif variant == "secondary act targets another work":
            prior_raw = prior_raw.replace(
                b"Valla ja linnaeelarve seaduses</b>", b"Riigieelarve seaduses</b>",
            )
            assert b"Riigieelarve seaduses</b>" in prior_raw
        elif variant == "secondary act names a different original":
            old_reference = "Valla ja linnaeelarve seaduses</b> (RT\u00a0I\u00a01993, 42, 615;".encode()
            assert old_reference in prior_raw
            prior_raw = prior_raw.replace(old_reference, old_reference.replace(b"42, 615;", b"42, 616;"))
        elif variant == "governing application elsewhere in chapter":
            schedule = next(
                row for row in source.iterfind(".//{*}paragrahv")
                if row.findtext("{*}paragrahvPealkiri") == "Seaduse rakendamine"
            )
            text = schedule.find("{*}loige/{*}sisuTekst/{*}tavatekst")
            assert text is not None
            text.text = "Käesoleva seaduse §-d 64–67 jõustuvad 2012. aasta 1. septembril."
        elif variant == "commencement conflicts with publisher record":
            ordinary = source.find("{*}metaandmed/{*}kehtivus/{*}kehtivuseAlgus")
            assert ordinary is not None
            ordinary.text = "2011-02-01"
        elif variant == "source revision identifies another act":
            identity = source.find("{*}metaandmed/{*}globaalID")
            assert identity is not None
            identity.text = "28551"
        else:
            commencement = next(
                row for row in source.iterfind(".//{*}paragrahv")
                if row.findtext("{*}paragrahvPealkiri") == "Seaduse jõustumine"
            )
            last = deepcopy(commencement[-1])
            number, printed = last.find("{*}loigeNr"), last.find("{*}kuvatavNr")
            text = last.find("{*}sisuTekst/{*}tavatekst")
            assert number is not None and printed is not None and text is not None
            number.text, printed.text = "3", "(3)"
            text.text = {
                "governing consent": "Käesoleva seaduse § 66 lõiget 1 kohaldatakse üksnes volikogu nõusolekul.",
                "governing deferral": "Käesoleva seaduse § 66 lõige 1 jõustub 2012. aasta 1. septembril.",
                "unrelated consent": "Käesoleva seaduse § 65 lõiget 1 kohaldatakse üksnes volikogu nõusolekul.",
            }[variant]
            commencement.append(last)

        revisions = {
            keys[base_id]: ET.tostring(base, encoding="utf-8"),
            keys[source_id]: ET.tostring(source, encoding="utf-8"),
            keys["13196585"]: prior_raw,
        }

        class ArchiveView:
            def get(self, key: str) -> bytes | None:
                return revisions[key] if key in revisions else archive.get(key)

        dated = replay_ee_to_pit(base_id, "2012-01-01", archive=ArchiveView(), oracle_id="103022011007")

    assert dated.error is None and dated.replayed is not None
    sections = _sections_by_label(dated.replayed.body)
    lowered = [op for op in dated.compiled_ops if op.witness_rule_id == _DATED_RULE]
    assert not sections["26"].attrs.get("kehtetu")
    if reason is None:
        assert len(lowered) == 26 and sections["26_1"].attrs["kehtetu"] is True
        assert not dated.divergences
    else:
        assert not lowered
        assert not sections["1"].attrs.get("kehtetu") and not sections["26_1"].attrs.get("kehtetu")
        assert any(
            row.kind == _RULE_ID and row.detail["reason"] == reason and row.detail["strict_disposition"] == "block"
            for row in dated.adjudications
        )


@pytest.mark.skipif(not _DEFAULT_RT_DB.exists(), reason="Riigi Teataja Farchive absent")
@pytest.mark.parametrize(
    ("source_id", "title", "source_fragment", "reason"),
    [
        ("12765603", "Riigilõivuseadus", "välja arvatud käesoleva paragrahvi lõikes 2",
         "ee_instruction_exception_unread"),
        ("26568", "Mootorsõidukiaktsiisi seadus", "tunnistatakse kehtetuks alates 2003. aasta 1. jaanuarist",
         "ee_unparsed_operation_clause"),
    ],
)
def test_other_archived_whole_act_repeals_do_not_become_provision_repeals(
    source_id: str, title: str, source_fragment: str, reason: str,
) -> None:
    with open_rt_archive(_DEFAULT_RT_DB, readonly=True) as archive:
        source = archive.get(f"https://www.riigiteataja.ee/akt/{source_id}.xml")
    assert source and source_fragment.encode() in source
    ops = parse_ee_amendment_ops(source, f"ee/{source_id}", target_title=title)
    [refused] = [op for op in ops if source_fragment in op.raw_text]
    assert refused.witness_rule_id == reason
    assert refused.target.path == ()


def test_exception_in_the_section_list_is_reported_not_lowered() -> None:
    # The list reader used to expand "välja arvatud § 3" into repeal ops, including § 3.
    ops, adjudications = _parse(
        "Vabariigi Valitsuse 1. jaanuari 2000. a määruse nr 1 „Proovi kord” §-d 2–4, välja arvatud § 3, "
        "tunnistatakse kehtetuks."
    )

    assert ops == []
    findings = [a for a in adjudications if a.kind == _RULE_ID]
    assert [f.detail["reason"] for f in findings] == ["exception_in_provision_list"]


def _base() -> IRStatute:
    return IRStatute(
        statute_id="ee/probe-base",
        title=_TITLE,
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=tuple(
                IRNode(kind=IRNodeKind.SECTION, label=str(n), text=f"Kehtiv § {n}.") for n in range(1, 7)
            ),
        ),
    )


@pytest.mark.parametrize("section_title", ["Rakendussätted", "Proovi korra muutmine"])
@pytest.mark.parametrize(
    ("clause", "reason"),
    [
        (_REPEAL_STEM + ", välja arvatud § 3.", "exception_in_governing_clause"),
        ("Välja arvatud § 3, " + _REPEAL_STEM + ".", "exception_in_governing_clause"),
        ("Kui § 5 jõustub, " + _REPEAL_STEM + ".", "repeal_clause_prefix_unreadable"),
        ("Alates 1. jaanuarist 2030 " + _REPEAL_STEM + ".", "repeal_clause_prefix_unreadable"),
        ("Ainult juhul, kui § 5 jõustub, " + _REPEAL_STEM + ".", "repeal_clause_prefix_unreadable"),
        ("Näiteks: «" + _REPEAL_STEM + ".»", "quoted_or_payload_repeal"),
        ("Näiteks: «" + _REPEAL_STEM + ".", "quoted_or_payload_repeal"),
        (_TITLE_CITATION + " §-d 2–4, muud sätted ja 6 tunnistatakse kehtetuks.", "section_list_unreadable"),
        (_TITLE_CITATION + " §-d 5¹–3 ja 6 tunnistatakse kehtetuks.", "section_list_unreadable"),
        (_REPEAL_STEM + " samal tingimusel.", "repeal_clause_tail_unreadable"),
    ],
)
def test_unqualified_cross_act_repeal_never_mutates_the_base(
    section_title: str, clause: str, reason: str,
) -> None:
    base = _base()
    xml = _transitional_act_xml(clause, section_title=section_title)
    findings: list[CompileAdjudication] = []
    ops = parse_ee_amendment_ops(xml, "ee/transitional-probe", target_title=_TITLE, adjudications_out=findings)

    assert all(op.action is not StructuralAction.REPEAL for op in ops)
    assert apply_ee_ops_conserved(base, ops).statute.body == base.body
    [finding] = [row for row in findings if row.kind == _RULE_ID]
    assert finding.detail["reason"] == reason
    assert finding.detail["clause_text"] == clause
    assert finding.detail["strict_disposition"] == "block"
    no_sink = parse_ee_amendment_ops(xml, "ee/transitional-probe", target_title=_TITLE)
    assert apply_ee_ops_conserved(base, no_sink).statute.body == base.body


@pytest.mark.parametrize("section_title", ["Rakendussätted", "Proovi korra muutmine"])
def test_sibling_paragraph_does_not_supply_or_change_the_repeal_scope(section_title: str) -> None:
    split_citation = _transitional_act_xml(_TITLE_CITATION, "§-d 2–4 tunnistatakse kehtetuks.", section_title=section_title)
    assert not any(
        op.action is StructuralAction.REPEAL
        for op in parse_ee_amendment_ops(split_citation, "ee/transitional-probe", target_title=_TITLE)
    )

    separate = _transitional_act_xml(
        _REPEAL_STEM + ".", "Välja arvatud § 7, kohaldatakse teist määrust.", section_title=section_title,
    )
    ops = parse_ee_amendment_ops(separate, "ee/transitional-probe", target_title=_TITLE)
    result = apply_ee_ops_conserved(_base(), ops).statute
    assert [node.label for node in result.body.children if node.attrs.get("kehtetu")] == ["2", "3", "4"]

    quoted = _transitional_act_xml("Näiteks: «", _REPEAL_STEM + ".", "Tsitaadi lõpp.»", section_title=section_title)
    findings: list[CompileAdjudication] = []
    ops = parse_ee_amendment_ops(quoted, "ee/transitional-probe", target_title=_TITLE, adjudications_out=findings)
    assert all(op.action is not StructuralAction.REPEAL for op in ops)
    assert apply_ee_ops_conserved(_base(), ops).statute.body == _base().body
    [finding] = [row for row in findings if row.kind == _RULE_ID]
    assert finding.detail["reason"] == "quoted_or_payload_repeal"
    assert finding.detail["quote_context"] == f"Näiteks: «\n{_REPEAL_STEM}.\nTsitaadi lõpp.»"

    unclosed = _transitional_act_xml("Näiteks: «", _REPEAL_STEM + ".", section_title=section_title)
    ops = parse_ee_amendment_ops(unclosed, "ee/transitional-probe", target_title=_TITLE)
    assert apply_ee_ops_conserved(_base(), ops).statute.body == _base().body


def test_only_a_complete_matching_clause_discharges_the_repeal_finding() -> None:
    from lawvm.estonia.grafter import (
        _EECrossActTransitionalRepealClause,
        _record_unlowered_cross_act_transitional_repeals,
    )

    instruction = "§-d 5 ja 6 ning § 7 lõige 2 tunnistatakse kehtetuks"
    targets = (
        LegalAddress(path=(("section", "5"),)),
        LegalAddress(path=(("section", "6"),)),
        LegalAddress(path=(("section", "7"), ("subsection", "2"))),
    )
    skipped = _EECrossActTransitionalRepealClause(
        witness=f"{_TITLE_CITATION} {instruction}.",
        instruction=instruction,
        reason="subsection_or_item_scoped_repeal",
        targets=targets,
        amendment_section="1",
    )
    complete = [
        LegalOperation(
            op_id=f"same-{index}",
            sequence=index,
            action=StructuralAction.REPEAL,
            target=target,
            raw_text=f"{instruction}.",
            provenance_tags=("old_format_amendment_section:1",),
        )
        for index, target in enumerate(targets, 1)
    ]
    unrelated = [
        LegalOperation(
            op_id="different-section",
            sequence=4,
            action=StructuralAction.REPEAL,
            target=targets[1],
            raw_text=f"{instruction}.",
            provenance_tags=("old_format_amendment_section:2",),
        ),
        LegalOperation(
            op_id="different-instruction",
            sequence=5,
            action=StructuralAction.REPEAL,
            target=targets[2],
            raw_text="§-d 15 ja 6 ning § 7 lõige 2 tunnistatakse kehtetuks.",
            provenance_tags=("old_format_amendment_section:1",),
        ),
    ]
    adjudications: list[CompileAdjudication] = []
    retained = _record_unlowered_cross_act_transitional_repeals(
        adjudications, (skipped,), final_ops=[complete[0], *unrelated], source_id="ee/x", target_title=_TITLE
    )
    assert retained == unrelated
    [finding] = adjudications
    assert finding.kind == _RULE_ID
    assert finding.detail["withheld_op_ids"] == ("same-1",)

    adjudications.clear()
    retained = _record_unlowered_cross_act_transitional_repeals(
        adjudications, (skipped,), final_ops=complete, source_id="ee/x", target_title=_TITLE
    )
    assert retained == complete
    assert not adjudications

    adjudications.clear()
    retained = _record_unlowered_cross_act_transitional_repeals(
        adjudications, (skipped, skipped), final_ops=complete, source_id="ee/x", target_title=_TITLE
    )
    assert retained == []
    assert len(adjudications) == 2
