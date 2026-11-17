import pytest
from datetime import date
from typing import Literal

from lawvm.core.canonical_intent import Insert
from lawvm.core import tree_ops as _tops
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource, StructuralAction
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.apply import apply_op
from lawvm.finland.apply_events import ApplyMutationEvent
from lawvm.finland.ops import AmendmentOp, FailedOp, OpType, ResolvedOp
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.strict_profile import default_finland_strict_profile

def _sec(label: str) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label)


def _chap(label: str, *sections: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.CHAPTER, label=label, children=sections)


def _sub(label: str, *children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.SUBSECTION, label=label, children=children)


def _body(*children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.BODY, children=children)


def test_structural_replacement_preserves_duplicate_label_preorder() -> None:
    body = _body(
        _chap("1", _sec("2")),
        _chap("2", _sec("1")),
        _chap("3", _sec("2")),
    )
    state = ReplayState(ir=body)
    assert state.provision_index

    chapter_path = (("chapter", "2"),)
    new_chapter = _chap("2", _sec("1"), _sec("2"))
    new_ir = _tops.replace_at(body, chapter_path, new_chapter)

    updated = state.with_ir(new_ir)

    assert updated.provision_index == ReplayState(ir=new_ir).provision_index
    assert updated.provision_index[("section", "2")] == [
        (("chapter", "1"), ("section", "2")),
        (("chapter", "2"), ("section", "2")),
        (("chapter", "3"), ("section", "2")),
    ]


def test_structural_replacement_builds_canonical_index_when_unprimed() -> None:
    body = _body(_chap("1", _sec("1")))
    state = ReplayState(ir=body)
    chapter_path = (("chapter", "1"),)
    new_chapter = _chap("1", _sec("1"), _sec("2"))
    new_ir = _tops.replace_at(body, chapter_path, new_chapter)

    updated = state.with_ir(new_ir)

    assert updated.provision_index == ReplayState(ir=new_ir).provision_index


def test_structural_replacement_uses_replacement_root_label() -> None:
    body = _body(_chap("1", _sec("1")))
    state = ReplayState(ir=body)
    assert state.provision_index

    old_path = (("chapter", "1"),)
    new_chapter = _chap("2", _sec("1"))
    new_ir = _tops.replace_at(body, old_path, new_chapter)

    updated = state.with_ir(new_ir)

    assert updated.provision_index == ReplayState(ir=new_ir).provision_index
    assert updated.resolve((("chapter", "1"), ("section", "1"))) is None
    assert updated.resolve((("chapter", "2"), ("section", "1"))) is not None


def test_structural_replacement_treats_sections_as_terminal() -> None:
    body = _body(_chap("1", _sec("1")))
    state = ReplayState(ir=body)
    assert state.provision_index

    section_path = (("chapter", "1"), ("section", "1"))
    nested_section = IRNode(kind=IRNodeKind.SECTION, label="99")
    new_section = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(_sub("1", nested_section),),
    )
    new_ir = _tops.replace_at(body, section_path, new_section)

    updated = state.with_ir(new_ir)

    assert updated.provision_index == ReplayState(ir=new_ir).provision_index
    assert ("section", "99") not in updated.provision_index


def test_tree_replacement_clears_removed_provision_paths() -> None:
    body = _body(_chap("1", _sec("1")))
    state = ReplayState(ir=body)
    assert state.provision_index

    new_ir = _body()

    updated = state.with_ir(new_ir)

    assert updated.provision_index == ReplayState(ir=new_ir).provision_index
    assert updated.find_section_path("1", "1") is None
    assert state.find_section_path("1", "1") == (("chapter", "1"), ("section", "1"))


def test_tree_replacement_invalidates_removed_section_path_cache() -> None:
    body = _body(_chap("6a", _sec("25"), _sec("25a")))
    state = ReplayState(ir=body)
    old_path = state.find_section_path("25", "6a")
    cached_index = state._provision_index

    new_ir = _body(_chap("6a", _sec("25a")))
    updated = state.with_ir(new_ir)

    assert old_path == (("chapter", "6a"), ("section", "25"))
    assert updated._provision_index is None
    assert state._provision_index is cached_index
    assert updated.find_section_path("25", "6a") is None
    assert updated.find_section_path("25a", "6a") == (("chapter", "6a"), ("section", "25a"))
    assert updated._provision_index == ReplayState(ir=new_ir).provision_index


def test_section_path_cache_reuses_roman_and_arabic_part_scope_aliases() -> None:
    state = ReplayState(
        ir=_body(
            IRNode(
                kind=IRNodeKind.PART,
                label="2",
                children=(_chap("1", _sec("7")),),
            )
        )
    )

    roman_path = state.find_section_path("7", "1", "II")
    arabic_path = state.find_section_path("7", "1", "2")

    assert roman_path == arabic_path == (
        ("part", "2"),
        ("chapter", "1"),
        ("section", "7"),
    )
    assert state._section_path_cache == {("7", "1", "2"): roman_path}


def _unlabeled(kind: IRNodeKind, *children: IRNode) -> IRNode:
    return IRNode(kind=kind, label=None, children=children)


def _replace_subtree(body: IRNode, path: tuple[tuple[str, str], ...], new_subtree: IRNode) -> tuple[ReplayState, IRNode]:
    state = ReplayState(ir=body)
    assert state.provision_index is not None
    new_ir = _tops.replace_at(body, path, new_subtree)
    updated = state.with_ir(new_ir)
    return updated, new_ir


def test_structural_replacement_provision_index_keys_unlabeled_nodes_as_the_rebuild_does() -> None:
    """Structural updates retain the canonical unlabeled-node population."""
    chapter_path = (("chapter", "2"),)
    cases = [
        # adds an unlabeled section
        (_body(_chap("2", _sec("1"))), _chap("2", _sec("1"), _unlabeled(IRNodeKind.SECTION))),
        # removes an unlabeled section
        (_body(_chap("2", _sec("1"), _unlabeled(IRNodeKind.SECTION))), _chap("2", _sec("1"))),
        # adds an unlabeled chapter level with a section inside; an earlier
        # unlabeled section fixes the insertion position of the shared key
        (
            _body(_unlabeled(IRNodeKind.SECTION), _chap("2", _sec("1")), _unlabeled(IRNodeKind.SECTION)),
            _chap("2", _unlabeled(IRNodeKind.CHAPTER, _sec("4")), _unlabeled(IRNodeKind.SECTION)),
        ),
    ]
    for body, new_chapter in cases:
        updated, new_ir = _replace_subtree(body, chapter_path, new_chapter)
        rebuilt = ReplayState(ir=new_ir)
        assert updated.provision_index == rebuilt.provision_index
        assert updated.find("section", ".") == rebuilt.find("section", ".") == _tops.find(new_ir, "section", ".")


def test_structural_replacement_excludes_section_descendants_from_sparse_queries() -> None:
    """Nested sections stay outside the sparse provision population."""
    body = _body(
        IRNode(kind=IRNodeKind.SECTION, label="1", children=(_sub("1", _sec("5")),)),
        _chap("2", _sec("1")),
        _chap("3", _sec("5")),
    )
    updated, new_ir = _replace_subtree(body, (("chapter", "2"),), _chap("2", _sec("1"), _sec("5")))
    assert updated.provision_index == ReplayState(ir=new_ir).provision_index
    assert updated.provision_index[("section", "5")] == [
        (("chapter", "2"), ("section", "5")),
        (("chapter", "3"), ("section", "5")),
    ]


@pytest.mark.parametrize("other_label", ["2", "2."], ids=["raw_duplicate", "normalized_collision"])
def test_structural_replacement_index_preserves_duplicate_paths_and_scoped_preorder(other_label: str) -> None:
    body = _body(
        _chap("2", _unlabeled(IRNodeKind.SECTION), _sec("1")),
        _chap(other_label, _unlabeled(IRNodeKind.SECTION), _sec("2")),
    )
    replacement = _chap("2", _unlabeled(IRNodeKind.SECTION), _sec("3"))
    updated, new_ir = _replace_subtree(body, (("chapter", "2"),), replacement)
    cold = ReplayState(ir=new_ir)
    assert updated.provision_index == cold.provision_index
    expected = [
        (("chapter", "2"), ("section", "")),
        (("chapter", other_label), ("section", "")),
    ]
    for index in (updated.provision_index, cold.provision_index, None):
        assert _tops.find_all(new_ir, "section", ".", "chapter", "2", label_index=index) == expected
    assert updated.find("section", "2", "chapter", "2") == (("chapter", other_label), ("section", "2"))


def test_structural_replacement_index_preserves_unlabeled_duplicate_multiplicity_within_subtree() -> None:
    body = _body(_chap("2", _unlabeled(IRNodeKind.SECTION), _unlabeled(IRNodeKind.SECTION)))
    replacement = _chap("2", *(_unlabeled(IRNodeKind.SECTION) for _ in range(3)))
    updated, new_ir = _replace_subtree(body, (("chapter", "2"),), replacement)
    assert updated.provision_index == ReplayState(ir=new_ir).provision_index
    assert updated.provision_index[("section", "")] == [(("chapter", "2"), ("section", ""))] * 3
    with pytest.raises(_tops.AmbiguousLookupError):
        _tops.find_unique(new_ir, "section", ".", label_index=updated.provision_index)


def test_structural_replacement_preserves_relabelled_duplicate_containers() -> None:
    body = _body(_chap("1", _sec("1")), _chap("2", _sec("2")))
    updated, new_ir = _replace_subtree(body, (("chapter", "1"),), _chap("2", _sec("3")))
    assert updated.provision_index == ReplayState(ir=new_ir).provision_index
    assert updated.provision_index[("chapter", "2")] == [(("chapter", "2"),)] * 2
    assert updated.find("section", "2", "chapter", "2") == (("chapter", "2"), ("section", "2"))


def test_structural_replacement_index_does_not_publish_descendants_of_an_unlabeled_section() -> None:
    body = _body(_chap("2", _sec("1")))
    replacement = _chap("2", _unlabeled(IRNodeKind.SECTION, _sec("99")))
    updated, new_ir = _replace_subtree(body, (("chapter", "2"),), replacement)
    assert updated.provision_index == ReplayState(ir=new_ir).provision_index
    assert updated.find("section", ".") == (("chapter", "2"), ("section", ""))
    assert updated.find("section", "99") is None


@pytest.mark.parametrize(
    "host_kind,host_label",
    [(IRNodeKind.CHAPTER, "2"), (IRNodeKind.SECTION, "2"), (IRNodeKind.SECTION, None)],
    ids=["nonterminal", "terminal", "unlabeled_terminal"],
)
@pytest.mark.parametrize(
    "replacement_kind", [IRNodeKind.SUBSECTION, IRNodeKind.CHAPTER],
    ids=["same_kind", "changed_kind"],
)
def test_structural_replacement_respects_enclosing_terminal_population(
    host_kind: IRNodeKind, host_label: str | None, replacement_kind: IRNodeKind,
) -> None:
    body = _body(IRNode(
        kind=host_kind, label=host_label, children=(_sub("1", _sec("99")),),
    ))
    state = ReplayState(ir=body)
    assert state.provision_index
    host_path = ((host_kind.value, host_label or ""),)
    expected_old = host_path + (("subsection", "1"), ("section", "99"))
    assert state.find("section", "99") == (
        expected_old if host_kind is IRNodeKind.CHAPTER else None
    )
    replacement = IRNode(kind=replacement_kind, label="1", children=(_sec("100"),))
    new_ir = _tops.replace_at(body, host_path + (("subsection", "1"),), replacement)

    updated = state.with_ir(new_ir)

    expected_new = host_path + ((replacement_kind.value, "1"), ("section", "100"))
    assert updated.find("section", "100") == (
        expected_new if host_kind is IRNodeKind.CHAPTER else None
    )
    assert updated.find("section", "99") is None
    assert updated.provision_index == ReplayState(ir=new_ir).provision_index
    assert updated.revision == state.revision + 1
    assert state.find("section", "99") == (
        expected_old if host_kind is IRNodeKind.CHAPTER else None
    )


@pytest.mark.parametrize("strict", [False, True], ids=["compatibility", "strict"])
@pytest.mark.parametrize("with_failure_sink", [False, True], ids=["no_sink", "sink"])
def test_full_apply_chapter_merge_keeps_the_canonical_sparse_query_population(
    strict: bool, with_failure_sink: bool,
) -> None:
    tree = _body(_chap("5", _sec("31"), _unlabeled(IRNodeKind.SECTION, _sec("99"))))
    state = ReplayState(ir=tree)
    assert state.provision_index
    context = StatuteContext(id="2000/1", title="Cache control", base_ir=tree, base_xml_bytes=b"")
    op = AmendmentOp(
        op_id="insert33", op_type=OpType.INSERT, target_unit_kind="section",
        target_section="33", target_chapter="5", source_statute="2000/2",
        source_issue_date=date(2020, 1, 1),
    )
    payload = IRNode(kind=IRNodeKind.SECTION, label="33", children=(
        IRNode(kind=IRNodeKind.CONTENT, text="new text"),
    ))
    address = LegalAddress(path=(("chapter", "5"), ("section", "33")))
    resolved = ResolvedOp.from_amendment_op(
        op, muutos_ir=payload, cross_ir=None, target_unit_kind="section",
        target_norm="33", target_chapter="5", target_address=address,
    )
    assert isinstance(resolved.intent, Insert)
    failures: list[FailedOp] | None = [] if with_failure_sink else None
    events: list[ApplyMutationEvent] = []
    result = apply_op(
        state, op, context, payload, replay_mode="legal_pit", rop=resolved,
        failed_ops_out=failures, mutation_events_out=events,
        strict_profile=default_finland_strict_profile() if strict else None,
    )
    assert result.ir != tree
    assert failures in (None, [])
    assert [(event.helper, event.outcome) for event in events] == [("_apply_whole_section_op", "applied")]
    assert result.provision_index == ReplayState(ir=result.ir).provision_index
    assert result.find_section_path("33", "5") == (("chapter", "5"), ("section", "33"))
    assert result.find("section", ".") == (("chapter", "5"), ("section", ""))
    assert result.find("section", "99") is None


@pytest.mark.parametrize("kind,replay_mode", [
    (IRNodeKind.CHAPTER, "legal_pit"),
    (IRNodeKind.CHAPTER, "official_consolidation"),
    (IRNodeKind.PART, "legal_pit"),
])
@pytest.mark.parametrize(
    "label,section_label", [("5.", "1"), ("5", "2"), ("5", "1")],
    ids=["raw_relabel", "changed_descendant", "stable_population"],
)
@pytest.mark.parametrize("strict", [False, True])
@pytest.mark.parametrize("with_failure_sink", [False, True])
def test_nonbase_container_insert_rebuilds_the_served_index(
    kind: IRNodeKind, label: str, section_label: str,
    replay_mode: Literal["legal_pit", "official_consolidation"],
    strict: bool, with_failure_sink: bool,
) -> None:
    tree = _body(IRNode(kind=kind, label="5", children=(_sec("1"),)))
    target_kind: Literal["chapter", "part"] = (
        "chapter" if kind is IRNodeKind.CHAPTER else "part"
    )
    state = ReplayState(ir=tree)
    assert state.find("section", "1") == ((kind.value, "5"), ("section", "1"))
    old_index = state.provision_index
    payload = IRNode(kind=kind, label=label, children=(_sec(section_label),))
    op = AmendmentOp(
        op_id="insert_container", op_type=OpType.INSERT,
        target_unit_kind=target_kind, target_section="5",
        source_statute="2000/2", source_issue_date=date(2020, 1, 1),
    )
    resolved = ResolvedOp.from_amendment_op(
        op, muutos_ir=payload, cross_ir=None, target_unit_kind=target_kind,
        target_norm="5", target_chapter=None,
        target_address=LegalAddress(path=((kind.value, "5"),)),
    )
    context = StatuteContext(
        id="2000/1", title="Cache control", base_ir=_body(), base_xml_bytes=b"",
    )
    failures: list[FailedOp] | None = [] if with_failure_sink else None
    events: list[ApplyMutationEvent] = []
    result = apply_op(
        state, op, context, payload, replay_mode=replay_mode, rop=resolved,
        failed_ops_out=failures, mutation_events_out=events,
        strict_profile=default_finland_strict_profile() if strict else None,
    )

    assert failures in (None, [])
    assert [(event.helper, event.outcome) for event in events] == [
        ("_apply_container_op", "applied"),
    ]
    assert result.ir == _body(payload)
    assert result.find(kind.value, "5") == ((kind.value, label),)
    assert result.find("section", section_label) == (
        (kind.value, label), ("section", section_label),
    )
    assert result.provision_index == {
        (kind.value, "5"): [((kind.value, label),)],
        ("section", section_label): [((kind.value, label), ("section", section_label))],
    }
    if section_label == "2":
        assert result.find("section", "1") is None
    assert result.provision_index == ReplayState(ir=result.ir).provision_index
    assert state.provision_index is old_index
    assert state.find("section", "1") == ((kind.value, "5"), ("section", "1"))


@pytest.mark.parametrize("replay_mode", ["legal_pit", "official_consolidation"])
@pytest.mark.parametrize("strict", [False, True])
@pytest.mark.parametrize("with_failure_sink", [False, True])
def test_fragmentary_chapter_replace_rebuilds_index_preorder(
    replay_mode: Literal["legal_pit", "official_consolidation"],
    strict: bool, with_failure_sink: bool,
) -> None:
    tree = _body(IRNode(kind=IRNodeKind.CHAPTER, label="5", children=(_sec("2"), _sec("1"))))
    state = ReplayState(ir=tree)
    assert list(state.provision_index) == [("chapter", "5"), ("section", "2"), ("section", "1")]
    payload = IRNode(kind=IRNodeKind.CHAPTER, label="5", children=(
        IRNode(kind=IRNodeKind.HEADING, text="New heading"), _sec("1"),
    ))
    op = AmendmentOp(
        op_id="replace_chapter_fragment", op_type=OpType.REPLACE,
        target_unit_kind="chapter", target_section="5",
        source_statute="2000/2", source_issue_date=date(2020, 1, 1),
    )
    resolved = ResolvedOp.from_amendment_op(
        op, muutos_ir=payload, cross_ir=None, target_unit_kind="chapter",
        target_norm="5", target_chapter=None,
        target_address=LegalAddress(path=(("chapter", "5"),)),
    )
    context = StatuteContext(
        id="2000/1", title="Cache control", base_ir=_body(), base_xml_bytes=b"",
    )
    failures: list[FailedOp] | None = [] if with_failure_sink else None
    events: list[ApplyMutationEvent] = []
    result = apply_op(
        state, op, context, payload, replay_mode=replay_mode, rop=resolved,
        failed_ops_out=failures, mutation_events_out=events,
        strict_profile=default_finland_strict_profile() if strict else None,
    )

    assert failures in (None, [])
    assert [(event.helper, event.outcome) for event in events] == [("_apply_container_op", "applied")]
    chapter = result.ir.children[0]
    assert [child.label for child in chapter.children if child.kind is IRNodeKind.SECTION] == ["1", "2"]
    assert list(result.provision_index) == [("chapter", "5"), ("section", "1"), ("section", "2")]
    assert state.find("section", "2") == (("chapter", "5"), ("section", "2"))


@pytest.mark.parametrize("strict", [False, True])
@pytest.mark.parametrize("with_failure_sink", [False, True])
def test_expired_temporary_section_insert_rebuilds_raw_path(
    strict: bool, with_failure_sink: bool,
) -> None:
    old_section = IRNode(kind=IRNodeKind.SECTION, label="27", text="Expired temporary text")
    tree = _body(IRNode(kind=IRNodeKind.CHAPTER, label="4", children=(old_section,)))
    state = ReplayState(ir=tree)
    old_path = (("chapter", "4"), ("section", "27"))
    assert state.find_section_path("27", "4") == old_path
    payload = IRNode(kind=IRNodeKind.SECTION, label="27.", text="New permanent text")
    history = [LegalOperation(
        op_id="snapshot_section_27", sequence=0, action=StructuralAction.REPLACE,
        target=LegalAddress(path=old_path), payload=old_section,
        source=OperationSource(
            statute_id="2003/156", enacted="2003-08-01",
            effective="2003-08-01", expires="2008-08-01",
        ),
    )]
    op = AmendmentOp(
        op_id="insert_permanent_section", op_type=OpType.INSERT,
        target_unit_kind="section", target_section="27", target_chapter="4",
        source_statute="2012/909", source_issue_date=date(2012, 12, 28),
    )
    resolved = ResolvedOp.from_amendment_op(
        op, muutos_ir=payload, cross_ir=None, target_unit_kind="section",
        target_norm="27", target_chapter="4",
        op_source=OperationSource(
            statute_id="2012/909", enacted="2012-12-28", effective="2013-01-01",
        ),
    )
    context = StatuteContext(
        id="2000/1", title="Cache control",
        base_ir=_body(IRNode(kind=IRNodeKind.CHAPTER, label="4")), base_xml_bytes=b"",
    )
    failures: list[FailedOp] | None = [] if with_failure_sink else None
    events: list[ApplyMutationEvent] = []
    result = apply_op(
        state, op, context, payload, replay_mode="legal_pit", rop=resolved,
        replay_history_ops=history, failed_ops_out=failures, mutation_events_out=events,
        strict_profile=default_finland_strict_profile() if strict else None,
    )

    assert failures in (None, [])
    assert [(event.helper, event.outcome) for event in events] == [("_apply_whole_section_op", "applied")]
    assert result.find_section_path("27", "4") == (("chapter", "4"), ("section", "27."))
    assert result.provision_index[("section", "27")] == [(("chapter", "4"), ("section", "27."))]
    assert state.find_section_path("27", "4") == old_path
