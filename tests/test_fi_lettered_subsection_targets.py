"""Regression witnesses for FI lettered momentti target preservation."""

from __future__ import annotations

from pathlib import Path

import pytest

from lawvm.core.clause_ast import LabelAmend, RefAmend, TextAmend
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.finland.johtolause.api import parse_clause
from lawvm.finland.ops import (
    AmendmentOp,
    OpType,
    _lettered_subsection_replace_transport_payload,
)


def test_replace_and_insert_keep_lettered_momentti_in_clause_ast() -> None:
    """The parser must preserve ``1 a momentti`` for both action families."""

    for text, expected_code in (
        ("muutetaan 99 §:n 1 a momentti", "M P 99 1a"),
        ("lisätään 99 §:ään uusi 1 a momentti", "L P 99 1a"),
    ):
        result = parse_clause(text)

        assert [op.code() for op in result.parsed_ops] == [expected_code]
        node = result.clause_ast.verb_groups[0].nodes[0]
        assert isinstance(node, (RefAmend, LabelAmend, TextAmend))
        assert node.target.path == (
            ("section", "99"),
            ("subsection", "1a"),
        )

    numeric = parse_clause("muutetaan 99 §:n 1 momentti")
    assert [op.code() for op in numeric.parsed_ops] == ["M P 99 1"]


def test_lettered_replace_transport_extracts_only_exact_target_child() -> None:
    """A complete section shell cannot smuggle a neighbouring subsection."""

    target = LegalAddress(
        path=(("section", "99"), ("subsection", "1a")),
    )
    op = AmendmentOp(
        op_id="synthetic-lettered-replace",
        op_type=OpType.REPLACE,
        lo=LegalOperation(
            op_id="synthetic-lettered-replace",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=target,
        ),
    )
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="99",
        children=(
            IRNode(kind=IRNodeKind.SUBSECTION, label="1"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1a",
                attrs={"lawvm_source_positional_label": "1"},
                children=(IRNode(kind=IRNodeKind.CONTENT, text="replacement"),),
            ),
            IRNode(kind=IRNodeKind.SUBSECTION, label="2"),
        ),
    )

    bound = _lettered_subsection_replace_transport_payload(op, target, section)

    assert bound is not None
    assert bound.kind is IRNodeKind.SUBSECTION
    assert bound.label == "1a"
    assert bound.children[0].text == "replacement"
    assert _lettered_subsection_replace_transport_payload(
        op,
        target,
        IRNode(
            kind=IRNodeKind.SECTION,
            label="99",
            children=(
                IRNode(
                    kind=IRNodeKind.SUBSECTION,
                    label="1",
                    attrs={"lawvm_source_positional_label": "1"},
                ),
            ),
        ),
    ) is None


def test_real_1996_965_replace_targets_preserve_lettered_momentti() -> None:
    """Pin the source clause that previously lowered ``99/101 1a`` as ``1``."""

    archive_path = Path("data/finlex.farchive")
    if not archive_path.exists():
        pytest.skip("canonical Finland farchive is not present")

    from farchive import Farchive

    from lawvm.finland.metadata import get_johtolause
    from lawvm.finland.transparent_store import TransparentCorpusStore

    store = TransparentCorpusStore(Farchive(archive_path, readonly=True), cache_only=True)
    try:
        xml = store.read_amendment("1996/965")
        if not xml:
            pytest.skip("1996/965 is absent from the canonical Finland farchive")
        result = parse_clause(get_johtolause(xml), statute_id="1996/965")

        targets = {
            node.target.path
            for group in result.clause_ast.verb_groups
            for node in group.nodes
            if isinstance(node, (RefAmend, LabelAmend, TextAmend))
            and node.target.path
            and node.target.path[0][0] == "section"
            and node.target.path[0][1] in {"99", "101"}
        }
        assert targets == {
            (("section", "99"), ("subsection", "1a")),
            (("section", "101"), ("subsection", "1a")),
        }
    finally:
        store.close()
