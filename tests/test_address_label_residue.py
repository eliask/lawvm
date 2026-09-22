"""Canonical labels are identifiers, not words or nested paths."""

from lawvm.core.address_label_residue import (
    NOT_STRUCTURAL_IDENTIFIER,
    PATH_SHAPED_LABEL,
    address_label_residues,
    is_structural_identifier,
    structural_label_residue,
)
from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.editorial_num_label import label_contains_editorial_num_prose


def test_words_are_not_identifiers_and_numbers_are() -> None:
    assert structural_label_residue("part", "PART 2") == (NOT_STRUCTURAL_IDENTIFIER,)
    assert structural_label_residue("chapter", "CHAPTER 2") == (NOT_STRUCTURAL_IDENTIFIER,)
    assert structural_label_residue("schedule", "SCHEDULE 1") == (NOT_STRUCTURAL_IDENTIFIER,)
    assert structural_label_residue("part", "partition") == (NOT_STRUCTURAL_IDENTIFIER,)
    assert structural_label_residue("section", "part") == (NOT_STRUCTURAL_IDENTIFIER,)
    assert structural_label_residue("part", "2") == ()
    assert structural_label_residue("section", "10b") == ()
    assert structural_label_residue("section", "4A") == ()
    assert structural_label_residue("paragraph", "1.") == ()
    assert structural_label_residue("chapter", "b1") == ()
    assert structural_label_residue("chapter", "k21") == ()
    assert structural_label_residue("section", "4A-1") == ()
    assert structural_label_residue("section", "3-1a") == ()
    assert structural_label_residue("section", "11A-1a") == ()
    assert structural_label_residue("paragraph", "①") == ()
    assert structural_label_residue("article", "第一条") == (NOT_STRUCTURAL_IDENTIFIER,)
    assert structural_label_residue("section", "aVIII") == ()
    assert structural_label_residue("section", "§14til91") == (NOT_STRUCTURAL_IDENTIFIER,)
    assert structural_label_residue("item", "a") == ()
    assert structural_label_residue("item", "bis") == ()


def test_long_roman_numerals_are_identifiers() -> None:
    assert is_structural_identifier("VIII")
    assert is_structural_identifier("XXXVIII")
    assert is_structural_identifier("xiv")
    assert not is_structural_identifier("PART")
    assert not is_structural_identifier("XXXX")
    assert structural_label_residue("part", "XXXVIII") == ()


def test_path_shaped_label_is_residue() -> None:
    assert structural_label_residue("section", "b1/k21/a15") == (
        NOT_STRUCTURAL_IDENTIFIER,
        PATH_SHAPED_LABEL,
    )
    assert structural_label_residue("section", "a15") == ()
    assert structural_label_residue("section", "10b") == ()


def test_walker_reports_part_residue_once() -> None:
    tree = IRNode(
        kind=IRNodeKind.PART,
        label="PART 4",
        children=(IRNode(kind=IRNodeKind.SECTION, label="1"),),
    )
    residues = address_label_residues(tree)
    assert [item.code for item in residues] == [NOT_STRUCTURAL_IDENTIFIER]
    assert residues[0].label == "PART 4"
    assert "PART 4" in residues[0].detail()


def test_finnish_editorial_glue_is_not_an_identifier() -> None:
    label = "10bmerkittykohtaoikaistu(v.1991,alkuperäinensanamuotokuului:10a"
    assert structural_label_residue("section", label) == (NOT_STRUCTURAL_IDENTIFIER,)
    assert label_contains_editorial_num_prose(label)
