"""Every path-addressed write primitive binds its target by one checked descent.

Write-target rule (``tree_ops._bind_walk``; AGENTS.md section 1.1,
owner decision 2026-11-07): enumerate every walk of the full path that
matches under normalization; a walk raw-exact at every step is the target;
otherwise several normalized walks are ``AmbiguousLookupError`` before any
write; otherwise the unique normalized walk is tolerated.  Exact raw
duplicates (``2``/``2``) stay first-match: recorded frontier R2.

Counterexamples retained from the complete-walk policy review:
with siblings ``"2"`` and ``"2."`` a write naming ``"2."`` used to land on
``"2"``; under duplicate parents the old per-step guard checked only the
first chain that resolved; insert/replace-or-insert/address writers had no
guard at all.

Readers bind through the same walk: ``resolve``/``resolve_required`` and,
the ordinal reader ``resolve_with_ordinals`` /
``resolve_address``.  Reads therefore raise ``AmbiguousLookupError`` where a
write would.  The anchor-relative inserts and the range relabel bind
through it too, keeping their stricter unique-occurrence relation
(``refuse_duplicates=True``): a duplicated occurrence is refused, not
first-matched.
"""

from collections.abc import Callable

import pytest

from lawvm.core import tree_ops as T
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource, StructuralAction
from lawvm.core.semantic_types import IRNodeKind
from lawvm.poland.replay import replay_poland_operations


def _sec(label: str | None, *children: IRNode, text: str = "") -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label, text=text, children=tuple(children))


def _ch(label: str | None, *children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.CHAPTER, label=label, children=tuple(children))


def _body(*children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.BODY, label="0", children=tuple(children))


def _texts(node: IRNode) -> list[tuple[str | None, str]]:
    return [(child.label, child.text) for child in node.children]


_NEW = _sec("x", text="NEW")


def _replacers() -> list[Callable[[IRNode, T.Path], IRNode]]:
    return [
        lambda tree, path: T.replace_at(tree, path, _NEW),
        lambda tree, path: T.replace_at_required(tree, path, _NEW),
        lambda tree, path: T.replace_at_witnessed(tree, path, _NEW).tree,
        lambda tree, path: T.replace_or_insert(tree, path, _NEW),
        lambda tree, path: T.replace_at_address_required(tree, LegalAddress(path=path), _NEW),
    ]


def _removers() -> list[Callable[[IRNode, T.Path], IRNode]]:
    return [
        T.remove_at,
        T.remove_at_required,
        lambda tree, path: T.remove_at_witnessed(tree, path).tree,
        lambda tree, path: T.remove_at_address_required(tree, LegalAddress(path=path)),
    ]


def _inserters() -> list[Callable[[IRNode, T.Path], IRNode]]:
    return [
        lambda tree, parent: T.insert_sorted(tree, parent, _sec("9", text="INS")),
        lambda tree, parent: T.insert_sorted_required(tree, parent, _sec("9", text="INS")),
        lambda tree, parent: T.insert_sorted_witnessed(tree, parent, _sec("9", text="INS")).tree,
        lambda tree, parent: T.insert_sorted_address_required(tree, LegalAddress(path=parent), _sec("9", text="INS")),
    ]


@pytest.mark.parametrize(("label", "hit"), [("2", 0), ("2.", 1)])
def test_raw_exact_sibling_wins_over_a_normalized_collision(label: str, hit: int) -> None:
    tree = _body(_sec("2", text="a"), _sec("2.", text="b"))
    for write in _replacers():
        out = write(tree, (("section", label),))
        assert [c.text for c in out.children] == ["NEW" if i == hit else t for i, t in enumerate(("a", "b"))]
    for write in _removers():
        out = write(tree, (("section", label),))
        assert [c.text for c in out.children] == [("a", "b")[1 - hit]]


def test_raw_exact_walk_wins_under_exact_duplicate_parents() -> None:
    """chapter "2"{"5."} then chapter "2"{"5"}; the exact "5" is the target."""
    tree = _body(_ch("2", _sec("5.", text="dotted")), _ch("2", _sec("5", text="exact")))
    path = (("chapter", "2"), ("section", "5"))
    for write in _replacers():
        out = write(tree, path)
        assert _texts(out.children[0]) == [("5.", "dotted")]
        assert _texts(out.children[1]) == [("x", "NEW")]
    for write in _removers():
        out = write(tree, path)
        assert _texts(out.children[0]) == [("5.", "dotted")]
        assert _texts(out.children[1]) == []
    witnessed = T.replace_at_witnessed(tree, path, _NEW)
    assert witnessed.audit.audit_status == "clean"


def test_unique_exact_write_under_a_colliding_scope_spelling_lands() -> None:
    """chapters "2"{1} and "2."{5}; ("2.", 5) has one raw-exact walk."""
    tree = _body(_ch("2", _sec("1", text="one")), _ch("2.", _sec("5", text="five")))
    path = (("chapter", "2."), ("section", "5"))
    for write in _replacers():
        out = write(tree, path)
        assert _texts(out.children[0]) == [("1", "one")]
        assert _texts(out.children[1]) == [("x", "NEW")]


def test_two_spellings_without_an_exact_walk_refuse_every_writer() -> None:
    tree = _body(_sec("2", text="a"), _sec("2.", text="b"))
    path = (("section", "2 "),)
    for write in _replacers() + _removers():
        with pytest.raises(T.AmbiguousLookupError):
            write(tree, path)
    nested = _body(_ch("2", _sec("5", text="a")), _ch("2.", _sec("5", text="b")))
    for write in _replacers() + _removers():
        with pytest.raises(T.AmbiguousLookupError):
            write(nested, (("chapter", "2 "), ("section", "5")))
    for insert in _inserters():
        with pytest.raises(T.AmbiguousLookupError):
            insert(nested, (("chapter", "2 "),))
    assert _texts(tree) == [("2", "a"), ("2.", "b")]


def test_insert_parent_binds_the_raw_exact_chapter() -> None:
    """insert under ("chapter", "2.") used to land in chapter "2"."""
    tree = _body(_ch("2", _sec("1", text="one")), _ch("2.", _sec("5", text="five")))
    for insert in _inserters():
        out = insert(tree, (("chapter", "2."),))
        assert _texts(out.children[0]) == [("1", "one")]
        assert _texts(out.children[1]) == [("5", "five"), ("9", "INS")]


def test_replace_or_insert_never_falls_through_beside_a_collision() -> None:
    tree = _body(_ch("2", _sec("5", text="a")), _ch("2.", _sec("5", text="b")))
    with pytest.raises(T.AmbiguousLookupError):
        T.replace_or_insert(tree, (("chapter", "2 "), ("section", "5")), _NEW)
    absent = T.replace_or_insert(tree, (("chapter", "2."), ("section", "7")), _sec("7", text="NEW"))
    assert _texts(absent.children[1]) == [("5", "b"), ("7", "NEW")]


def test_address_ordinal_selects_the_duplicate_occurrence() -> None:
    tree = _body(_sec("6", text="first"), _sec("6", text="second"))
    second = LegalAddress(path=(("section", "6"),), ordinals=((0, 2),))
    assert [c.text for c in T.replace_at_address_required(tree, second, _NEW).children] == ["first", "NEW"]
    assert [c.text for c in T.remove_at_address_required(tree, second).children] == ["first"]
    inserted = T.insert_after_address_once(tree, second, _sec("7", text="after"))
    assert inserted is not None
    assert [c.text for c in inserted.children] == ["first", "second", "after"]


def test_unlabeled_and_dotted_siblings_bind_their_own_spelling() -> None:
    tree = _body(_sec(None, text="a"), _sec(".", text="b"))
    assert [c.text for c in T.replace_at(tree, (("section", "."),), _NEW).children] == ["a", "NEW"]
    assert [c.text for c in T.remove_at(tree, (("section", ""),)).children] == ["b"]
    with pytest.raises(T.AmbiguousLookupError):
        T.replace_at(tree, (("section", "-"),), _NEW)


def test_supported_writes_are_unchanged() -> None:
    # A unique normalized spelling still resolves (one child, one spelling).
    tree = _body(_sec("1", text="a"), _sec("2", text="b"))
    replaced = T.replace_at(tree, (("section", "2."),), _sec("2", text="x"))
    assert _texts(replaced) == [("1", "a"), ("2", "x")]
    assert [c.label for c in T.remove_at(tree, (("section", "1"),)).children] == ["2"]
    # Exact raw duplicates stay first-match.
    dup = _body(_sec("3", text="a"), _sec("3", text="b"))
    assert [c.text for c in T.replace_at(dup, (("section", "3"),), _sec("3", text="x")).children] == ["x", "b"]
    assert [c.text for c in T.remove_at(dup, (("section", "3"),)).children] == ["b"]
    # A missing path stays a copy for the unchecked primitives and fails for the required ones.
    assert T.remove_at(tree, (("section", "9"),)) == tree
    assert T.replace_at(tree, (("section", "9"),), _NEW) == tree
    with pytest.raises(T.MissingPathError):
        T.replace_at_required(tree, (("section", "9"),), _NEW)
    with pytest.raises(T.MissingPathError):
        T.insert_sorted_required(tree, (("chapter", "9"),), _NEW)


def test_poland_replay_repeal_removes_the_raw_exact_section() -> None:
    """Production consumer: the Poland materializer calls unwitnessed remove_at."""
    op = LegalOperation(
        op_id="pl-repeal",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("section", "2."),)),
        source=OperationSource(statute_id="pl/test", effective="2026-01-01", enacted="2025-01-01"),
    )

    # On master this removed the "2" sibling and kept "2.".
    result = replay_poland_operations(_body(_sec("2", text="a"), _sec("2.", text="b")), (op,))
    assert _texts(result.state) == [("2", "a")]


def test_resolve_binds_the_node_replace_at_writes() -> None:
    """siblings "5." then "5"; reads and writes bind one node."""
    tree = _body(_sec("5.", text="DOT"), _sec("5", text="EXACT"))
    path = (("section", "5"),)
    for read in (
        lambda: T.resolve(tree, path),
        lambda: T.resolve_required(tree, path),
        lambda: T.resolve_address(tree, LegalAddress(path=path)),
    ):
        node = read()
        assert node is not None and node.text == "EXACT"
    assert [c.text for c in T.replace_at(tree, path, _NEW).children] == ["DOT", "NEW"]
    # Under exact-duplicate parents (review F2) the read binds the raw-exact walk too.
    nested = _body(_ch("2", _sec("5.", text="dotted")), _ch("2", _sec("5", text="exact")))
    found = T.resolve(nested, (("chapter", "2"), ("section", "5")))
    assert found is not None and found.text == "exact"
    # No raw-exact walk and two spellings: the read refuses as the write does.
    with pytest.raises(T.AmbiguousLookupError):
        T.resolve(tree, (("section", "5 "),))
    with pytest.raises(T.AmbiguousLookupError):
        T.resolve_required(tree, (("section", "5 "),))
    # One normalized spelling is still tolerated; a miss is still None.
    lone = _body(_sec("5", text="ONLY"))
    tolerated = T.resolve(lone, (("section", "5."),))
    assert tolerated is not None and tolerated.text == "ONLY"
    assert T.resolve(lone, (("section", "6"),)) is None


def test_witnessed_removal_under_a_collision_is_told_apart_by_bound_path_and_hash() -> None:
    """Review delta N4: removed_paths holds only the parent for either sibling."""
    tree = _body(_sec("1", text="a"), _sec("1.", text="b"))
    exact = T.remove_at_witnessed(tree, (("section", "1"),)).receipt
    dotted = T.remove_at_witnessed(tree, (("section", "1."),)).receipt

    assert exact.removed_paths == dotted.removed_paths
    assert exact.bound_target_path != dotted.bound_target_path
    assert exact.post_hashes != dotted.post_hashes


def _sub(label: str, text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.SUBSECTION, label=label, text=text)


def _read_write_same(tree: IRNode, address: LegalAddress) -> str:
    """Read the address, write it, and return the text of the node both bound."""
    read = T.resolve_address(tree, address)
    assert read is not None
    written = T.replace_at_address_required(tree, address, _NEW)
    walk = T._address_walk(tree, address)
    assert walk is not None and T._node_at(tree, walk) is read
    assert T._node_at(written, walk) is _NEW
    return read.text


def test_ordinal_reads_bind_the_node_ordinal_writes_bind() -> None:
    """an ordinal address reads and writes one node."""
    # Codex witness: the ordinal picks chapter 2; the unqualified section step
    # used to read the first normalized "5." while the write took raw "5".
    chapter = _body(_ch("2", _sec("5.", text="DOT"), _sec("5", text="EXACT")))
    address = LegalAddress(path=(("chapter", "2"), ("section", "5")), ordinals=((0, 1),))
    assert _read_write_same(chapter, address) == "EXACT"
    # Deeper level (Claude witness): ordinal on the section, collision below.
    deeper = _body(
        _sec("5", _sub("1.", "DOT1"), _sub("1", "EXACT1")),
        _sec("5", _sub("1", "B1")),
    )
    first = LegalAddress(path=(("section", "5"), ("subsection", "1")), ordinals=((0, 1),))
    assert _read_write_same(deeper, first) == "EXACT1"
    second = LegalAddress(path=(("section", "5"), ("subsection", "1")), ordinals=((0, 2),))
    assert _read_write_same(deeper, second) == "B1"


def test_sparse_ordinals_keep_the_raw_exact_rule_at_unqualified_depths() -> None:
    tree = _body(
        _ch("2.", _sec("5", text="dot-a")),
        _ch("2", _sec("5", text="a"), _sec("5", text="b")),
    )
    # Ordinal only on the section depth: the chapter step binds raw-exact "2".
    address = LegalAddress(path=(("chapter", "2"), ("section", "5")), ordinals=((1, 2),))
    assert _read_write_same(tree, address) == "b"
    # Two spellings and no raw-exact walk at the unqualified depth: read and
    # write both refuse before anything is written.
    spelled = _body(_ch("2.", _sec("5", text="a")), _ch("2 ", _sec("5", text="b")))
    ambiguous = LegalAddress(path=(("chapter", "2"), ("section", "5")), ordinals=((1, 1),))
    with pytest.raises(T.AmbiguousLookupError):
        T.resolve_address(spelled, ambiguous)
    with pytest.raises(T.AmbiguousLookupError):
        T.replace_at_address_required(spelled, ambiguous, _NEW)
    # An ordinal past the last occurrence is absent for both.
    past = LegalAddress(path=(("chapter", "2"), ("section", "5")), ordinals=((1, 3),))
    assert T.resolve_address(tree, past) is None
    with pytest.raises(T.MissingPathError):
        T.replace_at_address_required(tree, past, _NEW)


def test_japan_replace_reads_and_writes_the_same_ordinal_occurrence() -> None:
    """Production read-then-write consumer: the Japan REPLACE materializer.

    It reads the address, checks the payload label against the read node, and
    then writes the address.  Before the shared binding relation the read bound "1." and the write
    "1", so the label check refused the exact occurrence.
    """
    from lawvm.core.ir import IRStatute
    from lawvm.japan.replay import _materialize_japanese_operation, replay_japanese_operation

    statute = IRStatute(
        statute_id="401AC0000000002",
        title="序数試験法",
        body=_body(
            _sec("5", _sub("1.", "DOT1"), _sub("1", "EXACT1")),
            _sec("5", _sub("1", "B1")),
        ),
    )
    payload = _sub("1", "NEW1")
    operation = LegalOperation(
        op_id="jp-test:ordinal-read-write",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "5"), ("subsection", "1")), ordinals=((0, 1),)),
        payload=payload,
    )

    candidate = _materialize_japanese_operation(statute, operation)
    assert candidate.applied
    first, second = candidate.new_state.body.children
    assert [(c.label, c.text) for c in first.children] == [("1.", "DOT1"), ("1", "NEW1")]
    assert [(c.label, c.text) for c in second.children] == [("1", "B1")]

    # Duplicate-parent footprints remain a separate, unsupported boundary
    # family. The production entry reports the corrected materializer result
    # while preserving its existing phase-local refusal to publish that write.
    replay = replay_japanese_operation(statute, operation, authorize=True)
    assert replay.invariant_account is not None
    assert replay.invariant_account.materializer_claimed_applied
    assert not replay.applied
    assert replay.after is statute
    assert "phase_local_admission_required" in replay.invariant_account.invariant_rejection_codes


@pytest.mark.parametrize("relative", [False, True])
def test_anchor_relative_inserts_bind_the_raw_exact_anchor(relative: bool) -> None:
    """Review round 3 WT4: "5." beside "5", insert after "5" lands after "5"."""
    tree = _body(_sec("5.", text="DOT"), _sec("5", text="EXACT"), _sec("7", text="z"))
    added = _sec("6", text="NEW")
    after = (
        T.insert_relative_witnessed(tree, (), "5", added).tree
        if relative
        else T.insert_after(tree, (), "5", added)
    )
    assert _texts(after) == [("5.", "DOT"), ("5", "EXACT"), ("6", "NEW"), ("7", "z")]
    # The anchor-relative inserts keep the unique-occurrence relation: an
    # exact duplicate anchor or a duplicated parent walk is refused.
    for refused in (
        _body(_sec("5", text="a"), _sec("5", text="b")),
        _body(_ch("2", _sec("5", text="a")), _ch("2", _sec("5", text="b"))),
    ):
        parent = () if refused.children[0].kind == IRNodeKind.SECTION else (("chapter", "2"),)
        with pytest.raises(ValueError, match="exactly one"):
            if relative:
                T.insert_relative_witnessed(refused, parent, "5", added)
            else:
                T.insert_after(refused, parent, "5", added)
    # The other spelling still binds its own anchor.
    dotted = T.insert_after(tree, (), "5.", added)
    assert [c.label for c in dotted.children] == ["5.", "6", "5", "7"]
    with pytest.raises(T.MissingPathError):
        T.insert_relative_witnessed(tree, (("chapter", "9"),), "5", added)


def test_range_relabel_binds_the_raw_exact_parent_and_source() -> None:
    """Review round 3 WT4: chapters "2" and "2." each with section 5."""
    from lawvm.core.range_migration import RangeMigrationSpec, RangeMigrationStep

    def relabel(tree: IRNode, source: str, destination: str) -> T.RangeMigrationApplyResult:
        step = RangeMigrationStep(
            source=LegalAddress(path=(("chapter", "2"), ("section", source))),
            destination=LegalAddress(path=(("chapter", "2"), ("section", destination))),
        )
        return T.relabel_range_atomic(tree, RangeMigrationSpec(steps=(step,)))

    tree = _body(_ch("2", _sec("5", text="a")), _ch("2.", _sec("5", text="b")))
    result = relabel(tree, "5", "6")
    assert result.status == "applied" and result.node is not None
    assert [_texts(ch) for ch in result.node.children] == [[("6", "a")], [("5", "b")]]
    # Source: "5." beside "5", relabel "5" moves the raw-exact sibling.
    sources = _body(_ch("2", _sec("5.", text="dot"), _sec("5", text="exact")))
    moved = relabel(sources, "5", "6")
    assert moved.status == "applied" and moved.node is not None
    assert _texts(moved.node.children[0]) == [("5.", "dot"), ("6", "exact")]
    # Documented exception: an exact duplicate parent stays refused.
    duplicate = _body(_ch("2", _sec("5", text="a")), _ch("2", _sec("5", text="b")))
    blocked = relabel(duplicate, "5", "6")
    assert blocked.status == "blocked"
    assert blocked.reason_code == "core_range_migration_parent_unresolved"
    twin_sources = _body(_ch("2", _sec("5", text="a"), _sec("5", text="b")))
    assert relabel(twin_sources, "5", "6").reason_code == "core_range_migration_source_ambiguous"


@pytest.mark.parametrize("write", _replacers() + _removers())
def test_repeated_normalized_spelling_without_an_exact_walk_is_ambiguous(write: Callable[[IRNode, T.Path], IRNode]) -> None:
    tree = _body(_sec("2", text="A"), _sec("2", text="B"))
    path = (("section", "2."),)
    with pytest.raises(T.AmbiguousLookupError):
        T.resolve(tree, path)
    with pytest.raises(T.AmbiguousLookupError):
        write(tree, path)
    assert _texts(tree) == [("2", "A"), ("2", "B")]


def test_witnessed_write_retains_the_resolved_raw_path() -> None:
    tree = _body(_ch("2", _sec("5", text="OLD")))
    requested = (("chapter", "2."), ("section", "5."))
    outcome = T.replace_at_witnessed(tree, requested, _sec("5", text="NEW"))
    assert outcome.receipt.bound_target_path == (("chapter", "2"), ("section", "5"))
    assert outcome.audit.audit_status == "clean"
    assert outcome.tree.children[0].children[0].text == "NEW"




def test_exactness_is_decided_over_the_complete_walk() -> None:
    tree = _body(_ch("2", _sec("5.", text="A")), _ch("2.", _sec("5", text="B")))
    path = (("chapter", "2"), ("section", "5"))
    with pytest.raises(T.AmbiguousLookupError):
        T.resolve(tree, path)
    for write in _replacers() + _removers():
        with pytest.raises(T.AmbiguousLookupError):
            write(tree, path)
    assert tree.children[0].children[0].text == "A"
    assert tree.children[1].children[0].text == "B"
