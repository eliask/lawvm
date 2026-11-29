"""Cross-act transitional repeals that the section-list helper does not lower.

Another act's transitional provisions can repeal parts of the target act:
``… „Proovi kord” §-d 2–4 tunnistatakse kehtetuks``. The helper lowers only
act-named whole-section lists. A matched clause whose list names subsections
or items is left to the amendment-act parser. When no final repeal operation
carries the clause, it is reported as ``ee_cross_act_transitional_repeal_unlowered``
(strict disposition ``block``) with the clause snippet, and the target text is kept.
"""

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
