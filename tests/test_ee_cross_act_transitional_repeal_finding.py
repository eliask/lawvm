"""Cross-act transitional repeals that the section-list helper does not lower.

Another act's transitional provisions can repeal parts of the target act:
``… „Proovi kord” §-d 2–4 tunnistatakse kehtetuks``. The helper lowers only
act-named whole-section lists. A matched clause whose list names subsections
or items is left to the amendment-act parser. When no final repeal operation
carries the clause, it is reported as ``ee_cross_act_transitional_repeal_unlowered``
(strict disposition ``block``) with the clause snippet, and the target text is kept.
"""

from argparse import Namespace
import json
import xml.etree.ElementTree as ET

import pytest

from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.estonia.fetch import _DEFAULT_RT_DB, fetch_rt_xml, open_rt_archive
from lawvm.estonia.grafter import apply_ee_ops_conserved, parse_ee_amendment_ops
from lawvm.replay_adjudication import CompileAdjudication

_RULE_ID = "ee_cross_act_transitional_repeal_unlowered"
_TITLE = "Proovi kord"
_TITLE_CITATION = "Vabariigi Valitsuse 1. jaanuari 2000. a määruse nr 1 „Proovi kord”"
_REPEAL_STEM = _TITLE_CITATION + " §-d 2–4 tunnistatakse kehtetuks"
_BUDGET_LAW = "103022011005"
_JANUARY_REDACTION = "103022011007"
_REPEAL_ACT = "13361493"
_APPLICATION_UNRESOLVED = "statutory_repeal_application_scope_unproved"
_JANUARY_PROVISIONS = (*(str(number) for number in range(1, 26)), "26_1")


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
def test_archived_dated_repeals_explain_stated_dates_without_asserting_application(capsys) -> None:
    from lawvm.estonia.replay import replay_ee_to_pit
    from lawvm.tools.ee_explain import main

    with open_rt_archive(_DEFAULT_RT_DB, readonly=True) as archive:
        december = replay_ee_to_pit(_BUDGET_LAW, "2011-12-31", archive=archive, oracle_id=_BUDGET_LAW)
        january = replay_ee_to_pit(_BUDGET_LAW, "2012-01-01", archive=archive, oracle_id=_JANUARY_REDACTION)
        june = replay_ee_to_pit(_BUDGET_LAW, "2012-06-30", archive=archive, oracle_id=_JANUARY_REDACTION)

    for result in (december, january, june):
        assert result.error is None and result.replayed is not None
        sections = _sections_by_label(result.replayed.body)
        assert all(not sections[number].attrs.get("kehtetu") for number in (*_JANUARY_PROVISIONS, "26"))
        assert not any(
            op.action is StructuralAction.REPEAL
            and op.target.path in {(("section", number),) for number in _JANUARY_PROVISIONS}
            for op in result.compiled_ops
        )
    assert december.replayed and january.replayed and june.replayed and january.oracle
    assert _sections_by_label(january.oracle.body)["26_1"].attrs["kehtetu"] is True
    assert _sections_by_label(january.replayed.body)["26"] == _sections_by_label(december.replayed.body)["26"]
    assert january.replayed.body == june.replayed.body
    assert {op.target.path for op in january.compiled_ops} == {
        (("section", "8"), ("subsection", number)) for number in ("6", "7", "8", "9")
    } | {(("section", "8_1"),)}

    args = Namespace(base_id=_BUDGET_LAW, oracle_id=_JANUARY_REDACTION, verbose=False, json=True)
    main(args)
    report = json.loads(capsys.readouterr().out)
    january_notice, july_notice = [row for row in report["adjudications"] if row["kind"] == _RULE_ID]
    for finding in (january_notice, july_notice):
        assert finding["source_statute"] == f"ee/{_REPEAL_ACT}"
        assert finding["blocking"] is True
        assert finding["detail"]["strict_disposition"] == "block"
        assert finding["detail"]["source_section"] == "66"
        assert "unresolved" in finding["message"]
    details = january_notice["detail"]
    assert details["reason"] == _APPLICATION_UNRESOLVED
    assert details["source_subsection"] == "1"
    assert details["stated_date"] == "2012-01-01"
    assert details["stated_repeal_scope"] == "provisions"
    assert details["printed_citation"] == "RT I 1993, 42, 615; 2009, 35, 232"
    assert details["printed_section_labels"] == list(_JANUARY_PROVISIONS)
    assert "26¹" in details["clause_text"]
    assert any(
        clause.startswith("§ 59. (2) 2011. aasta eelarve")
        and "valla- ja linnaeelarve seaduse ja sellest lähtuvalt kehtestatud õigusaktide alusel" in clause
        for clause in details["application_clauses"]
    )
    assert july_notice["detail"]["source_subsection"] == "2"
    assert july_notice["detail"]["stated_date"] == "2012-07-01"
    assert july_notice["detail"]["stated_repeal_scope"] == "whole_act"
    assert july_notice["detail"]["printed_section_labels"] == []

    args.json = False
    main(args)
    text = capsys.readouterr().out
    assert "Repeals withheld" in text
    assert "§66(1)" in text and "§66(2)" in text
    assert "Date stated in source 2012-01-01" in text
    assert "Date stated in source 2012-07-01" in text
    assert "§ 59. (2) 2011. aasta eelarve" in text


@pytest.mark.skipif(not _DEFAULT_RT_DB.exists(), reason="Riigi Teataja Farchive absent")
@pytest.mark.parametrize(("governing_text", "isolate_repeal"), [
    ("Käesolevat seadust rakendatakse alates 2012. aasta 1. septembrist.", False),
    ("Käesolevat seadust kohaldatakse üksnes volikogu nõusolekul.", False),
    ("Käesolevat seadust rakendatakse 2020. aasta ja sellele järgnevate aastate suhtes.", False),
    ("Käesolevat seadust kohaldatakse üksnes volikogu nõusolekul.", True),
])
def test_application_changes_do_not_become_unconditional_statutory_repeals(
    governing_text: str, isolate_repeal: bool,
) -> None:
    from lawvm.estonia.replay import replay_ee_to_pit

    with open_rt_archive(_DEFAULT_RT_DB, readonly=True) as archive:
        source = ET.fromstring(fetch_rt_xml(_REPEAL_ACT, archive))
        application = next(
            row for row in source.iterfind(".//{*}paragrahv")
            if row.findtext("{*}paragrahvPealkiri") == "Seaduse rakendamine"
        )
        original = application.find("{*}loige/{*}sisuTekst/{*}tavatekst")
        assert original is not None and "2012. aasta" in (original.text or "")
        original.text = governing_text
        if isolate_repeal:
            repeal = next(
                row for row in source.iterfind(".//{*}paragrahv")
                if row.findtext("{*}paragrahvNr") == "66"
            )
            heading = repeal.find("{*}paragrahvPealkiri")
            whole_repeal = repeal.find("{*}loige[{*}loigeNr='2']")
            assert heading is not None and whole_repeal is not None
            heading.text = "Valla- ja linnaeelarve seaduse muutmine"
            repeal.remove(whole_repeal)
        raw = ET.tostring(source, encoding="utf-8")

        class ArchiveView:
            def get(self, url: str) -> bytes | None:
                if url == f"https://www.riigiteataja.ee/akt/{_REPEAL_ACT}.xml":
                    return raw
                return archive.get(url)

        result = replay_ee_to_pit(_BUDGET_LAW, "2012-01-01", archive=ArchiveView(), oracle_id=_JANUARY_REDACTION)
    assert result.error is None and result.replayed is not None
    sections = _sections_by_label(result.replayed.body)
    assert all(not sections[number].attrs.get("kehtetu") for number in (*_JANUARY_PROVISIONS, "26"))
    [finding] = [row for row in result.adjudications if row.detail.get("reason") == _APPLICATION_UNRESOLVED]
    assert finding.blocking is True
    assert finding.detail["stated_date"] == "2012-01-01"
    assert any(governing_text in clause for clause in finding.detail["application_clauses"])
    if isolate_repeal:
        assert len(finding.detail["withheld_op_ids"]) == len(_JANUARY_PROVISIONS)


@pytest.mark.skipif(not _DEFAULT_RT_DB.exists(), reason="Riigi Teataja Farchive absent")
@pytest.mark.parametrize("variant", [
    "quoted", "conditional", "other law", "whole first", "only whole",
    "foreign original imprint", "foreign later imprint", "isolated foreign imprint",
])
def test_archived_repeal_projection_keeps_separate_clauses_and_printed_claims(variant: str) -> None:
    from lawvm.estonia.replay import replay_ee_to_pit
    from lawvm.tools.replay_payloads import build_ee_replay_payload

    with open_rt_archive(_DEFAULT_RT_DB, readonly=True) as archive:
        root = ET.fromstring(fetch_rt_xml(_REPEAL_ACT, archive))
        repeal = next(
            node for node in root.iterfind(".//{*}paragrahv")
            if node.findtext("{*}paragrahvNr") == "66"
        )
        first, whole = repeal.findall("{*}loige")
        provision_clause = first.find("{*}sisuTekst/{*}tavatekst")
        assert provision_clause is not None and provision_clause.text and provision_clause[-1].tail
        if variant == "quoted":
            provision_clause.text = "„" + provision_clause.text
            provision_clause[-1].tail += "”"
        elif variant == "conditional":
            provision_clause.text = "Kui volikogu annab nõusoleku, siis " + provision_clause.text
        elif variant == "other law":
            provision_clause.text = provision_clause.text.replace("Valla- ja linnaeelarve", "Riigieelarve")
        elif variant == "whole first":
            repeal.remove(whole)
            repeal.insert(list(repeal).index(first), whole)
        elif variant == "only whole":
            repeal.remove(first)
        elif variant == "foreign later imprint":
            provision_clause.text = provision_clause.text.replace("2009, 35, 232", "2009, 35, 233")
        else:
            provision_clause.text = provision_clause.text.replace("1993, 42, 615", "2003, 1, 1")
            if variant == "isolated foreign imprint":
                repeal.remove(whole)
                heading = repeal.find("{*}paragrahvPealkiri")
                assert heading is not None
                heading.text = "Valla- ja linnaeelarve seaduse muutmine"
        replacement = ET.tostring(root, encoding="utf-8")

        class ArchiveView:
            def get(self, url: str) -> bytes | None:
                if url == f"https://www.riigiteataja.ee/akt/{_REPEAL_ACT}.xml":
                    return replacement
                return archive.get(url)

        result = replay_ee_to_pit(
            _BUDGET_LAW, "2012-01-01", archive=ArchiveView(), oracle_id=_JANUARY_REDACTION
        )

    assert result.error is None and result.replayed is not None
    assert not _sections_by_label(result.replayed.body)["26_1"].attrs.get("kehtetu")
    report = build_ee_replay_payload(result)
    dated = {
        row["detail"]["source_subsection"]: row["detail"]
        for row in report["adjudications"] if row["kind"] == _RULE_ID
    }
    if variant != "isolated foreign imprint":
        assert dated["2"]["reason"] == "whole_act_repeal_requires_statute_lifecycle"
        assert dated["2"]["stated_date"] == "2012-07-01"
        assert dated["2"]["strict_disposition"] == "block"
    if "imprint" in variant:
        january = dated["1"]
        assert january["reason"] == "statutory_repeal_publication_unproved"
        assert january["stated_date"] == "2012-01-01"
        assert january["printed_section_labels"] == list(_JANUARY_PROVISIONS)
        assert not any(key in january for key in ("stated_provisions", "resolved_target_addresses"))
        assert january["printed_citation"] in january["clause_text"]
        assert january["strict_disposition"] == "block"
        if variant == "isolated foreign imprint":
            assert len(january["withheld_op_ids"]) == len(_JANUARY_PROVISIONS)
    elif variant == "whole first":
        assert dated["1"]["reason"] == _APPLICATION_UNRESOLVED
    else:
        assert "1" not in dated


@pytest.mark.skipif(not _DEFAULT_RT_DB.exists(), reason="Riigi Teataja Farchive absent")
def test_public_dated_replay_serializes_nested_source_findings(capsys) -> None:
    from lawvm.tools.ee_replay import main

    main(Namespace(
        base_id=_BUDGET_LAW, as_of="2012-01-01", archive=None, verbose=False,
        show_text=False, json=True,
    ))
    report = json.loads(capsys.readouterr().out)
    assert report["error"] is None
    assert any(
        isinstance(finding["detail"].get("shape_markers"), dict)
        for finding in report["adjudications"]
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
