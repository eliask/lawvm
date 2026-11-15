"""Grouping helpers for Finnish amendment compile planning."""

from collections import defaultdict
from dataclasses import dataclass
from dataclasses import replace as dc_replace
from typing import Protocol, TypeVar, cast, overload
from collections.abc import Callable, Iterator, Mapping

from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.target_selector import AddressSegment, ScopeStatus, TargetScope, TargetSelector
from lawvm.finland.labels import leaf_label_identity_key
from lawvm.finland.ops import (
    AmendmentOp,
    OpType,
    _lo_with_path_update,
    normalize_scope_confidence,
    scope_confidence_from_tags,
)
from lawvm.finland.helpers import _norm_num_token
from lawvm.core.regex_safety import compile_classifier_regex

_GROUP_KEY_NON_WORD_RE = compile_classifier_regex(
    r"[^\d\w]",
    classifier_id="finland.group_plan.GROUP_KEY_NON_WORD_RE",
    enable_prefilter=False,
)

@dataclass(frozen=True, slots=True)
class _GroupOpMergeSignature:
    """Typed structural signature used to remove duplicate merged operations."""

    op_type: OpType
    target_unit_kind: str
    target_section: str
    target_chapter: str
    target_part: str
    target_paragraph: int | None
    target_item: str
    target_special: str


def _selector_scope_label(op: AmendmentOp, kind: str) -> str | None:
    value: str | None = None
    for segment in op.target_selector.scope.path:
        if segment.kind == kind:
            value = segment.label
    return value


def _selector_relative_label(op: AmendmentOp, kind: str) -> str | None:
    value: str | None = None
    for segment in op.target_selector.relative_path:
        if segment.kind == kind:
            value = segment.label
    return value


def _op_merge_signature(op: AmendmentOp) -> _GroupOpMergeSignature:
    selector = op.target_selector
    focus = selector.relative_path[0]
    paragraph_label = _selector_relative_label(op, "subsection")
    paragraph = int(paragraph_label) if paragraph_label is not None else None
    item = _selector_relative_label(op, "item") or ""
    chapter = _selector_scope_label(op, "chapter") or ""
    part = _selector_scope_label(op, "part") or ""
    return _GroupOpMergeSignature(
        op_type=op.op_type,
        target_unit_kind=focus.kind,
        target_section=_norm_num_token(focus.label or ""),
        target_chapter=_norm_num_token(chapter) if chapter else "",
        target_part=_norm_num_token(part) if part else "",
        target_paragraph=paragraph,
        target_item=leaf_label_identity_key(item) if item else "",
        target_special=str(selector.special_raw or "").strip(),
    )


def _selector_with_chapter(op: AmendmentOp, chapter: str) -> TargetSelector:
    selector = op.target_selector
    scope_path = list(selector.scope.path)
    chapter_index = next(
        (index for index in range(len(scope_path) - 1, -1, -1) if scope_path[index].kind == "chapter"),
        None,
    )
    if chapter_index is None:
        scope_path.append(AddressSegment("chapter", chapter))
    else:
        scope_path[chapter_index] = AddressSegment("chapter", chapter)
    return dc_replace(
        selector,
        scope=TargetScope(
            scope_status=ScopeStatus.EXPLICIT_SCOPE,
            path=tuple(scope_path),
        ),
    )


class SectionPathLookup(Protocol):
    def find_section_path(
        self,
        target_norm: str,
        target_chapter: str | None = None,
        target_part: str | None = None,
    ) -> tuple[tuple[str, str], ...] | None: ...


@dataclass(frozen=True, slots=True, eq=False)
class GroupTargetKey:
    """Normalized amendment-operation group key.

    Legacy callers historically used ``(unit_kind, target_norm, chapter, part)``
    tuples.  This carrier remains tuple-compatible while giving phase-boundary
    code named fields.
    """

    unit_kind: IRNodeKind
    target_norm: str
    target_chapter: str | None
    target_part: str | None

    def _as_tuple(self) -> tuple[IRNodeKind, str, str | None, str | None]:
        return (self.unit_kind, self.target_norm, self.target_chapter, self.target_part)

    def __iter__(self) -> Iterator[IRNodeKind | str | None]:
        return iter(self._as_tuple())

    def __len__(self) -> int:
        return 4

    @overload
    def __getitem__(self, index: int) -> IRNodeKind | str | None: ...

    @overload
    def __getitem__(self, index: slice) -> tuple[IRNodeKind, str, str | None, str | None]: ...

    def __getitem__(
        self,
        index: int | slice,
    ) -> IRNodeKind | str | None | tuple[IRNodeKind, str, str | None, str | None]:
        if isinstance(index, slice):
            return cast(tuple[IRNodeKind, str, str | None, str | None], self._as_tuple()[index])
        return self._as_tuple()[index]

    def __eq__(self, other: object) -> bool:
        if isinstance(other, GroupTargetKey):
            return self._as_tuple() == other._as_tuple()
        if isinstance(other, tuple):
            return self._as_tuple() == other
        return False

    def __hash__(self) -> int:
        return hash(self._as_tuple())


_GroupKeyType = TypeVar(
    "_GroupKeyType", GroupTargetKey, tuple[IRNodeKind, str, str | None, str | None]
)


def target_group_key(op: AmendmentOp) -> GroupTargetKey:
    def norm(s: str) -> str:
        return _GROUP_KEY_NON_WORD_RE.sub("", s).lower()

    # For osa/part targets, use _norm_num_token which converts Roman numerals
    # to Arabic (III→3, V→5). The master tree stores parts with Arabic labels
    # but the PEG parser emits Roman numeral labels from the johtolause.
    selector = op.target_selector
    focus = selector.relative_path[0]
    target_unit_kind = focus.kind
    target_section = focus.label
    target_chapter = next(
        (segment.label for segment in selector.scope.path if segment.kind == "chapter"),
        None,
    )
    target_part = next(
        (segment.label for segment in selector.scope.path if segment.kind == "part"),
        None,
    )
    section_norm = (
        _norm_num_token(target_section)
        if target_unit_kind == "part" and target_section
        else norm(target_section)
    )
    chapter = norm(target_chapter) if target_unit_kind == "section" and target_chapter else None
    part = (
        _norm_num_token(target_part)
        if target_unit_kind in {"section", "chapter"} and target_part
        else None
    )
    return GroupTargetKey(IRNodeKind(target_unit_kind), section_norm, chapter, part)


def normalize_group_target_key(
    key: GroupTargetKey | tuple[IRNodeKind, str, str | None, str | None],
) -> GroupTargetKey:
    if isinstance(key, GroupTargetKey):
        return key
    unit_kind, target_norm, target_chapter, target_part = key
    return GroupTargetKey(unit_kind, target_norm, target_chapter, target_part)


def group_ops_by_target(ops: list[AmendmentOp]) -> dict[GroupTargetKey, list[AmendmentOp]]:
    section_groups: dict[GroupTargetKey, list[AmendmentOp]] = defaultdict(list)
    for op in ops:
        section_groups[target_group_key(op)].append(op)
    return section_groups


def coalesce_same_target_mixed_scope_section_groups(
    section_groups: Mapping[_GroupKeyType, list[AmendmentOp]],
    *,
    master: SectionPathLookup,
    find_body_section_chapter: Callable[[str], str | None],
) -> dict[GroupTargetKey, list[AmendmentOp]]:
    """Merge mixed-scope section groups while preserving scope-upgrade evidence.

    A bare section group must not silently inherit scoped ownership from a
    sibling group. When coalescing is needed to keep one sparse section payload
    coherent, inherited bare ops are tagged so the scope upgrade survives as a
    first-class witness instead of disappearing inside group formation.
    """
    merged = {normalize_group_target_key(key): value for key, value in section_groups.items()}
    section_keys = [key for key in merged if key.unit_kind is IRNodeKind.SECTION]
    buckets: dict[tuple[str, str | None], list[GroupTargetKey]] = defaultdict(list)

    for key in section_keys:
        buckets[(key.target_norm, key.target_part)].append(key)

    for (target_norm, target_part), keys in buckets.items():
        unscoped_key = next((key for key in keys if not key.target_chapter), None)
        scoped_keys = [key for key in keys if key.target_chapter]
        if unscoped_key is None or len(scoped_keys) != 1:
            continue
        scoped_key = scoped_keys[0]
        scoped_chapter = scoped_key.target_chapter
        if scoped_chapter is None:
            continue

        live_path = master.find_section_path(target_norm, None, target_part)
        if live_path is None:
            continue
        live_chapter = next((label for kind, label in live_path if kind == "chapter"), None)
        if live_chapter != scoped_chapter:
            continue

        body_chapter = find_body_section_chapter(target_norm)
        if body_chapter not in (None, scoped_chapter):
            continue

        scoped_ops = merged.get(scoped_key)
        unscoped_ops = merged.get(unscoped_key)
        if not scoped_ops or not unscoped_ops:
            continue

        scoped_signatures = {_op_merge_signature(op) for op in scoped_ops}
        unique_tagged_unscoped_ops: list[AmendmentOp] = []
        for op in unscoped_ops:
            merged_scope_confidence = normalize_scope_confidence(
                scope_confidence_from_tags(
                    (*op.scope_provenance_tags, "mixed_scope_group_merge"),
                    resolved_chapter=scoped_chapter,
                ),
                resolved_chapter=scoped_chapter,
            )
            tagged_op = dc_replace(
                op,
                target_selector=_selector_with_chapter(op, scoped_chapter),
                scope_provenance_tags=tuple(op.scope_provenance_tags) + ("mixed_scope_group_merge",),
                scope_confidence=merged_scope_confidence,
                lo=_lo_with_path_update(op.lo, chapter=scoped_chapter) if op.lo is not None else op.lo,
            )
            if _op_merge_signature(tagged_op) not in scoped_signatures:
                unique_tagged_unscoped_ops.append(tagged_op)

        if not unique_tagged_unscoped_ops:
            del merged[unscoped_key]
            continue

        merged[scoped_key] = sorted(
            [*scoped_ops, *unique_tagged_unscoped_ops],
            key=lambda op: (
                op.lo.sequence if op.lo is not None else 10**9,
                _op_merge_signature(op).target_paragraph or 0,
            ),
        )
        del merged[unscoped_key]

    return merged


__all__ = [
    "GroupTargetKey",
    "SectionPathLookup",
    "coalesce_same_target_mixed_scope_section_groups",
    "target_group_key",
    "normalize_group_target_key",
    "group_ops_by_target",
]
