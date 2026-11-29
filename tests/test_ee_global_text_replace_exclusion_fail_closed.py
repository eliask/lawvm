"""Statute-wide EE text replacements with an exception list that is not read completely.

A clause such as ``seaduse tekstis, välja arvatud § 5 lõikes 2 ja § 7 lõike 1
punktis 3, asendatakse sõna …`` names provisions the replacement must not
touch. When any part of that list is not one of the recognised exclusion
shapes, lowering the replacement with the rest of the list would rewrite an
excepted provision. The parser keeps the whole clause as an unparsed-clause
residual (``ee_global_text_replace_exclusion_unconsumed``) and replay rejects it.
"""

import pytest

from lawvm.core.ir import IRNode, IRStatute, LegalOperation, OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.estonia.fetch import _DEFAULT_RT_DB, open_rt_archive
from lawvm.estonia.grafter import EEApplyResult, apply_ee_ops_conserved, parse_ee_amendment_ops
from lawvm.estonia.peg import extract_ee_ops
from lawvm.replay_adjudication import CompileAdjudication

_RULE_ID = "ee_global_text_replace_exclusion_unconsumed"
_SOURCE = OperationSource(statute_id="ee/exclusion-probe", title="Proovi seadus")


def _amendment_xml(item_text: str) -> bytes:
    return (
        '<oigusakt xmlns="muutmisseadus_1_10.02.2010"><sisu><paragrahv>'
        "<paragrahvNr>1</paragrahvNr>"
        "<paragrahvPealkiri>Proovi seaduse muutmine</paragrahvPealkiri>"
        "<sisuTekst><tavatekst>Proovi seaduses tehakse järgmised muudatused:</tavatekst></sisuTekst>"
        "<sisuTekst><HTMLKonteiner><![CDATA["
        f"<p><b>1)</b> {item_text}</p>"
        "<p><b>2)</b> paragrahv 9 tunnistatakse kehtetuks.</p>"
        "]]></HTMLKonteiner></sisuTekst>"
        "</paragrahv></sisu></oigusakt>"
    ).encode()


def _statute() -> IRStatute:
    def sec(label: str, *children: IRNode) -> IRNode:
        return IRNode(kind=IRNodeKind.SECTION, label=label, children=children)

    def sub(label: str, text: str, *children: IRNode) -> IRNode:
        return IRNode(kind=IRNodeKind.SUBSECTION, label=label, text=text, children=children)

    def item(label: str, text: str) -> IRNode:
        return IRNode(kind=IRNodeKind.ITEM, label=label, text=text)

    return IRStatute(
        statute_id="ee/proovi",
        title="Proovi seadus",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                sec("5", sub("1", "Amet otsustab."), sub("2", "Amet teatab.")),
                sec("7", sub("1", "Loetelu:", item("1", "amet kontrollib;"), item("3", "amet registreerib."))),
                sec("9", sub("1", "Amet lõpetab.")),
            ),
        ),
    )


def _texts(node: IRNode) -> list[str]:
    out = [node.text] if node.text else []
    for child in node.children:
        out.extend(_texts(child))
    return out


def _replay(item_text: str) -> tuple[list[str], list[CompileAdjudication], EEApplyResult]:
    ops = parse_ee_amendment_ops(
        _amendment_xml(item_text),
        "ee/exclusion-amendment",
        target_title="Proovi seadus",
    )
    adjudications: list[CompileAdjudication] = []
    result = apply_ee_ops_conserved(_statute(), ops, adjudications_out=adjudications)
    return _texts(result.statute.body), adjudications, result


def test_unread_exception_rejects_the_whole_replacement_through_replay() -> None:
    texts, adjudications, result = _replay(
        "seaduse tekstis, välja arvatud § 5 lõikes 2 ja § 7 lõike 1 punktis 3, "
        "asendatakse sõna „amet” sõnaga „keskus”;"
    )

    # The excepted item keeps its text; so does every other unit, because the
    # replacement is not lowered with a partial exception set.
    assert "amet registreerib." in texts
    assert "Amet otsustab." in texts
    assert "Keskus otsustab." not in texts
    # The other instruction of the same act still applies.
    assert "Amet lõpetab." not in texts

    rejected = [item for item in result.skipped_items if item.item.witness_rule_id == _RULE_ID]
    assert len(rejected) == 1
    assert rejected[0].reason_code == "ee_replay_unparsed_operation_skipped"
    residual = rejected[0].item
    assert residual.action is StructuralAction.META
    assert residual.payload is not None
    assert residual.payload.attrs["source_family"] == "ee_unparsed_operation_clause"
    assert residual.payload.attrs["residual_rule"] == _RULE_ID
    assert residual.payload.attrs["unconsumed_text"] == "§ 7 lõike 1 punktis 3"
    assert "välja arvatud § 5 lõikes 2 ja § 7 lõike 1 punktis 3" in residual.payload.text
    skipped = [a for a in adjudications if a.op_id == residual.op_id]
    assert [a.kind for a in skipped] == ["ee_replay_unparsed_operation_skipped"]
    assert skipped[0].blocking is True


def test_fully_read_exception_list_still_lowers_with_its_exclusions() -> None:
    texts, adjudications, result = _replay(
        "seaduse tekstis, välja arvatud § 5 lõikes 2 ja § 7, asendatakse sõna „amet” sõnaga „keskus”;"
    )

    assert "Keskus otsustab." in texts
    assert "Amet teatab." in texts
    assert "amet registreerib." in texts
    assert not [item for item in result.skipped_items if item.item.witness_rule_id == _RULE_ID]
    assert not [a for a in adjudications if a.kind == "ee_replay_unparsed_operation_skipped"]


@pytest.mark.parametrize(
    ("clause", "unconsumed"),
    [
        # An item shape the exclusion grammar does not read.
        (
            "1) seaduse tekstis, välja arvatud § 5 lõikes 2 ja § 7 punktis 3, "
            "asendatakse sõna „amet” sõnaga „keskus”;",
            "§ 7 punktis 3",
        ),
        # A chapter in the list: the period used to keep the clause out of the
        # statute-wide branch, and the excepted references became targets.
        (
            "1) seaduse tekstis, välja arvatud § 5 lõikes 2 ja 9. peatükis, "
            "asendatakse sõna „amet” sõnaga „keskus”;",
            "§ 5 lõikes 2 ja 9. peatükis",
        ),
        # The exception follows the replacement instead of preceding it.
        (
            "1) seaduse tekstis asendatakse sõna „amet” sõnaga „keskus”, välja arvatud § 7;",
            "välja arvatud § 7;",
        ),
        # Leading text that is not a provision of this act.
        (
            "1) seaduse tekstis, välja arvatud riigilõivuseaduse § 7, "
            "asendatakse sõna „amet” sõnaga „keskus”;",
            "riigilõivuseaduse § 7",
        ),
    ],
)
def test_unread_exception_shapes_lower_to_one_residual(clause: str, unconsumed: str) -> None:
    ops = extract_ee_ops(clause, _SOURCE)

    assert [(op.action, op.witness_rule_id) for op in ops] == [(StructuralAction.META, _RULE_ID)]
    assert ops[0].payload is not None
    assert ops[0].payload.attrs["unconsumed_text"] == unconsumed


@pytest.mark.parametrize(
    ("clause", "exclude_paths", "exclude_heading_paths"),
    [
        (
            "1) seaduse tekstis, välja arvatud §-des 5 ja 7, asendatakse sõna „amet” sõnaga „keskus”;",
            ((("section", "5"),), (("section", "7"),)),
            None,
        ),
        (
            "1) seaduse tekstis, välja arvatud § 5 lõigetes 1–3 ning § 12 pealkirjas, "
            "asendatakse sõna „amet” sõnaga „keskus”;",
            (
                (("section", "5"), ("subsection", "1")),
                (("section", "5"), ("subsection", "2")),
                (("section", "5"), ("subsection", "3")),
            ),
            ((("section", "12"),),),
        ),
    ],
)
def test_read_exception_shapes_lower_to_the_replacement(
    clause: str,
    exclude_paths: tuple[tuple[tuple[str, str], ...], ...],
    exclude_heading_paths: tuple[tuple[tuple[str, str], ...], ...] | None,
) -> None:
    ops = extract_ee_ops(clause, _SOURCE)

    assert [op.action for op in ops] == [StructuralAction.TEXT_PATCH]
    assert ops[0].payload is not None
    assert ops[0].payload.attrs["exclude_paths"] == exclude_paths
    assert ops[0].payload.attrs.get("exclude_heading_paths") == exclude_heading_paths


requires_rt_archive = pytest.mark.skipif(
    not _DEFAULT_RT_DB.exists(), reason="Riigi Teataja Farchive absent"
)


def _archived_amendment_ops(akt_viide: str, target_title: str) -> list[LegalOperation]:
    archive = open_rt_archive(_DEFAULT_RT_DB, readonly=True)
    xml = archive.get(f"https://www.riigiteataja.ee/akt/{akt_viide}.xml")
    assert xml, f"archived source missing for {akt_viide}"
    return parse_ee_amendment_ops(xml, f"ee/{akt_viide}", target_title=target_title)


@requires_rt_archive
@pytest.mark.parametrize(
    ("akt_viide", "target_title", "unconsumed"),
    [
        # Act 128062014060 § 5 p 1: "määruse tekstis, välja arvatud § 33 lõike 3
        # punktis 5, § 34 lõike 3 punktis 2 ja § 45 lõike 3 punktis 5, asendatakse
        # läbivalt sõna „järelevalveametnik” …" — item-scoped exceptions.
        (
            "128062014060",
            "Suu- ja sõrataudi tõrje eeskiri",
            "§ 33 lõike 3 punktis 5; § 34 lõike 3 punktis 2; § 45 lõike 3 punktis 5",
        ),
        # Act 119052016018 § 1 p 1: "määruses asendatakse läbivalt, välja arvatud
        # § 2 lõike 5¹ esimeses lauses, sõna „toll“ …" — sentence-scoped exception
        # placed after the verb.
        (
            "119052016018",
            "Ühendusevälise riigi füüsilisele isikule võõrandatava kauba ekspordina käsitamise kord",
            "välja arvatud § 2 lõike 5 1 esimeses lauses, sõna „toll“ tekstiosaga "
            "„toll või Politsei– ja Piirivalveamet“ vastavas käändes;",
        ),
    ],
)
def test_real_unread_exceptions_keep_the_replacement_as_a_residual(
    akt_viide: str, target_title: str, unconsumed: str
) -> None:
    ops = _archived_amendment_ops(akt_viide, target_title)

    residuals = [op for op in ops if op.witness_rule_id == _RULE_ID]
    assert len(residuals) == 1
    assert residuals[0].action is StructuralAction.META
    assert residuals[0].payload is not None
    assert " ".join(str(residuals[0].payload.attrs["unconsumed_text"]).split()) == unconsumed
    # No statute-wide rewrite of the same word survives next to the residual.
    old_word = "järelevalveametnik" if akt_viide == "128062014060" else "toll"
    assert not [
        op
        for op in ops
        if op.action is StructuralAction.TEXT_PATCH
        and not op.target.path
        and op.payload is not None
        and op.payload.attrs.get("old_text") == old_word
    ]


@requires_rt_archive
@pytest.mark.parametrize(
    ("akt_viide", "target_title", "old_text", "exclude_paths"),
    [
        # Act 108122020001 § 1 p 1: "seaduses, välja arvatud § 5 lõikes 3, § 7
        # lõikes 5, § 9 lõikes 1, §-des 10 ja 14, § 19¹ lõigetes 2, 5 ja 6 ning
        # § 19² lõikes 3, asendatakse sõnad „Põllumajandusamet” ning …".
        (
            "108122020001",
            "Mahepõllumajanduse seadus",
            "Põllumajandusamet",
            (
                (("section", "10"),),
                (("section", "14"),),
                (("section", "19_1"), ("subsection", "2")),
                (("section", "19_1"), ("subsection", "5")),
                (("section", "19_1"), ("subsection", "6")),
                (("section", "19_2"), ("subsection", "3")),
                (("section", "5"), ("subsection", "3")),
                (("section", "7"), ("subsection", "5")),
                (("section", "9"), ("subsection", "1")),
            ),
        ),
        # Act 128062014060 § 4 p 1: "määruse tekstis, välja arvatud §-s 27,
        # asendatakse läbivalt sõna „järelevalveametnik” …".
        (
            "128062014060",
            "Sigade klassikalise katku ja sigade aafrika katku tõrje eeskiri",
            "järelevalveametnik",
            ((("section", "27"),),),
        ),
    ],
)
def test_real_read_exceptions_lower_with_their_exclusions(
    akt_viide: str,
    target_title: str,
    old_text: str,
    exclude_paths: tuple[tuple[tuple[str, str], ...], ...],
) -> None:
    ops = _archived_amendment_ops(akt_viide, target_title)

    assert not [op for op in ops if op.witness_rule_id == _RULE_ID]
    rewrites = [
        op
        for op in ops
        if op.action is StructuralAction.TEXT_PATCH
        and not op.target.path
        and op.payload is not None
        and op.payload.attrs.get("old_text") == old_text
    ]
    assert len(rewrites) == 1
    assert rewrites[0].payload is not None
    # The clause-read exclusions come first; the grafter may append exclusions
    # it infers from later operations of the same act (e.g. § 14 lõige 2 in
    # act 108122020001), which this reader does not own.
    read_paths = rewrites[0].payload.attrs["exclude_paths"][: len(exclude_paths)]
    assert read_paths == exclude_paths


def test_exception_words_inside_nested_quoted_payload_do_not_reject() -> None:
    # "välja arvatud" inside a quoted payload that itself contains a quote is
    # payload text, not an exception of the replacement.
    ops = extract_ee_ops(
        "1) seaduse tekstis asendatakse sõna «saade, välja arvatud „uudis“ programmis» sõnaga «saade»;",
        _SOURCE,
    )

    assert [op.action for op in ops] == [StructuralAction.TEXT_PATCH]
    assert all(op.witness_rule_id != _RULE_ID for op in ops)


_UNREAD_RULE = "ee_instruction_exception_unread"


@pytest.mark.parametrize(
    "clause",
    [
        # "läbivalt" after the verb keeps the clause out of the statute-wide forms;
        # it used to be lowered at the excepted § 27 lõige 2.
        "1) seaduses, välja arvatud § 27 lõikes 2, asendatakse läbivalt sõna „amet” sõnaga „keskus”;",
        "1) määruse kogu tekstis, välja arvatud § 3 lõikes 3, asendatakse sõna „amet” sõnaga „keskus”;",
        "1) seaduse (RT I 2000, 1, 1) tekstis, välja arvatud selle seaduse § 5, asendatakse sõna „amet” sõnaga „keskus”;",
        "1) seaduse tekstis (välja arvatud § 5) asendatakse sõna „amet” sõnaga „keskus”;",
        "1) seaduse 2. peatükis, välja arvatud § 9, asendatakse sõna „amet” sõnaga „keskus”;",
        "1) paragrahvis 5, välja arvatud lõikes 2, asendatakse sõna „amet” sõnaga „keskus”;",
        "1) seaduse tekstis, v.a § 5, asendatakse sõna „amet” sõnaga „keskus”;",
        "1) seaduse tekstis peale § 5 asendatakse sõna „amet” sõnaga „keskus”;",
        # An excepted unit in a repeal: lowering it would repeal the excepted subsection.
        "1) paragrahv 5, välja arvatud lõige 2, tunnistatakse kehtetuks;",
    ],
)
def test_exception_outside_the_read_statute_wide_shape_is_one_residual(clause: str) -> None:
    ops = extract_ee_ops(clause, _SOURCE)

    assert [(op.action, op.target.path, op.witness_rule_id) for op in ops] == [
        (StructuralAction.META, (), _UNREAD_RULE)
    ]
    assert ops[0].payload is not None
    assert ops[0].payload.attrs["source_family"] == "ee_unparsed_operation_clause"
    assert any(
        marker in str(ops[0].payload.attrs["unconsumed_text"]) for marker in ("välja arvatud", "v.a", "peale")
    )


@pytest.mark.parametrize(
    ("clause", "unconsumed_part"),
    [
        # A second marker after the verb: only the first was read before.
        (
            "1) seaduse tekstis, välja arvatud § 5 lõikes 2, asendatakse sõna „amet” sõnaga „keskus”, "
            "välja arvatud §-s 7;",
            "välja arvatud §–s 7",  # the reader reports dash-folded text
        ),
        # A reversed range expands to no label at all.
        ("1) seaduse tekstis, välja arvatud §-des 7–5, asendatakse sõna „amet” sõnaga „keskus”;", "7–5"),
        # A synonym after the verb.
        (
            "1) seaduse tekstis asendatakse sõna „amet” sõnaga „keskus”, erandina § 5 lõikes 2;",
            "erandina § 5 lõikes 2",
        ),
        # A postposed marker with nothing after it.
        ("1) seaduse tekstis asendatakse sõna „amet” sõnaga „keskus”, välja arvatud,", "välja arvatud"),
    ],
)
def test_every_marker_of_a_statute_wide_clause_must_be_read(clause: str, unconsumed_part: str) -> None:
    ops = extract_ee_ops(clause, _SOURCE)

    assert [(op.action, op.witness_rule_id) for op in ops] == [(StructuralAction.META, _RULE_ID)]
    assert ops[0].payload is not None
    assert unconsumed_part in str(ops[0].payload.attrs["unconsumed_text"])


@pytest.mark.parametrize(
    "clause",
    [
        "1) paragrahvi 5 lõikes 2 asendatakse sõnad „välja arvatud juhul” sõnadega „kui”;",
        "1) paragrahvi 5 lõige 2 muudetakse ja sõnastatakse järgmiselt: (2) Amet otsustab, välja arvatud juhul, "
        "kui seadus sätestab teisiti.",
    ],
)
def test_exception_words_in_payload_do_not_gate_the_instruction(clause: str) -> None:
    ops = extract_ee_ops(clause, _SOURCE)

    assert ops
    assert all(op.witness_rule_id not in {_RULE_ID, _UNREAD_RULE} for op in ops)
    assert all(op.target.path == (("section", "5"), ("subsection", "2")) for op in ops)


@requires_rt_archive
@pytest.mark.parametrize(
    ("akt_viide", "target_title", "excepted_paths"),
    [
        # Act 111062013001 § 1 p 2: "seaduses, välja arvatud § 27 lõikes 2 ja §-s 61,
        # asendatakse läbivalt sõna „kultuuriminister” …" — lowered at § 27(2) and § 61.
        ("111062013001", "Meediateenuste seadus", {(("section", "27"), ("subsection", "2")), (("section", "61"),)}),
        # Act 761218 § 1: "Seaduse kogu tekstis, välja arvatud lause alguses,
        # asendatakse …" — lowered at § 1.
        ("761218", "Alkoholiseadus", {(("section", "1"),)}),
        # Act 128122024013 § 1 p 1: "määruses, välja arvatud § 5 lõike 4 punktis 3,
        # asendatakse lühend „PTA” …" — lowered at § 5(4)(3).
        (
            "128122024013",
            "Perioodi 2023–2027 maaparandussüsteemi ajakohastamise, keskkonnakaitserajatise ehitamise ja "
            "eratee arendamise investeeringutoetus",
            {(("section", "5"), ("subsection", "4"), ("item", "3"))},
        ),
        # Act 104072023001 § 4 (direct-title old-format body): "… määruses nr 24 „…“,
        # välja arvatud § 7 lõike 6 sissejuhatavas lauseosas ja lõikes 7 ning §-s 14,
        # asendatakse sõna „Maaeluministeerium“ …" — lowered statute-wide with no exclusion.
        ("104072023001", "Eesti maaelu arengukava 2014–2020 seire ja hindamise kord", set()),
    ],
)
def test_real_excepted_provisions_are_not_rewritten(
    akt_viide: str,
    target_title: str,
    excepted_paths: set[tuple[tuple[str, str], ...]],
) -> None:
    ops = _archived_amendment_ops(akt_viide, target_title)

    residuals = [op for op in ops if op.witness_rule_id in {_RULE_ID, _UNREAD_RULE}]
    assert len(residuals) >= 1
    assert all(op.action is StructuralAction.META for op in residuals)
    # No rewrite lowered from an exception clause, in particular none at an
    # excepted provision (other items of the act may address it on their own).
    rewritten_from_exception_clause = {
        op.target.path
        for op in ops
        if op.action is StructuralAction.TEXT_PATCH and "välja arvatud" in (op.raw_text or "")
    }
    assert rewritten_from_exception_clause.isdisjoint(excepted_paths)
    assert not [
        op
        for op in ops
        if op.action is StructuralAction.TEXT_PATCH
        and "välja arvatud" in (op.raw_text or "")
        and not (op.payload is not None and op.payload.attrs.get("exclude_paths"))
    ]
    for residual in residuals:
        assert residual.payload is not None
        assert "välja arvatud" in residual.payload.text
