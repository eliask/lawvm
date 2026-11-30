"""An amending section number, an appendix, or a quote cannot supply a body target."""

import re
from copy import deepcopy

import pytest
from lxml import etree

from lawvm.core.ir import IRNode, IRStatute, LegalOperation, OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.tree_ops import find_unique, resolve_required
from lawvm.estonia.fetch import _DEFAULT_RT_DB, fetch_rt_xml, open_rt_archive
from lawvm.estonia.grafter import apply_ee_ops_conserved, parse_ee_amendment_ops, parse_ee_statute
from lawvm.estonia.replay import replay_ee_to_pit
from lawvm.estonia.peg import extract_ee_ops
from lawvm.estonia.target_resolution import strip_direct_target_title_prefix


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
    return [op for op in ops if snippet in (op.raw_text or (op.source.raw_text if op.source else ""))]


@pytest.mark.parametrize("table_only", [False, True])
def test_archived_sentence_repeal_keeps_independently_named_whole_siblings(table_only: bool) -> None:
    title = "Keskkonnasõbraliku majandamise toetus"
    clause = "paragrahvi 19 lõike 2 teine lause, § 20 lõige 4"
    ops = _archived_clause(
        "104012018001", title, clause,
        transfer=(clause, f"Ainult tabelis {clause}") if table_only else None,
    )
    pairs = (("19", "2"), ("20", "4"), ("21", "3"), ("22", "3"), ("23", "2"))
    sections = tuple(
        IRNode(kind=IRNodeKind.SECTION, label=section, children=(
            IRNode(kind=IRNodeKind.SUBSECTION, label=subsection, text="Esimene lause. Teine lause."),
        ))
        for section, subsection in pairs
    )
    base = IRStatute(statute_id="ee/proov", title=title, body=IRNode(kind=IRNodeKind.BODY, children=sections))
    findings = []
    result = apply_ee_ops_conserved(base, ops, adjudications_out=findings)
    first = resolve_required(result.statute.body, (("section", "19"), ("subsection", "2")))
    assert first.text == "Esimene lause. Teine lause."
    assert any(f.kind == "ee_replay_unparsed_operation_skipped" and f.blocking for f in findings)
    if table_only:
        assert result.statute.body == base.body
        assert not result.applied_ops
    else:
        assert [(op.action, op.target.path) for op in result.applied_ops] == [
            (StructuralAction.REPEAL, (("section", section), ("subsection", subsection)))
            for section, subsection in pairs[1:]
        ]
        assert any(
            op.action is StructuralAction.META and op.payload is not None
            and op.payload.attrs.get("unconsumed_text") == "section:19/subsection:2 sentences (2,)"
            for op in ops
        )


@pytest.mark.parametrize("sibling_order", ["published", "reversed", "limited_table"])
@pytest.mark.skipif(not _DEFAULT_RT_DB.is_file(), reason="Riigi Teataja archive unavailable")
def test_archived_dotted_siblings_keep_their_own_structural_subject(sibling_order: str) -> None:
    title = "Eesti Vabariigi omandireformi aluste seadus"
    act = "28561"
    with open_rt_archive(_DEFAULT_RT_DB, readonly=True) as archive:
        original = archive.get(f"https://www.riigiteataja.ee/akt/{act}.xml")
    assert original
    raw = original.decode()
    repeal = re.search(r"<p>\s*8\.\s+Tunnistatakse kehtetuks §-d\s+38 ja\s+39\.\s*</p>", raw)
    replacement_group = re.search(r"<p>\s*7\.\s+Paragrahvis\s+37:\s*</p>", raw)
    assert repeal and replacement_group
    if sibling_order == "reversed":
        raw = (
            raw[:replacement_group.start()] + repeal.group()
            + raw[replacement_group.start():repeal.start()] + raw[repeal.end():]
        )
    elif sibling_order == "limited_table":
        raw = raw[:repeal.start()] + repeal.group().replace(
            "Tunnistatakse kehtetuks", "Ainult tabelis tunnistatakse kehtetuks",
        ) + raw[repeal.end():]
    operations = [
        operation for operation in parse_ee_amendment_ops(raw.encode(), f"ee/{act}", target_title=title)
        if "old_format_amendment_section:33" in operation.provenance_tags
    ]
    def section(number: str) -> IRNode:
        return IRNode(
            kind=IRNodeKind.SECTION, label=number, children=tuple(
                IRNode(kind=IRNodeKind.SUBSECTION, label=str(i), text=f"Sätte {number} lõige {i}.")
                for i in range(1, 5)
            ),
        )
    base = IRStatute(
        statute_id="ee/proov", title=title,
        body=IRNode(kind=IRNodeKind.BODY, children=tuple(
            section(str(number)) for number in range(32, 41)
        ) + (section("35_2"),)),
    )
    findings = []
    result = apply_ee_ops_conserved(base, operations, adjudications_out=findings)
    restored = resolve_required(result.statute.body, (("section", "37"), ("subsection", "2")))
    assert restored.text.startswith("Rahvakapitali obligatsioonid on nimelised ja pärandatavad.")
    assert "kehtetuks" not in restored.text
    assert resolve_required(result.statute.body, (("section", "37"), ("subsection", "3"))) == section("37").children[2]
    assert resolve_required(result.statute.body, (("section", "35"), ("subsection", "2"))).text.startswith(
        "Munitsipaalomandis oleva vara erastamist korraldab"
    )
    assert resolve_required(result.statute.body, (("section", "35_2"),)) == section("35_2")
    assert resolve_required(result.statute.body, (("section", "40"),)) == section("40")
    sibling_ops = [operation for operation in result.applied_ops if operation.target.path in (
        (("section", "38"),), (("section", "39"),),
    )]
    if sibling_order == "limited_table":
        assert not sibling_ops
        assert resolve_required(result.statute.body, (("section", "38"),)) == section("38")
        assert any(finding.kind == "ee_replay_unparsed_operation_skipped" and finding.blocking for finding in findings)
    else:
        assert [(operation.action, operation.target.path) for operation in sibling_ops] == [
            (StructuralAction.REPEAL, (("section", "38"),)),
            (StructuralAction.REPEAL, (("section", "39"),)),
        ]
        assert not findings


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



def test_archived_abbreviated_title_preserves_its_own_repeal_list() -> None:
    title = "Eesti NSV tsiviilkoodeks"
    amendment_id = "174795"
    if not _DEFAULT_RT_DB.is_file():
        pytest.skip("Riigi Teataja archive unavailable")
    with open_rt_archive(_DEFAULT_RT_DB, readonly=True) as archive:
        raw_amendment = archive.get(f"https://www.riigiteataja.ee/akt/{amendment_id}.xml")
        raw_other = archive.get("https://www.riigiteataja.ee/akt/33709.xml")
    assert raw_amendment and raw_other
    ops = parse_ee_amendment_ops(raw_amendment, f"ee/{amendment_id}", target_title=title)
    expected = [*range(162, 195), *range(206, 280), 299, 347, *range(350, 450), *range(452, 470), 474, 475, 477, 478]
    assert [(op.action, op.target.path) for op in ops] == [
        (StructuralAction.REPEAL, (("section", str(label)),)) for label in expected
    ]
    for rival in ("Eesti NSV töökoodeks", "Eesti NSV kriminaalkoodeks"):
        assert not parse_ee_amendment_ops(raw_amendment, f"ee/{amendment_id}", target_title=rival)
    live = IRStatute(statute_id="ee/code", title=title, body=IRNode(kind=IRNodeKind.BODY, children=tuple(
        IRNode(kind=IRNodeKind.SECTION, label=str(label), text=f"Jõus § {label}") for label in (162, 195, 478)
    )))
    selected = [op for op in ops if op.target.path in {(("section", "162"),), (("section", "478"),)}]
    result = apply_ee_ops_conserved(live, selected)
    assert len(result.applied_ops) == 2
    assert [(node.label, node.text) for node in result.statute.body.children] == [
        ("162", ""), ("195", "Jõus § 195"), ("478", ""),
    ]

    # Pärimisseadus § 174(1) independently uses the same abbreviation and
    # journals for a different range, 531–565. The full act's legacy HTML
    # work-selection route is separate from this exact clause test.
    xml = etree.fromstring(raw_other)
    html_block, = (element.text for element in xml.iter() if etree.QName(element).localname == "HTMLKonteiner")
    assert html_block
    html_body = etree.HTML(html_block)
    paragraphs = [
        " ".join("".join(str(part) for part in element.itertext()).split())
        for element in html_body.iter("p")
    ]
    original, = (
        text.removeprefix("(1) ")
        for text in paragraphs if "ENSV tsiviilkoodeksi" in text and "531–565" in text
    )
    operand, bound = strip_direct_target_title_prefix(original, title)
    assert bound and operand == "§-d 531–565 tunnistatakse kehtetuks."
    assert strip_direct_target_title_prefix(original, "Eesti NSV töökoodeks") == (original, False)


def test_archived_repeal_accounts_for_each_unlowered_independent_member() -> None:
    if not _DEFAULT_RT_DB.is_file():
        pytest.skip("Riigi Teataja archive unavailable")
    with open_rt_archive(_DEFAULT_RT_DB, readonly=True) as archive:
        raw = archive.get("https://www.riigiteataja.ee/akt/174795.xml")
    assert raw
    title = "Elamuseadus"
    ops = parse_ee_amendment_ops(raw, "ee/174795", target_title=title)
    mixed = [op for op in ops if op.raw_text.startswith("paragrahvid 1–6, § 8 punkt 3")]
    assert len([op for op in mixed if op.action is StructuralAction.REPEAL]) == 49
    assert {
        op.payload.attrs["unconsumed_text"]
        for op in mixed if op.action is StructuralAction.META and op.payload is not None
    } == {"section:8/item:3", "section:17/subsection:1"}



@pytest.mark.parametrize("qualifier", ["Ainult vormil", "Üksnes lisas 2"])
def test_archived_qualified_prefix_cannot_borrow_the_regulation_citation(qualifier: str) -> None:
    title = "Koolieelse lasteasutuse nõustamise tingimused ja kord sisehindamise küsimustes"
    intro = "<p>Haridus- ja teadusministri\n\n13. augusti 2009. a määruse nr 62"
    operation, = _archived_clause("113092012001", title, qualifier, transfer=(
        intro, f"<p>{qualifier} {intro[3:]}",
    ))
    assert operation.action is StructuralAction.META
    assert qualifier in operation.raw_text



def test_named_work_heading_cannot_strip_a_citation_inside_deletion_wording() -> None:
    operation, = _archived_clause("128052025001", "", "Arengu- ja humanitaarabi andmise tingimuse")
    assert operation.action is StructuralAction.TEXT_PATCH
    assert operation.target.path == (("section", "11"), ("subsection", "3"))
    assert operation.raw_text.startswith("paragrahvi 11 lõikest 3 jäetakse välja lauseosa")
    assert operation.text_patch is not None
    assert "Arengu- ja humanitaarabi andmise tingimused ja kord" in operation.text_patch.selector.match_text



def test_printed_regulation_heading_owns_the_following_journal_and_repeal() -> None:
    title = "Noteerimisnõuded"
    snippet = "§ 71 lõige 1 tunnistatakse kehtetuks."
    operation, = _archived_clause("109112010001", title, snippet)
    assert operation.action is StructuralAction.REPEAL
    assert operation.target.path == (("section", "71"), ("subsection", "1"))
    assert not _archived_clause("109112010001", "Eesti NSV töökoodeks", snippet)


@pytest.mark.parametrize(("head", "tail"), [
    ("Paragrahvi 14 lõikes 1", "."),
    ("Paragrahvi 14 lõike 1 tabelirea 2 tekstis", "."),
    ("Paragrahvi 14 lõike 1 veeru 2 lahtris", "."),
    ("Paragrahvi 14 lõike 1 tabelipealkirjas", "."),
    ("Paragrahvi 14 lõikes 1", " üksnes vormil."),
    ("Ainult vormil paragrahvi 14 lõikes 1", "."),
    ("Kui kinnitus on antud, paragrahvi 14 lõikes 1", "."),
    ("Paragrahvi 14 lõikes 1", " üksnes siis, kui kinnitus on antud."),
])
def test_archived_literal_substitution_requires_complete_body_scope(head: str, tail: str) -> None:
    title = "Riigisaladuse ja salastatud välisteabe kaitse kord"
    original = (
        "<p><b>54)</b> &bdquo;Riigisaladuse ja salastatud v&auml;listeabe kaitse korra&rdquo; "
        "lisa&#160;2 lisade loetelu punktis&#160;1\nasendatakse s&otilde;nad "
        "&bdquo;taotleja ankeedi lisa&rdquo; s&otilde;nadega &bdquo;pikendaja ankeet&rdquo;;</p>"
    )
    changed = f"{head} asendatakse sõna „vana” sõnaga „uus”{tail}"
    operation, = _archived_clause("114012011006", title, changed, transfer=(
        original, f"<p><b>54)</b> {changed}</p>",
    ))
    body = IRNode(kind=IRNodeKind.BODY, children=(
        IRNode(kind=IRNodeKind.SECTION, label="14", children=(
            IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="vana säte"),
            IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="vana säte"),
        )),
    ))
    base = IRStatute(statute_id="ee/proov", title=title, body=body)
    findings = []
    result = apply_ee_ops_conserved(base, [operation], adjudications_out=findings)
    if head == "Paragrahvi 14 lõikes 1" and tail == ".":
        assert len(result.applied_ops) == 1
        assert [node.text for node in result.statute.body.children[0].children] == ["uus säte", "vana säte"]
    else:
        assert result.statute == base and not result.applied_ops
        assert any(finding.blocking for finding in findings)


@pytest.mark.parametrize(("wording", "admitted"), [
    ("Paragrahvi 14 lõike 1 tabelis lisatakse punkt 2 järgmises sõnastuses: „2) uus.”", False),
    ("Paragrahvi 14 lõiget 1 täiendatakse tabelis punktiga 2 järgmises sõnastuses: „2) uus.”", False),
    ("Paragrahvi 14 lõige 1 sõnastatakse tabelis järgmiselt: „(1) uus.”", False),
    ("Paragrahvi 14 lõige 1 sõnastatakse järgmiselt: „(1) uus.” üksnes tabelis.", False),
    ("Paragrahvi 14 lõike 1 tabelirea 2 lahtris lisatakse punkt 2 järgmises sõnastuses: „2) uus.”", False),
    ("Paragrahvi 14 lõige 1 sõnastatakse järgmiselt: „(1) uus sõnastus tabelis.”", True),
    ("Paragrahvi 14 lõiget 1 täiendatakse punktiga 2 järgmises sõnastuses: „2) uus.”", True),
])
def test_archived_structural_instruction_cannot_address_body_through_a_table(
    wording: str, admitted: bool,
) -> None:
    title = "Riigisaladuse ja salastatud välisteabe kaitse kord"
    (operation,) = _archived_clause("114012011006", title, wording, transfer=(
        "<p><b>54)</b> &bdquo;Riigisaladuse ja salastatud v&auml;listeabe kaitse korra&rdquo; "
        "lisa&#160;2 lisade loetelu punktis&#160;1\nasendatakse s&otilde;nad "
        "&bdquo;taotleja ankeedi lisa&rdquo; s&otilde;nadega &bdquo;pikendaja ankeet&rdquo;;</p>",
        f"<p><b>54)</b> {wording}</p>",
    ))
    unchanged = IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="sõltumatu lõige")
    body = IRNode(kind=IRNodeKind.BODY, children=(
        IRNode(kind=IRNodeKind.SECTION, label="14", children=(
            IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="vana säte", children=(
                IRNode(kind=IRNodeKind.ITEM, label="1", text="alles olev punkt;"),
            )),
            unchanged,
        )),
    ))
    base = IRStatute(statute_id="ee/proov", title=title, body=body)
    findings = []
    result = apply_ee_ops_conserved(base, [operation], adjudications_out=findings)
    if admitted:
        assert len(result.applied_ops) == 1
        changed, sibling = result.statute.body.children[0].children
        assert sibling == unchanged
        if operation.action is StructuralAction.INSERT:
            assert [(child.label, child.text) for child in changed.children] == [
                ("1", "alles olev punkt;"), ("2", "uus."),
            ]
        else:
            assert changed.text == "uus sõnastus tabelis."
    else:
        assert result.statute == base and not result.applied_ops
        assert operation.witness_rule_id == "ee_unparsed_operation_clause"
        assert any(finding.blocking for finding in findings)


def test_archived_sentence_wording_changes_only_the_named_sentence() -> None:
    title = "Majandustegevuse seadustiku üldosa seadus"
    operation, = _archived_clause("102012025003", title, "§ 22 lõike 6 teises lauses")
    unaffected = IRNode(kind=IRNodeKind.SUBSECTION, label="5", text="Säte kaitseb rahvatervise huve.")
    named = IRNode(
        kind=IRNodeKind.SUBSECTION, label="6",
        text="Säte arvestab rahvatervise huve. Asutus tagab rahvatervise kaitse.",
    )
    base = IRStatute(statute_id="ee/proov", title=title, body=IRNode(
        kind=IRNodeKind.BODY, children=(
            IRNode(kind=IRNodeKind.SECTION, label="22", children=(unaffected, named)),
        ),
    ))
    result = apply_ee_ops_conserved(base, [operation])
    sibling, changed = result.statute.body.children[0].children
    assert len(result.applied_ops) == 1
    assert sibling == unaffected
    assert changed.text == "Säte arvestab rahvatervise huve. Asutus tagab rahvastiku tervise kaitse."


@pytest.mark.parametrize(("sid", "title", "section", "subsection", "old", "new"), [
    ("109112010001", "Perioodi 2007–2013 struktuuritoetuse väljamaksmise tingimused ja kord",
     "3", "1", "Eesti kroon", "euro"),
    ("1006309", "Lõhkematerjaliseadus", "1", "2", "Päästeameti", "riigi päästeasutuste"),
])
def test_archived_journal_scope_preserves_literal_wording_change(
    sid: str, title: str, section: str, subsection: str, old: str, new: str,
) -> None:
    snippet = f"§ {section} lõikes {subsection} asendatakse"
    operation, = _archived_clause(sid, title, snippet)
    assert operation.action is StructuralAction.TEXT_PATCH
    assert operation.target.path == (("section", section), ("subsection", subsection))
    base = IRStatute(statute_id="ee/proov", title=title, body=IRNode(
        kind=IRNodeKind.BODY, children=(
            IRNode(kind=IRNodeKind.SECTION, label=section, children=(
                IRNode(kind=IRNodeKind.SUBSECTION, label=subsection, text=f"Sätte sõnastus on {old}."),
            )),
        ),
    ))
    result = apply_ee_ops_conserved(base, [operation])
    assert len(result.applied_ops) == 1
    assert result.statute.body.children[0].children[0].text == f"Sätte sõnastus on {new}."
    rival_ops = _archived_clause(sid, "Eesti NSV töökoodeks", snippet)
    assert not any(op.text_patch and op.text_patch.selector.match_text == old for op in rival_ops)


def test_archived_wording_does_not_use_an_unbound_anchor_as_a_global_replacement() -> None:
    title = "Toetuse andmise tingimused ja kord rohevesiniku kasutuselevõtuks ühistranspordisektoris"
    operation, = _archived_clause("128052025010", title, "tehakse järgmine muudatus:")
    assert operation.payload is not None and "pärast sõna „kui”" in operation.payload.text
    base = IRStatute(statute_id="ee/proov", title=title, body=IRNode(
        kind=IRNodeKind.BODY, children=(
            IRNode(kind=IRNodeKind.SECTION, label="7", children=(
                IRNode(kind=IRNodeKind.SUBSECTION, label="2",
                       text="Tähtaeg on 31. mai, välja arvatud kui määrus näeb ette 31. mai."),
            )),
        ),
    ))
    findings = []
    result = apply_ee_ops_conserved(base, [operation], adjudications_out=findings)
    assert result.statute == base and not result.applied_ops
    assert [item.reason_code for item in result.skipped_items] == ["ee_replay_unparsed_operation_skipped"]
    assert any(finding.blocking for finding in findings)


@pytest.mark.parametrize(("wording", "admitted"), [
    ("asendatakse enne sõna „Teine” sõna „vana” sõnaga „uus”", False),
    ("enne sõna „Teine” asendatakse sõna „vana” sõnaga „uus”", False),
    ("asendatakse sõna „vana” sõnaga „uus” enne sõna „Teine”", False),
    ("pärast sõna „Teine” asendatakse sõna „vana” sõnaga „uus”", False),
    ("asendatakse pärast sõna „Teine” sõna „vana” sõnaga „uus”", False),
    ("asendatakse sõna „vana” pärast sõna „Teine” sõnaga „uus”", False),
    ("sõna „Teine” järel asendatakse sõna „vana” sõnaga „uus”", False),
    ("asendatakse peale sõna „Teine” sõna „vana” sõnaga „uus”", False),
    ("asendatakse sõna „vana” sõnadega „uus pärast sõna lõppu”", True),
])
def test_archived_clause_keeps_positional_wording_out_of_unbound_replay(wording: str, admitted: bool) -> None:
    title = "Riigisaladuse ja salastatud välisteabe kaitse kord"
    original = (
        "<p><b>54)</b> &bdquo;Riigisaladuse ja salastatud v&auml;listeabe kaitse korra&rdquo; "
        "lisa&#160;2 lisade loetelu punktis&#160;1\nasendatakse s&otilde;nad "
        "&bdquo;taotleja ankeedi lisa&rdquo; s&otilde;nadega &bdquo;pikendaja ankeet&rdquo;;</p>"
    )
    changed = f"Paragrahvi 14 lõikes 1 {wording}."
    operation, = _archived_clause("114012011006", title, wording, transfer=(
        original, f"<p><b>54)</b> {changed}</p>",
    ))
    base = IRStatute(statute_id="ee/proov", title=title, body=IRNode(
        kind=IRNodeKind.BODY, children=(
            IRNode(kind=IRNodeKind.SECTION, label="14", children=(
                IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Esimene vana. Teine vana."),
                IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="Sõltumatu vana."),
            )),
        ),
    ))
    findings = []
    result = apply_ee_ops_conserved(base, [operation], adjudications_out=findings)
    if admitted:
        assert len(result.applied_ops) == 1
        assert "uus pärast sõna lõppu" in result.statute.body.children[0].children[0].text
        assert result.statute.body.children[0].children[1].text == "Sõltumatu vana."
    else:
        assert result.statute == base and not result.applied_ops
        assert operation.payload is not None and changed in operation.payload.text
        assert any(finding.blocking for finding in findings)


def test_archived_insertion_anchor_belongs_to_its_own_verb_before_a_replacement() -> None:
    title = "Tööstusomandi õiguskorralduse aluste seadus"
    operations = _archived_clause("106012023002", title, "kaebust läbivaatav")
    base = IRStatute(statute_id="ee/proov", title=title, body=IRNode(
        kind=IRNodeKind.BODY, children=(
            IRNode(kind=IRNodeKind.SECTION, label="40_2", children=(
                IRNode(kind=IRNodeKind.SUBSECTION, label="1",
                       text="Esiteks otsustatakse vaidlus. Kui põhjendatud, võib esimees otsustada."),
            )),
        ),
    ))
    result = apply_ee_ops_conserved(base, operations)
    assert len(result.applied_ops) == 2
    assert result.statute.body.children[0].children[0].text == (
        "Esiteks otsustatakse vaidlus. Kui põhjendatud, võib kaebust läbivaatav koosseisu eesistuja otsustada."
    )


@pytest.mark.parametrize("suffix", [".", " pärast sõna „Teine”."])
def test_unnumbered_regulation_replacement_keeps_its_phrase_anchor(suffix: str) -> None:
    sid = "104112020001"
    title = "Mahepõllumajandusliku tootmise nõuded"
    lead = f"Põllumajandusministri 20. veebruari 2009. a määruses nr 25 „{title}” "
    original = (
        lead + "asendatakse sõna „Põllumajandusamet” ning sõnad „Veterinaar- ja Toiduamet” "
        "sõnadega „Põllumajandus- ja Toiduamet” vastavas käändes."
    )
    shortened = "asendatakse sõna „Põllumajandusamet” sõnaga „keskus”"
    operation, = _archived_clause(sid, title, shortened, transfer=(original, lead + shortened + suffix))
    base = IRStatute(statute_id="ee/proov", title=title, body=IRNode(
        kind=IRNodeKind.BODY, children=(
            IRNode(kind=IRNodeKind.SECTION, label="1", text="Esimene Põllumajandusamet. Teine Põllumajandusamet."),
        ),
    ))
    findings = []
    result = apply_ee_ops_conserved(base, [operation], adjudications_out=findings)
    if suffix == ".":
        assert len(result.applied_ops) == 1
        assert result.statute.body.children[0].text == "Esimene keskus. Teine keskus."
    else:
        assert result.statute == base and not result.applied_ops
        assert operation.payload is not None and suffix in operation.payload.text
        assert any(finding.blocking for finding in findings)


@pytest.mark.parametrize(
    "transfer",
    [
        "",
        "wrong_work_title",
        "wrong_instrument_number",
        "wrong_journal",
        "extra_work",
        "extra_tail",
        "preamble_condition",
    ],
)
@pytest.mark.skipif(not _DEFAULT_RT_DB.is_file(), reason="Riigi Teataja archive unavailable")
def test_dated_quoted_regulation_chapeau_requires_actual_published_work(
    transfer: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.estonia import replay

    amend_id = "127122011008"
    with open_rt_archive(readonly=True) as archive:
        original = fetch_rt_xml(amend_id, archive)
        base = parse_ee_statute(fetch_rt_xml("109092011004", archive), "ee/109092011004")
        if transfer:
            root = etree.fromstring(original)
            block = root.find("{*}sisu/{*}sisuTekst/{*}HTMLKonteiner")
            assert block is not None and block.text
            if transfer == "extra_work":
                block.text += (
                    "<p>Kultuuriministri 22. detsembri 2023. a määrust nr 28 "
                    "„Tartu Kunstimuuseumi tegevuse lõpetamine” muudetakse järgmiselt:</p>"
                    "<p><b>6)</b> paragrahvis 3 asendatakse arv „229 843 357” arvuga „1”;</p>"
                )
            elif transfer == "extra_tail":
                block.text += " Ainult ministri nõusolekul."
            elif transfer == "preamble_condition":
                basis = root.find("{*}sisu/{*}preambul/{*}tavatekst")
                assert basis is not None and basis.text
                basis.text += " Muudatused jõustuvad ainult ministri nõusolekul."
            else:
                old, new = {
                    "wrong_work_title": ("tasandusfondi", "teise fondi"),
                    "wrong_instrument_number": ("määrust nr 33", "määrust nr 34"),
                    "wrong_journal": ("09.09.2011", "08.09.2011"),
                }[transfer]
                assert old in block.text
                block.text = block.text.replace(old, new, 1)
            changed = etree.tostring(root)

            def fetch(source: str, store=None) -> bytes:
                return changed if source == amend_id else fetch_rt_xml(source, store)

            monkeypatch.setattr(replay, "fetch_rt_xml", fetch)
        result = replay_ee_to_pit("109092011004", "2011-12-30", archive, oracle_id="127122011011")
    assert result.error is None
    assert result.replayed is not None and result.oracle is not None
    addresses = (
        (("chapter", "1"), ("section", "3")),
        *((("chapter", "3"), ("section", "18"), ("subsection", n)) for n in ("1", "2", "3")),
    )
    for path in addresses:
        expected = resolve_required((base if transfer else result.oracle).body, path)
        actual = resolve_required(result.replayed.body, path)
        # The predecessor and this reader both join the currency word to the
        # amount in one paragraph. Compare the authored amount independently.
        assert re.sub(r"(?<=\d) (?=eurot\b)", "", actual.text) == re.sub(
            r"(?<=\d) (?=eurot\b)", "", expected.text,
        )
        assert tuple(child.text for child in actual.children) == tuple(child.text for child in expected.children)
    if transfer:
        assert all(op.action is StructuralAction.META for op in result.compiled_ops)
        assert any(f.kind == "ee_replay_unparsed_operation_skipped" and f.blocking for f in result.adjudications)
    else:
        assert [op.action for op in result.compiled_ops] == [StructuralAction.TEXT_PATCH] * 4 + [StructuralAction.META]
        assert any(f.kind == "ee_replay_meta_non_body_skipped" and f.blocking for f in result.adjudications)


@pytest.mark.parametrize(
    "transfer",
    ["", "number", "incomplete_target_number", "target_date_suffix", "before_content", "after_content", "preamble", "heading",
     "article_note", "future_application", "late_reference", "extra_full_stop", "large_target_attachment",
     "malformed_after_attachment", "duplicate_metadata_after_attachment", "target_dtd", "large_retained_metadata"],
)
@pytest.mark.skipif(not _DEFAULT_RT_DB.is_file(), reason="Riigi Teataja archive unavailable")
def test_one_printed_regulation_change_binds_its_complete_body_clause(transfer: str) -> None:
    with open_rt_archive(readonly=True) as archive:
        original = fetch_rt_xml("102022024008", archive)
        base_xml = fetch_rt_xml("109012024034", archive)
        oracle = parse_ee_statute(fetch_rt_xml("102022024009", archive), "ee/102022024009")
    base = parse_ee_statute(base_xml, "ee/109012024034")
    restriction = "Järgmist muudatust kohaldatakse üksnes ministri nõusolekul."
    if transfer == "number":
        before = "määruses nr 28".encode()
        assert original.count(before) == 1
        original = original.replace(before, "määruses nr 38".encode())
    elif transfer in {"incomplete_target_number", "target_date_suffix"}:
        target = etree.fromstring(base_xml)
        if transfer == "incomplete_target_number":
            number = target.find("{*}metaandmed/{*}vastuvoetud/{*}aktiNr")
            assert number is not None and number.text == "28"
            etree.SubElement(number, "suffix").text = "1"
        else:
            day = target.find("{*}metaandmed/{*}vastuvoetud/{*}aktikuupaev")
            assert day is not None and day.text == "2023-12-22"
            day.text += " kuni 2024-12-22"
        base_xml = etree.tostring(target)
    elif transfer in {
        "large_target_attachment", "malformed_after_attachment", "duplicate_metadata_after_attachment",
        "target_dtd", "large_retained_metadata",
    }:
        target = etree.fromstring(base_xml)
        metadata = target.find("{*}metaandmed")
        assert metadata is not None
        if transfer == "large_retained_metadata":
            etree.SubElement(metadata, "note").text = "a" * (2 * 1024**2)
        else:
            # The real RT 1002444 has multiple large fail segments in its
            # lisaViide siblings, separate from the metadata above.
            attachment = etree.SubElement(target, "lisaViide")
            etree.SubElement(attachment, "fail").text = "a" * (11 * 1024**2)
        if transfer == "duplicate_metadata_after_attachment":
            target.append(deepcopy(metadata))
        base_xml = etree.tostring(target)
        if transfer == "malformed_after_attachment":
            end = base_xml.rindex(b"</")
            base_xml = base_xml[:end] + b"<truncated" + base_xml[end:]
        if transfer == "target_dtd":
            base_xml = b'<!DOCTYPE akt SYSTEM "unused.dtd">' + base_xml
    elif transfer and transfer != "late_reference":
        root = etree.fromstring(original)
        body = root.find("{*}sisu")
        assert body is not None
        paragraphs = body.findall("{*}paragrahv")
        if transfer in {"before_content", "after_content"}:
            content = paragraphs[0].find("{*}sisuTekst")
            assert content is not None
            sibling = etree.Element(content.tag.replace("sisuTekst", "tavatekst"))
            sibling.text = restriction
            content.insert(0 if transfer == "before_content" else 1, sibling)
        elif transfer == "preamble":
            preamble = body.find("{*}preambul/{*}tavatekst")
            assert preamble is not None and preamble.text
            preamble.text += " " + restriction
        elif transfer == "heading":
            name = root.find("{*}aktinimi/{*}nimi")
            assert name is not None and len(name) == 1
            name.append(deepcopy(name[0]))
        elif transfer in {"article_note", "future_application"}:
            application = paragraphs[1].find("{*}sisuTekst/{*}tavatekst")
            assert application is not None and application.text and "Paragrahvi 1" in application.text
            application.text = (
                application.text.replace("Paragrahvi 1", "Paragrahvi 8") if transfer == "article_note"
                else application.text.replace("2024. aasta", "2026. aasta")
            )
        else:
            html = paragraphs[0].find("{*}sisuTekst/{*}HTMLKonteiner")
            assert html is not None and html.text and "muudatus:" in html.text
            html.text = html.text.replace("muudatus:", "muudatus.")
        original = etree.tostring(root)
    operations = parse_ee_amendment_ops(
        original, "ee/102022024008", target_title=base.title,
        target_statute=base, target_source_xml=base_xml,
        ref_effective="2024-02-06" if transfer == "late_reference" else "",
    )
    findings = []
    result = apply_ee_ops_conserved(base, operations, adjudications_out=findings)
    path = (("section", "3"),)
    supported = transfer in {"", "large_target_attachment"}
    expected = resolve_required((oracle if supported else base).body, path)
    actual = resolve_required(result.statute.body, path)
    assert tuple(child.text for child in actual.children) == tuple(child.text for child in expected.children)
    if supported:
        assert [(op.action, op.target.path) for op in result.applied_ops] == [(StructuralAction.TEXT_PATCH, path)]
        assert operations[0].source is not None and operations[0].source.effective == "2024-02-05"
    else:
        assert not result.applied_ops
        assert any(f.kind == "ee_replay_unparsed_operation_skipped" and f.blocking for f in findings)


@pytest.mark.skipif(not _DEFAULT_RT_DB.is_file(), reason="Riigi Teataja archive unavailable")
def test_publication_matches_original_with_large_printed_attachments() -> None:
    from lawvm.estonia.target_resolution import _EECitedRegulation, _ee_target_publication_matches

    with open_rt_archive(readonly=True) as archive:
        original = fetch_rt_xml("1002444", archive)
    cited = _EECitedRegulation(
        "vabariigi valitsuse 28. veebruari 2006. a nr 59",
        "Hoiualade kaitse alla võtmine Lääne maakonnas",
        "e", "",
    )
    assert _ee_target_publication_matches(original, cited, "RT I, 21.03.2006, 92")
    assert not _ee_target_publication_matches(original, cited, "RT I, 21.03.2006, 93")


@pytest.mark.parametrize(
    ("before", "after", "sections"),
    [
        ("115092015022", "101092020003", ("3",)),
        ("110112017019", "101092020004", ("3", "15")),
        ("113022019002", "101092020005", ("5",)),
        ("131032015017", "101092020006", ("3",)),
        ("116032018003", "101092020007", ("5",)),
    ],
)
@pytest.mark.skipif(not _DEFAULT_RT_DB.is_file(), reason="Riigi Teataja archive unavailable")
def test_each_omnibus_regulation_keeps_its_own_printed_target(
    before: str, after: str, sections: tuple[str, ...],
) -> None:
    with open_rt_archive(readonly=True) as archive:
        source = fetch_rt_xml("101092020002", archive)
        base_raw = fetch_rt_xml(before, archive)
        oracle = parse_ee_statute(fetch_rt_xml(after, archive), f"ee/{after}")
    base = parse_ee_statute(base_raw, f"ee/{before}")
    operations = parse_ee_amendment_ops(
        source, "ee/101092020002", target_title=base.title, target_statute=base, target_source_xml=base_raw,
    )
    result = apply_ee_ops_conserved(base, operations)
    assert [(op.action, op.target.path) for op in result.applied_ops] == [
        (StructuralAction.TEXT_PATCH, (("section", section),)) for section in sections
    ]
    for section in sections:
        assert _published_section_text(result.statute, section) == _published_section_text(oracle, section)


def _published_section_text(statute: IRStatute, section: str) -> tuple[str, ...]:
    path = find_unique(statute.body, "section", section)
    assert path is not None
    node = resolve_required(statute.body, path)
    return (node.text, *(child.text for child in node.children))


@pytest.mark.parametrize(
    "transfer",
    ["", "duplicate_heading", "citation", "adjacent_condition", "preamble",
     "future_application", "impossible_application", "content_before_publication"],
)
@pytest.mark.skipif(not _DEFAULT_RT_DB.is_file(), reason="Riigi Teataja archive unavailable")
def test_dated_omnibus_regulation_requires_a_complete_printed_group(
    transfer: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.estonia import replay

    source_id, before, after = "101092020002", "113022019002", "101092020005"
    with open_rt_archive(readonly=True) as archive:
        original = fetch_rt_xml(source_id, archive)
        base = parse_ee_statute(fetch_rt_xml(before, archive), f"ee/{before}")
        if transfer:
            root = etree.fromstring(original)
            body = root.find("{*}sisu")
            assert body is not None
            paragraphs = body.findall("{*}paragrahv")
            chosen = paragraphs[2]
            official_heading = chosen.find("{*}paragrahvPealkiri")
            restriction = " Järgmist muudatust kohaldatakse üksnes ministri nõusolekul."
            assert official_heading is not None and official_heading.text
            if transfer == "duplicate_heading":
                competing = paragraphs[1].find("{*}paragrahvPealkiri")
                assert competing is not None
                competing.text = official_heading.text
            elif transfer == "citation":
                assert " nr " in official_heading.text
                official_heading.text = official_heading.text.replace(" nr ", " nr 9", 1)
            elif transfer == "adjacent_condition":
                last = chosen.findall("{*}sisuTekst")[-1]
                unowned = etree.SubElement(last, last.tag.replace("sisuTekst", "tavatekst"))
                unowned.text = restriction.strip()
            elif transfer in {"future_application", "impossible_application", "content_before_publication"}:
                timing = paragraphs[-1].find("{*}sisuTekst/{*}tavatekst")
                assert timing is not None and timing.text
                if transfer == "future_application":
                    timing.text = timing.text.replace("2018. aasta", "2027. aasta")
                elif transfer == "impossible_application":
                    timing.text = timing.text.replace("1. septembrist", "31. veebruarist")
                else:
                    effective = root.find("{*}metaandmed/{*}kehtivus/{*}kehtivuseAlgus")
                    assert effective is not None
                    effective.text = "2018-09-03+03:00"
            else:
                preamble = body.find("{*}preambul/{*}tavatekst")
                assert preamble is not None and preamble.text
                preamble.text += restriction
            changed = etree.tostring(root)

            def fetch(source: str, store=None) -> bytes:
                return changed if source == source_id else fetch_rt_xml(source, store)

            monkeypatch.setattr(replay, "fetch_rt_xml", fetch)
        result = replay_ee_to_pit(before, "2020-09-04", archive, oracle_id=after)
    assert result.error is None and result.replayed is not None and result.oracle is not None
    assert _published_section_text(result.replayed, "5") == _published_section_text(base if transfer else result.oracle, "5")
    if transfer:
        assert all(op.action is StructuralAction.META for op in result.compiled_ops)
        assert any(f.kind == "ee_replay_unparsed_operation_skipped" and f.blocking for f in result.adjudications)
        if transfer in {"future_application", "impossible_application", "content_before_publication"}:
            assert any(
                op.payload is not None and op.payload.attrs["parser_action"] == "regulation_commencement"
                for op in result.compiled_ops
            )
    else:
        assert source_id in result.amendments_applied
        operation, = result.compiled_ops
        assert operation.source is not None and operation.source.effective == "2020-09-04"


@pytest.mark.parametrize(
    "transfer",
    ["", "both_citations", "extra_content", "foreign_tail", "preamble", "late_commencement",
     "impossible_commencement", "competing_reference", "broken_item_punctuation", "unclosed_item"],
)
@pytest.mark.skipif(not _DEFAULT_RT_DB.is_file(), reason="Riigi Teataja archive unavailable")
def test_dated_regulation_title_alias_keeps_its_issued_identity_and_scope(
    transfer: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.estonia import replay

    source_id, before, after = "118072025001", "122042022003", "118072025011"
    with open_rt_archive(readonly=True) as archive:
        original = fetch_rt_xml(source_id, archive)
        base = parse_ee_statute(fetch_rt_xml(before, archive), f"ee/{before}")
        if transfer:
            root = etree.fromstring(original)
            body = root.find("{*}sisu")
            assert body is not None
            para = body.findall("{*}paragrahv")[6]
            heading = para.find("{*}paragrahvPealkiri")
            content = para.find("{*}sisuTekst")
            assert heading is not None and heading.text and content is not None
            restriction = "Järgmist muudatust kohaldatakse üksnes ministri nõusolekul."
            if transfer == "foreign_tail":
                other = body.findall("{*}paragrahv")[5].find("{*}sisuTekst/{*}HTMLKonteiner")
                assert other is not None and other.text
                other.text += f"<p>{restriction}</p>"
            elif transfer == "both_citations":
                html = content.find("{*}HTMLKonteiner")
                assert html is not None and html.text and "nr 41" in heading.text and "nr 41" in html.text
                heading.text = heading.text.replace("nr 41", "nr 91")
                html.text = html.text.replace("nr 41", "nr 91")
            elif transfer in {"late_commencement", "impossible_commencement", "competing_reference"}:
                note = body.findall("{*}paragrahv")[-1].find("{*}sisuTekst/{*}tavatekst")
                assert note is not None and note.text
                note.text = note.text.replace(
                    "1. augustil 2025.",
                    "31. veebruaril 2025." if transfer == "impossible_commencement" else "1. augustil 2027.",
                )
                if transfer == "competing_reference":
                    effective = root.find("{*}metaandmed/{*}kehtivus/{*}kehtivuseAlgus")
                    assert effective is not None
                    effective.text = "2027-08-01"
            elif transfer in {"broken_item_punctuation", "unclosed_item"}:
                html = content.find("{*}HTMLKonteiner")
                assert html is not None and html.text
                html.text = (
                    html.text.replace("sõnastatakse järgmiselt:", "sõnastatakse järgmiselt.")
                    if transfer == "broken_item_punctuation" else html.text.removesuffix("</p>")
                )
            else:
                container = content if transfer == "extra_content" else body.find("{*}preambul")
                assert container is not None
                extra = etree.SubElement(container, content.tag.replace("sisuTekst", "tavatekst"))
                extra.text = restriction
            changed = etree.tostring(root)

            def fetch(source: str, store=None) -> bytes:
                return changed if source == source_id else fetch_rt_xml(source, store)

            monkeypatch.setattr(replay, "fetch_rt_xml", fetch)
        result = replay_ee_to_pit(before, "2025-08-01", archive, oracle_id=after)
    if transfer:
        assert any(f.kind == "ee_replay_unparsed_operation_skipped" and f.blocking for f in result.adjudications)
        if transfer in {"late_commencement", "impossible_commencement", "competing_reference"}:
            assert any(
                op.payload is not None and op.payload.attrs.get("parser_action") == "regulation_commencement"
                for op in result.compiled_ops
            )
    else:
        assert result.error is None
    assert result.replayed is not None and result.oracle is not None
    expected = base if transfer else result.oracle
    for item in ("3", "4"):
        path = (("section", "2"), ("subsection", "2"), ("item", item))
        assert resolve_required(result.replayed.body, path).text == resolve_required(expected.body, path).text
