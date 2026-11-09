"""Tests for the chapter-qualified uncovered-body target resolver.

The resolver is pure, so it is tested against a tiny fake state — no corpus,
no full ReplayState. Each test pins one resolution rule / invariant.
"""
from typing import Optional, Set

import pytest

import lawvm.finland.uncovered_target_resolve as utr
from lawvm.core import tree_ops as _tops
from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.target_selector import AddressSegment, ScopeStatus, TargetScope, TargetSelector
from lawvm.finland.scoped_section_resolver import ProvisionIndex, find_scoped_section_path
from lawvm.finland.ops import OpType
from lawvm.finland.target_selector_codec import TargetSelectorCodecV1
from lawvm.finland.uncovered_target_resolve import (
    ProvisionPath,
    ResolvedTarget,
    TargetVerdict,
    resolve_insert_chapter,
    resolve_target,
)


def _sec(label: str) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label)


def _chapter(label: str, *children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.CHAPTER, label=label, children=tuple(children))


def _part(label: str, *children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.PART, label=label, children=tuple(children))


def _body(*children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.BODY, children=tuple(children))


class FakeOp:
    """Minimal typed operation for the family-base-repeal check."""

    def __init__(
        self,
        op_type: str,
        section: Optional[str],
        *,
        paragraph: int | None = None,
        special_raw: str | None = None,
    ) -> None:
        relative_path = [AddressSegment("section", section or "")]
        if paragraph is not None:
            relative_path.append(AddressSegment("subsection", str(paragraph)))
        self.op_type = OpType(op_type)
        self.target_selector = TargetSelector(
            relative_path=tuple(relative_path),
            scope=TargetScope(scope_status=ScopeStatus.UNSPECIFIED),
            special_raw=special_raw,
        )


class FakeIRState:
    """Carries only ``.ir`` (an opaque sentinel); find_family is monkeypatched."""

    ir = object()


class FakeState:
    """Minimal StateLookup: a label→path map keyed by (label, chapter, part).

    ``find_section_path(label, chapter, part)`` returns the scoped path; a
    bare-label lookup returns the path registered under chapter=None (the
    "unique" slot).
    """

    def __init__(
        self,
        scoped: dict[tuple[str, Optional[str], Optional[str]], ProvisionPath],
        duplicate_section_labels: Set[str],
        *,
        ir: Optional[IRNode] = None,
    ) -> None:
        self._scoped = scoped
        self.duplicate_section_labels = duplicate_section_labels
        self._ir = ir
        self._provision_index: ProvisionIndex = (
            _tops.build_provision_label_index(ir) if ir is not None else {}
        )

    @property
    def ir(self) -> IRNode:
        return self._ir if self._ir is not None else IRNode(kind=IRNodeKind.BODY)

    @property
    def provision_index(self) -> ProvisionIndex:
        return self._provision_index

    def find_section_path(
        self,
        label: str,
        chapter_num: Optional[str] = None,
        part_num: Optional[str] = None,
    ) -> Optional[ProvisionPath]:
        if self._ir is not None:
            return find_scoped_section_path(
                self._ir,
                target_section=label,
                target_chapter=chapter_num,
                target_part=part_num,
                provision_index=self._provision_index,
            )
        return self._scoped.get((label, chapter_num, part_num))


def test_scoped_match_is_existing() -> None:
    state = FakeState({("5", "2", None): (("chapter", "2"), ("section", "5"))}, set())
    r = resolve_target("5", "2", None, state, owned_chapter_labels=set())
    assert r.verdict is TargetVerdict.EXISTING
    assert r.cross_chapter is False
    assert r.reason == "scoped_match"


def test_no_live_section_is_new() -> None:
    state = FakeState({}, set())
    r = resolve_target("5", "2", None, state, owned_chapter_labels=set())
    assert r.verdict is TargetVerdict.NEW
    assert r.existing_path is None


def test_unscoped_fallback_only_for_unique_label() -> None:
    # Label "5" is unique (not duplicated) and not scoped to chapter 2, but exists
    # bare → unscoped fallback finds it.
    state = FakeState({("5", None, None): (("chapter", "9"), ("section", "5"))}, duplicate_section_labels=set())
    r = resolve_target("5", "2", None, state, owned_chapter_labels=set())
    assert r.verdict is TargetVerdict.EXISTING
    assert r.used_unscoped_fallback is True
    # Found in chapter 9 but declared chapter 2 → cross-chapter.
    assert r.cross_chapter is True
    assert r.reason == "cross_chapter_mismatch"


def test_duplicate_label_blocks_unscoped_fallback() -> None:
    # "1" exists bare but is duplicated across chapters → no unscoped fallback,
    # and scoped lookup for chapter 7 misses → NEW (the chapter-restart guard:
    # do not grab an arbitrary chapter's "1 §").
    state = FakeState({("1", None, None): (("chapter", "3"), ("section", "1"))}, duplicate_section_labels={"1"})
    r = resolve_target("1", "7", None, state, owned_chapter_labels=set())
    assert r.verdict is TargetVerdict.NEW
    assert r.used_unscoped_fallback is False


def test_no_chapter_context_duplicate_label_is_ambiguous() -> None:
    # No chapter context + duplicated label + a bare match → AMBIGUOUS, not a
    # silent wrong-chapter replace.
    state = FakeState({("1", None, None): (("chapter", "3"), ("section", "1"))}, duplicate_section_labels={"1"})
    r = resolve_target("1", None, None, state, owned_chapter_labels=set())
    assert r.verdict is TargetVerdict.AMBIGUOUS
    assert r.cross_chapter is True
    assert r.reason == "duplicate_label_no_chapter_context"


def test_newly_owned_chapter_blocks_unscoped_fallback() -> None:
    # Chapter 4 is newly inserted by this amendment; a same-numbered section in an
    # existing chapter must not be matched via the unscoped fallback.
    state = FakeState({("5", None, None): (("chapter", "9"), ("section", "5"))}, duplicate_section_labels=set())
    r = resolve_target("5", "4", None, state, owned_chapter_labels={"4"})
    assert r.verdict is TargetVerdict.NEW
    assert r.used_unscoped_fallback is False


def test_scoped_duplicate_without_unique_walk_is_ambiguous() -> None:
    ir = _body(
        _part("1", _chapter("2", _sec("8"))),
        _part("2", _chapter("2", _sec("8"))),
    )
    state = FakeState({}, {"8"}, ir=ir)

    r = resolve_target("8", "2", None, state, owned_chapter_labels=set())

    assert r.verdict is TargetVerdict.AMBIGUOUS
    assert r.existing_path is None
    assert r.reason == "ambiguous_complete_walk"


def test_genuinely_absent_label_remains_new() -> None:
    ir = _body(_part("1", _chapter("2", _sec("8"))))
    state = FakeState({}, set(), ir=ir)

    r = resolve_target("9", "2", None, state, owned_chapter_labels=set())

    assert r.verdict is TargetVerdict.NEW
    assert r.existing_path is None
    assert r.reason == "no_live_section_scoped_or_unique_unscoped"


def test_unique_scoped_section_remains_existing() -> None:
    ir = _body(
        _part("1", _chapter("2", _sec("8"))),
        _chapter("3", _sec("8")),
    )
    state = FakeState({}, {"8"}, ir=ir)

    r = resolve_target("8", "2", None, state, owned_chapter_labels=set())

    assert r.verdict is TargetVerdict.EXISTING
    assert r.existing_path == (("part", "1"), ("chapter", "2"), ("section", "8"))
    assert r.cross_chapter is False


class _CensusOnlyState:
    """A lookup that always misses; only the IR census can answer."""

    def __init__(self, ir: IRNode, duplicate_section_labels: Set[str]) -> None:
        self.ir = ir
        self.duplicate_section_labels = duplicate_section_labels
        self.provision_index = _tops.build_provision_label_index(ir)

    def find_section_path(
        self,
        label: str,
        chapter_num: Optional[str] = None,
        part_num: Optional[str] = None,
    ) -> Optional[ProvisionPath]:
        return None


class _PartIgnoringState:
    """A lookup that drops the part argument and returns a fixed path."""

    def __init__(
        self,
        ir: IRNode,
        path: ProvisionPath,
        duplicate_section_labels: Set[str],
    ) -> None:
        self.ir = ir
        self._path = path
        self.duplicate_section_labels = duplicate_section_labels
        self.provision_index = _tops.build_provision_label_index(ir)

    def find_section_path(
        self,
        label: str,
        chapter_num: Optional[str] = None,
        part_num: Optional[str] = None,
    ) -> Optional[ProvisionPath]:
        return self._path


def test_part_scoped_duplicate_binds_unique_live_candidate() -> None:
    # The same chapter/section exists in two parts; the requested part selects
    # exactly one live candidate, which must be EXISTING (not absence → NEW).
    ir = _body(
        _part("1", _chapter("2", _sec("8"))),
        _part("2", _chapter("2", _sec("8"))),
    )
    state = FakeState({}, {"8"}, ir=ir)

    r = resolve_target("8", "2", "1", state, owned_chapter_labels=set())

    assert r.verdict is TargetVerdict.EXISTING
    assert r.existing_path == (("part", "1"), ("chapter", "2"), ("section", "8"))
    assert r.cross_chapter is False


def test_part_scoped_census_unique_candidate_is_existing() -> None:
    # Lookup misses, but the part-scoped census proves exactly one live
    # candidate: only an empty census (len == 0) is absence.
    ir = _body(
        _part("1", _chapter("2", _sec("8"))),
        _part("2", _chapter("2", _sec("8"))),
    )
    state = _CensusOnlyState(ir, duplicate_section_labels={"8"})

    r = resolve_target("8", "2", "1", state, owned_chapter_labels=set())

    assert r.verdict is TargetVerdict.EXISTING
    assert r.existing_path == (("part", "1"), ("chapter", "2"), ("section", "8"))
    assert r.cross_chapter is False
    assert r.reason == "part_scoped_unique_candidate"


def test_unique_section_in_requested_part_is_existing() -> None:
    ir = _body(
        _part("1", _chapter("2", _sec("8"))),
        _part("2", _chapter("3", _sec("8"))),
    )
    state = FakeState({}, {"8"}, ir=ir)

    r = resolve_target("8", "2", "1", state, owned_chapter_labels=set())

    assert r.verdict is TargetVerdict.EXISTING
    assert r.existing_path == (("part", "1"), ("chapter", "2"), ("section", "8"))
    assert r.reason == "scoped_match"


def test_part_qualified_lookup_does_not_bind_outside_declared_part() -> None:
    # Only part 1 has chapter 2 section 8; requesting part 2 must not bind it.
    ir = _body(_part("1", _chapter("2", _sec("8"))))
    state = FakeState({}, set(), ir=ir)

    r = resolve_target("8", "2", "2", state, owned_chapter_labels=set())

    assert r.verdict is TargetVerdict.NEW
    assert r.existing_path is None
    assert r.cross_chapter is False
    assert r.reason == "no_live_section_scoped_or_unique_unscoped"


def test_lookup_ignoring_part_cannot_leak_outside_scope() -> None:
    # Defense in depth: even a lookup that drops the part argument cannot
    # return a path outside the declared part scope.
    ir = _body(_part("1", _chapter("2", _sec("8"))))
    state = _PartIgnoringState(
        ir,
        (("part", "1"), ("chapter", "2"), ("section", "8")),
        duplicate_section_labels=set(),
    )

    r = resolve_target("8", "2", "2", state, owned_chapter_labels=set())

    assert r.verdict is TargetVerdict.NEW
    assert r.existing_path is None


def test_invariant_rejects_malformed_existing() -> None:
    with pytest.raises(ValueError):
        ResolvedTarget(
            verdict=TargetVerdict.EXISTING,
            label="5",
            amend_chapter="2",
            amend_part=None,
            existing_path=None,
            cross_chapter=False,
            used_unscoped_fallback=False,
            reason="x",
        )


# ---------------------------------------------------------------------------
# resolve_insert_chapter — NEW-insert family-base chapter override
# ---------------------------------------------------------------------------


def _patch_find_family(monkeypatch, result: Optional[ProvisionPath]) -> None:
    monkeypatch.setattr(utr._tops, "find_family", lambda *a, **k: result)


def test_insert_no_chapter_context_keeps_declared(monkeypatch) -> None:
    r = resolve_insert_chapter("5a", None, "1", FakeIRState(), [], None, set())
    assert (r.effective_chapter, r.effective_part) == (None, "1")
    assert r.reason == "no_chapter_context"


def test_insert_chapter_not_new_keeps_declared(monkeypatch) -> None:
    # chapter 2 is owned (not new) → no override.
    r = resolve_insert_chapter("5a", "2", None, FakeIRState(), [], None, owned_chapter_labels={"2"})
    assert r.effective_chapter == "2"
    assert r.reason == "declared_chapter_not_new"


def test_insert_no_family_base_keeps_declared(monkeypatch) -> None:
    _patch_find_family(monkeypatch, None)
    r = resolve_insert_chapter("5a", "9", None, FakeIRState(), [], new_chapter_labels={"9"}, owned_chapter_labels=set())
    assert r.effective_chapter == "9"
    assert r.reason == "no_family_base"


def test_insert_family_in_other_chapter_overrides(monkeypatch) -> None:
    # Family base "5" lives in chapter 3; declared new chapter is "9"; not a
    # sub-chapter, base not repealed → redirect to chapter 3.
    _patch_find_family(monkeypatch, (("chapter", "3"), ("section", "5")))
    r = resolve_insert_chapter("5a", "9", None, FakeIRState(), [], new_chapter_labels={"9"}, owned_chapter_labels=set())
    assert r.effective_chapter == "3"
    assert r.reason == "family_base_override"


def test_insert_source_owned_new_chapter_beats_family_base_override(monkeypatch) -> None:
    _patch_find_family(monkeypatch, (("chapter", "2"), ("section", "17")))
    r = resolve_insert_chapter(
        "17a",
        "3",
        None,
        FakeIRState(),
        [],
        new_chapter_labels={"3"},
        owned_chapter_labels={"3"},
        source_owned_chapter_labels={"3"},
    )
    assert r.effective_chapter == "3"
    assert r.reason == "source_owned_chapter"


def test_insert_source_owned_new_part_beats_family_base_override(monkeypatch) -> None:
    _patch_find_family(monkeypatch, (("part", "1"), ("chapter", "4"), ("section", "129")))
    r = resolve_insert_chapter(
        "129",
        "4",
        "5",
        FakeIRState(),
        [],
        new_chapter_labels={"4"},
        owned_chapter_labels={"4"},
        source_owned_part_labels={"5"},
    )
    assert (r.effective_chapter, r.effective_part) == ("4", "5")
    assert r.reason == "source_owned_part"


def test_insert_family_base_repealed_keeps_declared(monkeypatch) -> None:
    _patch_find_family(monkeypatch, (("chapter", "3"), ("section", "5")))

    def _forbidden_legacy_projection(_selector):
        raise AssertionError("family-base repeal must not read target_cols")

    monkeypatch.setattr(TargetSelectorCodecV1, "to_legacy", _forbidden_legacy_projection)
    ops = [FakeOp("REPEAL", "5")]
    r = resolve_insert_chapter("5a", "9", None, FakeIRState(), ops, new_chapter_labels={"9"}, owned_chapter_labels=set())
    assert r.effective_chapter == "9"
    assert r.reason == "family_base_repealed"


def test_insert_family_base_repeal_ignores_descendant_target(monkeypatch) -> None:
    _patch_find_family(monkeypatch, (("chapter", "3"), ("section", "5")))
    ops = [FakeOp("REPEAL", "5", paragraph=1)]
    r = resolve_insert_chapter("5a", "9", None, FakeIRState(), ops, new_chapter_labels={"9"}, owned_chapter_labels=set())
    assert r.effective_chapter == "3"
    assert r.reason == "family_base_override"


def test_insert_sub_chapter_keeps_declared(monkeypatch) -> None:
    # Declared chapter "3a" is a sub-chapter of the family's chapter "3" → keep.
    _patch_find_family(monkeypatch, (("chapter", "3"), ("section", "5")))
    r = resolve_insert_chapter("5a", "3a", None, FakeIRState(), [], new_chapter_labels={"3a"}, owned_chapter_labels=set())
    assert r.effective_chapter == "3a"
    assert r.reason == "declared_is_sub_chapter"
