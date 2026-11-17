"""Scoped label lookup: the label index and the traversal answer one relation.

A node matches ``(kind, label)``
when its normalized label key (``""`` for an unlabeled node) equals the
query's; with a scope it must also have a strict ancestor matching
``(scope_kind, scope_label)`` by the same rule.  Each matching node yields its
own raw-label path once, in preorder.

Re-resolving each scope path loses occurrence information: duplicate scope
labels drop or duplicate matches and normalization collisions can emit a path
that never held the matching node. The cache must preserve this same query
population, including unlabeled nodes for an empty-normalized query.
"""

from itertools import product
from datetime import date

import pytest

from lawvm.core import tree_ops as T
from lawvm.core.ir import IRNode
from lawvm.core.reference_mention import CiteConfidence, CiteKind, ProvisionRef, ReferenceMention
from lawvm.core.semantic_types import IRNodeKind
from lawvm.corpus_store import get_corpus_store
from lawvm.finland.references.broken_detection import (
    BrokenReason,
    BrokenReferenceFinding,
    default_provision_present,
    detect_broken,
)
from lawvm.finland.statute import ReplayState
from lawvm.finland.xml_statute import XMLStatute


def _n(kind: IRNodeKind, label: str | None, *children: IRNode, text: str = "") -> IRNode:
    return IRNode(kind=kind, label=label, text=text, children=tuple(children))


def _sec(label: str | None, *children: IRNode, text: str = "") -> IRNode:
    return _n(IRNodeKind.SECTION, label, *children, text=text)


def _ch(label: str | None, *children: IRNode) -> IRNode:
    return _n(IRNodeKind.CHAPTER, label, *children)


def _body(*children: IRNode) -> IRNode:
    return _n(IRNodeKind.BODY, None, *children)


def _both_find_all(
    tree: IRNode, kind: str, label: str, scope_kind: str | None = None, scope_label: str | None = None
) -> list[T.Path]:
    unindexed = T.find_all(tree, kind, label, scope_kind, scope_label)
    indexed = T.find_all(tree, kind, label, scope_kind, scope_label, label_index=T.build_label_index(tree))
    assert unindexed == indexed
    return unindexed


def _both_find(
    tree: IRNode, kind: str, label: str, scope_kind: str | None = None, scope_label: str | None = None
) -> T.Path | None:
    unindexed = T.find(tree, kind, label, scope_kind, scope_label)
    indexed = T.find(tree, kind, label, scope_kind, scope_label, label_index=T.build_label_index(tree))
    assert unindexed == indexed
    return unindexed


def test_duplicate_raw_scope_reaches_target_in_second_occurrence() -> None:
    target = _sec("2", text="in the second chapter 3")
    tree = _body(_ch("3", _sec("1")), _ch("3", target))

    path = _both_find(tree, "section", "2", "chapter", "3")

    assert path == (("chapter", "3"), ("section", "2"))
    assert T.resolve(tree, path) is target
    # Section 1 lives only in the first chapter 3: one node, one path (the
    # traversal used to return it once per duplicate scope label).
    assert _both_find_all(tree, "section", "1", "chapter", "3") == [(("chapter", "3"), ("section", "1"))]


def test_duplicate_raw_scope_with_target_in_both_is_ambiguity_not_a_pick() -> None:
    tree = _body(_ch("3", _sec("1", text="a")), _ch("3", _sec("1", text="b")))
    idx = T.build_label_index(tree)

    matches = _both_find_all(tree, "section", "1", "chapter", "3")

    assert matches == [(("chapter", "3"), ("section", "1"))] * 2
    for label_index in (None, idx):
        with pytest.raises(T.AmbiguousLookupError):
            T.find_unique(tree, "section", "1", "chapter", "3", label_index=label_index)


def test_normalized_scope_collision_emits_no_phantom_path() -> None:
    sec_1 = _sec("1")
    sec_5 = _sec("5")
    tree = _body(_ch("2", sec_1), _ch("2.", sec_5))

    ones = _both_find_all(tree, "section", "1", "chapter", "2")
    fives = _both_find_all(tree, "section", "5", "chapter", "2")

    assert ones == [(("chapter", "2"), ("section", "1"))]
    assert (("chapter", "2."), ("section", "1")) not in ones
    assert fives == [(("chapter", "2."), ("section", "5"))]
    assert T.resolve(tree, ones[0]) is sec_1
    assert T.resolve(tree, fives[0]) is sec_5


def test_nested_matching_scopes_yield_each_target_once() -> None:
    tree = _body(_ch("3", _ch("3", _sec("1"))))

    assert _both_find_all(tree, "section", "1", "chapter", "3") == [
        (("chapter", "3"), ("chapter", "3"), ("section", "1"))
    ]


def test_unlabeled_node_matches_an_empty_normalized_query_on_both_paths() -> None:
    """An unlabeled node's key is "" (its path step label), indexed or not."""
    tree = _body(_sec(None, text="a"), _sec(".", text="b"))

    assert _both_find_all(tree, "section", ".") == [(("section", ""),), (("section", "."),)]
    assert _both_find(tree, "section", ".") == (("section", ""),)
    # A labeled-only query never reaches the unlabeled node.
    assert _both_find_all(tree, "section", "1") == []
    # An unlabeled scope container scopes an empty-normalized scope query.
    scoped = _body(_n(IRNodeKind.CHAPTER, None, _sec("1")), _ch("2", _sec("1")))
    assert _both_find_all(scoped, "section", "1", "chapter", ".") == [(("chapter", ""), ("section", "1"))]
    # Real consumer shape (Japan table-of-contents lookup): enumerate the
    # unlabeled containers of one kind.
    wrappers = _body(_n(IRNodeKind.HCONTAINER, None), _n(IRNodeKind.HCONTAINER, "x"), _n(IRNodeKind.HCONTAINER, None))
    assert _both_find_all(wrappers, "hcontainer", "") == [(("hcontainer", ""),), (("hcontainer", ""),)]


def test_label_index_and_traversal_agree_on_enumerated_profile() -> None:
    """Enumerate duplicate labels, normalization collisions and query scopes."""
    labels = ("1", "2", "2.", "3")
    rows = 0
    for a, b, x, y in product(labels, labels, ("2", "2."), ("1", "2")):
        chapters = (_ch(a, _sec("1"), _sec(x)), _ch(b, _sec(y)))
        for tree in (_n(IRNodeKind.PART, "0", *chapters), _n(IRNodeKind.PART, "0", _sec("1"), *chapters)):
            idx = T.build_label_index(tree)
            for lab, scope in product(("1", "2", "2."), (None, "1", "2", "3")):
                scope_kind = "chapter" if scope else None
                unindexed = T.find_all(tree, "section", lab, scope_kind, scope)
                assert unindexed == T.find_all(tree, "section", lab, scope_kind, scope, label_index=idx)
                assert T.find(tree, "section", lab, scope_kind, scope) == (unindexed[0] if unindexed else None)
                assert T.find(tree, "section", lab, scope_kind, scope, label_index=idx) == (
                    unindexed[0] if unindexed else None
                )
                for path in unindexed:
                    # Every answer names a node whose ancestors carry its path.
                    node = T.resolve(tree, path)
                    assert node is not None and T.normalized_label_key(node.label) == T.normalized_label_key(lab)
                rows += 1
    assert rows == 4 * 4 * 2 * 2 * 2 * 3 * 4


def test_replay_state_and_unindexed_lookup_agree_on_duplicate_chapter() -> None:
    target = _sec("2")
    ir = _body(_ch("3", _sec("1")), _ch("3", target))

    replay_path = ReplayState(ir=ir).find("section", "2", scope_kind="chapter", scope_label="3")

    assert replay_path == T.find(ir, "section", "2", scope_kind="chapter", scope_label="3")
    assert replay_path is not None and T.resolve(ir, replay_path) is target


@pytest.mark.parametrize(
    "section_a,section_b",
    [("3", "3"), ("2", "2.")],
    ids=["duplicate_raw_section", "normalized_section_collision"],
)
def test_reference_presence_sees_subsection_in_colliding_section(section_a: str, section_b: str) -> None:
    """Production consumer of the unindexed scoped find_all."""
    tree = _body(
        _sec(section_a, _n(IRNodeKind.SUBSECTION, "1")),
        _sec(section_b, _n(IRNodeKind.SUBSECTION, "2")),
    )
    ref = ProvisionRef(statute_id="2000/1", section_label=section_a, subsection_num=2)

    assert default_provision_present(tree, ref) is True
    absent = ProvisionRef(statute_id="2000/1", section_label=section_a, subsection_num=3)
    assert default_provision_present(tree, absent) is False


def test_xml_statute_index_answer_equals_traversal_on_duplicate_chapter() -> None:
    """The section convenience reader preserves the complete-path lookup."""
    statute = XMLStatute(b"<akomaNtoso><act><body/></act></akomaNtoso>")
    target = _sec("2")
    statute.ir = _body(_ch("3", _sec("1")), _ch("3", target))

    assert statute.find_section("2", chapter_num="3") is target
    assert statute.find_section("9", chapter_num="3") is None


def test_xml_statute_public_part_reader_needs_no_traversal_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    statute = XMLStatute(b"<akomaNtoso><act><body/></act></akomaNtoso>")
    part = _n(IRNodeKind.PART, "4", _ch("3", _sec("2")))
    statute.ir = _body(part)

    def unavailable_traversal(
        tree: IRNode, kind: str, label: str,
        scope_kind: str | None, scope_label: str | None, *, first_only: bool,
    ) -> list[T.Path]:
        raise AssertionError("unindexed predecessor is unavailable")

    monkeypatch.setattr(T, "_label_query_matches", unavailable_traversal)
    assert statute.find_part("4") is part
    assert statute.find_part("9") is None
    replacement = _n(IRNodeKind.PART, "9")
    statute.ir = _body(replacement)
    assert statute.find_part("9") is replacement
    assert statute.find_part("4") is None


@pytest.mark.parametrize("first_label,second_label", [("3", "3"), ("2", "2.")])
@pytest.mark.parametrize("subsection", [2, 3], ids=["present", "absent"])
def test_broken_reference_consumer_preserves_scoped_presence(
    first_label: str, second_label: str, subsection: int,
) -> None:
    tree = _body(
        _sec(first_label, _n(IRNodeKind.SUBSECTION, "1")),
        _sec(second_label, _n(IRNodeKind.SUBSECTION, "2")),
    )
    target = ProvisionRef(statute_id="2000/1", section_label=first_label, subsection_num=subsection)
    mention = ReferenceMention(
        source_provision_ref=ProvisionRef(statute_id="2000/2", section_label="1"),
        target_provision_ref=target,
        cite_kind=CiteKind.CROSS_STATUTE,
        cite_confidence=CiteConfidence.EXACT,
        phrase_lemma="ref_element",
        source_span=None,
        valid_at_interval=(date(2020, 1, 1), None),
        edge_subtype="CITES",
    )

    def tree_as_of(statute_id: str, on: date) -> IRNode:
        assert statute_id == "2000/1"
        return tree

    findings = detect_broken(
        (mention,), tree_as_of=tree_as_of,
        provision_present=default_provision_present, current_as_of=date(2021, 1, 1),
    )
    if subsection == 2:
        assert findings == []
    else:
        (finding,) = findings
        assert isinstance(finding, BrokenReferenceFinding)
        assert finding.reason is BrokenReason.NEVER_EXISTED
        assert finding.target == target


def test_archive_chapter_queries_agree_across_both_indexes_and_traversal() -> None:
    """The requested reconciliation statute is a native lookup control."""
    store = get_corpus_store(readonly=True)
    try:
        source = store.read_source("2009/1599")
        assert source is not None
        tree = XMLStatute(source).ir
    finally:
        store.close()
    full = T.build_label_index(tree)
    sparse = T.build_provision_label_index(tree)
    for section in ("3", "26", "28", "30", "32", "33"):
        expected_tail = (("chapter", "6"), ("section", section))
        for index in (None, full, sparse):
            (path,) = T.find_all(tree, "section", section, "chapter", "6", label_index=index)
            assert path[-2:] == expected_tail
            node = T.resolve(tree, path)
            assert node is not None and node.kind is IRNodeKind.SECTION
            assert T.normalized_label_key(node.label) == section
