"""EE subitem targets read the ``alampunkt`` case forms as a suffix alternation.

The subitem pattern was written ``alampunkt[i|is]?``: a character class that
matches one of ``i``, ``|`` or ``s``. ``alampunktis 2`` (inessive) therefore did
not match and the target stopped at the item, while ``alampunkts 2`` did.
"""

import pytest

from lawvm.core.ir import IRNode, IRStatute, LegalAddress
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.estonia.grafter import apply_ee_ops_conserved, parse_ee_amendment_ops
from lawvm.estonia.peg import parse_target


@pytest.mark.parametrize("stem", ["alampunkt", "alapunkt"])
@pytest.mark.parametrize("suffix", ["", "i", "is", "ist", "iga"])
def test_subitem_case_forms_are_read_as_a_suffix_alternation(stem: str, suffix: str) -> None:
    target = parse_target(f"paragrahvi 7 lõike 1 punkti 3 {stem}{suffix} 2 tunnistatakse kehtetuks")

    assert target == LegalAddress(
        path=(("section", "7"), ("subsection", "1"), ("item", "3"), ("subitem", "2"))
    )


@pytest.mark.parametrize("surface", ["alampunkt|", "alampunkts"])
def test_character_class_artifacts_are_not_subitem_forms(surface: str) -> None:
    target = parse_target(f"paragrahvi 7 lõike 1 punkti 3 {surface} 2 tunnistatakse kehtetuks")

    assert target == LegalAddress(path=(("section", "7"), ("subsection", "1"), ("item", "3")))


@pytest.mark.parametrize(
    ("target", "fully_addressed"),
    [
        ("paragrahvi 7 lõike 1 punkti 3 alampunktis 2 ja lõike 2 punkti 3 alampunktis 5", True),
        ("paragrahvi 7 lõike 1 punktide 3 ja 4 alampunktis 2", False),
    ],
)
def test_compound_subitem_text_patch_requires_each_full_address(target: str, fully_addressed: bool) -> None:
    xml = f"""
    <oigusakt xmlns="muutmisseadus_1_10.02.2010"><sisu><paragrahv>
      <paragrahvNr>1</paragrahvNr><paragrahvPealkiri>Proovi seaduse muutmine</paragrahvPealkiri>
      <sisuTekst><tavatekst>Proovi seaduses tehakse järgmised muudatused:</tavatekst></sisuTekst>
      <sisuTekst><HTMLKonteiner><![CDATA[<p><b>1)</b>
      {target} asendatakse sõna „vana” sõnaga „uus”.</p>]]></HTMLKonteiner></sisuTekst>
    </paragrahv></sisu></oigusakt>
    """.encode()
    parent_item = IRNode(kind=IRNodeKind.ITEM, label="3", text="vana", children=(
        IRNode(kind=IRNodeKind.ITEM, label="2", text="vana"),
        IRNode(kind=IRNodeKind.ITEM, label="5", text="vana"),
    ))
    section = IRNode(kind=IRNodeKind.SECTION, label="7", children=(
        IRNode(kind=IRNodeKind.SUBSECTION, label="1", children=(parent_item,)),
        IRNode(kind=IRNodeKind.SUBSECTION, label="2", children=(parent_item,)),
        IRNode(kind=IRNodeKind.ITEM, label="2", text="vana"),
        IRNode(kind=IRNodeKind.ITEM, label="5", text="vana"),
    ))
    statute = IRStatute(
        statute_id="ee/proovi", title="Proovi seadus", body=IRNode(kind=IRNodeKind.BODY, children=(section,)),
    )
    ops = parse_ee_amendment_ops(xml, "ee/amendment", target_title="Proovi seadus")
    result = apply_ee_ops_conserved(statute, ops)
    if not fully_addressed:
        assert result.statute == statute
        assert [(item.item.witness_rule_id, item.reason_code) for item in result.skipped_items] == [
            ("ee_target_subitem_scope_unread", "ee_replay_unparsed_operation_skipped"),
        ]
        return
    assert [(op.action, op.target.path) for op in result.applied_ops] == [
        (StructuralAction.TEXT_PATCH, (("section", "7"), ("subsection", "1"), ("item", "3"), ("subitem", "2"))),
        (StructuralAction.TEXT_PATCH, (("section", "7"), ("subsection", "2"), ("item", "3"), ("subitem", "5"))),
    ]
    first, second, section_item_2, section_item_5 = result.statute.body.children[0].children
    assert [child.text for child in first.children[0].children] == ["uus", "vana"]
    assert [child.text for child in second.children[0].children] == ["vana", "uus"]
    assert first.children[0].text == second.children[0].text == "vana"
    assert section_item_2.text == section_item_5.text == "vana"
    assert not result.skipped_items
