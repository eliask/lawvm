from types import SimpleNamespace
from typing import Any, cast

import pytest

from lawvm.core.ir import IRNode, LegalAddress, LegalOperation
from lawvm.core.parse_witness import ParseWitness
from lawvm.core.provenance import OperationSource
from lawvm.core.semantic_types import FacetKind, IRNodeKind, StructuralAction
from lawvm.finland.scope import (
    _chapter_chunk_mentions_lo,
    _johtolause_explicitly_binds_chapter_section,
    _johtolause_explicitly_mentions_chaptered_section_target,
    assign_chapter_scope_from_johtolause,
    assign_scope_from_renumber_destinations,
    clear_scope_caches,
    normalize_section_host_address,
    strip_unjustified_chapter_scope_from_unique_sections,
)
import lawvm.finland.scope as scope_module
from lawvm.finland.ops import (
    AmendmentOp,
    ScopeConfidence,
    ScopeResolutionConfidence,
    ScopeResolutionSource,
    lo_scope_confidence,
    lo_with_scope_confidence,
)
from lawvm.finland.statute import ReplayState


def test_clear_scope_caches_releases_replay_root_references() -> None:
    """Scope indexes are replay-local and cannot accumulate statute roots."""

    root = IRNode(kind=IRNodeKind.BODY)
    scope_module._CHAPTER_SECTION_INDEX_CACHE[(id(root), 0)] = (root, cast(Any, object()))
    scope_module._CHAPTER_SECTION_INDEX_BY_PROVISION_INDEX_CACHE[id(root)] = (
        cast(Any, root),
        cast(Any, object()),
    )
    scope_module._PART_SCOPED_CHAPTERS_CACHE[(id(root), 0, None)] = (
        root,
        [root],
    )

    clear_scope_caches()

    assert not scope_module._CHAPTER_SECTION_INDEX_CACHE
    assert not scope_module._CHAPTER_SECTION_INDEX_BY_PROVISION_INDEX_CACHE
    assert not scope_module._PART_SCOPED_CHAPTERS_CACHE


def test_scope_confidence_path_scan_preserves_last_duplicate_chapter() -> None:
    """The allocation-free chapter lookup keeps the legacy last-value rule."""

    operation = LegalOperation(
        op_id="duplicate-chapter-scope",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(
                ("chapter", "1"),
                ("section", "8"),
                ("chapter", "3"),
            )
        ),
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_from_explicit_chunk",
            source=ScopeResolutionSource.EXPLICIT_CHUNK,
            confidence=ScopeResolutionConfidence.EXPLICIT,
        ),
    )

    witness = lo_scope_confidence(operation)
    assert witness is not None
    assert witness.resolved_chapter == "3"
    normalized = lo_with_scope_confidence(operation, witness)
    assert isinstance(normalized.scope_confidence, ScopeConfidence)
    assert normalized.scope_confidence.resolved_chapter == "3"


def test_chapter_chunk_mentions_lo_preserves_last_duplicate_path_labels() -> None:
    operation = LegalOperation(
        op_id="duplicate-scope-path",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(
                ("section", "3"),
                ("section", "4"),
            )
        ),
    )

    assert _chapter_chunk_mentions_lo("muutetaan 4 §", operation)
    assert not _chapter_chunk_mentions_lo("muutetaan 3 §", operation)


def test_base_section_chapter_cache_preserves_duplicate_and_part_scope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.PART,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="2",
                        children=(IRNode(kind=IRNodeKind.SECTION, label="8"),),
                    ),
                ),
            ),
            IRNode(
                kind=IRNodeKind.PART,
                label="2",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="3",
                        children=(IRNode(kind=IRNodeKind.SECTION, label="8"),),
                    ),
                ),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="4",
                children=(IRNode(kind=IRNodeKind.SECTION, label="8"),),
            ),
        ),
    )
    scope_module.clear_scope_caches()
    calls = 0
    original = scope_module._build_base_section_chapter_index

    def build(base_ir: IRNode):
        nonlocal calls
        calls += 1
        return original(base_ir)

    monkeypatch.setattr(scope_module, "_build_base_section_chapter_index", build)

    assert scope_module._section_chapter_candidates_in_base_ir(root, "8") == (
        "2",
        "3",
        "4",
    )
    assert scope_module._section_chapter_candidates_in_base_ir(
        root,
        "8",
        part_label="1",
    ) == ("2",)
    assert scope_module._section_chapter_candidates_in_base_ir(
        root,
        "8",
        part_label="2",
    ) == ("3",)
    index = scope_module._base_section_chapter_index(root)
    first, second, third = index.scopes_by_section["8"]
    assert first is not None and second is not None and third is not None
    assert ((first.part, first.chapter), (second.part, second.chapter), (third.part, third.chapter)) == (
        ("1", "2"), ("2", "3"), (None, "4")
    )
    assert calls == 1

    scope_module.clear_scope_caches()
    assert not scope_module._BASE_SECTION_CHAPTER_INDEX_CACHE


def test_master_section_scope_defaults_to_cached_index(monkeypatch: pytest.MonkeyPatch) -> None:
    root = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=(IRNode(kind=IRNodeKind.SECTION, label="5"),),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2",
                children=(IRNode(kind=IRNodeKind.SECTION, label="6"),),
            ),
        ),
    )
    master = cast(Any, SimpleNamespace(ir=root, revision=0))

    monkeypatch.setattr(
        scope_module,
        "_iter_part_scoped_chapters",
        lambda *_args, **_kwargs: pytest.fail(
            "default scope lookup must use the chapter index"
        ),
    )

    assert scope_module._master_has_section_in_chapter(master, "5", "1")
    assert not scope_module._master_has_section_in_chapter(master, "5", "2")
    assert not scope_module._master_has_section_in_stated_part_different_chapter(
        master,
        "5",
        "1",
    )


def test_unique_section_scope_defaults_to_cached_index(monkeypatch: pytest.MonkeyPatch) -> None:
    root = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=(
                    IRNode(kind=IRNodeKind.SECTION, label="5"),
                    IRNode(kind=IRNodeKind.SECTION, label="5a"),
                ),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2",
                children=(IRNode(kind=IRNodeKind.SECTION, label="6"),),
            ),
        ),
    )
    master = cast(Any, SimpleNamespace(ir=root, revision=0))

    monkeypatch.setattr(
        scope_module,
        "_iter_part_scoped_chapters",
        lambda *_args, **_kwargs: pytest.fail(
            "default unique scope lookup must use the chapter index"
        ),
    )

    assert scope_module._unique_section_chapter(master, "5") == "1"
    assert scope_module._unique_section_chapter(master, "6") == "2"
    assert scope_module._unique_section_chapter(master, "5", part_label="9") is None
    assert scope_module._unique_base_section_chapter(master, "5a") == "1"
    assert scope_module._unique_base_section_chapter(master, "6a") == "2"


def test_section_host_address_uses_canonical_structural_chapter_label() -> None:
    address = LegalAddress(
        path=(("chapter", "7kap"), ("section", "4")),
    )

    assert normalize_section_host_address(address) == LegalAddress(
        path=(("chapter", "7"), ("section", "4")),
    )


def test_strip_unjustified_chapter_scope_keeps_explicit_chapters_when_master_is_flat() -> None:
    master = SimpleNamespace(
        ir=SimpleNamespace(kind=IRNodeKind.BODY, children=()),
        find_section=lambda section, chapter=None: None,
        duplicate_section_labels=set(),
    )
    lo = LegalOperation(
        op_id="t1",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("chapter", "2"), ("section", "2a"))),
    )

    got = strip_unjustified_chapter_scope_from_unique_sections(
        [lo],
        "lisätään 2 lukuun uusi 2 a §",
        cast(Any, master),
    )

    assert got[0].target.path == (("chapter", "2"), ("section", "2a"))


def test_strip_flat_master_descendant_replace_drops_spurious_chapter_scope() -> None:
    master = SimpleNamespace(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="2"),),
        ),
        find_section_path=lambda section, chapter=None, part=None: (
            (("section", "2"),)
            if section == "2" and chapter is None and part is None
            else None
        ),
        duplicate_section_labels=set(),
    )
    lo = LegalOperation(
        op_id="replace_2_1_6",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("chapter", "1"), ("section", "2"), ("subsection", "1"), ("item", "6"))
        ),
    )

    got = strip_unjustified_chapter_scope_from_unique_sections(
        [lo],
        "muutetaan Väylävirastosta annetun lain (862/2009) 2 §:n 1 momentin 6 kohta",
        cast(Any, master),
    )

    assert got[0].target.path == (("section", "2"), ("subsection", "1"), ("item", "6"))
    assert "chapter_scope_stripped_flat_unique_descendant" in got[0].provenance_tags


def test_strip_flat_master_descendant_replace_keeps_direct_chapter_phrase() -> None:
    master = SimpleNamespace(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="2"),),
        ),
        find_section_path=lambda section, chapter=None, part=None: (
            (("section", "2"),)
            if section == "2" and chapter is None and part is None
            else None
        ),
        duplicate_section_labels=set(),
    )
    lo = LegalOperation(
        op_id="replace_1_2_1_6",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("chapter", "1"), ("section", "2"), ("subsection", "1"), ("item", "6"))
        ),
    )

    got = strip_unjustified_chapter_scope_from_unique_sections(
        [lo],
        "muutetaan lain 1 luvun 2 §:n 1 momentin 6 kohta",
        cast(Any, master),
    )

    assert got[0].target.path == (
        ("chapter", "1"),
        ("section", "2"),
        ("subsection", "1"),
        ("item", "6"),
    )


def test_strip_unjustified_chapter_scope_keeps_grouped_insert_chunk_binding() -> None:
    master = SimpleNamespace(
        ir=SimpleNamespace(
            kind=IRNodeKind.BODY,
            children=(SimpleNamespace(kind=IRNodeKind.CHAPTER, label="1", children=()),),
        ),
        find_section=lambda section, chapter=None: None,
        duplicate_section_labels=set(),
    )
    lo = LegalOperation(
        op_id="t2",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("chapter", "2"), ("section", "2a"))),
    )

    got = strip_unjustified_chapter_scope_from_unique_sections(
        [lo],
        "lisätään 2 lukuun uusi 2 a, 3 a ja 7 a §",
        cast(Any, master),
    )

    assert got[0].target.path == (("chapter", "2"), ("section", "2a"))


def test_strip_unjustified_chapter_scope_strips_facet_insert_from_carried_wrong_chapter() -> None:
    master = SimpleNamespace(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.CHAPTER, label="1", children=()),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="2",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="5"),),
                ),
            ),
        ),
        find_section=lambda section, chapter=None: (
            object() if section == "5" and chapter == "2" else None
        ),
        duplicate_section_labels=set(),
    )
    lo = LegalOperation(
        op_id="t2a",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("chapter", "1"), ("section", "5")), special=FacetKind.INTRO),
    )

    got = strip_unjustified_chapter_scope_from_unique_sections(
        [lo],
        "lisätään 1 lukuun uusi 1 a § sekä 5 §:ään uusi johdantokappale",
        cast(Any, master),
    )

    assert got[0].target.path == (("section", "5"),)
    assert "chapter_scope_stripped_section_facet_insert" in got[0].provenance_tags


def test_strip_unjustified_chapter_scope_keeps_explicit_chaptered_facet_insert() -> None:
    master = SimpleNamespace(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.CHAPTER, label="1", children=()),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="2",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="5"),),
                ),
            ),
        ),
        find_section=lambda section, chapter=None: (
            object() if section == "5" and chapter == "2" else None
        ),
        duplicate_section_labels=set(),
    )
    lo = LegalOperation(
        op_id="t2b",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("chapter", "1"), ("section", "5")), special=FacetKind.INTRO),
    )

    got = strip_unjustified_chapter_scope_from_unique_sections(
        [lo],
        "lisätään 1 luvun 5 §:ään uusi johdantokappale",
        cast(Any, master),
    )

    assert got[0].target.path == (("chapter", "1"), ("section", "5"))


def test_strip_unjustified_chapter_scope_keeps_explicit_renumber_scope() -> None:
    master = SimpleNamespace(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.CHAPTER, label="1", children=(IRNode(kind=IRNodeKind.SECTION, label="11"),)),),
        ),
        find_section=lambda section, chapter=None: (
            object() if chapter == "1" and section == "11" else None
        ),
        duplicate_section_labels=set(),
    )
    lo = LegalOperation(
        op_id="t3",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("chapter", "4"), ("section", "11"))),
        provenance_tags=("renumber_clause",),
    )

    got = strip_unjustified_chapter_scope_from_unique_sections(
        [lo],
        "muutetaan 4 luvun 3–10 §:n numero 44–51:ksi sekä 11 §:n numero 52:ksi",
        cast(Any, master),
    )

    assert got[0].target.path == (("chapter", "4"), ("section", "11"))


def test_johtolause_explicitly_binds_does_not_treat_plain_luku_as_section_scope() -> None:
    assert _johtolause_explicitly_binds_chapter_section(
        "muutetaan 3 luku, 23-25 §, 26 §:n 3 momentti sekä 43 §",
        "3",
        "26",
    ) is False


def test_johtolause_explicitly_binds_range_interior_section() -> None:
    # "8 lukuun uusi 31–33 §" covers §32 even though "32" doesn't appear literally.
    # Regression test for 2023/1308 §32 misrouted to chapter:1 instead of chapter:8.
    johto = "lisätään 8 lukuun uusi 31–33 §, seuraavasti:"
    assert _johtolause_explicitly_binds_chapter_section(johto, "8", "32") is True
    # Range endpoints are already handled by literal match; range check also fires for them
    assert _johtolause_explicitly_binds_chapter_section(johto, "8", "31") is True
    assert _johtolause_explicitly_binds_chapter_section(johto, "8", "33") is True
    # Different chapter → not bound
    assert _johtolause_explicitly_binds_chapter_section(johto, "9", "32") is False


def test_johtolause_scope_prefilter_reuses_pure_query_result() -> None:
    johto = "lisätään 8 lukuun uusi 31–33 §, seuraavasti:"
    predicate = _johtolause_explicitly_binds_chapter_section
    predicate.cache_clear()
    try:
        assert predicate(johto, "8", "32") is True
        first_info = predicate.cache_info()
        assert predicate(johto, "8", "32") is True
        second_info = predicate.cache_info()
    finally:
        predicate.cache_clear()

    assert first_info.misses == 1
    assert second_info.hits == 1


def test_johtolause_explicitly_mentions_chaptered_section_target_requires_direct_pairing() -> None:
    assert _johtolause_explicitly_mentions_chaptered_section_target(
        "lisätään 1 luvun 5 §:n 1 momenttiin uusi 14 kohta",
        "1",
        "5",
    ) is True
    assert _johtolause_explicitly_mentions_chaptered_section_target(
        "lisätään 1 lukuun uusi 1 a §, 5 §:n 1 momenttiin uusi 14 kohta",
        "1",
        "5",
    ) is False


def test_strip_unjustified_chapter_scope_keeps_inline_same_label_move_targets() -> None:
    master = SimpleNamespace(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="5",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="34"),),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="6",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="33"), IRNode(kind=IRNodeKind.SECTION, label="34")),
                ),
            ),
        ),
        find_section=lambda section, chapter=None: (
            next(
                (
                    child
                    for ch in (
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="5",
                            children=(IRNode(kind=IRNodeKind.SECTION, label="34"),),
                        ),
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="6",
                            children=(IRNode(kind=IRNodeKind.SECTION, label="33"), IRNode(kind=IRNodeKind.SECTION, label="34")),
                        ),
                    )
                    if ch.label == chapter
                    for child in ch.children
                    if child.kind == IRNodeKind.SECTION and child.label == section
                ),
                None,
            )
        ),
        duplicate_section_labels={"34"},
    )
    moved33 = LegalOperation(
        op_id="m1",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("chapter", "5"), ("section", "33"))),
    )
    moved34 = LegalOperation(
        op_id="m2",
        sequence=2,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("chapter", "5"), ("section", "34"))),
    )

    got = strip_unjustified_chapter_scope_from_unique_sections(
        [moved33, moved34],
        "muutetaan 31-34 §, joista 33 ja 34 § samalla siirretään 5 lukuun",
        cast(Any, master),
    )

    assert got[0].target.path == (("chapter", "5"), ("section", "33"))
    assert got[1].target.path == (("chapter", "5"), ("section", "34"))


def test_strip_unjustified_chapter_scope_keeps_singular_same_label_move_target() -> None:
    master = SimpleNamespace(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="5b",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="29e"),),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="6",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="29e"),),
                ),
            ),
        ),
        find_section=lambda section, chapter=None: (
            next(
                (
                    child
                    for ch in (
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="5b",
                            children=(IRNode(kind=IRNodeKind.SECTION, label="29e"),),
                        ),
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="6",
                            children=(IRNode(kind=IRNodeKind.SECTION, label="29e"),),
                        ),
                    )
                    if ch.label == chapter
                    for child in ch.children
                    if child.kind == IRNodeKind.SECTION and child.label == section
                ),
                None,
            )
        ),
        duplicate_section_labels={"29e"},
    )
    moved29e = LegalOperation(
        op_id="m3",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("chapter", "5b"), ("section", "29e"))),
    )

    got = strip_unjustified_chapter_scope_from_unique_sections(
        [moved29e],
        "muutetaan 29 a-29 d §, 29 e §, joka samalla siirretään 5 b lukuun, sekä 29 g ja 30-32 §",
        cast(Any, master),
    )

    assert got[0].target.path == (("chapter", "5b"), ("section", "29e"))
    assert "chapter_scope_stripped_unique_section" not in got[0].provenance_tags


def test_chapter_chunks_accept_genitive_luvun_form() -> None:
    from lawvm.finland.scope import chapter_chunks_from_johtolause

    assert chapter_chunks_from_johtolause(
        "muutetaan 3 luvun otsikko, 3 §:n 1 momentti, 4 § ja 5 a §"
    ) == [("3", " otsikko, 3 §:n 1 momentti, 4 § ja 5 a §")]


def test_chapter_chunks_parse_comitative_letter_suffixed_chapter() -> None:
    # ``uusi 16 a luku uusine 145 a―145 f §:ineen`` (Rakennusasetus 1959/266,
    # amended by 628/1969) declares new chapter 16a via the comitative case. The
    # letter-suffixed chapter label must survive; without the T1 fix the ``16 a
    # luku`` form failed the digit-only chapter regex and no chunk was emitted.
    from lawvm.finland.scope import chapter_chunks_from_johtolause

    chunks = chapter_chunks_from_johtolause(
        "lisätään asetukseen uusi III A osasto, johon sisältyy uusi 16 a luku "
        "uusine 145 a―145 f §:ineen"
    )
    assert len(chunks) == 1
    label, chunk = chunks[0]
    assert label == "16a"
    assert "145 a―145 f §:ineen" in chunk


def test_chapter_chunks_digit_only_form_unchanged_by_comitative_relaxation() -> None:
    # The letter-suffix relaxation must not perturb the incumbent digit-only
    # chapter grammar (byte-identical chunk output).
    from lawvm.finland.scope import chapter_chunks_from_johtolause

    assert chapter_chunks_from_johtolause(
        "muutetaan 3 luvun 5 §, sekä lisätään 4 luvun uusi 12 §"
    ) == [("3", " 5 §, sekä lisätään "), ("4", " uusi 12 §")]


def test_comitative_lettered_range_covers_interior_sections() -> None:
    # ``145 a―145 f §:ineen`` covers the whole letter span while writing only the
    # endpoints; every interior label (145b..145e) must be recognised, and
    # out-of-span / different-base labels must not.
    from lawvm.finland.scope import _chapter_chunk_mentions_section_label as mentions

    chunk = " uusine 145 a―145 f §:ineen"
    for letter in "abcdef":
        assert mentions(chunk, f"145{letter}") is True, letter
    assert mentions(chunk, "145g") is False
    assert mentions(chunk, "146a") is False
    # The abbreviated ``145 a―f`` form is equivalent.
    assert mentions(" uusine 145 a―f §:ineen", "145d") is True
    # A bare numeric range must not be misread as a letter span.
    assert mentions("145–147 §", "145b") is False
    # An un-terminated letter range (no section sign) must not fire.
    assert mentions("145 a―145 f valmistelussa", "145d") is False


def test_assign_chapter_scope_stamps_comitative_chapter_on_interior_section() -> None:
    # End-to-end: a REPLACE of an interior lettered section (145d) whose home is
    # the comitative-declared chapter 16a must be scoped to 16a, not to the
    # numeric-stem chapter of base §145.
    text = (
        "lisätään asetukseen uusi 16 a luku uusine 145 a―145 f §:ineen, "
        "seuraavasti"
    )
    legal_ops = [
        LegalOperation(
            op_id="op_145d",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "145d"),)),
        ),
    ]
    master = SimpleNamespace(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="16",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="145"),),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="16a",
                    children=(
                        IRNode(kind=IRNodeKind.SECTION, label="145a"),
                        IRNode(kind=IRNodeKind.SECTION, label="145d"),
                        IRNode(kind=IRNodeKind.SECTION, label="145f"),
                    ),
                ),
            ),
        ),
        find_section=lambda section, chapter=None: (
            object() if chapter == "16a" and section in {"145a", "145d", "145f"} else None
        ),
        duplicate_section_labels=set(),
    )

    scoped = assign_chapter_scope_from_johtolause(legal_ops, text, cast(Any, master))

    assert ("chapter", "16a") in scoped[0].target.path
    assert ("chapter", "16") not in scoped[0].target.path


def test_assign_chapter_scope_from_explicit_chunk_for_unique_sections() -> None:
    text = (
        "muutetaan 3 luvun otsikko, 3 §:n 1 momentti, 4 §, "
        "5 §:n 2 momentin 3 ja 4 kohta sekä 5 a ja 8-10 §"
    )
    legal_ops = [
        LegalOperation(
            op_id="op1",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "3"), ("subsection", "1"))),
        ),
        LegalOperation(
            op_id="op2",
            sequence=2,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "4"),)),
        ),
        LegalOperation(
            op_id="op3",
            sequence=3,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "5"), ("subsection", "2"), ("item", "3"))),
        ),
        LegalOperation(
            op_id="op4",
            sequence=4,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "5"), ("subsection", "2"), ("item", "4"))),
        ),
        LegalOperation(
            op_id="op5",
            sequence=5,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "5a"),)),
        ),
        LegalOperation(
            op_id="op6",
            sequence=6,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "8"),)),
        ),
        LegalOperation(
            op_id="op7",
            sequence=7,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "9"),)),
        ),
        LegalOperation(
            op_id="op8",
            sequence=8,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "10"),)),
        ),
    ]
    master = SimpleNamespace(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="3",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="3"),
                        IRNode(kind=IRNodeKind.SECTION, label="4"),
                        IRNode(kind=IRNodeKind.SECTION, label="5"),
                        IRNode(kind=IRNodeKind.SECTION, label="5a"),
                        IRNode(kind=IRNodeKind.SECTION, label="8"),
                        IRNode(kind=IRNodeKind.SECTION, label="9"),
                        IRNode(kind=IRNodeKind.SECTION, label="10"),),
                ),),
        ),
        find_section=lambda section, chapter=None: (
            object() if chapter == "3" and section in {"3", "4", "5", "5a", "8", "9", "10"} else None
        ),
        duplicate_section_labels=set(),
    )

    scoped = assign_chapter_scope_from_johtolause(legal_ops, text, cast(Any, master))

    for lo in scoped:
        assert ("chapter", "3") in lo.target.path
        assert "chapter_scope_from_preamble" not in lo.provenance_tags
    explicit_chunk_ids = {lo.op_id for lo in scoped if "chapter_scope_from_explicit_chunk" in lo.provenance_tags}
    carry_forward_ids = {lo.op_id for lo in scoped if "chapter_scope_carry_forward" in lo.provenance_tags}
    assert explicit_chunk_ids == {"op1", "op2", "op3", "op5", "op6", "op7", "op8"}
    assert carry_forward_ids == {"op4"}
    assert getattr(scoped[0], "scope_confidence", None) is not None
    scope_confidence = cast(Any, scoped[0]).scope_confidence
    assert scope_confidence.tag == "chapter_scope_from_explicit_chunk"


def test_assign_chapter_scope_from_johtolause_respects_part_scope() -> None:
    master = SimpleNamespace(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="I",
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="1",
                            children=(IRNode(kind=IRNodeKind.SECTION, label="1"), IRNode(kind=IRNodeKind.SECTION, label="2")),
                        ),
                    ),
                ),
                IRNode(
                    kind=IRNodeKind.PART,
                    label="II",
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="1",
                            children=(
                                IRNode(kind=IRNodeKind.SECTION, label="1"),
                                IRNode(kind=IRNodeKind.SECTION, label="2"),
                                IRNode(kind=IRNodeKind.SECTION, label="3"),
                            ),
                        ),
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="2",
                            children=(IRNode(kind=IRNodeKind.SECTION, label="3"),),
                        ),
                    ),
                ),
            ),
        ),
        duplicate_section_labels={"1", "2", "3"},
    )
    lo = LegalOperation(
        op_id="part_scope_1",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("part", "II"), ("section", "3"))),
        destination=LegalAddress(path=(("section", "5"),)),
        provenance_tags=("renumber_clause",),
    )

    scoped = assign_chapter_scope_from_johtolause(
        [lo],
        (
            "muutetaan II osan 1 luvun 1 §:n numero 3:ksi, 2 §:n numero 4:ksi "
            "ja 3 §:n numero 5:ksi, 2 luvun 1 §:n numero 19:ksi"
        ),
        cast(Any, master),
    )

    assert scoped[0].target.path == (("part", "II"), ("chapter", "1"), ("section", "3"))
    assert "chapter_scope_from_preamble" in scoped[0].provenance_tags
    scope_confidence = cast(Any, scoped[0]).scope_confidence
    assert scope_confidence.resolved_chapter == "1"
    assert scope_confidence.source == "preamble"
    assert scope_confidence.confidence == "inferred"


def test_scope_confidence_from_tags_classifies_preamble_tag_and_rejects_unknown() -> None:
    """The canonical preamble tag classifies; unknown tags stay unrecognized."""
    from lawvm.finland.ops import scope_confidence_from_tags

    witness = scope_confidence_from_tags(["chapter_scope_from_preamble"])
    assert witness is not None
    assert witness.tag == "chapter_scope_from_preamble"
    assert witness.source == "preamble"
    assert witness.confidence == "inferred"
    assert scope_confidence_from_tags(["chapter_scope_from_mystery"]) is None


def test_strip_scope_keeps_explicit_chunk_whole_section_target_for_later_body_backed_rewrite() -> None:
    lo = LegalOperation(
        op_id="op84",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("part", "3"), ("chapter", "7"), ("section", "84"))),
        provenance_tags=("chapter_scope_from_explicit_chunk",),
    )
    master = SimpleNamespace(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="5",
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="13",
                            children=(IRNode(kind=IRNodeKind.SECTION, label="84"),),
                        ),
                    ),
                ),
            ),
        ),
        duplicate_section_labels=set(),
    )

    got = strip_unjustified_chapter_scope_from_unique_sections(
        [lo],
        "muutetaan III osan ja 7 luvun otsikko sekä 84 §",
        cast(Any, master),
    )

    assert got[0].target.path == (("part", "3"), ("chapter", "7"), ("section", "84"))
    assert "chapter_scope_stripped_unique_section" not in got[0].provenance_tags


def test_strip_scope_keeps_explicit_chunk_whole_section_target_from_scope_confidence() -> None:
    lo = lo_with_scope_confidence(
        LegalOperation(
            op_id="op84_conf",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("part", "3"), ("chapter", "7"), ("section", "84"))),
        ),
        ScopeConfidence(
            tag="chapter_scope_from_explicit_chunk",
            source=ScopeResolutionSource.EXPLICIT_CHUNK,
            confidence=ScopeResolutionConfidence.EXPLICIT,
            resolved_chapter="7",
        ),
    )
    master = SimpleNamespace(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="5",
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="13",
                            children=(IRNode(kind=IRNodeKind.SECTION, label="84"),),
                        ),
                    ),
                ),
            ),
        ),
        duplicate_section_labels=set(),
    )

    got = strip_unjustified_chapter_scope_from_unique_sections(
        [lo],
        "muutetaan III osan ja 7 luvun otsikko sekä 84 §",
        cast(Any, master),
    )

    assert got[0].target.path == (("part", "3"), ("chapter", "7"), ("section", "84"))
    assert "chapter_scope_stripped_unique_section" not in got[0].provenance_tags


def test_assign_chapter_scope_prefers_plain_section_chunk_over_subsection_mention() -> None:
    text = (
        "muutetaan 1 luvun 1 §:n 4 momentti, 2 §:n 4 momentti, "
        "6 §:n 1 momentti, 7 §:n 1 momentti, 2 luvun otsikko ja 1 §, "
        "2 §:n 2 momentti, 4 §:n 1 momentin 4 kohta, 8 §:n 4 momentti ja 10 §:n 1 momentti"
    )
    legal_ops = [
        LegalOperation(
            op_id="op1",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("chapter", "1"), ("section", "1"), ("subsection", "4"))),
        ),
        LegalOperation(
            op_id="op2",
            sequence=2,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "1"),)),
        ),
        LegalOperation(
            op_id="op3",
            sequence=3,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "2"), ("subsection", "2"))),
        ),
    ]
    master = SimpleNamespace(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="1",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="1"), IRNode(kind=IRNodeKind.SECTION, label="2")),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="2",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="1"), IRNode(kind=IRNodeKind.SECTION, label="2")),
                ),),
        ),
        find_section=lambda section, chapter=None: (
            object() if chapter in {"1", "2"} and section in {"1", "2"} else None
        ),
        duplicate_section_labels={"1", "2"},
    )

    scoped = assign_chapter_scope_from_johtolause(legal_ops, text, cast(Any, master))

    assert dict(scoped[1].target.path).get("chapter") == "2"
    assert "chapter_scope_from_preamble" in scoped[1].provenance_tags
    assert dict(scoped[2].target.path).get("chapter") == "2"


def test_assign_chapter_scope_does_not_bind_plain_section_to_subsection_only_genitive() -> None:
    text = "muutetaan 1 luvun 1 §:n 4 momentti sekä 2 luvun otsikko ja 1 §"
    legal_ops = [
        LegalOperation(
            op_id="op1",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("chapter", "1"), ("section", "1"), ("subsection", "4"))),
        ),
        LegalOperation(
            op_id="op2",
            sequence=2,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "1"),)),
        ),
    ]
    master = SimpleNamespace(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="1",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="1"),),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="2",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="1"),),
                ),
            ),
        ),
        find_section=lambda section, chapter=None: (
            object() if chapter in {"1", "2"} and section == "1" else None
        ),
        duplicate_section_labels={"1"},
    )

    scoped = assign_chapter_scope_from_johtolause(legal_ops, text, cast(Any, master))

    assert dict(scoped[1].target.path).get("chapter") == "2"
    assert "chapter_scope_from_preamble" in scoped[1].provenance_tags


def test_assign_scope_from_renumber_destinations_carries_section_scope() -> None:
    renumber = LegalOperation(
        op_id="renumber_5_159",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("part", "III"), ("chapter", "2"), ("section", "5"))),
        destination=LegalAddress(path=(("section", "159"),)),
    )
    insert = LegalOperation(
        op_id="insert_159_4",
        sequence=2,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "159"), ("subsection", "4"))),
    )

    scoped = assign_scope_from_renumber_destinations([renumber, insert])
    insert_path = dict(scoped[1].target.path)

    assert insert_path.get("part") == "III"
    assert insert_path.get("chapter") == "2"
    assert "grouped_part_scope" in scoped[1].provenance_tags
    assert "chapter_scope_carry_forward" in scoped[1].provenance_tags
    assert getattr(scoped[1], "scope_confidence", None) is not None
    scope_confidence = cast(Any, scoped[1]).scope_confidence
    assert scope_confidence.tag == "grouped_part_scope"
    assert scope_confidence.source == "grouped_part"
    assert scope_confidence.confidence == "inferred"
    assert scope_confidence.resolved_chapter == "2"


def test_assign_scope_from_renumber_destinations_consumes_carry_forward_once() -> None:
    renumber = LegalOperation(
        op_id="renumber_5_159",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("part", "III"), ("chapter", "2"), ("section", "5"))),
        destination=LegalAddress(path=(("section", "159"),)),
    )
    first_insert = LegalOperation(
        op_id="insert_159_4",
        sequence=2,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "159"), ("subsection", "4"))),
    )
    second_insert = LegalOperation(
        op_id="insert_159_5",
        sequence=3,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "159"), ("subsection", "5"))),
    )

    scoped = assign_scope_from_renumber_destinations([renumber, first_insert, second_insert])

    first_path = dict(scoped[1].target.path)
    second_path = dict(scoped[2].target.path)

    assert first_path.get("part") == "III"
    assert first_path.get("chapter") == "2"
    assert "grouped_part_scope" in scoped[1].provenance_tags
    assert "chapter_scope_carry_forward" in scoped[1].provenance_tags
    assert getattr(scoped[1], "scope_confidence", None) is not None
    scope_confidence = cast(Any, scoped[1]).scope_confidence
    assert scope_confidence.tag == "grouped_part_scope"
    assert second_path.get("part") is None
    assert second_path.get("chapter") is None
    assert "grouped_part_scope" not in scoped[2].provenance_tags
    assert "chapter_scope_carry_forward" not in scoped[2].provenance_tags


def test_assign_scope_from_renumber_destinations_repairs_jolloin_companion_scope() -> None:
    source = OperationSource(statute_id="1990/1367")
    renumber = LegalOperation(
        op_id="renumber_47_1_to_2",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("chapter", "2"), ("section", "47"), ("subsection", "1"))),
        destination=LegalAddress(path=(("section", "47"), ("subsection", "2"))),
        source=source,
        witness_rule_id="fi.jolloin_renumber",
    )
    insert = LegalOperation(
        op_id="insert_47_1",
        sequence=2,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("chapter", "11"), ("section", "47"), ("subsection", "1"))),
        source=source,
    )

    scoped = assign_scope_from_renumber_destinations([renumber, insert])

    assert scoped[0].target.path == (
        ("chapter", "11"),
        ("section", "47"),
        ("subsection", "1"),
    )
    assert "jolloin_renumber_scope_from_companion_target" in scoped[0].provenance_tags
    witness = lo_scope_confidence(scoped[0])
    assert witness is not None
    assert witness.tag == "jolloin_renumber_scope_from_companion_target"
    assert witness.rung_id == "explicit_source_with_context"
    assert witness.resolved_chapter == "11"
    (amendment_op,) = AmendmentOp.from_lo(scoped[0], 0)
    assert amendment_op.scope_confidence == witness
    assert scoped[1].target.path == insert.target.path


def test_assign_scope_from_renumber_destinations_preserves_immutable_base_identity() -> None:
    """An unbound synthetic companion cannot override the base chapter proof."""

    base_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="3",
                children=(
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="11",
                        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="2"),),
                    ),
                ),
            ),
        ),
    )
    live = ReplayState(ir=base_ir)
    renumber = LegalOperation(
        op_id="renumber_11_2_to_3",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(
            path=(("section", "11"), ("subsection", "2")),
        ),
        destination=LegalAddress(
            path=(("section", "11"), ("subsection", "3")),
        ),
        witness_rule_id="fi.jolloin_renumber",
    )
    synthetic_companion = LegalOperation(
        op_id="insert_11_2_synthetic",
        sequence=2,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            path=(("chapter", "5"), ("section", "11"), ("subsection", "2")),
        ),
    )

    scoped = assign_chapter_scope_from_johtolause(
        [renumber, synthetic_companion],
        "",
        live,
        base_ir=base_ir,
    )
    scoped = assign_scope_from_renumber_destinations(scoped)

    assert scoped[0].target.path == (
        ("chapter", "3"),
        ("section", "11"),
        ("subsection", "2"),
    )
    assert "chapter_scope_from_base_unique_descendant" in scoped[0].provenance_tags
    assert "jolloin_renumber_scope_from_companion_target" not in scoped[0].provenance_tags


def test_sibling_subsections_both_get_base_unique_descendant_scope() -> None:
    """A later sibling keeps the base-descendant proof instead of carry-forward."""

    base_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="3",
                children=(
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="9",
                        children=(
                            IRNode(kind=IRNodeKind.SUBSECTION, label="2"),
                            IRNode(kind=IRNodeKind.SUBSECTION, label="3"),
                        ),
                    ),
                ),
            ),
        ),
    )
    live = ReplayState(ir=base_ir)
    subsection_two = LegalOperation(
        op_id="replace_9_2",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "9"), ("subsection", "2"))),
    )
    subsection_three = LegalOperation(
        op_id="replace_9_3",
        sequence=2,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "9"), ("subsection", "3"))),
    )

    scoped = assign_chapter_scope_from_johtolause(
        [subsection_two, subsection_three],
        "",
        live,
        base_ir=base_ir,
    )

    for operation, subsection in zip(scoped, ("2", "3"), strict=True):
        assert operation.target.path == (
            ("chapter", "3"),
            ("section", "9"),
            ("subsection", subsection),
        )
        witness = lo_scope_confidence(operation)
        assert witness is not None
        assert witness.tag == "chapter_scope_from_base_unique_descendant"
        assert "chapter_scope_carry_forward" not in operation.provenance_tags


def test_assign_scope_from_renumber_destinations_witnesses_exact_jolloin_pair() -> None:
    renumber = LegalOperation(
        op_id="renumber_4_2_to_3",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(
            path=(("chapter", "1"), ("section", "4"), ("subsection", "2"))
        ),
        destination=LegalAddress(
            path=(("chapter", "1"), ("section", "4"), ("subsection", "3"))
        ),
        witness_rule_id="fi.jolloin_renumber",
    )

    scoped = assign_scope_from_renumber_destinations([renumber])
    witness = lo_scope_confidence(scoped[0])

    assert scoped[0].target.path == renumber.target.path
    assert scoped[0].destination == renumber.destination
    assert witness is not None
    assert witness.tag == "target_scope_from_jolloin_renumber_pair"
    assert witness.rung_id == "explicit_source"


def test_assign_scope_from_renumber_destinations_uses_typed_jolloin_parse_witness() -> None:
    renumber = LegalOperation(
        op_id="renumber_unqualified_destination",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(
            path=(
                ("chapter", "10"),
                ("section", "2"),
                ("subsection", "4"),
            )
        ),
        destination=LegalAddress(
            path=(("section", "2"), ("subsection", "5"))
        ),
        # The grammar-owned parse witness is the canonical ``jolloin`` proof;
        # the legacy operation field carries only the generic clause label.
        parse_witness=ParseWitness(rule_id="fi.jolloin_renumber"),
        witness_rule_id="renumber_clause",
    )

    (scoped,) = assign_scope_from_renumber_destinations([renumber])

    witness = lo_scope_confidence(scoped)
    assert witness is not None
    assert witness.tag == "target_scope_from_jolloin_renumber_pair"
    assert witness.rung_id == "explicit_source"
    assert witness.resolved_chapter == "10"


def test_assign_scope_from_renumber_destinations_does_not_witness_cross_parent_pair() -> None:
    renumber = LegalOperation(
        op_id="renumber_cross_parent",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(
            path=(("chapter", "1"), ("section", "4"), ("subsection", "2"))
        ),
        destination=LegalAddress(
            path=(("chapter", "1"), ("section", "5"), ("subsection", "3"))
        ),
        witness_rule_id="fi.jolloin_renumber",
    )

    scoped = assign_scope_from_renumber_destinations([renumber])

    assert scoped[0].scope_confidence is None


def test_assign_scope_from_renumber_destinations_scans_past_unrelated_same_source_ops() -> None:
    source = OperationSource(statute_id="1990/1367")
    renumber = LegalOperation(
        op_id="renumber_47_1_to_2",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("chapter", "2"), ("section", "47"), ("subsection", "1"))),
        destination=LegalAddress(path=(("section", "47"), ("subsection", "2"))),
        source=source,
        witness_rule_id="fi.jolloin_renumber",
    )
    unrelated = LegalOperation(
        op_id="insert_9a",
        sequence=2,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("chapter", "2"), ("section", "9a"))),
        source=source,
    )
    later_insert = LegalOperation(
        op_id="insert_47_1",
        sequence=3,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("chapter", "11"), ("section", "47"), ("subsection", "1"))),
        source=source,
    )

    scoped = assign_scope_from_renumber_destinations(
        [renumber, unrelated, later_insert]
    )

    assert scoped[0].target.path == (
        ("chapter", "11"),
        ("section", "47"),
        ("subsection", "1"),
    )
    assert "jolloin_renumber_scope_from_companion_target" in scoped[0].provenance_tags
    assert lo_scope_confidence(scoped[0]) is not None


def test_assign_scope_from_renumber_destinations_does_not_use_non_insert_jolloin_witness() -> None:
    source = OperationSource(statute_id="1990/1367")
    renumber = LegalOperation(
        op_id="renumber_47_1_to_2",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("chapter", "2"), ("section", "47"), ("subsection", "1"))),
        destination=LegalAddress(path=(("section", "47"), ("subsection", "2"))),
        source=source,
        witness_rule_id="fi.jolloin_renumber",
    )
    replace = LegalOperation(
        op_id="replace_47_1",
        sequence=2,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("chapter", "11"), ("section", "47"), ("subsection", "1"))),
        source=source,
    )

    scoped = assign_scope_from_renumber_destinations([renumber, replace])

    assert scoped[0].target.path == renumber.target.path
    assert "jolloin_renumber_scope_from_companion_target" not in scoped[0].provenance_tags


def test_assign_scope_from_renumber_destinations_stops_at_same_leaf_non_insert() -> None:
    source = OperationSource(statute_id="2024/448")
    renumber = LegalOperation(
        op_id="renumber_173_2_to_3",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("chapter", "18"), ("section", "173"), ("subsection", "2"))),
        destination=LegalAddress(path=(("section", "173"), ("subsection", "3"))),
        source=source,
        witness_rule_id="fi.jolloin_renumber",
    )
    replace = LegalOperation(
        op_id="replace_173_2",
        sequence=2,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("chapter", "18"), ("section", "173"), ("subsection", "2"))),
        source=source,
    )
    later_insert = LegalOperation(
        op_id="insert_173_2",
        sequence=3,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            path=(("part", "2"), ("chapter", "18"), ("section", "173"), ("subsection", "2"))
        ),
        source=source,
    )

    scoped = assign_scope_from_renumber_destinations([renumber, replace, later_insert])

    assert scoped[0].target.path == renumber.target.path
    assert "jolloin_renumber_scope_from_companion_target" not in scoped[0].provenance_tags


def test_assign_scope_from_renumber_destinations_stops_at_same_scope_insert() -> None:
    source = OperationSource(statute_id="2009/226")
    renumber = LegalOperation(
        op_id="renumber_66_2_to_3",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("chapter", "8"), ("section", "66"), ("subsection", "2"))),
        destination=LegalAddress(path=(("section", "66"), ("subsection", "3"))),
        source=source,
        witness_rule_id="fi.jolloin_renumber",
    )
    same_scope_insert = LegalOperation(
        op_id="insert_66_2_current",
        sequence=2,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("chapter", "8"), ("section", "66"), ("subsection", "2"))),
        source=source,
    )
    later_insert = LegalOperation(
        op_id="insert_66_2_later",
        sequence=3,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("chapter", "10"), ("section", "66"), ("subsection", "2"))),
        source=source,
    )

    scoped = assign_scope_from_renumber_destinations([renumber, same_scope_insert, later_insert])

    assert scoped[0].target.path == renumber.target.path
    assert "jolloin_renumber_scope_from_companion_target" not in scoped[0].provenance_tags


def test_assign_scope_from_renumber_destinations_preserves_live_unique_jolloin_scope() -> None:
    source = OperationSource(statute_id="2009/226")
    renumber = LegalOperation(
        op_id="renumber_66_2_to_3",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("chapter", "8"), ("section", "66"), ("subsection", "2"))),
        destination=LegalAddress(path=(("section", "66"), ("subsection", "3"))),
        source=source,
        provenance_tags=("renumber_clause", "chapter_scope_from_unique_live_section"),
        witness_rule_id="fi.jolloin_renumber",
    )
    later_insert = LegalOperation(
        op_id="insert_66_2_later",
        sequence=2,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("chapter", "10"), ("section", "66"), ("subsection", "2"))),
        source=source,
    )

    scoped = assign_scope_from_renumber_destinations([renumber, later_insert])

    assert scoped[0].target.path == renumber.target.path
    assert "jolloin_renumber_scope_from_companion_target" not in scoped[0].provenance_tags


def test_assign_scope_from_renumber_destinations_skips_multi_jolloin_sources() -> None:
    source = OperationSource(statute_id="2023/393")
    renumber_14 = LegalOperation(
        op_id="renumber_14_4_to_5",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("chapter", "2"), ("section", "14"), ("subsection", "4"))),
        destination=LegalAddress(path=(("section", "14"), ("subsection", "5"))),
        source=source,
        witness_rule_id="fi.jolloin_renumber",
    )
    renumber_28 = LegalOperation(
        op_id="renumber_28_2_to_3",
        sequence=2,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("chapter", "2"), ("section", "28"), ("subsection", "2"))),
        destination=LegalAddress(path=(("section", "28"), ("subsection", "3"))),
        source=source,
        witness_rule_id="fi.jolloin_renumber",
    )
    insert_14 = LegalOperation(
        op_id="insert_14_4",
        sequence=3,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("chapter", "4"), ("section", "14"), ("subsection", "4"))),
        source=source,
    )

    scoped = assign_scope_from_renumber_destinations([renumber_14, renumber_28, insert_14])

    assert scoped[0].target.path == renumber_14.target.path
    assert scoped[1].target.path == renumber_28.target.path
    assert "jolloin_renumber_scope_from_companion_target" not in scoped[0].provenance_tags
    assert "jolloin_renumber_scope_from_companion_target" not in scoped[1].provenance_tags


def test_assign_scope_from_renumber_destinations_does_not_cross_source_for_jolloin_scope() -> None:
    renumber = LegalOperation(
        op_id="renumber_47_1_to_2",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("chapter", "2"), ("section", "47"), ("subsection", "1"))),
        destination=LegalAddress(path=(("section", "47"), ("subsection", "2"))),
        source=OperationSource(statute_id="1990/1367"),
        witness_rule_id="fi.jolloin_renumber",
    )
    later_insert = LegalOperation(
        op_id="insert_47_1_later",
        sequence=2,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("chapter", "11"), ("section", "47"), ("subsection", "1"))),
        source=OperationSource(statute_id="1993/665"),
    )

    scoped = assign_scope_from_renumber_destinations([renumber, later_insert])

    assert scoped[0].target.path == renumber.target.path
    assert "jolloin_renumber_scope_from_companion_target" not in scoped[0].provenance_tags


def test_strip_unjustified_chapter_scope_keeps_insert_when_section_absent_from_stated_chapter() -> None:
    # Regression test for 2011/587 §4a.
    # §4a exists in chapter:15 (from a VÄLIAIKAINEN amendment) but NOT in chapter:3.
    # The johtolause inserts §4a into chapter:3 ("sekä lukuun uusi 4 a §" back-ref).
    # The unique-chapter check should NOT strip chapter:3 scope just because §4a
    # happens to live in chapter:15 — the INSERT is creating a genuinely new entry.
    master = SimpleNamespace(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="3",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="4"),),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="15",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="4a"),),
                ),
            ),
        ),
        find_section=lambda section, chapter=None: (
            next(
                (
                    child
                    for ch in (
                        IRNode(kind=IRNodeKind.CHAPTER, label="3", children=(IRNode(kind=IRNodeKind.SECTION, label="4"),)),
                        IRNode(kind=IRNodeKind.CHAPTER, label="15", children=(IRNode(kind=IRNodeKind.SECTION, label="4a"),)),
                    )
                    if ch.label == chapter
                    for child in ch.children
                    if child.kind == IRNodeKind.SECTION and child.label == section
                ),
                None,
            )
        ),
        duplicate_section_labels=set(),
    )
    insert_4a = LegalOperation(
        op_id="insert_3_4a",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("chapter", "3"), ("section", "4a"))),
    )

    got = strip_unjustified_chapter_scope_from_unique_sections(
        [insert_4a],
        # "lukuun" is a back-ref to "3 luvun" earlier in the sentence
        "lisätään 3 luvun 4 §:ään uusi 3 momentti sekä lukuun uusi 4 a §",
        cast(Any, master),
    )

    assert got[0].target.path == (("chapter", "3"), ("section", "4a"))
    assert "chapter_scope_stripped_unique_section" not in got[0].provenance_tags


def test_strip_subsection_insert_with_chapter_carryforward_different_chapter() -> None:
    """Regression: subsection-level INSERT with chapter carry-forward must have its
    chapter stripped when the section uniquely lives in a different chapter.

    Pattern: "lisätään 1 lukuun uusi 1 a §, 5 §:n 1 momenttiin uusi 14 kohta"
    produces INSERT chapter:1 section:5 subsection:1 item:14, but section:5 is
    in chapter:2. The carry-forward chapter:1 must be stripped so the op can
    find section:5 globally.

    Regression for 1984/602 + 1994/1317 FAILED ops.
    """
    ch1 = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="1",
        children=(IRNode(kind=IRNodeKind.SECTION, label="1"),),
    )
    ch2 = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="2",
        children=(IRNode(kind=IRNodeKind.SECTION, label="5"),),
    )
    master = SimpleNamespace(
        ir=IRNode(kind=IRNodeKind.BODY, children=(ch1, ch2)),
        find_section=lambda section, chapter=None: (
            object() if chapter == "2" and section == "5" else None
        ),
        duplicate_section_labels=set(),
    )
    # Subsection-level INSERT: add item:14 to §5's subsection:1
    subsec_insert = LegalOperation(
        op_id="ins_sub",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            path=(("chapter", "1"), ("section", "5"), ("subsection", "1"), ("item", "14"))
        ),
    )
    johto = "lisätään 1 lukuun uusi 1 a §, 5 §:n 1 momenttiin uusi 14 kohta"

    got = strip_unjustified_chapter_scope_from_unique_sections(
        [subsec_insert], johto, cast(Any, master)
    )

    # Carry-forward chapter scope must be stripped so later phases can find the
    # real owning section.
    pd = dict(got[0].target.path)
    assert pd.get("chapter") is None, f"Expected chapter stripped, got path={dict(got[0].target.path)}"
    assert pd.get("section") == "5"
    assert "chapter_scope_stripped_subsection_insert" in got[0].provenance_tags


def test_strip_subsection_insert_keeps_direct_chaptered_section_phrase() -> None:
    ch1 = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="1",
        children=(),
    )
    ch2 = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="2",
        children=(IRNode(kind=IRNodeKind.SECTION, label="5"),),
    )
    master = SimpleNamespace(
        ir=IRNode(kind=IRNodeKind.BODY, children=(ch1, ch2)),
        find_section=lambda section, chapter=None: (
            object() if chapter == "2" and section == "5" else None
        ),
        duplicate_section_labels=set(),
    )
    subsec_insert = LegalOperation(
        op_id="ins_sub_direct",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            path=(("chapter", "1"), ("section", "5"), ("subsection", "1"), ("item", "14"))
        ),
    )

    got = strip_unjustified_chapter_scope_from_unique_sections(
        [subsec_insert],
        "lisätään 1 luvun 5 §:n 1 momenttiin uusi 14 kohta",
        cast(Any, master),
    )

    pd = dict(got[0].target.path)
    assert pd.get("chapter") == "1"
    assert pd.get("section") == "5"
    assert "chapter_scope_stripped_subsection_insert" not in got[0].provenance_tags


def test_strip_whole_section_insert_with_chapter_carryforward_preserves_scope() -> None:
    """Regression guard: whole-section INSERT with chapter carry-forward where the
    section does NOT exist yet must preserve chapter scope (it's genuinely new there).
    """
    master = SimpleNamespace(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.CHAPTER, label="1", children=()),),
        ),
        find_section=lambda section, chapter=None: None,
        duplicate_section_labels=set(),
    )
    whole_insert = LegalOperation(
        op_id="ins_whole",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("chapter", "1"), ("section", "1a"))),
    )
    johto = "lisätään 1 lukuun uusi 1 a §"

    got = strip_unjustified_chapter_scope_from_unique_sections(
        [whole_insert], johto, cast(Any, master)
    )

    # Chapter must NOT be stripped: §1a is genuinely new in chapter:1.
    pd = dict(got[0].target.path)
    assert pd.get("chapter") == "1"
    assert pd.get("section") == "1a"


def test_strip_whole_section_insert_drops_stale_letter_suffix_stem_wrapper_scope() -> None:
    from lxml import etree

    from lawvm.finland.source_model import AmendmentSourceModel

    master = SimpleNamespace(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="106"),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="10",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="81"),),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="15",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="107"),),
                ),
            ),
        ),
        find_section_path=lambda section, chapter=None, part=None: (
            (("section", "106"),)
            if section == "106" and chapter is None and part is None
            else None
        ),
        duplicate_section_labels=set(),
    )
    source = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <chapter>
              <num>10 luku</num>
              <section><num>106 §</num><content><p>stem</p></content></section>
              <section><num>106 a §</num><content><p>stale suffix wrapper</p></content></section>
            </chapter>
            <chapter>
              <num>15 luku</num>
              <section><num>106 b §</num><content><p>owned suffix wrapper</p></content></section>
              <section><num>107 §</num><content><p>neighbor</p></content></section>
            </chapter>
          </body>
        </act>
        """
    )
    stale = LegalOperation(
        op_id="insert_106a",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("part", "3"), ("chapter", "10"), ("section", "106a"))),
    )
    owned = LegalOperation(
        op_id="insert_106b",
        sequence=2,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("chapter", "15"), ("section", "106b"))),
    )

    got = strip_unjustified_chapter_scope_from_unique_sections(
        [stale, owned],
        "lisätään lakiin uusi 106 a ja 106 b §",
        cast(Any, master),
        source_model=AmendmentSourceModel.from_tree(source),
    )

    assert got[0].target.path == (("section", "106a"),)
    assert "chapter_scope_stripped_stale_stem_body_wrapper" in got[0].provenance_tags
    assert got[1].target.path == (("chapter", "15"), ("section", "106b"))


def test_strip_unjustified_chapter_scope_requires_same_batch_chapter_anchor() -> None:
    master = SimpleNamespace(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="5",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="23"),),
                ),
            ),
        ),
        duplicate_section_labels=set(),
    )
    lo = LegalOperation(
        op_id="replace_3_23_no_anchor",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("chapter", "3"), ("section", "23"))),
    )

    got = strip_unjustified_chapter_scope_from_unique_sections(
        [lo],
        "muutetaan 23 §",
        cast(Any, master),
    )

    assert dict(got[0].target.path).get("chapter") == "3"
    assert "chapter_scope_stripped_unique_section" not in got[0].provenance_tags


def test_duplicate_label_scope_without_chapter_anchor_is_not_stripped() -> None:
    master = SimpleNamespace(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="3",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="10"),),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="5",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="23"),),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="6",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="23"),),
                ),
            ),
        ),
        duplicate_section_labels={"23"},
    )
    lo = LegalOperation(
        op_id="replace_3_23",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("chapter", "3"), ("section", "23"))),
    )
    johto = (
        "muutetaan 2 §:n johdantokappale sekä 4-6, 10, 18 ja 20 kohta, "
        "5 ja 7 §, 3 luvun otsikko, 14 §, 18 §:n 4 momentti sekä 19 ja 23 §"
    )

    got = strip_unjustified_chapter_scope_from_unique_sections(
        [lo], johto, cast(Any, master)
    )

    assert dict(got[0].target.path).get("chapter") == "3"
    assert "chapter_scope_stripped_duplicate_label_outside_stated_chapter" not in got[0].provenance_tags


def test_assign_chapter_scope_from_johtolause_scopes_unique_insert_without_chapter_chunk() -> None:
    master = SimpleNamespace(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="3",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="10"),),
                ),
            ),
        ),
        duplicate_section_labels=set(),
    )
    lo = LegalOperation(
        op_id="insert_10_no_chunk",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "10"),)),
    )

    got = assign_chapter_scope_from_johtolause(
        [lo],
        "lisätään työjärjestykseen uusi 10 §, jolloin nykyinen 10 § siirtyy 10 a §:ksi",
        cast(Any, master),
    )

    assert got[0].target.path == (("chapter", "3"), ("section", "10"))
    assert "chapter_scope_carry_forward" in got[0].provenance_tags


def test_assign_chapter_scope_from_johtolause_scopes_letter_suffix_replace_from_stem_host() -> None:
    master = SimpleNamespace(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="5",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="86"),),
                ),
            ),
        ),
        find_section_path=lambda section, chapter=None, part=None: (
            (("chapter", "5"), ("section", section))
            if section == "86" and chapter in (None, "5")
            else None
        ),
        duplicate_section_labels=set(),
    )
    lo = LegalOperation(
        op_id="replace_86b_stem_host",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "86b"),)),
    )

    got = assign_chapter_scope_from_johtolause(
        [lo],
        "muutetaan ulkomaalaislain (301/2004) 86 b §, sellaisena kuin se on laissa 1218/2013, seuraavasti:",
        cast(Any, master),
    )

    assert got[0].target.path == (("chapter", "5"), ("section", "86b"))
    assert "chapter_scope_from_letter_suffix_stem_host" in got[0].provenance_tags


def test_assign_chapter_scope_from_johtolause_does_not_steal_root_stem_suffix_into_later_chapter() -> None:
    master = SimpleNamespace(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="106"),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="16",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="133"),),
                ),
            ),
        ),
        find_section_path=lambda section, chapter=None, part=None: (
            (("section", "106"),)
            if section == "106" and chapter is None and part is None
            else None
        ),
        duplicate_section_labels=set(),
    )
    lo = LegalOperation(
        op_id="insert_106a",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "106a"),)),
    )

    got = assign_chapter_scope_from_johtolause(
        [lo],
        (
            "lisätään lakiin uusi 106 a, 106 b, 108 a ja 110 a §, "
            "lakiin uusi 134 a § sekä muutetaan 16 luvun otsikko"
        ),
        cast(Any, master),
    )

    assert got[0].target.path == (("section", "106a"),)
    assert "chapter_scope_from_explicit_chunk" not in got[0].provenance_tags


def test_assign_chapter_scope_from_johtolause_scopes_unique_replace_without_chapter_chunk() -> None:
    master = SimpleNamespace(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="5",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="86b"),),
                ),
            ),
        ),
        find_section_path=lambda section, chapter=None, part=None: (
            (("chapter", "5"), ("section", "86b"))
            if section == "86b" and chapter in (None, "5")
            else None
        ),
        duplicate_section_labels=set(),
    )
    lo = LegalOperation(
        op_id="replace_86b_no_chunk",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "86b"),)),
    )

    got = assign_chapter_scope_from_johtolause(
        [lo],
        "muutetaan ulkomaalaislain (301/2004) 86 b §, sellaisena kuin se on laissa 1218/2013, seuraavasti:",
        cast(Any, master),
    )

    assert got[0].target.path == (("chapter", "5"), ("section", "86b"))
    assert "chapter_scope_from_unique_live_section" in got[0].provenance_tags
