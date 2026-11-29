"""An amending section number, an appendix, or a quote cannot supply a body target."""

import pytest

from lawvm.core.ir import IRNode, IRStatute, LegalOperation, OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.estonia.fetch import _DEFAULT_RT_DB, open_rt_archive
from lawvm.estonia.grafter import apply_ee_ops_conserved, parse_ee_amendment_ops
from lawvm.estonia.peg import extract_ee_ops


def _archived_clause(
    act: str, title: str, snippet: str, *, transfer: tuple[str, str] | None = None,
) -> list[LegalOperation]:
    if not _DEFAULT_RT_DB.is_file():
        pytest.skip("Riigi Teataja archive unavailable")
    with open_rt_archive(_DEFAULT_RT_DB, readonly=True) as archive:
        raw = archive.get(f"https://www.riigiteataja.ee/akt/{act}.xml")
        assert raw
    if transfer is not None:
        old, new = (text.encode() for text in transfer)
        assert raw.count(old) == 1
        raw = raw.replace(old, new)
    ops = parse_ee_amendment_ops(raw, f"ee/{act}", target_title=title)
    return [op for op in ops if snippet in (op.raw_text or "")]


@pytest.mark.parametrize("title", ["", "Korteriühistuseadus"])
@pytest.mark.parametrize("spelling", ["Paragrahvi", "paragrahvi", "§"])
def test_printed_amendment_section_is_not_an_additional_repeal(title: str, spelling: str) -> None:
    subject = f"{spelling} 11 lõiked 3 ja 4"
    ops = _archived_clause("77274", title, subject, transfer=(
        "Paragrahvi\xa011\nlõiked\xa03 ja\xa04", subject,
    ) if spelling != "Paragrahvi" else None)
    wrapper_number = IRNode(kind=IRNodeKind.SECTION, label="5", text="Teine säte")
    section = IRNode(kind=IRNodeKind.SECTION, label="11", children=tuple(
        IRNode(kind=IRNodeKind.SUBSECTION, label=label, text=label) for label in ("2", "3", "4")
    ))
    work = IRStatute(statute_id="ee/korteri", title=title, body=IRNode(
        kind=IRNodeKind.BODY, children=(wrapper_number, section),
    ))
    result = apply_ee_ops_conserved(work, ops)
    assert [op.target.path for op in result.applied_ops] == [
        (("section", "11"), ("subsection", "3")), (("section", "11"), ("subsection", "4")),
    ]
    assert not result.skipped_items
    assert result.statute.body.children[0] == wrapper_number
    assert [child.text for child in result.statute.body.children[1].children] == ["2", "", ""]
    # Each operation has authority for exactly its own enumerated subsection.
    first = apply_ee_ops_conserved(work, ops[:1])
    assert [child.text for child in first.statute.body.children[1].children] == ["2", "", "4"]


@pytest.mark.parametrize(("act", "title", "snippet", "protected"), [
    ("114012011006", "Riigisaladuse ja salastatud välisteabe kaitse kord",
     "taotleja ankeedi lisa", "Riigisaladuse ja salastatud välisteabe kaitse korra; taotleja ankeedi lisa"),
    ("13357712", "", "1. osa III jao", "Projekti koondeelarve"),
    ("919178", "", "parargrahvi 49", "halduskohtule halduskohtumenetluse seadustikus sätestatud korras"),
    ("12793199", "", "punkti 22 täiendatakse alapunktiga 3", "Kinnisasi"),
])
def test_unread_local_subject_cannot_change_a_body_provision(
    act: str, title: str, snippet: str, protected: str,
) -> None:
    ops = _archived_clause(act, title, snippet)
    assert len(ops) == 1
    assert ops[0].action is StructuralAction.META
    body = IRNode(kind=IRNodeKind.BODY, children=(
        IRNode(kind=IRNodeKind.SECTION, label="14", text=protected),
        IRNode(kind=IRNodeKind.PART, label="1_1", text=protected),
        IRNode(kind=IRNodeKind.SECTION, label="23", children=(
            IRNode(kind=IRNodeKind.ITEM, label="22", text=protected),
        )),
    ))
    work = IRStatute(statute_id="ee/proov", title=title, body=body)
    result = apply_ee_ops_conserved(work, ops)
    assert result.statute == work
    assert len(result.skipped_items) == 1
    assert result.skipped_items[0].reason_code in {
        "ee_replay_meta_non_body_skipped", "ee_replay_unparsed_operation_skipped",
    }


@pytest.mark.parametrize(("text", "admitted"), [
    ("kogu tekstis asendatakse sõnad „vana” ja „endine” sõnaga „uus”.", True),
    ("sõnad „vana” ja „endine” asendatakse sõnaga „uus”.", True),
    ("sõnad „vana” ja „endine” asendatakse sõnaga „uus” ainult tabelis.", False),
    ("sõnad „vana” ja „endine” üksnes tabelis asendatakse sõnaga „uus”.", False),
])
def test_work_wide_wording_requires_the_entire_instruction(text: str, admitted: bool) -> None:
    ops = extract_ee_ops(text, OperationSource(statute_id="ee/muutja"))
    work = IRStatute(statute_id="ee/proov", title="Proovi seadus", body=IRNode(
        kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="vana endine"),),
    ))
    result = apply_ee_ops_conserved(work, ops)
    if admitted:
        assert len(result.applied_ops) == 2
        assert result.statute.body.children[0].text == "uus uus"
    else:
        assert result.statute == work
        assert [s.reason_code for s in result.skipped_items] == ["ee_replay_unparsed_operation_skipped"]


@pytest.mark.parametrize("instruction", [
    "§ 11 lõiked 3 ja 4 tunnistatakse kehtetuks ainult tabelis.",
    "Paragrahvi 11 lõiked 3 ja 4 tunnistatakse kehtetuks üksnes kindlal kuupäeval.",
    "Paragrahvi 11 lõikes 3 tabelis asendatakse sõna „vana” sõnaga „uus”.",
    "Käesoleva määruse lisas 2 paragrahvi 11 lõikes 3 asendatakse sõna „vana” sõnaga „uus”.",
    "Määruse lisast 2 jäetakse välja § 11.",
])
def test_published_clause_with_unrepresented_scope_is_withheld(instruction: str) -> None:
    ops = _archived_clause("77274", "Korteriühistuseadus", instruction.rstrip("."), transfer=(
        "Paragrahvi\xa011\nlõiked\xa03 ja\xa04 tunnistatakse kehtetuks.", instruction,
    ))
    assert len(ops) == 1
    base = IRStatute(statute_id="ee/proov", title="Korteriühistuseadus", body=IRNode(
        kind=IRNodeKind.BODY, children=tuple(IRNode(kind=IRNodeKind.SECTION, label=number, children=(
            IRNode(kind=IRNodeKind.SUBSECTION, label="3", text="vana"),
            IRNode(kind=IRNodeKind.SUBSECTION, label="4", text="vana"),
        )) for number in ("5", "11")),
    ))
    findings = []
    result = apply_ee_ops_conserved(base, ops, adjudications_out=findings)
    assert result.statute == base and not result.applied_ops
    assert len(result.skipped_items) == 1
    assert any(finding.blocking for finding in findings)


@pytest.mark.parametrize(("ending", "admitted"), [
    (".", True), (" ainult tabelis.", False), (" üksnes selle lisa esimeses reas.", False),
])
def test_quoted_act_title_does_not_authorize_a_partially_read_global_rewrite(ending: str, admitted: bool) -> None:
    clause = "Vabariigi Valitsuse määruse „Proovi kord” asendatakse sõnad „vana” ja „endine” sõnaga „uus”" + ending
    ops = extract_ee_ops(clause, OperationSource(statute_id="ee/muutja"))
    work = IRStatute(statute_id="ee/proov", title="Proovi kord", body=IRNode(
        kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="vana endine"),),
    ))
    result = apply_ee_ops_conserved(work, ops)
    assert len(result.applied_ops) == (2 if admitted else 0)
    assert result.statute.body.children[0].text == ("uus uus" if admitted else "vana endine")


def test_nested_regulation_title_ends_before_the_operative_article_and_payload() -> None:
    title = "2023. aastal „Eesti maaelu arengukava 2014–2020” alusel antavad Euroopa Liidu ühise põllumajanduspoliitika kohased maaelu arengu toetused"
    ops = _archived_clause("109062023005", title, "Maaeluministri 27. jaanuari 2023")
    assert len(ops) == 1
    op = ops[0]
    assert op.action is StructuralAction.INSERT
    assert op.target.path == (("section", "2"), ("subsection", "3"), ("item", "3"))
    assert op.payload is not None
    assert op.payload.text == (
        "3) „Investeeringud majandustegevuse mitmekesistamiseks maapiirkonnas "
        "mittepõllumajandusliku tegevuse suunas”."
    )


def test_fronted_restriction_does_not_become_a_work_wide_wording_change() -> None:
    title = "Riigisaladuse ja salastatud välisteabe kaitse kord"
    clause = f"Ainult tabelis Vabariigi Valitsuse määruse „{title}” asendatakse sõna „vana” sõnaga „uus”."
    ops = extract_ee_ops(clause, OperationSource(statute_id="ee/proov"))
    work = IRStatute(statute_id="ee/proov", title=title, body=IRNode(
        kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="vana"),),
    ))
    findings = []
    result = apply_ee_ops_conserved(work, ops, adjudications_out=findings)
    assert result.statute == work and not result.applied_ops
    assert [s.reason_code for s in result.skipped_items] == ["ee_replay_unparsed_operation_skipped"]
    assert any(finding.blocking for finding in findings)


@pytest.mark.parametrize("subject", [
    "Paragrahvi 14 lõige 1", "Paragrahvi 14 lõiked 1 ja 2", "§-d 14 ja 15",
    "Paragrahvi 14 lõike 1 punktid 1 ja 2", "5. peatüki 2. jagu",
])
@pytest.mark.parametrize(("lead", "inside", "tail"), [
    ("", "", " üksnes vormil."), ("", "", " üksnes lisas 2."),
    ("", "", " ainult lisas 2 ja paragrahv 16 tunnistatakse kehtetuks."),
    ("Üksnes vormil ", "", "."), ("", " tabelireal", "."),
])
def test_archived_repeal_requires_its_full_operative_clause(subject: str, lead: str, inside: str, tail: str) -> None:
    title = "Riigisaladuse ja salastatud välisteabe kaitse kord"
    changed = f"{lead}{subject}{inside} tunnistatakse kehtetuks{tail}"
    ops = _repeal_transfer_in_maintenance_act(title, changed)
    subsection = IRNode(kind=IRNodeKind.SUBSECTION, label="1", children=tuple(
        IRNode(kind=IRNodeKind.ITEM, label=str(number), text=f"Punkt {number}") for number in (1, 2)
    ))
    chapter = IRNode(kind=IRNodeKind.CHAPTER, label="5", children=(
        IRNode(kind=IRNodeKind.DIVISION, label="2", children=(
            IRNode(kind=IRNodeKind.SECTION, label="17", text="Säte"),
        )),
    ))
    base = IRStatute(statute_id="ee/proov", title=title, body=IRNode(kind=IRNodeKind.BODY, children=(
        IRNode(kind=IRNodeKind.SECTION, label="14", children=(
            subsection, IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="Muu säte"),
        )),
        *(IRNode(kind=IRNodeKind.SECTION, label=str(number), text="Muu säte") for number in (15, 16)),
        chapter,
    )))
    findings = []
    result = apply_ee_ops_conserved(base, ops, adjudications_out=findings)
    assert len(ops) == 1
    assert not result.applied_ops and result.statute == base
    assert any(finding.blocking for finding in findings)



def _repeal_transfer_in_maintenance_act(title: str, changed: str) -> list[LegalOperation]:
    original = (
        "<p><b>54)</b> &bdquo;Riigisaladuse ja salastatud v&auml;listeabe kaitse korra&rdquo; "
        "lisa&#160;2 lisade loetelu punktis&#160;1\nasendatakse s&otilde;nad "
        "&bdquo;taotleja ankeedi lisa&rdquo; s&otilde;nadega &bdquo;pikendaja ankeet&rdquo;;</p>"
    )
    return _archived_clause("114012011006", title, changed, transfer=(
        original, f"<p><b>54)</b> {changed}</p>",
    ))


@pytest.mark.parametrize(("suffix", "effective"), [
    ("", ""),
    (" alates 2012. aasta 1. septembrist", "2012-09-01"),
    (" alates 2012. aasta 1. detsembrist", "2012-12-01"),
    (" alates 2012. aasta 31. veebruarist", None),
    (" alates 2012. aasta 1. detsembrist ainult vormil", None),
])
def test_archive_repeal_binds_the_complete_local_calendar_date(suffix: str, effective: str | None) -> None:
    title = "Riigisaladuse ja salastatud välisteabe kaitse kord"
    wording = f"Paragrahvi 14 lõige 1 tunnistatakse kehtetuks{suffix}."
    operation, = _repeal_transfer_in_maintenance_act(title, wording)
    body = IRNode(kind=IRNodeKind.BODY, children=(
        IRNode(kind=IRNodeKind.SECTION, label="14", children=(
            IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Alles olev norm"),
            IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="Iseseisev norm"),
        )),
    ))
    base = IRStatute(statute_id="ee/proov", title=title, body=body)
    findings = []
    applied = apply_ee_ops_conserved(base, [operation], adjudications_out=findings)
    assert operation.raw_text == wording
    if effective is None:
        assert applied.statute == base and not applied.applied_ops
        assert any(finding.blocking for finding in findings)
    else:
        assert operation.source is not None and operation.source.effective == effective
        assert [child.text for child in applied.statute.body.children[0].children] == ["", "Iseseisev norm"]
