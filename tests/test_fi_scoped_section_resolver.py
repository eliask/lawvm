from lawvm.core import tree_ops as _tops
from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.tree_ops import Path
from lawvm.finland.scoped_section_resolver import (
    chapter_candidate_paths,
    chapter_candidate_paths_for_write,
    find_scoped_section_insert_parent_path,
    find_scoped_section_path,
    find_scoped_section_path_for_write,
    find_unique_chapter_path,
    find_unique_chapter_path_for_write,
    find_unique_part_path,
    find_unique_part_path_for_write,
    section_candidate_paths,
    section_candidate_paths_for_write,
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

    assert find_scoped_section_path(
        ir,
        target_section="8",
        target_chapter="1",
        target_part="II",
    ) == (("part", "2"), ("chapter", "1"), ("section", "8"))

    assert find_scoped_section_path(
        ir,
        target_section="9",
        target_chapter="1",
        target_part="II",
    ) is None


def test_scoped_section_path_prefers_one_raw_exact_walk_over_normalized_aliases() -> None:
    """One complete raw-exact walk wins even when a normalized alias also matches."""
    ir = _body(
        _part("2", _chapter("2", _sec("5")), _chapter("2.", _sec("5."))),
    )
    index = _tops.build_label_index(ir)

    assert find_scoped_section_path(
        ir,
        target_section="5",
        target_chapter="2",
        target_part="2",
        provision_index=index,
    ) == (("part", "2"), ("chapter", "2"), ("section", "5"))


def test_scoped_section_path_keeps_two_raw_alias_walks_ambiguous() -> None:
    """No complete raw-exact walk and two normalized walks remain ambiguous."""
    ir = _body(
        _part("2", _chapter("2", _sec("5.")), _chapter("2.", _sec("5"))),
    )
    index = _tops.build_label_index(ir)

    assert find_scoped_section_path(
        ir,
        target_section="5",
        target_chapter="2",
        target_part="2",
        provision_index=index,
    ) is None
    assert len(
        section_candidate_paths(
            ir,
            target_section="5",
            target_chapter="2",
            target_part="2",
            provision_index=index,
        )
    ) == 2


def test_census_retains_identical_occurrences_and_withholds_first_match_authority() -> None:
    """Two sibling ``section:8`` nodes are two legal occurrences, not one match."""
    ir = _body(_chapter("1", _sec("8"), _sec("8"), _sec("9")))
    index = _tops.build_label_index(ir)

    expected = (
        (("chapter", "1"), ("section", "8")),
        (("chapter", "1"), ("section", "8")),
    )
    for provision_index in (None, index):
        assert section_candidate_paths(
            ir,
            target_section="8",
            target_chapter="1",
            provision_index=provision_index,
        ) == expected
        assert find_scoped_section_path(
            ir,
            target_section="8",
            target_chapter="1",
            provision_index=provision_index,
        ) is None

    assert ReplayState(ir=ir).find_section_path("8", "1") is None
    assert find_scoped_section_path(
        ir,
        target_section="9",
        target_chapter="1",
        provision_index=index,
    ) == (("chapter", "1"), ("section", "9"))


def test_scoped_section_path_uses_one_normalized_walk_when_no_raw_exact_exists() -> None:
    """Zero raw-exact and one normalized candidate is the normalized-unique binding."""
    ir = _body(_part("2", _chapter("2.", _sec("5."))))

    assert find_scoped_section_path(
        ir,
        target_section="5",
        target_chapter="2",
        target_part="II",
    ) == (("part", "2"), ("chapter", "2."), ("section", "5."))


def test_unscoped_section_path_prefers_raw_exact_and_withholds_alias_ambiguity() -> None:
    exact_ir = _body(_sec("5"), _sec("5."))
    assert find_scoped_section_path(
        exact_ir,
        target_section="5",
    ) == (("section", "5"),)

    alias_ir = _body(_sec("5."), _sec("5.."))
    assert find_scoped_section_path(
        alias_ir,
        target_section="5",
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


def test_unique_part_path_retains_repeated_physical_parts() -> None:
    ir = _body(
        _part("2", _chapter("9", _sec("16"))),
        _part("2", _chapter("9", _sec("16"))),
    )
    index = _tops.build_provision_label_index(ir)

    expected = (
        (("part", "2"),),
        (("part", "2"),),
    )
    assert find_unique_part_path(ir, "II") == (("part", "2"),)
    assert find_unique_part_path(ir, "II", provision_index=index) == (("part", "2"),)
    assert find_unique_part_path_for_write(ir, "II") is None
    assert find_unique_part_path_for_write(ir, "II", provision_index=index) is None
    # The duplicate path values are two physical candidates, not one write key.
    assert tuple(
        path
        for path in index[("part", "2")]
    ) == expected

    wrapped_alias = _body(
        _part("2", _chapter("9", _sec("16"))),
        _hcontainer(_part("2", _chapter("9", _sec("16")))),
    )
    assert find_unique_part_path(wrapped_alias, "II") == (("part", "2"),)
    assert find_unique_part_path_for_write(wrapped_alias, "II") is None


def test_unique_chapter_path_counts_empty_and_repeated_physical_chapters() -> None:
    ir = _body(
        _part("1", _chapter("9")),
        _part("2", _chapter("9")),
    )
    index = _tops.build_provision_label_index(ir)

    assert find_unique_chapter_path(ir, "9", provision_index=index) is None
    assert find_unique_chapter_path(
        ir,
        "9",
        target_part="2",
        provision_index=index,
    ) == (("part", "2"), ("chapter", "9"))

    repeated = _body(
        _part("2", _chapter("9"), _chapter("9")),
    )
    assert chapter_candidate_paths(
        repeated,
        "9",
        target_part="II",
    ) == (
        (("part", "2"), ("chapter", "9")),
        (("part", "2"), ("chapter", "9")),
    )
    assert find_unique_chapter_path(repeated, "9", target_part="II") is None


def test_unique_chapter_path_matches_numeric_source_label_with_index() -> None:
    ir = _body(_chapter("2luku.", _sec("1")))
    index = _tops.build_provision_label_index(ir)

    assert find_unique_chapter_path(ir, "2", provision_index=index) == (
        ("chapter", "2luku."),
    )
    assert section_candidate_paths(
        ir,
        target_section="1",
        target_chapter="2",
        provision_index=index,
    ) == ((("chapter", "2luku."), ("section", "1")),)
    assert find_scoped_section_path_for_write(
        ir,
        target_section="1",
        target_chapter="2",
        provision_index=index,
    ) == (("chapter", "2luku."), ("section", "1"))


def test_write_census_keeps_equal_wrapper_and_shared_physical_occurrences() -> None:
    shared_section = _sec("16")
    shared_chapter = _chapter("9", shared_section)
    ir = _body(
        _part("2", shared_chapter),
        _hcontainer(_part("2", shared_chapter)),
    )

    # Query projection retains the settled identical-wrapper equivalence.
    assert chapter_candidate_paths(ir, "9", target_part="II") == (
        (("part", "2"), ("chapter", "9")),
    )
    assert section_candidate_paths(
        ir,
        target_section="16",
        target_chapter="9",
        target_part="II",
    ) == ((("part", "2"), ("chapter", "9"), ("section", "16")),)

    # A mutation needs a physical parent census; equal content is not
    # topology identity and cannot authorize the first occurrence.
    duplicate_chapters = (
        (("hcontainer", ""), ("part", "2"), ("chapter", "9")),
        (("part", "2"), ("chapter", "9")),
    )
    duplicate_sections = (
        (
            ("hcontainer", ""),
            ("part", "2"),
            ("chapter", "9"),
            ("section", "16"),
        ),
        (("part", "2"), ("chapter", "9"), ("section", "16")),
    )
    assert chapter_candidate_paths_for_write(ir, "9", target_part="II") == duplicate_chapters
    assert find_unique_chapter_path_for_write(ir, "9", target_part="II") is None
    assert section_candidate_paths_for_write(
        ir,
        target_section="16",
        target_chapter="9",
        target_part="II",
    ) == duplicate_sections
    assert find_scoped_section_path_for_write(
        ir,
        target_section="16",
        target_chapter="9",
        target_part="II",
    ) is None


def test_scoped_section_path_uses_index_for_part_scoped_lookup() -> None:
    ir = _body(
        _part("1", _chapter("1", _sec("8"))),
        _part("2", _chapter("1", _sec("8")), _chapter("2", _sec("8"))),
    )
    index = _tops.build_label_index(ir)

    for target_section, target_chapter in (("8", "2"), ("9", "2")):
        indexed = find_scoped_section_path(
            ir,
            target_section=target_section,
            target_chapter=target_chapter,
            target_part="II",
            provision_index=index,
        )
        scanned = find_scoped_section_path(
            ir,
            target_section=target_section,
            target_chapter=target_chapter,
            target_part="II",
        )
        assert indexed == scanned

    assert find_scoped_section_path(
        ir,
        target_section="8",
        target_chapter="2",
        target_part="II",
        provision_index=index,
    ) == (("part", "2"), ("chapter", "2"), ("section", "8"))

    assert find_scoped_section_path(
        ir,
        target_section="9",
        target_chapter="2",
        target_part="II",
        provision_index=index,
    ) is None


def test_scoped_section_path_rejects_ambiguous_chapterless_part_lookup() -> None:
    ir = _body(
        _part("2", _chapter("1", _sec("8")), _chapter("2", _sec("8"))),
    )
    index = _tops.build_label_index(ir)

    indexed = find_scoped_section_path(
        ir,
        target_section="8",
        target_part="II",
        provision_index=index,
    )
    assert indexed == find_scoped_section_path(ir, target_section="8", target_part="II")
    assert indexed is None


def test_scoped_section_path_rejects_ambiguous_chapterless_part_lookup_without_index() -> None:
    ir = _body(
        _part("2", _chapter("1", _sec("8")), _chapter("2", _sec("8"))),
    )

    assert find_scoped_section_path(
        ir,
        target_section="8",
        target_part="II",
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

    assert find_scoped_section_path(
        ir,
        target_section="7",
        target_chapter="8",
        provision_index=index,
    ) == (("part", "3"), ("chapter", "8"), ("section", "7"))

    assert find_scoped_section_path(
        ir,
        target_section="7",
        target_chapter="6",
        provision_index=index,
    ) is None


def test_chapter_scoped_section_path_canonicalizes_hcontainer_wrapper_duplicates() -> None:
    ir = _body(
        _chapter("5", _sec("83")),
        _hcontainer(_chapter("5", _sec("83"))),
    )
    index = _tops.build_label_index(ir)

    assert find_scoped_section_path(
        ir,
        target_section="83",
        target_chapter="5",
        provision_index=index,
    ) == (("chapter", "5"), ("section", "83"))


def test_distinct_live_nodes_at_one_canonical_address_are_ambiguous() -> None:
    """Wrapper aliasing cannot erase two distinct live legal occurrences."""

    def _text_section(label: str, text: str) -> IRNode:
        return IRNode(
            kind=IRNodeKind.SECTION,
            label=label,
            children=(
                IRNode(kind=IRNodeKind.CONTENT, text=text),
            ),
        )

    ir = _body(
        _chapter("5", _text_section("83", "direct")),
        _hcontainer(_chapter("5", _text_section("83", "wrapped"))),
    )
    index = _tops.build_label_index(ir)

    assert section_candidate_paths(
        ir,
        target_section="83",
        target_chapter="5",
        provision_index=index,
    ) == (
        (("chapter", "5"), ("section", "83")),
        (("chapter", "5"), ("section", "83")),
    )
    assert find_scoped_section_path(
        ir,
        target_section="83",
        target_chapter="5",
        provision_index=index,
    ) is None


def test_complete_walk_withholds_chapter_alias_ambiguity() -> None:
    """Chapter 2 / section 5. versus chapter 2. / section 5 is not first-match."""
    state = ReplayState(
        ir=_body(
            _chapter("2", _sec("5.")),
            _chapter("2.", _sec("5")),
        )
    )

    # Unscoped, the section label "5" is itself raw-exact, so that walk wins.
    assert state.find_section_path("5") == (
        ("chapter", "2."),
        ("section", "5"),
    )
    # Under a declared chapter scope neither complete walk is wholly raw-exact.
    assert state.find_section_path("5", "2") is None
    assert state.find_section_path("5.", "2") == (
        ("chapter", "2"),
        ("section", "5."),
    )
    assert state.find_section_path("5", "2.") == (
        ("chapter", "2."),
        ("section", "5"),
    )


def test_insert_parent_refuses_duplicate_scoped_chapters() -> None:
    """Two live chapters at the same scoped address are not first-match parents."""
    ir = _body(
        _part(
            "2",
            _chapter("1", _sec("8")),
            _chapter("1", _sec("9")),
        )
    )

    for use_index in (False, True):
        assert find_scoped_section_insert_parent_path(
            ir,
            chapter_label="1",
            part_label="2",
            find_part_path=lambda label: (("part", "2"),),
            find_insert_parent_path=lambda label: (("chapter", "1"),),
            missing_part_policy="not_found",
            missing_chapter_in_part_policy="not_found",
            provision_index=_tops.build_label_index(ir) if use_index else None,
        ) is None


def test_replay_state_raw_label_relabel_rebuilds_index_and_forgets_old_path() -> None:
    """A raw 5. -> 5 relabel invalidates the cached path and the section index."""
    import lawvm.core.tree_ops as tree_ops

    state = ReplayState(ir=_body(_chapter("2", _sec("5."))))
    old_path = (("chapter", "2"), ("section", "5."))
    assert state.find_section_path("5", "2") == old_path
    assert ("section", "5") in state.provision_index

    relabelled_ir = tree_ops.replace_at(
        state.ir,
        old_path,
        _sec("5"),
    )
    relabelled_state = state.with_ir(relabelled_ir)

    assert relabelled_state.find_section_path("5", "2") == (
        ("chapter", "2"),
        ("section", "5"),
    )
    assert section_candidate_paths(
        relabelled_state.ir,
        target_section="5",
        target_chapter="2",
        provision_index=relabelled_state.provision_index,
    ) == ((("chapter", "2"), ("section", "5")),)
    assert relabelled_state.find_section_path("5.", "2") == (
        ("chapter", "2"),
        ("section", "5"),
    )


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
