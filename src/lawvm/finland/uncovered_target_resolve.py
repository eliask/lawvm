"""Chapter-qualified target resolution for uncovered-body recovery.

This is the ``WHERE does this body unit go?`` phase, isolated as a pure function
with an explicit, auditable verdict. It is the dominant correctness concern in
uncovered recovery: Finnish statutes frequently restart section numbering per
chapter (e.g. Metsälaki/Vesilaki — the same ``§ 1`` exists in many chapters), so
resolving a bare label without chapter qualification silently lands content in
the wrong chapter.

Reconstruction note (hostile-source / missing-spec compilation): the legacy
``_process_section_candidate`` cascade interleaves this resolution with
disposition (insert/replace/merge) and mutation. Here we separate *resolution*
(pure, read-only, one typed verdict) from disposition, so every placement
decision is inspectable and the chapter-restart invariant is enforced in exactly
one place rather than scattered across guards.

The verdict carries its own provenance (``reason``) so the recovery's placement
decisions can be audited without re-deriving them.
"""
import re
from dataclasses import dataclass
from enum import Enum
from typing import Any, TYPE_CHECKING, Protocol
from collections.abc import Iterable, Sequence

from lawvm.core import tree_ops as _tops
from lawvm.core.target_selector import TargetSelector
from lawvm.finland.helpers import _norm_num_token
from lawvm.finland.ops import OpType
from lawvm.finland.scoped_section_resolver import (
    ProvisionIndex,
    path_matches_part_scope,
    section_candidate_paths,
)

PathStep = tuple[str, str]
ProvisionPath = tuple[PathStep, ...]

if TYPE_CHECKING:
    from lawvm.finland.statute import ReplayState

class TargetVerdict(Enum):
    """The kind of placement a resolved target implies."""

    EXISTING = "existing"      # resolves to a live section in the master tree
    NEW = "new"                # no live section found → this is an INSERT
    AMBIGUOUS = "ambiguous"    # duplicate label + no usable chapter context → unsafe to place


class StateLookup(Protocol):
    """The read-only slice of ReplayState the resolver depends on.

    Declared explicitly so the resolver is testable without a full ReplayState
    and so its inputs are an auditable contract rather than an opaque object.
    """

    @property
    def duplicate_section_labels(self) -> set[str]: ...

    @property
    def ir(self) -> Any: ...

    @property
    def provision_index(self) -> ProvisionIndex: ...

    def find_section_path(
        self,
        label: str,
        chapter_num: str | None = ...,
        part_num: str | None = ...,
    ) -> ProvisionPath | None: ...


class IRStateLookup(Protocol):
    """The read-only slice of ReplayState ``resolve_insert_chapter`` depends on.

    Only the materialized IR tree is consulted (via ``find_family``); declaring it
    as an explicit protocol keeps the family-base resolution testable with a tiny
    fake rather than a full ReplayState.
    """

    @property
    def ir(self) -> Any: ...


class _FamilyRepealOp(Protocol):
    """Typed operation slice needed by the family-base repeal predicate."""

    @property
    def op_type(self) -> OpType: ...
    @property
    def target_selector(self) -> TargetSelector: ...


@dataclass(frozen=True, slots=True)
class ResolvedTarget:
    """Typed, auditable verdict for where an uncovered body section belongs.

    Pure data: resolution does not mutate the tree. ``reason`` is the provenance
    string for the audit trail (which rule produced this verdict).
    """

    verdict: TargetVerdict
    label: str
    amend_chapter: str | None
    amend_part: str | None
    existing_path: ProvisionPath | None
    cross_chapter: bool
    used_unscoped_fallback: bool
    reason: str

    def __post_init__(self) -> None:
        # Invariants — these encode what a well-formed verdict must satisfy, so a
        # malformed resolution fails loud instead of silently mis-placing content.
        if self.verdict is TargetVerdict.EXISTING and self.existing_path is None:
            raise ValueError("EXISTING verdict requires a non-None existing_path")
        if self.verdict is TargetVerdict.NEW and self.existing_path is not None:
            raise ValueError("NEW verdict must not carry an existing_path")
        if self.used_unscoped_fallback and self.amend_chapter is None:
            raise ValueError("unscoped fallback only applies when a chapter context was present")


def _path_chapter(path: ProvisionPath) -> str | None:
    return next((lbl for kind, lbl in path if kind == "chapter"), None)


def resolve_target(
    label: str,
    amend_chapter: str | None,
    amend_part: str | None,
    state: "ReplayState | StateLookup",
    owned_chapter_labels: Sequence[str] | set[str],
) -> ResolvedTarget:
    """Resolve where an uncovered body section ``label`` belongs in the master.

    Pure and read-only. Returns one typed verdict:

    - ``EXISTING``: a live section was found (scoped, or unscoped-but-unique).
      ``cross_chapter`` is set when the found section sits in a different chapter
      than the amendment declared — the caller must NOT blindly replace it.
    - ``NEW``: no live section → INSERT at the declared chapter.
    - ``AMBIGUOUS``: the label is duplicated across chapters and there is no
      usable chapter context to disambiguate → placing it anywhere risks the
      wrong chapter (the chapter-restart-numbering failure mode). The caller
      should surface this rather than guess.

    The unscoped fallback (look up without a chapter when the chapter-scoped
    lookup misses) is deliberately gated: only when the label is globally unique
    AND the declared chapter is not one this amendment newly inserts. Both guards
    prevent a same-numbered section in an unrelated chapter from being matched.
    A declared part is never dropped: the fallback stays inside that part, and a
    part-scoped census with exactly one live candidate is EXISTING, not absence.
    """
    owned = set(owned_chapter_labels)

    # 1. Chapter/part-scoped lookup first.  A declared part is never dropped:
    # a part-qualified request must not bind a same-numbered chapter/section
    # from a different part (§1.1).
    existing_path = state.find_section_path(label, amend_chapter, amend_part)
    used_unscoped_fallback = False

    # 2. Unscoped fallback — only when safe (unique label, not a newly-owned chapter).
    if existing_path is None and amend_chapter:
        if label not in state.duplicate_section_labels and amend_chapter not in owned:
            existing_path = state.find_section_path(label, None, amend_part)
            used_unscoped_fallback = existing_path is not None

    # A lookup implementation that ignores the part argument must not leak a
    # path outside the declared part into the verdict.
    if existing_path is not None and not path_matches_part_scope(existing_path, amend_part):
        existing_path = None
        used_unscoped_fallback = False

    # 3. No live section anywhere → NEW insert, unless the complete census
    # finds occurrences under the declared scope; a unique part-scoped census
    # candidate is a live section, not absence.
    if existing_path is None:
        candidates = section_candidate_paths(
            state.ir,
            target_section=label,
            target_chapter=amend_chapter,
            target_part=amend_part,
            provision_index=state.provision_index,
        )
        if len(candidates) > 1:
            return ResolvedTarget(
                verdict=TargetVerdict.AMBIGUOUS,
                label=label,
                amend_chapter=amend_chapter,
                amend_part=amend_part,
                existing_path=None,
                cross_chapter=False,
                used_unscoped_fallback=False,
                reason="ambiguous_complete_walk",
            )
        if len(candidates) == 1:
            return ResolvedTarget(
                verdict=TargetVerdict.EXISTING,
                label=label,
                amend_chapter=amend_chapter,
                amend_part=amend_part,
                existing_path=candidates[0],
                cross_chapter=False,
                used_unscoped_fallback=False,
                reason=(
                    "part_scoped_unique_candidate"
                    if amend_part is not None
                    else "scoped_unique_candidate"
                ),
            )
        # The census is empty: this label genuinely has no live occurrence
        # under the declared scope, so NEW is the safe verdict.
        return ResolvedTarget(
            verdict=TargetVerdict.NEW,
            label=label,
            amend_chapter=amend_chapter,
            amend_part=amend_part,
            existing_path=None,
            cross_chapter=False,
            used_unscoped_fallback=False,
            reason="no_live_section_scoped_or_unique_unscoped",
        )

    # 4. A live section was found. Decide cross-chapter / ambiguity.
    cross_chapter = False
    reason = "scoped_match" if not used_unscoped_fallback else "unscoped_unique_match"

    if amend_chapter is not None:
        found_chapter = _path_chapter(existing_path)
        if found_chapter is None or found_chapter != amend_chapter:
            cross_chapter = True
            reason = "cross_chapter_mismatch"
    elif label in state.duplicate_section_labels:
        # No chapter context + the label is duplicated across chapters: the lookup
        # landed in an arbitrary chapter. Treat as ambiguous so the caller does
        # not replace the wrong chapter's section.
        return ResolvedTarget(
            verdict=TargetVerdict.AMBIGUOUS,
            label=label,
            amend_chapter=None,
            amend_part=amend_part,
            existing_path=existing_path,
            cross_chapter=True,
            used_unscoped_fallback=used_unscoped_fallback,
            reason="duplicate_label_no_chapter_context",
        )

    return ResolvedTarget(
        verdict=TargetVerdict.EXISTING,
        label=label,
        amend_chapter=amend_chapter,
        amend_part=amend_part,
        existing_path=existing_path,
        cross_chapter=cross_chapter,
        used_unscoped_fallback=used_unscoped_fallback,
        reason=reason,
    )


@dataclass(frozen=True, slots=True)
class InsertChapter:
    """Effective chapter/part for a NEW section insert, with provenance."""

    effective_chapter: str | None
    effective_part: str | None
    reason: str


def _family_base_repealed(ops: Iterable[_FamilyRepealOp], family_base_label: str | None) -> bool:
    if not family_base_label:
        return False
    return any(
        op.op_type == OpType.REPEAL
        and op.target_selector.major_kind() == "section"
        and len(op.target_selector.relative_path) == 1
        and op.target_selector.relative_path[0].kind == "section"
        and op.target_selector.relative_path[0].label
        and _norm_num_token(op.target_selector.relative_path[0].label) == family_base_label
        and op.target_selector.special_raw is None
        for op in ops
    )


def resolve_insert_chapter(
    label: str,
    amend_chapter: str | None,
    amend_part: str | None,
    state: "ReplayState | IRStateLookup",
    ops: Iterable[_FamilyRepealOp],
    new_chapter_labels: set[str] | None,
    owned_chapter_labels: Sequence[str] | set[str],
    source_owned_chapter_labels: set[str] | None = None,
    source_owned_part_labels: set[str] | None = None,
) -> InsertChapter:
    """Decide the effective chapter/part for a NEW section INSERT.

    When the amendment declares the section under a chapter it newly inserts, but
    the section's numeric family base (e.g. ``5`` for ``5a``) already lives in a
    different existing chapter — and that chapter is neither a sub-chapter of the
    declared one nor having its base section repealed by this amendment — the
    insert is redirected to the family's chapter. Otherwise the declared chapter
    stands. Pure / read-only; the verdict carries its own provenance.
    """
    owned = set(owned_chapter_labels)
    effective_chapter = amend_chapter
    effective_part = amend_part

    if not amend_chapter:
        return InsertChapter(effective_chapter, effective_part, "no_chapter_context")
    if amend_part and amend_part in set(source_owned_part_labels or ()):
        return InsertChapter(effective_chapter, effective_part, "source_owned_part")

    if new_chapter_labels is not None:
        chapter_is_new = amend_chapter in new_chapter_labels
    else:
        chapter_is_new = amend_chapter not in owned
    if not chapter_is_new:
        return InsertChapter(effective_chapter, effective_part, "declared_chapter_not_new")
    if amend_chapter in set(source_owned_chapter_labels or ()):
        return InsertChapter(effective_chapter, effective_part, "source_owned_chapter")

    # First look for the family base within the declared chapter; if absent, look
    # in any chapter (but never match a same-numbered base in an unrelated chapter
    # when one exists in the declared chapter).
    family_path = _tops.find_family(
        state.ir, "section", label, scope_kind="chapter", scope_label=amend_chapter
    )
    if family_path is None:
        family_path = _tops.find_family(state.ir, "section", label)
    if family_path is None:
        return InsertChapter(effective_chapter, effective_part, "no_family_base")

    family_chapter = next((lbl for k, lbl in family_path if k == "chapter"), None)
    family_part = next((lbl for k, lbl in family_path if k == "part"), None)
    if not family_chapter or family_chapter == amend_chapter:
        return InsertChapter(effective_chapter, effective_part, "family_base_same_chapter")

    # lawvm-regex: prefilter family-base extraction from a section label (e.g. `5` from `5a`); label-token lex, no source text
    base_match = re.match(r"^(\d+)[a-z]*$", label)
    family_base_label = base_match.group(1) if base_match else None
    if _family_base_repealed(ops, family_base_label):
        return InsertChapter(effective_chapter, effective_part, "family_base_repealed")

    # lawvm-regex: prefilter sub-chapter base extraction from a chapter label; label-token lex, no source text
    amend_ch_base = re.match(r"^(\d+)", amend_chapter)
    is_sub_chapter = amend_ch_base is not None and amend_ch_base.group(1) == family_chapter
    if is_sub_chapter:
        return InsertChapter(effective_chapter, effective_part, "declared_is_sub_chapter")

    return InsertChapter(family_chapter, family_part, "family_base_override")
