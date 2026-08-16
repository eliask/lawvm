from lawvm.core import tree_ops as _tops
from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.tree_ops import Path
from lawvm.finland.scoped_section_resolver import (
    find_scoped_section_insert_parent_path,
    find_scoped_section_path,
    find_unique_part_path,
    section_candidate_paths,
    section_paths_for_label,
    unique_root_or_only_section_path,
    unique_same_part_different_chapter_section_path,
)
from lawvm.finland.statute import ReplayState


def _sec(label: str) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label)


def _chapter(label: str, *children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.CHAPTER, label=label, children=tuple(children))


def _part(label: str, *children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.PART, label=label, children=tuple(children))


def _hcontainer(*children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.HCONTAINER, children=tuple(children))


def _body(*children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.BODY, children=tuple(children))


def test_scoped_section_path_normalizes_roman_part_scope_without_dropping_it() -> None:
    ir = _body(
        _part("1", _chapter("1", _sec("8"))),
        _part("2", _chapter("1", _sec("8"))),
    )
    index = _tops.build_label_index(ir)

    def find_path(kind: str, label: str, scope_kind: str | None, scope_label: str | None) -> Path | None:
        return _tops.find(
            ir,
            kind,
            label,
            scope_kind=scope_kind,
            scope_label=scope_label,
            label_index=index,
        )

    assert find_scoped_section_path(
        ir,
        target_section="8",
        target_chapter="1",
        target_part="II",
        find_path=find_path,
    ) == (("part", "2"), ("chapter", "1"), ("section", "8"))

    assert find_scoped_section_path(
        ir,
        target_section="9",
        target_chapter="1",
        target_part="II",
        find_path=find_path,
    ) is None


def test_unique_part_path_normalizes_letter_suffixed_roman_alias() -> None:
    ir = _body(_hcontainer(_part("iia", _chapter("1"))))
    index = _tops.build_provision_label_index(ir)

    assert find_unique_part_path(
        ir,
        "2a",
        provision_index=index,
    ) == (("hcontainer", ""), ("part", "iia"))


def test_part_scope_matches_swedish_del_prefix_against_canonical_address() -> None:
    ir = _body(_part("deliv", _chapter("1", _sec("8"))))
    index = _tops.build_label_index(ir)

    assert section_paths_for_label(index, "8", target_part="4") == (
        (("part", "deliv"), ("chapter", "1"), ("section", "8")),
    )


def test_unique_part_path_preserves_canonical_alias_ambiguity() -> None:
    ir = _body(_part("IIa"), _part("2a"))
    index = _tops.build_provision_label_index(ir)

    assert find_unique_part_path(ir, "2a", provision_index=index) is None


def test_scoped_section_path_uses_index_for_part_scoped_lookup() -> None:
    ir = _body(
        _part("1", _chapter("1", _sec("8"))),
        _part("2", _chapter("1", _sec("8")), _chapter("2", _sec("8"))),
    )
    index = _tops.build_label_index(ir)

    def fail_find_path(
        _kind: str,
        _label: str,
        _scope_kind: str | None,
        _scope_label: str | None,
    ) -> Path | None:
        raise AssertionError("indexed part-scoped lookup should not scan through find_path")

    assert find_scoped_section_path(
        ir,
        target_section="8",
        target_chapter="2",
        target_part="II",
        find_path=fail_find_path,
        provision_index=index,
    ) == (("part", "2"), ("chapter", "2"), ("section", "8"))

    assert find_scoped_section_path(
        ir,
        target_section="9",
        target_chapter="2",
        target_part="II",
        find_path=fail_find_path,
        provision_index=index,
    ) is None


def test_scoped_section_path_rejects_ambiguous_chapterless_part_lookup() -> None:
    ir = _body(
        _part("2", _chapter("1", _sec("8")), _chapter("2", _sec("8"))),
    )
    index = _tops.build_label_index(ir)

    def fail_find_path(
        _kind: str,
        _label: str,
        _scope_kind: str | None,
        _scope_label: str | None,
    ) -> Path | None:
        raise AssertionError("ambiguous indexed lookup must not fall through to scanning")

    assert find_scoped_section_path(
        ir,
        target_section="8",
        target_part="II",
        find_path=fail_find_path,
        provision_index=index,
    ) is None


def test_scoped_section_path_rejects_ambiguous_chapterless_part_lookup_without_index() -> None:
    ir = _body(
        _part("2", _chapter("1", _sec("8")), _chapter("2", _sec("8"))),
    )

    assert find_scoped_section_path(
        ir,
        target_section="8",
        target_part="II",
        find_path=lambda *_args: None,
    ) is None


def test_section_candidate_paths_retains_all_part_scoped_duplicates() -> None:
    ir = _body(
        _part("2", _chapter("1", _sec("8")), _chapter("2", _sec("8"))),
    )
    index = _tops.build_label_index(ir)

    indexed = section_candidate_paths(
        ir,
        target_section="8",
        target_part="II",
        provision_index=index,
    )
    recursive = section_candidate_paths(
        ir,
        target_section="8",
        target_part="II",
    )

    expected = (
        (("part", "2"), ("chapter", "1"), ("section", "8")),
        (("part", "2"), ("chapter", "2"), ("section", "8")),
    )
    assert indexed == expected
    assert recursive == expected

    reversed_index = {
        key: tuple(reversed(tuple(paths))) if key == ("section", "8") else paths
        for key, paths in index.items()
    }
    assert section_candidate_paths(
        ir,
        target_section="8",
        target_part="II",
        provision_index=reversed_index,
    ) == expected


def test_replay_state_rejects_ambiguous_chapterless_part_lookup() -> None:
    """The production convenience path must not reintroduce first-match lookup."""

    ir = _body(
        _part("2", _chapter("1", _sec("8")), _chapter("2", _sec("8"))),
    )

    assert ReplayState(ir=ir).find_section_path("8", target_part="II") is None


def test_chapter_scoped_section_path_uses_index_without_hijacking_ambiguity() -> None:
    ir = _body(
        _part("1", _chapter("6", _sec("7"))),
        _part("2", _chapter("6", _sec("7"))),
        _part("3", _chapter("8", _sec("7"))),
    )
    index = _tops.build_label_index(ir)

    def find_path(kind: str, label: str, scope_kind: str | None, scope_label: str | None) -> Path | None:
        return _tops.find(
            ir,
            kind,
            label,
            scope_kind=scope_kind,
            scope_label=scope_label,
            label_index=index,
        )

    assert find_scoped_section_path(
        ir,
        target_section="7",
        target_chapter="8",
        find_path=find_path,
        provision_index=index,
    ) == (("part", "3"), ("chapter", "8"), ("section", "7"))

    assert find_scoped_section_path(
        ir,
        target_section="7",
        target_chapter="6",
        find_path=find_path,
        provision_index=index,
    ) is None


def test_chapter_scoped_section_path_canonicalizes_hcontainer_wrapper_duplicates() -> None:
    ir = _body(
        _chapter("5", _sec("83")),
        _hcontainer(_chapter("5", _sec("83"))),
    )
    index = _tops.build_label_index(ir)

    def find_path(kind: str, label: str, scope_kind: str | None, scope_label: str | None) -> Path | None:
        return _tops.find(
            ir,
            kind,
            label,
            scope_kind=scope_kind,
            scope_label=scope_label,
            label_index=index,
        )

    assert find_scoped_section_path(
        ir,
        target_section="83",
        target_chapter="5",
        find_path=find_path,
        provision_index=index,
    ) == (("chapter", "5"), ("section", "83"))


def test_scoped_section_insert_parent_path_keeps_missing_scope_policies_explicit() -> None:
    ir = _body(
        _part("1", _chapter("1", _sec("8"))),
        _part("2", _sec("root")),
    )

    def find_part_path(label: str) -> Path | None:
        return _tops.find(ir, "part", label)

    def fallback_parent(_chapter_label: str | None) -> Path:
        return (("chapter", "fallback"),)

    assert find_scoped_section_insert_parent_path(
        ir,
        chapter_label="9",
        part_label="2",
        find_part_path=find_part_path,
        find_insert_parent_path=fallback_parent,
        missing_part_policy="fallback",
        missing_chapter_in_part_policy="part",
    ) == (("part", "2"),)

    assert find_scoped_section_insert_parent_path(
        ir,
        chapter_label="9",
        part_label="2",
        find_part_path=find_part_path,
        find_insert_parent_path=fallback_parent,
        missing_part_policy="not_found",
        missing_chapter_in_part_policy="not_found",
    ) is None

    assert find_scoped_section_insert_parent_path(
        ir,
        chapter_label="1",
        part_label="3",
        find_part_path=find_part_path,
        find_insert_parent_path=fallback_parent,
        missing_part_policy="fallback",
        missing_chapter_in_part_policy="part",
    ) == (("chapter", "fallback"),)

    assert find_scoped_section_insert_parent_path(
        ir,
        chapter_label="1",
        part_label="3",
        find_part_path=find_part_path,
        find_insert_parent_path=fallback_parent,
        missing_part_policy="not_found",
        missing_chapter_in_part_policy="not_found",
    ) is None


def test_scoped_section_insert_parent_path_uses_provision_index_for_part_chapter() -> None:
    ir = _body(
        _part("1", _chapter("1", _sec("8"))),
        _part("2", _chapter("1", _sec("9"))),
    )
    provision_index = _tops.build_provision_label_index(ir)

    def fail_find_insert_parent(_chapter_label: str | None) -> Path:
        raise AssertionError("fallback parent lookup should not be used")

    assert find_scoped_section_insert_parent_path(
        ir,
        chapter_label="1",
        part_label="2",
        find_part_path=lambda label: _tops.find(ir, "part", label, label_index=provision_index),
        find_insert_parent_path=fail_find_insert_parent,
        missing_part_policy="not_found",
        missing_chapter_in_part_policy="not_found",
        provision_index=provision_index,
    ) == (("part", "2"), ("chapter", "1"))


def test_section_candidate_selectors_keep_part_and_chapter_boundaries() -> None:
    ir = _body(
        _sec("8"),
        _part("1", _chapter("1", _sec("8"))),
        _part("2", _chapter("1", _sec("8")), _chapter("2", _sec("8"))),
    )
    index = _tops.build_label_index(ir)

    all_paths = section_paths_for_label(index, "8")
    assert unique_root_or_only_section_path(all_paths) == (("section", "8"),)

    part_two_paths = section_paths_for_label(index, "8", target_part="II")
    assert part_two_paths == (
        (("part", "2"), ("chapter", "1"), ("section", "8")),
        (("part", "2"), ("chapter", "2"), ("section", "8")),
    )
    assert unique_root_or_only_section_path(part_two_paths) is None
    assert unique_same_part_different_chapter_section_path(
        all_paths,
        target_part="II",
        target_chapter="1",
    ) == (("part", "2"), ("chapter", "2"), ("section", "8"))
