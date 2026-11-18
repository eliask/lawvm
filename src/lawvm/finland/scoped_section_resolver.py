"""Finland-local scoped provision lookup helpers.

This module owns the small but load-bearing Finland policy for resolving a
section under an optional chapter/part scope. It is intentionally local to the
Finland frontend because Roman/Arabic part-label equivalence is a Finnish source
normalization rule, not a core tree-ops rule.
"""

from collections.abc import Callable, Iterable, Mapping
import json
from typing import Literal

from lawvm.core import tree_ops as _tops
from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.tree_ops import Path, normalized_label_key
from lawvm.finland.helpers import _norm_num_token, canonical_structural_label

FindPartPath = Callable[[str], Path | None]
FindInsertParentPath = Callable[[str | None], Path | None]
MissingPartPolicy = Literal["fallback", "not_found"]
MissingChapterInPartPolicy = Literal["part", "not_found"]
ProvisionIndex = Mapping[tuple[str, str], Iterable[Path]]

def _kind_name(kind: IRNodeKind) -> str:
    return str(kind.value)


def unique_chapter_scoped_section_path(
    ir: IRNode,
    *,
    target_section: str,
    target_chapter: str,
    provision_index: ProvisionIndex | None = None,
) -> Path | None:
    """Return the unique ``.../chapter:X/section:Y`` path, ignoring part scope.

    Finnish source formulae often cite ``X luku Y §`` even when the live
    structure nests that chapter under an ``osa``.  That is not permission to
    drop or guess scope: this helper only succeeds when the requested
    chapter/section pair has exactly one direct live match across the tree.
    """

    return _select_complete_walk(
        section_candidate_paths(
            ir,
            target_section=target_section,
            target_chapter=target_chapter,
            provision_index=provision_index,
        ),
        target_section=target_section,
        target_chapter=target_chapter,
        target_part=None,
    )


def find_scoped_section_path(
    ir: IRNode,
    *,
    target_section: str,
    target_chapter: str | None = None,
    target_part: str | None = None,
    provision_index: ProvisionIndex | None = None,
) -> Path | None:
    """Find a Finland section path under optional chapter/part scope.

    Part labels accept either the source token or its Finnish normalized numeric
    form, so a Roman source reference like ``II`` can bind an Arabic IR part
    label ``2``. If a part scope is present, lookup never silently drops it.
    """

    # One complete-candidate census feeds the settled whole-walk rule; no
    # convenience first-match helper can reintroduce traversal-order authority.
    return _select_complete_walk(
        section_candidate_paths(
            ir,
            target_section=target_section,
            target_chapter=target_chapter,
            target_part=target_part,
            provision_index=provision_index,
        ),
        target_section=target_section,
        target_chapter=target_chapter,
        target_part=target_part,
    )


def _select_complete_walk(
    candidates: tuple[Path, ...],
    *,
    target_section: str,
    target_chapter: str | None,
    target_part: str | None,
) -> Path | None:
    """Apply the settled exact/normalized complete-walk selection rule.

    ``candidates`` is the complete normalized-label census under the declared
    scope.  One raw-exact complete walk wins even when normalized aliases also
    match.  More than one raw-exact walk is ambiguous.  With no raw-exact walk,
    exactly one normalized candidate is the normalized-unique binding; two or
    more remain ambiguous.
    """
    exact = tuple(
        path
        for path in candidates
        if _path_is_raw_exact(
            path,
            target_section=target_section,
            target_chapter=target_chapter,
            target_part=target_part,
        )
    )
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        return None
    if len(candidates) == 1:
        return candidates[0]
    return None


def _path_is_raw_exact(
    path: Path,
    *,
    target_section: str,
    target_chapter: str | None,
    target_part: str | None,
) -> bool:
    labels = {kind: label for kind, label in path}
    if labels.get("section") != target_section:
        return False
    if target_chapter is not None and labels.get("chapter") != target_chapter:
        return False
    if target_part is not None and labels.get("part") != target_part:
        return False
    return True


def section_candidate_paths(
    ir: IRNode,
    *,
    target_section: str,
    target_chapter: str | None = None,
    target_part: str | None = None,
    provision_index: ProvisionIndex | None = None,
) -> tuple[Path, ...]:
    """Return the complete same-label candidate census for a scoped query.

    This is an evidence helper, not a resolver: it never selects a path and it
    deliberately retains every canonical path that satisfies the declared
    chapter/part scope.  The apply ladder can therefore carry an ambiguity
    account without exposing traversal or index order as legal precedence.
    Two occurrences with the same raw path remain two distinct legal
    occurrences; different raw paths that are only hcontainer wrappers of one
    legal path still collapse to that single canonical path.
    """

    candidates = _section_raw_candidate_paths(
        ir,
        target_section=target_section,
        target_chapter=target_chapter,
        target_part=target_part,
        provision_index=provision_index,
    )
    return tuple(sorted(_canonical_occurrence_paths(ir, candidates)))


def section_candidate_paths_for_write(
    ir: IRNode,
    *,
    target_section: str,
    target_chapter: str | None = None,
    target_part: str | None = None,
    provision_index: ProvisionIndex | None = None,
) -> tuple[Path, ...]:
    """Return raw section occurrences for a mutation target census."""
    return tuple(
        sorted(
            _section_raw_candidate_paths(
                ir,
                target_section=target_section,
                target_chapter=target_chapter,
                target_part=target_part,
                provision_index=provision_index,
            )
        )
    )


def find_scoped_section_path_for_write(
    ir: IRNode,
    *,
    target_section: str,
    target_chapter: str | None = None,
    target_part: str | None = None,
    provision_index: ProvisionIndex | None = None,
) -> Path | None:
    """Resolve one raw section occurrence for a mutation-bound parent."""
    candidates = section_candidate_paths_for_write(
        ir,
        target_section=target_section,
        target_chapter=target_chapter,
        target_part=target_part,
        provision_index=provision_index,
    )
    exact = tuple(
        path
        for path in candidates
        if _path_is_raw_exact(
            path,
            target_section=target_section,
            target_chapter=target_chapter,
            target_part=target_part,
        )
    )
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        return None
    return candidates[0] if len(candidates) == 1 else None


def _section_raw_candidate_paths(
    ir: IRNode,
    *,
    target_section: str,
    target_chapter: str | None = None,
    target_part: str | None = None,
    provision_index: ProvisionIndex | None = None,
) -> list[Path]:
    target_section_norm = normalized_label_key(target_section)
    candidates: tuple[Path, ...]
    if provision_index is not None:
        candidates = section_paths_for_label(
            provision_index,
            target_section,
            target_part=target_part,
        )
    else:
        gathered: list[Path] = []

        def walk(
            node: IRNode,
            path: Path,
            current_chapter: str | None,
        ) -> None:
            node_kind = _kind_name(node.kind)
            next_chapter = node.label if node_kind == "chapter" else current_chapter
            for child in node.children:
                child_kind = _kind_name(child.kind)
                child_path = path + ((child_kind, child.label or ""),)
                if (
                    child_kind == "section"
                    and normalized_label_key(child.label) == target_section_norm
                ):
                    gathered.append(child_path)
                walk(child, child_path, next_chapter)

        walk(ir, (), None)
        candidates = tuple(gathered)

    if target_chapter:
        target_chapter_norm = _norm_num_token(target_chapter)
        candidates = tuple(
            path
            for path in candidates
            if _path_matches_chapter_scope(path, target_chapter_norm)
        )
    if target_part:
        candidates = tuple(
            path for path in candidates if path_matches_part_scope(path, target_part)
        )
    return list(candidates)


def find_unique_part_path(
    ir: IRNode,
    target_part: str,
    *,
    provision_index: ProvisionIndex | None = None,
) -> Path | None:
    """Resolve exactly one Finland part across Roman/Arabic label aliases.

    The core label index deliberately has no jurisdiction-specific Roman-part
    semantics. This frontend-local resolver compares every part candidate with
    ``_norm_num_token`` and succeeds only for one canonical legal path; two
    aliases remain ambiguous instead of acquiring first-match authority.
    """
    candidates = _part_candidate_paths(
        ir,
        target_part,
        provision_index=provision_index,
    )
    unique = _unique_canonical_legal_paths(ir, candidates)
    return unique[0] if len(unique) == 1 else None


def find_unique_part_path_for_write(
    ir: IRNode,
    target_part: str,
    *,
    provision_index: ProvisionIndex | None = None,
) -> Path | None:
    """Resolve one physical part for a mutation parent.

    The read/query resolver may collapse identical hcontainer spellings of one
    canonical legal path. A write cannot make that assumption: raw paths are
    retained and repeated physical occurrences are ambiguous. One raw-exact
    occurrence may still win over normalized aliases, matching the settled
    address-selection rule.
    """
    candidates = tuple(
        sorted(
            _part_candidate_paths(
                ir,
                target_part,
                provision_index=provision_index,
            )
        )
    )
    exact = tuple(
        path
        for path in candidates
        if next(
            (label for kind, label in reversed(path) if kind == "part"),
            None,
        )
        == target_part
    )
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        return None
    return candidates[0] if len(candidates) == 1 else None


def _part_candidate_paths(
    ir: IRNode,
    target_part: str,
    *,
    provision_index: ProvisionIndex | None = None,
) -> list[Path]:
    expected = _norm_num_token(target_part)
    candidates: list[Path] = []
    if provision_index is not None:
        for (kind, _indexed_label), raw_paths in provision_index.items():
            if kind != "part":
                continue
            for raw_path in raw_paths:
                path = _tops._as_path(raw_path)
                part_label = next(
                    (label for step_kind, label in reversed(path) if step_kind == "part"),
                    "",
                )
                if _norm_num_token(part_label) == expected:
                    candidates.append(path)
    else:
        def walk(node: IRNode, path: Path) -> None:
            for child in node.children:
                child_path = path + ((_kind_name(child.kind), child.label or ""),)
                if (
                    _kind_name(child.kind) == "part"
                    and child.label
                    and _norm_num_token(child.label) == expected
                ):
                    candidates.append(child_path)
                walk(child, child_path)

        walk(ir, ())

    return candidates


def chapter_candidate_paths(
    ir: IRNode,
    target_chapter: str,
    *,
    target_part: str | None = None,
    provision_index: ProvisionIndex | None = None,
) -> tuple[Path, ...]:
    """Return the complete physical chapter census for a scoped target.

    Chapters may be empty, so a section census cannot stand in for this one.
    Wrapper spellings are collapsed only when they describe one live subtree;
    repeated physical occurrences remain repeated candidates.
    """
    candidates = _chapter_raw_candidate_paths(
        ir,
        target_chapter,
        target_part=target_part,
        provision_index=provision_index,
    )
    return tuple(sorted(_canonical_occurrence_paths(ir, candidates)))


def chapter_candidate_paths_for_write(
    ir: IRNode,
    target_chapter: str,
    *,
    target_part: str | None = None,
    provision_index: ProvisionIndex | None = None,
) -> tuple[Path, ...]:
    """Return raw chapter occurrences for a mutation parent census."""
    return tuple(
        sorted(
            _chapter_raw_candidate_paths(
                ir,
                target_chapter,
                target_part=target_part,
                provision_index=provision_index,
            )
        )
    )


def _chapter_raw_candidate_paths(
    ir: IRNode,
    target_chapter: str,
    *,
    target_part: str | None = None,
    provision_index: ProvisionIndex | None = None,
) -> list[Path]:
    expected = _norm_num_token(target_chapter).removesuffix("luku")
    candidates: list[Path] = []
    if provision_index is not None:
        for (kind, _indexed_label), raw_paths in provision_index.items():
            if kind != "chapter":
                continue
            for raw_path in raw_paths:
                path = _tops._as_path(raw_path)
                chapter_label = next(
                    (label for kind, label in reversed(path) if kind == "chapter"),
                    "",
                )
                if _norm_num_token(chapter_label).removesuffix("luku") == expected:
                    candidates.append(path)
    else:
        def walk(node: IRNode, path: Path) -> None:
            for child in node.children:
                child_path = path + ((_kind_name(child.kind), child.label or ""),)
                if child.kind is IRNodeKind.CHAPTER and child.label:
                    if _norm_num_token(child.label).removesuffix("luku") == expected:
                        candidates.append(child_path)
                walk(child, child_path)

        walk(ir, ())

    if target_part:
        candidates = [
            path for path in candidates if path_matches_part_scope(path, target_part)
        ]
    return candidates


def find_unique_chapter_path(
    ir: IRNode,
    target_chapter: str,
    *,
    target_part: str | None = None,
    provision_index: ProvisionIndex | None = None,
) -> Path | None:
    """Resolve one chapter parent without traversal-order authority."""
    candidates = chapter_candidate_paths(
        ir,
        target_chapter,
        target_part=target_part,
        provision_index=provision_index,
    )
    exact = tuple(
        path
        for path in candidates
        if next(
            (label for kind, label in reversed(path) if kind == "chapter"),
            None,
        )
        == target_chapter
    )
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        return None
    return candidates[0] if len(candidates) == 1 else None


def find_unique_chapter_path_for_write(
    ir: IRNode,
    target_chapter: str,
    *,
    target_part: str | None = None,
    provision_index: ProvisionIndex | None = None,
) -> Path | None:
    """Resolve one raw chapter occurrence for a mutation parent."""
    candidates = chapter_candidate_paths_for_write(
        ir,
        target_chapter,
        target_part=target_part,
        provision_index=provision_index,
    )
    exact = tuple(
        path
        for path in candidates
        if next(
            (label for kind, label in reversed(path) if kind == "chapter"),
            None,
        )
        == target_chapter
    )
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        return None
    return candidates[0] if len(candidates) == 1 else None


def find_scoped_section_insert_parent_path(
    ir: IRNode,
    *,
    chapter_label: str | None,
    part_label: str | None,
    find_part_path: FindPartPath,
    find_insert_parent_path: FindInsertParentPath,
    missing_part_policy: MissingPartPolicy,
    missing_chapter_in_part_policy: MissingChapterInPartPolicy,
    provision_index: ProvisionIndex | None = None,
) -> Path | None:
    """Resolve the parent path for inserting a section under optional scope.

    Existing FI call sites disagree intentionally on two recovery policies.
    Typed relabel dispatch may fall back when a part scope cannot be found and
    may insert directly under the part if the requested chapter is absent.
    Structure bootstrap paths are stricter: a declared part/chapter scope must
    exist. The policies are explicit here so future resolver adoption does not
    smuggle either behavior through copy-pasted branches.
    """

    if part_label:
        part_path = find_part_path(part_label)
        if part_path is None:
            if missing_part_policy == "not_found":
                return None
        else:
            part_node = _tops.resolve(ir, part_path)
            if part_node is None:
                if missing_part_policy == "not_found":
                    return None
            elif chapter_label:
                chapter_candidates: list[Path] = []
                if provision_index is not None:
                    expected_chapter = _norm_num_token(chapter_label).removesuffix(
                        "luku"
                    )
                    for (kind, _indexed_label), raw_paths in provision_index.items():
                        if kind != "chapter":
                            continue
                        for candidate in raw_paths:
                            chapter_path = _tops._as_path(candidate)
                            candidate_label = next(
                                (
                                    label
                                    for kind, label in reversed(chapter_path)
                                    if kind == "chapter"
                                ),
                                "",
                            )
                            if (
                                _norm_num_token(candidate_label).removesuffix("luku")
                                != expected_chapter
                            ):
                                continue
                            if (
                                len(chapter_path) > len(part_path)
                                and chapter_path[: len(part_path)] == part_path
                            ):
                                chapter_candidates.append(chapter_path)
                else:
                    expected = normalized_label_key(chapter_label)
                    for child in part_node.children:
                        if (
                            child.kind is IRNodeKind.CHAPTER
                            and child.label
                            and normalized_label_key(child.label) == expected
                        ):
                            chapter_candidates.append(
                                _tops._as_path(
                                    part_path
                                    + (("chapter", child.label),)
                                )
                            )
                exact_chapters = tuple(
                    path
                    for path in chapter_candidates
                    if next(
                        (
                            label
                            for kind, label in reversed(path)
                            if kind == "chapter"
                        ),
                        None,
                    )
                    == chapter_label
                )
                if len(exact_chapters) == 1:
                    return exact_chapters[0]
                if len(exact_chapters) > 1:
                    # Two live chapters at one scoped address are ambiguous.
                    # Traversal order is not a legal precedence rule.
                    return None
                if len(chapter_candidates) == 1:
                    return chapter_candidates[0]
                if len(chapter_candidates) > 1:
                    return None
                if missing_chapter_in_part_policy == "not_found":
                    return None
            if part_node is not None:
                return _tops._as_path(part_path)

    return find_insert_parent_path(chapter_label)


def path_matches_part_scope(path: Path, target_part: str | None) -> bool:
    """Return whether a path is inside the requested part scope.

    A declared part scope must bind an actual part step. Roman/Arabic
    equivalence is Finland-local and goes through ``_norm_num_token``.
    """

    if not target_part:
        return True
    parts = [label for kind, label in path if kind == "part" and label]
    if not parts:
        return False
    # The late typed address waist canonicalizes FI/SV structural part labels
    # (for example ``deliv`` → ``4``), while a live source tree may still
    # carry the source-shaped label.  Compare both sides through the same
    # structural-label seam before applying numeric normalization; otherwise
    # an explicit scoped target can miss its source and fall back to an
    # unrelated root duplicate.
    return _norm_num_token(canonical_structural_label("part", parts[-1])) == _norm_num_token(
        canonical_structural_label("part", target_part)
    )


def _nearest_chapter_label(path: Path) -> str | None:
    for kind, label in reversed(path):
        if kind == "chapter":
            return label
    return None


def _path_matches_chapter_scope(path: Path, target_chapter_norm: str) -> bool:
    chapter_label = _nearest_chapter_label(path)
    if chapter_label is None:
        return False
    return _norm_num_token(chapter_label).removesuffix("luku") == target_chapter_norm.removesuffix(
        "luku"
    )


def _canonical_legal_path(path: Path) -> Path:
    return tuple((kind, label) for kind, label in path if kind != "hcontainer")


def _admitted_canonical_legal_path(ir: IRNode, path: Path) -> Path:
    canonical = _canonical_legal_path(path)
    if canonical != path and _tops.resolve(ir, canonical) is None:
        return path
    return canonical


def _canonical_occurrence_paths(ir: IRNode, paths: Iterable[Path]) -> tuple[Path, ...]:
    """Collapse wrapper aliases without erasing repeated legal occurrences.

    The census counts identical raw paths separately because they represent
    distinct live nodes. Different raw paths that canonicalize to the same
    legal path are spellings of one candidate only when their live subtrees are
    structurally identical; when they differ, the canonical address keeps one
    occurrence per raw walk so the resolver reports ambiguity instead of
    silently binding the first spelling. Do not use this census as proof of
    physical node count without the topology owner's node identity.
    """
    raw_counts: dict[Path, int] = {}
    raw_order: list[Path] = []
    for path in paths:
        if path not in raw_counts:
            raw_order.append(path)
            raw_counts[path] = 0
        raw_counts[path] += 1

    canonical_raws: dict[Path, list[Path]] = {}
    canonical_order: list[Path] = []
    for raw_path in raw_order:
        canonical = _admitted_canonical_legal_path(ir, raw_path)
        if canonical not in canonical_raws:
            canonical_order.append(canonical)
            canonical_raws[canonical] = []
        canonical_raws[canonical].append(raw_path)

    out: list[Path] = []
    for canonical in canonical_order:
        raws = canonical_raws[canonical]
        if len(raws) == 1:
            out.extend([canonical] * raw_counts[raws[0]])
            continue
        identities = {_live_subtree_identity(ir, raw) for raw in raws}
        if len(identities) == 1:
            out.extend(
                [canonical] * max(raw_counts[raw] for raw in raws)
            )
            continue
        # Distinct live subtrees at one canonical legal address are distinct
        # legal occurrences. Preserve their multiplicity so the complete-walk
        # rule reports ambiguity rather than silently selecting a spelling.
        for raw in raws:
            out.extend([canonical] * raw_counts[raw])
    return tuple(out)


def _live_subtree_identity(ir: IRNode, path: Path) -> str:
    node = _tops.resolve(ir, path)
    if node is None:
        return f"unresolved:{path!r}"
    return json.dumps(
        node.to_jsonable_dict(),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _unique_canonical_legal_paths(ir: IRNode, paths: Iterable[Path]) -> tuple[Path, ...]:
    return tuple(dict.fromkeys(_canonical_occurrence_paths(ir, paths)))


def section_paths_for_label(
    provision_index: ProvisionIndex,
    section_label: str,
    *,
    target_part: str | None = None,
) -> tuple[Path, ...]:
    """Return indexed same-label section paths, optionally restricted to a part."""

    label_norm = normalized_label_key(section_label)
    return tuple(
        path
        for path in (_tops._as_path(raw_path) for raw_path in (provision_index[("section", label_norm)] if ("section", label_norm) in provision_index else ()))
        if path_matches_part_scope(path, target_part)
    )


def unique_root_or_only_section_path(paths: Iterable[Path]) -> Path | None:
    """Prefer a unique root-level section, otherwise require a unique candidate."""

    candidates = tuple(paths)
    root_matches = tuple(
        path
        for path in candidates
        if not any(kind == "chapter" for kind, _label in path)
    )
    if len(root_matches) == 1:
        return root_matches[0]
    if len(candidates) == 1:
        return candidates[0]
    return None


def unique_same_part_different_chapter_section_path(
    paths: Iterable[Path],
    *,
    target_part: str | None,
    target_chapter: str | None,
) -> Path | None:
    """Select the unique same-part section outside the target chapter, if any."""

    if not target_part or not target_chapter:
        return None
    part_scoped = tuple(
        path
        for path in paths
        if path_matches_part_scope(path, target_part)
        and next((str(label) for kind, label in path if kind == "chapter"), None)
        not in (None, target_chapter)
    )
    if len(part_scoped) == 1:
        return part_scoped[0]
    return None
