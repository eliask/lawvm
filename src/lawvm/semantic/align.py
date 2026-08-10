from __future__ import annotations

import re
from typing import Any

from rapidfuzz.distance import Indel

from lawvm.semantic.model import (
    _FACET_KINDS,
    _WORDING_FACET_KIND,
    AlignedSemanticNode,
    SemanticStructureFacet,
    SemanticStructureNode,
    _facet_map_from_tuple,
    _node_wording_facet,
    semantic_structural_children,
)


def _aligned_semantic_facets_to_dict(
    left: SemanticStructureNode | None,
    right: SemanticStructureNode | None,
) -> dict[str, Any]:
    aligned: dict[str, Any] = {}
    for left_facet, right_facet, match_basis in align_semantic_facets(left, right):
        facet = left_facet if left_facet is not None else right_facet
        if facet is None:
            continue
        item: dict[str, Any] = {"match_basis": match_basis}
        if left_facet is not None:
            item["left"] = left_facet.to_dict()
        if right_facet is not None:
            item["right"] = right_facet.to_dict()
        aligned[facet.kind] = item
    left_wording = _node_wording_facet(left)
    right_wording = _node_wording_facet(right)
    if left_wording is not None or right_wording is not None:
        item = {
            "match_basis": (
                "exact_kind"
                if left_wording is not None and right_wording is not None
                else "left_only"
                if left_wording is not None
                else "right_only"
            )
        }
        if left_wording is not None:
            item["left"] = left_wording.to_dict()
        if right_wording is not None:
            item["right"] = right_wording.to_dict()
        aligned[_WORDING_FACET_KIND] = item
    return aligned


def align_semantic_facets(
    left: SemanticStructureNode | None,
    right: SemanticStructureNode | None,
) -> list[tuple[SemanticStructureFacet | None, SemanticStructureFacet | None, str]]:
    left_facets = _facet_map_from_tuple(left.facets if left is not None else ())
    right_facets = _facet_map_from_tuple(right.facets if right is not None else ())
    aligned: list[tuple[SemanticStructureFacet | None, SemanticStructureFacet | None, str]] = []
    for kind in _FACET_KINDS:
        left_facet = left_facets.get(kind)
        right_facet = right_facets.get(kind)
        if left_facet is not None and right_facet is not None:
            aligned.append((left_facet, right_facet, "exact_kind"))
        elif left_facet is not None:
            aligned.append((left_facet, None, "left_only"))
        elif right_facet is not None:
            aligned.append((None, right_facet, "right_only"))
    return aligned


def _structural_children(
    node: SemanticStructureNode | None,
) -> tuple[SemanticStructureNode, ...]:
    if node is None:
        return ()
    return node.children


_ORDINAL_FALLBACK_BASIS = "ordinal_fallback"
_CONTENT_ANCHOR_BASIS = "content_anchor"
_SEQUENCE_ALIGNMENT_BASIS = "sequence_alignment"
_ORDINAL_ALIGNMENT_KINDS = frozenset({"subsection", "item", "subitem"})
_SEQUENCE_ALIGNMENT_MIN_SIMILARITY = 0.55
_SEQUENCE_ALIGNMENT_MAX_CELLS = 200_000
_ALIGNMENT_WS_RE = re.compile(r"\s+")
_ALIGNMENT_LEADING_ORDINAL_RE = re.compile(r"^\s*\d+(?:\.\d+)*[.)]\s+")


def _is_positional_fallback_label(node: SemanticStructureNode) -> bool:
    """Whether a fallback label has the shape emitted by ordinal projection.

    Comparison-only cross-basis alignment must not treat arbitrary labels on a
    hand-built/test node as positional evidence.  Production fallback labels
    are numeric ordinals (or opaque ``__ord_N__`` markers).
    """

    return node.label.isdigit() or node.label.startswith("__ord_")


def _alignment_text(node: SemanticStructureNode) -> str:
    """Return the local wording witness used by comparison-only alignment.

    This is deliberately a projection witness, not a legal identity.  Child
    structure is aligned separately, so including descendants here would make
    a parent match authorize a child match by accident.
    """

    parts = [node.text]
    parts.extend(facet.text for facet in node.facets)
    text = _ALIGNMENT_WS_RE.sub(" ", " ".join(parts)).strip().casefold()
    # Some official XML projections repeat a printed list ordinal in the
    # wording while replay carries it structurally in the label/NUM node.  It
    # is a comparison-only presentation witness, so remove one leading ordinal
    # before content anchoring.  Replay authority never consumes this value.
    return _ALIGNMENT_LEADING_ORDINAL_RE.sub("", text, count=1)


def _alignment_similarity_text(left_text: str, right_text: str) -> float:
    """Return the bounded wording similarity used by fallback alignment.

    This is comparison evidence only.  The previous implementation used
    :class:`difflib.SequenceMatcher` for every cell in the sibling dynamic
    program.  Large FI list/table projections can contain hundreds of
    fallback siblings, making that quadratic cell loop quadratic *again* in
    each wording length.  ``rapidfuzz`` is already a LawVM dependency and
    computes the same normalized Indel-style similarity in native code; the
    admission threshold and ambiguity handling remain unchanged.
    """

    if not left_text or not right_text:
        return 0.0
    return float(Indel.normalized_similarity(left_text, right_text))


def _alignment_similarity(left: SemanticStructureNode, right: SemanticStructureNode) -> float:
    return _alignment_similarity_text(_alignment_text(left), _alignment_text(right))


def _shares_content_prefix(left: SemanticStructureNode, right: SemanticStructureNode) -> bool:
    """Recognize a small, deterministic wording anchor for short test/source text."""

    left_words = _alignment_text(left).split()
    right_words = _alignment_text(right).split()
    return bool(left_words and right_words and left_words[0] == right_words[0])


def _fallback_content_anchor_pairs(
    left: list[tuple[int, SemanticStructureNode]],
    right: list[tuple[int, SemanticStructureNode]],
) -> list[tuple[tuple[int, SemanticStructureNode], tuple[int, SemanticStructureNode], str]]:
    """Pair unique equal wording anchors before considering ordinal labels.

    Synthetic ordinal labels are positional hints, not intrinsic identity.  A
    unique exact wording anchor is stronger evidence and prevents an inserted
    sibling from shifting every later ordinal into a false pair.
    """

    left_by_text: dict[str, list[tuple[int, SemanticStructureNode]]] = {}
    right_by_text: dict[str, list[tuple[int, SemanticStructureNode]]] = {}
    for entry in left:
        text = _alignment_text(entry[1])
        if text:
            left_by_text.setdefault(text, []).append(entry)
    for entry in right:
        text = _alignment_text(entry[1])
        if text:
            right_by_text.setdefault(text, []).append(entry)
    pairs: list[tuple[tuple[int, SemanticStructureNode], tuple[int, SemanticStructureNode], str]] = []
    for text, left_entries in left_by_text.items():
        right_entries = right_by_text.get(text, [])
        if len(left_entries) == 1 and len(right_entries) == 1:
            pairs.append((left_entries[0], right_entries[0], _CONTENT_ANCHOR_BASIS))
    return pairs


def _sequence_alignment_pairs(
    left: list[tuple[int, SemanticStructureNode]],
    right: list[tuple[int, SemanticStructureNode]],
) -> list[tuple[tuple[int, SemanticStructureNode], tuple[int, SemanticStructureNode], str]]:
    """Return only an unambiguous minimum-edit alignment of fallback siblings.

    The old implementation paired ``left[i]`` with ``right[i]``.  That is an
    ordinal cascade: one inserted/deleted child makes every later pair wrong.
    This bounded dynamic-programming alignment admits a pair only when its
    wording similarity is strong and the optimum is not tied.  If the input is
    too large or the optimum is ambiguous, it returns no speculative pairs; the
    caller then emits ordinary missing-node evidence.
    """

    if not left or not right or len(left) * len(right) > _SEQUENCE_ALIGNMENT_MAX_CELLS:
        return []
    rows = len(left)
    cols = len(right)
    inf = float("inf")
    costs = [[inf] * (cols + 1) for _ in range(rows + 1)]
    costs[rows][cols] = 0.0
    for i in range(rows - 1, -1, -1):
        costs[i][cols] = 1.0 + costs[i + 1][cols]
    for j in range(cols - 1, -1, -1):
        costs[rows][j] = 1.0 + costs[rows][j + 1]
    # Materialize each local witness once.  ``_alignment_text`` carries only
    # comparison prose, never a legal identity or replay authority.
    left_texts = [_alignment_text(node) for _index, node in left]
    right_texts = [_alignment_text(node) for _index, node in right]
    similarities = [
        [
            _alignment_similarity_text(left_texts[i], right_texts[j])
            for j in range(cols)
        ]
        for i in range(rows)
    ]
    for i in range(rows - 1, -1, -1):
        for j in range(cols - 1, -1, -1):
            best = min(
                1.0 + costs[i + 1][j],
                1.0 + costs[i][j + 1],
            )
            similarity = similarities[i][j]
            if similarity >= _SEQUENCE_ALIGNMENT_MIN_SIMILARITY:
                best = min(best, (1.0 - similarity) + costs[i + 1][j + 1])
            costs[i][j] = best

    pairs: list[tuple[tuple[int, SemanticStructureNode], tuple[int, SemanticStructureNode], str]] = []
    i = j = 0
    ambiguous = False
    while i < rows and j < cols:
        candidates: list[tuple[str, float]] = [
            ("left_only", 1.0 + costs[i + 1][j]),
            ("right_only", 1.0 + costs[i][j + 1]),
        ]
        similarity = similarities[i][j]
        if similarity >= _SEQUENCE_ALIGNMENT_MIN_SIMILARITY:
            candidates.append(("pair", (1.0 - similarity) + costs[i + 1][j + 1]))
        best = min(cost for _, cost in candidates)
        best_actions = [action for action, cost in candidates if abs(cost - best) <= 1e-9]
        if len(best_actions) != 1:
            # A tie involving a pair is precisely the unsafe case.  Ties among
            # two skip actions merely mean both units remain unmatched.
            if "pair" in best_actions:
                ambiguous = True
                break
            if best_actions[0] == "left_only":
                i += 1
            else:
                j += 1
            continue
        action = best_actions[0]
        if action == "pair":
            pairs.append((left[i], right[j], _SEQUENCE_ALIGNMENT_BASIS))
            i += 1
            j += 1
        elif action == "left_only":
            i += 1
        else:
            j += 1
    if ambiguous:
        return []
    return pairs


def align_semantic_children(
    left_children: tuple[SemanticStructureNode, ...] | list[SemanticStructureNode],
    right_children: tuple[SemanticStructureNode, ...] | list[SemanticStructureNode],
) -> list[tuple[SemanticStructureNode | None, SemanticStructureNode | None, str]]:
    aligned_indexed: list[
        tuple[int | None, int | None, SemanticStructureNode | None, SemanticStructureNode | None, str]
    ] = []
    left_children = semantic_structural_children(left_children)
    right_children = semantic_structural_children(right_children)
    right_map: dict[str, list[tuple[int, SemanticStructureNode]]] = {}
    for idx, child in enumerate(right_children):
        right_map.setdefault(child.key(idx), []).append((idx, child))
    unmatched_left: list[tuple[int, SemanticStructureNode]] = []
    for idx, child in enumerate(left_children):
        key = child.key(idx)
        bucket = right_map.get(key)
        if not bucket:
            unmatched_left.append((idx, child))
            continue
        # Synthetic ordinal labels are not canonical identity.  Defer a pair
        # when both sides are ordinal fallbacks, or when a cross-basis pair has
        # no local wording witness.  This lets the normal exact-label case
        # retain its established behaviour while preventing an inserted
        # oracle sibling from cascading later explicit replay labels.
        candidate_index = next(
            (
                pos
                for pos, (_right_idx, candidate) in enumerate(bucket)
                if len(bucket) == 1
                and not (
                    child.label_basis == _ORDINAL_FALLBACK_BASIS
                    and candidate.label_basis == _ORDINAL_FALLBACK_BASIS
                )
                and not (
                    _ORDINAL_FALLBACK_BASIS in {child.label_basis, candidate.label_basis}
                    and _alignment_text(child) != _alignment_text(candidate)
                )
            ),
            None,
        )
        if candidate_index is None:
            unmatched_left.append((idx, child))
            continue
        right_idx, match = bucket.pop(candidate_index)
        if child.label and match.label:
            basis = (
                _ORDINAL_FALLBACK_BASIS
                if _ORDINAL_FALLBACK_BASIS in {child.label_basis, match.label_basis}
                else "exact_label"
            )
        else:
            basis = "exact_kind"
        aligned_indexed.append((idx, right_idx, child, match, basis))
        if not bucket:
            right_map.pop(key, None)

    unmatched_right: list[tuple[int, SemanticStructureNode]] = []
    for bucket in right_map.values():
        unmatched_right.extend(bucket)

    # Only the ordinal-fallback lane may use these comparison-only alignment
    # witnesses.  Explicit labels that fail the first pass remain visible as
    # missing nodes; they must not be paired on prose coincidence.
    matched_left_ids: set[int] = set()
    matched_right_ids: set[int] = set()
    for kind in _ORDINAL_ALIGNMENT_KINDS:
        left_kind = [
            entry
            for entry in unmatched_left
            if entry[1].kind == kind
        ]
        right_kind = [
            entry
            for entry in unmatched_right
            if entry[1].kind == kind
        ]
        if not left_kind or not right_kind:
            continue
        # Cross-basis alignment is comparison evidence only.  Admit it when
        # one sibling side is entirely synthetic/ordinal, which is the
        # source/oracle shape that makes numeric labels a positional cascade;
        # do not turn two independently explicit lists into prose matching.
        duplicate_label_lane = any(
            sum(1 for entry in (*left_kind, *right_kind) if entry[1].label == label) > 1
            for label in {entry[1].label for entry in (*left_kind, *right_kind)}
        )
        if not (
            all(entry[1].label_basis == _ORDINAL_FALLBACK_BASIS for entry in left_kind)
            or all(entry[1].label_basis == _ORDINAL_FALLBACK_BASIS for entry in right_kind)
            or duplicate_label_lane
        ):
            continue
        if not (
            all(
                entry[1].label_basis != _ORDINAL_FALLBACK_BASIS
                or _is_positional_fallback_label(entry[1])
                for entry in left_kind
            )
            and all(
                entry[1].label_basis != _ORDINAL_FALLBACK_BASIS
                or _is_positional_fallback_label(entry[1])
                for entry in right_kind
            )
        ):
            continue

        for left_entry, right_entry, basis in _fallback_content_anchor_pairs(
            left_kind, right_kind
        ):
            aligned_indexed.append(
                (left_entry[0], right_entry[0], left_entry[1], right_entry[1], basis)
            )
            matched_left_ids.add(id(left_entry[1]))
            matched_right_ids.add(id(right_entry[1]))

        left_remaining = [entry for entry in left_kind if id(entry[1]) not in matched_left_ids]
        right_remaining = [entry for entry in right_kind if id(entry[1]) not in matched_right_ids]

        # A same-label fallback is retained only when it has a local wording
        # witness.  This preserves ordinary wording edits while refusing a
        # blind ordinal pair after a sibling insertion.  The witness may be
        # cross-basis (explicit replay label vs synthetic oracle label), but
        # only inside the guarded lane above.
        left_by_label: dict[str, list[tuple[int, SemanticStructureNode]]] = {}
        right_by_label: dict[str, list[tuple[int, SemanticStructureNode]]] = {}
        for entry in left_remaining:
            left_by_label.setdefault(entry[1].label, []).append(entry)
        for entry in right_remaining:
            right_by_label.setdefault(entry[1].label, []).append(entry)
        for label in sorted(set(left_by_label) & set(right_by_label)):
            lhs = left_by_label[label]
            rhs = right_by_label[label]
            if len(lhs) != 1 or len(rhs) != 1:
                continue
            left_entry, right_entry = lhs[0], rhs[0]
            if not (
                _alignment_similarity(left_entry[1], right_entry[1]) >= _SEQUENCE_ALIGNMENT_MIN_SIMILARITY
                or _shares_content_prefix(left_entry[1], right_entry[1])
            ):
                continue
            aligned_indexed.append(
                (left_entry[0], right_entry[0], left_entry[1], right_entry[1], _ORDINAL_FALLBACK_BASIS)
            )
            matched_left_ids.add(id(left_entry[1]))
            matched_right_ids.add(id(right_entry[1]))

        left_remaining = [entry for entry in left_remaining if id(entry[1]) not in matched_left_ids]
        right_remaining = [entry for entry in right_remaining if id(entry[1]) not in matched_right_ids]
        for left_entry, right_entry, basis in _sequence_alignment_pairs(
            left_remaining, right_remaining
        ):
            aligned_indexed.append(
                (left_entry[0], right_entry[0], left_entry[1], right_entry[1], basis)
            )
            matched_left_ids.add(id(left_entry[1]))
            matched_right_ids.add(id(right_entry[1]))

    for idx, child in unmatched_left:
        if id(child) not in matched_left_ids:
            aligned_indexed.append((idx, None, child, None, "left_only"))
    for idx, child in unmatched_right:
        if id(child) not in matched_right_ids:
            aligned_indexed.append((None, idx, None, child, "right_only"))

    # Preserve the established left-first ordering while keeping right-only
    # evidence after all left-bearing rows.  The ordering is presentation only;
    # no legal identity is derived from it.
    aligned_indexed.sort(
        key=lambda row: (
            row[0] is None,
            row[0] if row[0] is not None else row[1] if row[1] is not None else 0,
            row[1] if row[1] is not None else -1,
        )
    )
    return [(left, right, basis) for _li, _ri, left, right, basis in aligned_indexed]


def align_semantic_trees(
    left: SemanticStructureNode | None,
    right: SemanticStructureNode | None,
    *,
    match_basis: str | None = None,
) -> AlignedSemanticNode | None:
    if left is None and right is None:
        return None
    if match_basis is not None:
        basis = match_basis
    elif left is None:
        basis = "right_only"
    elif right is None:
        basis = "left_only"
    elif left.kind == right.kind and left.label == right.label:
        if left.label:
            if "ordinal_fallback" in {left.label_basis, right.label_basis}:
                basis = "ordinal_fallback"
            else:
                basis = "exact_label"
        else:
            basis = "exact_kind"
    else:
        basis = "ambiguous"
    left_children = _structural_children(left)
    right_children = _structural_children(right)
    aligned_structural_children = align_semantic_children(left_children, right_children)
    children = tuple(
        child
        for child in (
            align_semantic_trees(left_child, right_child, match_basis=child_basis)
            for left_child, right_child, child_basis in aligned_structural_children
        )
        if child is not None
    )
    return AlignedSemanticNode(left=left, right=right, match_basis=basis, children=children)
