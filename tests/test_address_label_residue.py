"""Canonical labels must not still carry the source's kind word or a path."""

from lawvm.core.address_label_residue import (
    KIND_WORD_RESIDUE,
    PATH_SHAPED_LABEL,
    address_label_residues,
    structural_label_residue,
)
from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.editorial_num_label import label_contains_editorial_num_prose


def test_uk_kind_word_is_residue_and_bare_number_is_not() -> None:
    assert structural_label_residue("part", "PART 2") == (KIND_WORD_RESIDUE,)
    assert structural_label_residue("chapter", "CHAPTER 2") == (KIND_WORD_RESIDUE,)
    assert structural_label_residue("schedule", "SCHEDULE 1") == (KIND_WORD_RESIDUE,)
    assert structural_label_residue("part", "2") == ()
    assert structural_label_residue("part", "partition") == ()
    assert structural_label_residue("section", "part") == ()


def test_path_shaped_label_is_residue() -> None:
    assert structural_label_residue("section", "b1/k21/a15") == (PATH_SHAPED_LABEL,)
    assert structural_label_residue("section", "10b") == ()


def test_walker_reports_part_residue_once() -> None:
    tree = IRNode(
        kind=IRNodeKind.PART,
        label="PART 4",
        children=(IRNode(kind=IRNodeKind.SECTION, label="1"),),
    )
    residues = address_label_residues(tree)
    assert [item.code for item in residues] == [KIND_WORD_RESIDUE]
    assert residues[0].label == "PART 4"
    assert "PART 4" in residues[0].detail()


def test_finnish_editorial_glue_is_not_a_kind_word() -> None:
    label = "10bmerkittykohtaoikaistu(v.1991,alkuperäinensanamuotokuului:10a"
    assert structural_label_residue("section", label) == ()
    assert label_contains_editorial_num_prose(label)
