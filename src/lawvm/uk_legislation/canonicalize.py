from __future__ import annotations

import re
from functools import lru_cache
from typing import Any, NamedTuple, Optional

from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.mutation_boundary import TreePath
from lawvm.core.tree_ops import _NESTING_ORDER
from lawvm.roman import roman_to_arabic

UK_TRANSPARENT_WRAPPER_KINDS = frozenset(
    {
        "p1group",
        "pblock",
        "crossheading",
        "body",
        "content",
    }
)
_UK_SECTIONLIKE_KINDS = frozenset({"p1group", "section", "article", "rule", "regulation"})
_UK_SUBSECTIONLIKE_KINDS = frozenset({"p2", "subsection", "point"})
_UK_PARAGRAPHLIKE_KINDS = frozenset({"p3", "paragraph", "point"})
_UK_ITEMLIKE_KINDS = frozenset({"p4", "item", "point"})
_UK_CHAPTERLIKE_KINDS = frozenset({"pblock", "chapter", "crossheading", "division"})

_UK_SCHEDULE_CONTAINER_KINDS = frozenset({"part", "chapter", "crossheading", "division"})
_UK_SCHEDULE_SECTIONLIKE_KINDS = frozenset({"section", "article", "rule", "regulation"})
_UK_SCHEDULE_DESCENDANT_KINDS = frozenset(
    {"paragraph", "subsection", "subparagraph", "item", "point", "p1", "p2", "p3", "p4"}
)
_UK_BODY_CONTAINER_KINDS = frozenset({"part", "chapter", "crossheading", "division"})
_UK_BODY_SECTIONLIKE_KINDS = frozenset({"section", "article", "rule", "regulation", "p1group", "p1"})
_UK_BODY_DESCENDANT_KINDS = frozenset(
    {"paragraph", "subsection", "subparagraph", "item", "point", "p2", "p3", "p4"}
)


class UKCanonicalNodeMatch(NamedTuple):
    node: Optional[IRNode]
    parent: Optional[IRNode]
    index: Optional[int]


class UKBodyPredecessorParent(NamedTuple):
    parent: Optional[IRNode]
    predecessor_index: Optional[int]
    predecessor_label: Optional[str]


class UKInsertionParentResolution(NamedTuple):
    parent: Optional[IRNode]
    insert_index: Optional[int]


class _UKBodyPredecessorCandidate(NamedTuple):
    sort_key: tuple[tuple[int, object], ...]
    parent: IRNode
    index: int
    label: str


def _clean_num(s: str) -> str:
    return str(s or "").strip().strip("()").replace("\u00a0", " ").lower()


# Structural container kinds that UK legislation numbers with an *ordinal* scheme
# (Roman in the original enrolled text of older Acts, Arabic in the modern
# consolidation). These are the levels where a Roman label and an Arabic label
# denote the SAME provision. Deliberately EXCLUDES: schedules (lettered \u2014
# "Schedule A", "Schedule C" \u2014 where "C" is the letter C, not Roman 100), and all
# leaf levels (paragraph / subsection / subparagraph / item / point) where a label
# like "(iv)" is a genuine distinct printed series, not an alias for "4"
# (mirrors finland/labels.py `leaf_label_identity_key`, which keeps `iv` as `iv`).
_COMPARE_ROMAN_NUMBERED_KINDS = frozenset(
    {"section", "part", "chapter", "article", "rule", "regulation", "subpart"}
)


def _roman_compare_token(token: str) -> Optional[str]:
    """Return the Arabic form of *token* iff it is an UPPERCASE canonical Roman
    numeral (a structural ordinal), else None.

    Upper-case is required because lowercase ``i``/``ii``/``iv`` are leaf
    paragraph labels whose identity must be preserved; ``roman_to_arabic`` is
    case-insensitive, so the case guard is what keeps leaf labels intact.
    """
    core = token[:-1] if token.endswith(".") else token
    if not core or core != core.upper() or core == core.lower():
        return None
    value = roman_to_arabic(core)
    return str(value) if value is not None else None


@lru_cache(maxsize=65536)
def canonicalize_compare_eid(eid: str) -> str:
    """Numeral-scheme-canonicalize a UK eId for oracle COMPARISON only.

    Older enacted Acts number sections/parts in Roman (``section-II``); the modern
    consolidated oracle uses Arabic (``section-2``). A raw string intersection
    then scores these as zero common eIds despite identical provisions. This
    canonicalizes the Roman ordinal of a Roman-numbered structural container kind
    to Arabic so the comparison is numbering-scheme invariant \u2014 per hierarchy
    level (only the token immediately after a kind in
    ``_COMPARE_ROMAN_NUMBERED_KINDS``, only when UPPERCASE), so leaf labels like a
    paragraph ``(iv)`` and lettered schedules (``schedule-C``) are left untouched.

    A cosmetic trailing dot on a label token (the oracle renders ``part-I.`` /
    ``section-14.`` where the enacted text has ``part-I`` / ``section-14``) is a
    number-formatting artifact, not a real difference, so it is stripped per token
    before matching.

    Comparison-layer only: this never changes compiled or materialized eIds, only
    how two eId sets are matched when scoring against the oracle.
    """
    tokens = [t[:-1] if t.endswith(".") else t for t in eid.split("-")]
    out: list[str] = []
    i = 0
    n = len(tokens)
    while i < n:
        out.append(tokens[i])
        if tokens[i] in _COMPARE_ROMAN_NUMBERED_KINDS and i + 1 < n:
            converted = _roman_compare_token(tokens[i + 1])
            if converted is not None:
                out.append(converted)
                i += 2
                continue
        i += 1
    return "-".join(out)


# The UK ``supplements`` compartment root selector. A UK ``LegalAddress`` whose
# ``root`` equals this string lives in the schedules compartment (``IRStatute.
# supplements``), mirroring the SE-bilaga / EU-annex ``root="supplements"``
# convention (FABLE_UNIVERSAL_ALGEBRA §5.3 / §7 delta #6). ``root=None`` (the
# default) names the statute ``body``.
UK_SUPPLEMENTS_ROOT = "supplements"


def uk_is_schedule_address(addr: LegalAddress) -> bool:
    """Return True when *addr* targets the UK schedules (``supplements``) root.

    The schedule-compartment signal is the typed ``root`` selector
    (``root == "supplements"``) — the drift-robust successor to the bespoke
    ``path[0][0] == "schedule"`` leaf-kind sniff (§5.3 / §7 delta #6). The path
    sniff is retained as a fallback so an address that has not yet been stamped
    with ``root`` (e.g. a raw pre-canonicalization construction) still routes to
    the schedule lane — this keeps the migration byte-identical: every address
    that reached the schedule lane before still reaches it now, whether it
    carries ``root="supplements"`` or only the legacy ``("schedule", …)`` first
    path element.
    """

    if addr.root is not None:
        # An explicit compartment selector owns routing.  A legacy path-kind
        # sniff may fill an omitted root, but it must never override an
        # explicit body, annex, or other frontend-local root.
        return addr.root == UK_SUPPLEMENTS_ROOT
    return bool(addr.path) and addr.path[0][0] == "schedule"


def uk_addr_container(addr: LegalAddress) -> str:
    if uk_is_schedule_address(addr):
        return "schedule"
    return "section"


def uk_is_transparent_wrapper_kind(kind: str) -> bool:
    return str(kind or "").lower() in UK_TRANSPARENT_WRAPPER_KINDS


def uk_semantic_path_key(
    parent_path_key: str,
    *,
    kind: str,
    clean_label: str,
) -> str:
    node_key_part = f"{kind}-{clean_label}" if clean_label else kind
    if uk_is_transparent_wrapper_kind(kind):
        return parent_path_key
    return f"{parent_path_key}:{node_key_part}" if parent_path_key else node_key_part


def uk_should_descend_transparently(node: IRNode) -> bool:
    return uk_is_transparent_wrapper_kind(str(node.kind))


def uk_should_bubble_structural_commencement(node: IRNode) -> bool:
    return uk_is_transparent_wrapper_kind(str(node.kind)) or str(node.kind or "") in {
        "part",
        "chapter",
        "schedule",
        "section",
        "article",
        "rule",
        "regulation",
        "subsection",
        "paragraph",
        "subparagraph",
        "item",
        "wrapper",
        "hcontainer",
    }


def uk_schedule_root_candidates(
    schedules: list[IRNode],
    *,
    sched_label: Optional[str],
    remaining_path: TreePath,
    match_kind_label,
) -> list[UKCanonicalNodeMatch]:
    roots: list[UKCanonicalNodeMatch] = []
    if sched_label:
        for i, sch in enumerate(schedules):
            if match_kind_label(sch, "schedule", sched_label):
                roots.append(UKCanonicalNodeMatch(sch, None, i))
                break
        if not roots and len(schedules) == 1:
            sch = schedules[0]
            if not _clean_num(str(sch.label or "")):
                roots.append(UKCanonicalNodeMatch(sch, None, 0))
        return roots

    unlabeled: list[UKCanonicalNodeMatch] = [
        UKCanonicalNodeMatch(sch, None, i)
        for i, sch in enumerate(schedules)
        if not _clean_num(str(sch.label or ""))
    ]
    if len(unlabeled) == 1:
        sch, _, idx = unlabeled[0]
        return [UKCanonicalNodeMatch(sch, None, idx)]
    if remaining_path:
        return [UKCanonicalNodeMatch(sch, None, i) for i, sch in enumerate(schedules)]
    return []


def uk_schedule_ordinal_paragraph_matches(
    curr_cands: list[UKCanonicalNodeMatch],
    *,
    p_kind: Optional[str],
    p_label: Optional[str],
) -> list[UKCanonicalNodeMatch]:
    if p_kind is None or str(p_kind).lower() not in {"paragraph", "p1"} or not p_label:
        return []
    clean = _clean_num(str(p_label))
    if not clean.isdigit():
        return []
    ordinal = int(clean)
    ordinal_matches: list[UKCanonicalNodeMatch] = []
    for curr_node, _, _ in curr_cands:
        if curr_node is None:
            continue
        paragraph_children = [
            UKCanonicalNodeMatch(child, curr_node, i)
            for i, child in enumerate(curr_node.children)
            if str(child.kind) == "p1group" and not _clean_num(str(child.label or ""))
        ]
        if 1 <= ordinal <= len(paragraph_children):
            wrapper, wrapper_parent, wrapper_idx = paragraph_children[ordinal - 1]
            if wrapper is None:
                continue
            wrapper_paragraph_children = [
                UKCanonicalNodeMatch(child, wrapper, i)
                for i, child in enumerate(wrapper.children)
                if str(child.kind) == "paragraph"
            ]
            exact_children = [
                row
                for row in wrapper_paragraph_children
                if row.node is not None and _clean_num(str(row.node.label or "")) == clean
            ]
            if len(wrapper_paragraph_children) == 1 and len(exact_children) == 1:
                ordinal_matches.append(exact_children[0])
            else:
                ordinal_matches.append(UKCanonicalNodeMatch(wrapper, wrapper_parent, wrapper_idx))
    return ordinal_matches


_UK_SCHEDULE_PARTITION_TRANSPARENT_KINDS = frozenset({"part", "crossheading"})


def uk_schedule_partition_transparent_matches(
    curr_cands: list[UKCanonicalNodeMatch],
    *,
    p_kind: Optional[str],
    p_label: Optional[str],
    match_kind_label,
) -> list[UKCanonicalNodeMatch]:
    """Match a schedule ``paragraph`` step through ``Part``/``crossheading`` wrappers.

    UK schedules frequently nest their paragraphs under ``Part`` partitions which
    in turn wrap unlabelled ``crossheading`` nodes (``schedule:N -> Part -> cross-
    heading -> paragraph:M``).  Amendment target addresses name only
    ``schedule:N/paragraph:M`` with no ``part``/``crossheading`` step, so the
    direct-child match fails.

    This helper makes those partition wrappers *structurally transparent* for the
    paragraph step: it descends through ``Part``/``crossheading`` nodes only and
    collects nodes that match ``p_kind``/``p_label`` directly beneath them (or
    directly under the schedule root).  Unlike a fully recursive descent it never
    dives into non-partition nodes (e.g. a nested ``schedule`` or the paragraphs'
    own children), so it cannot pick up a same-labelled paragraph buried in an
    unrelated subtree — keeping the resolution unambiguous and clean.

    The returned matches carry the *real* parent/index of the paragraph (its
    enclosing ``crossheading``/``Part``/schedule), so apply/insert positioning is
    unaffected.  Only paragraph-kind steps are eligible; any other step kind
    returns no matches so the caller falls back to its existing behaviour.
    """
    if p_kind is None or str(p_kind).lower() not in {"paragraph", "p1"} or not p_label:
        return []

    matches: list[UKCanonicalNodeMatch] = []

    def _descend(node: IRNode) -> None:
        for i, child in enumerate(node.children):
            child_kind = str(child.kind or "").lower()
            if match_kind_label(child, p_kind, p_label):
                matches.append(UKCanonicalNodeMatch(child, node, i))
                # Stop once ambiguity is certain; the caller only needs 0/1/≥2.
                if len(matches) >= 2:
                    return
                continue
            if child_kind in _UK_SCHEDULE_PARTITION_TRANSPARENT_KINDS:
                _descend(child)
                if len(matches) >= 2:
                    return

    for curr_node, _, _ in curr_cands:
        if curr_node is None:
            continue
        _descend(curr_node)
        if len(matches) >= 2:
            break
    return matches


def uk_schedule_partition_schedule_entry_matches(
    curr_cands: list[UKCanonicalNodeMatch],
    *,
    p_label: Optional[str],
    match_kind_label,
) -> list[UKCanonicalNodeMatch]:
    """Match a typed Schedule definition entry through transparent partitions.

    The logical Schedule address omits Part/anonymous crossheading wrappers,
    but the enacted IR may place a definition schedule_entry directly below
    one. Descend through those wrappers only and require the source-carried
    definition-term matcher; never fall back to rendered entry text or to an
    arbitrary schedule descendant.
    """

    if not p_label:
        return []
    matches: list[UKCanonicalNodeMatch] = []

    def _descend(node: IRNode) -> None:
        for i, child in enumerate(node.children):
            if match_kind_label(child, "schedule_entry", p_label):
                matches.append(UKCanonicalNodeMatch(child, node, i))
                if len(matches) >= 2:
                    return
                continue
            child_kind = str(child.kind or "").lower()
            if child_kind in _UK_SCHEDULE_PARTITION_TRANSPARENT_KINDS:
                _descend(child)
                if len(matches) >= 2:
                    return

    for curr_node, _, _ in curr_cands:
        if curr_node is None:
            continue
        _descend(curr_node)
        if len(matches) >= 2:
            break
    return matches


def uk_compound_subsection_candidate(
    curr_node: IRNode,
    label: str,
    *,
    match_kind_label,
) -> UKCanonicalNodeMatch:
    clean = _clean_num(label)
    suffix_start = -1
    for idx, ch in enumerate(clean):
        if ch.isalpha():
            suffix_start = idx
            break
    if suffix_start <= 0:
        return UKCanonicalNodeMatch(None, None, None)
    base, suffix = clean[:suffix_start], clean[suffix_start:]
    for i, child in enumerate(curr_node.children):
        if not match_kind_label(child, "subsection", base):
            continue
        for j, grandchild in enumerate(child.children):
            if (
                match_kind_label(grandchild, "paragraph", suffix)
                or match_kind_label(grandchild, "item", suffix)
                or match_kind_label(grandchild, "point", suffix)
            ):
                return UKCanonicalNodeMatch(grandchild, child, j)
    return UKCanonicalNodeMatch(None, None, None)


def uk_recursive_kind_match(
    node: IRNode,
    *,
    kind: str,
    label: str,
    match_kind_label,
) -> UKCanonicalNodeMatch:
    for i, child in enumerate(node.children):
        if match_kind_label(child, kind, label):
            return UKCanonicalNodeMatch(child, node, i)
        if not child.children:
            continue
        res_n, res_p, res_i = uk_recursive_kind_match(
            child,
            kind=kind,
            label=label,
            match_kind_label=match_kind_label,
        )
        if res_n is not None:
            return UKCanonicalNodeMatch(res_n, res_p, res_i)
    return UKCanonicalNodeMatch(None, None, None)


def uk_recursive_kind_match_all(
    node: IRNode,
    *,
    kind: str,
    label: str,
    match_kind_label,
    out: list[UKCanonicalNodeMatch],
    limit: int | None = 2,
) -> None:
    """Collect descendant matches, stopping once *limit* are found.

    Callers only need to distinguish 0 / 1 / ≥2 matches to decide between
    no-recovery / unique-recovery / ambiguous-refuse, so the default *limit*
    of 2 short-circuits as soon as ambiguity is confirmed.  Any caller that
    genuinely needs every match (none currently exists) may pass
    ``limit=None`` to disable the short-circuit.

    Unlike ``uk_recursive_kind_match`` this accumulates into *out* so the
    caller can inspect the final count.
    """
    for i, child in enumerate(node.children):
        if limit is not None and len(out) >= limit:
            return
        if match_kind_label(child, kind, label):
            out.append(UKCanonicalNodeMatch(child, node, i))
            if limit is not None and len(out) >= limit:
                return
            # Keep descending: a matching node can itself have matching
            # descendants under different parents (rare but must be counted).
        if child.children:
            uk_recursive_kind_match_all(
                child,
                kind=kind,
                label=label,
                match_kind_label=match_kind_label,
                out=out,
                limit=limit,
            )


def _roman_suffix_sort_key(text: str) -> Optional[tuple[int, str]]:
    raw = str(text or "").strip().lower()
    if not raw or not re.fullmatch(r"[a-z]+", raw):
        return None
    for split_at in range(len(raw), 0, -1):
        prefix = raw[:split_at]
        suffix = raw[split_at:]
        roman = roman_to_arabic(prefix)
        if roman is not None:
            return (roman, suffix)
    return None


def _effective_insert_label_key(label: Optional[str], *, peers: list[str], label_sort_key) -> tuple[int, Any]:
    raw = str(label or "").strip().lower()
    peer_raw = [str(peer or "").strip().lower() for peer in peers if str(peer or "").strip()]
    peer_alpha = bool(peer_raw) and all(re.fullmatch(r"[a-z]+", peer) for peer in peer_raw)
    peer_roman_scheme = peer_alpha and all(_roman_suffix_sort_key(peer) is not None for peer in peer_raw)
    raw_roman_key = _roman_suffix_sort_key(raw)
    if raw_roman_key is not None and peer_roman_scheme:
        roman, suffix = raw_roman_key
        return (0, ((0, roman), (1, suffix)))

    peer_single = {peer for peer in peer_raw if re.fullmatch(r"[a-z]", peer)}
    peer_has_alpha_suffix = any(len(peer) > 1 and peer[0] in peer_single for peer in peer_raw)
    peer_has_nonroman_alpha = any(
        re.fullmatch(r"[a-z]+", peer)
        and not re.fullmatch(r"[ivxlcdm]+", peer)
        and _roman_suffix_sort_key(peer) is None
        for peer in peer_raw
    )
    raw_is_alpha_suffix = len(raw) > 1 and raw[0] in peer_single
    alphabetic_suffix_scheme = (
        peer_alpha
        and (
            all(re.fullmatch(r"[a-z]", peer) for peer in peer_raw)
            or (peer_has_alpha_suffix and peer_has_nonroman_alpha)
            or (raw_is_alpha_suffix and peer_has_nonroman_alpha)
            or (bool(re.fullmatch(r"[a-z]", raw)) and peer_has_nonroman_alpha)
        )
    )
    if raw and re.fullmatch(r"[a-z]+", raw) and alphabetic_suffix_scheme:
        return (0, ((1, raw),))
    return (1, label_sort_key(label))


def uk_insert_into_children(
    children: list[IRNode],
    node_to_insert: IRNode,
    *,
    label_sort_key,
) -> None:
    if node_to_insert.label:
        insert_kind = str(node_to_insert.kind)
        insert_label = _clean_num(node_to_insert.label or "")
        for i, child in enumerate(children):
            if str(child.kind) != insert_kind:
                continue
            if _clean_num(child.label or "") != insert_label:
                continue
            existing_eid = child.attrs.get("eId")
            if existing_eid and not node_to_insert.attrs.get("eId"):
                new_attrs = dict(node_to_insert.attrs)
                new_attrs["eId"] = existing_eid
                node_to_insert = IRNode(
                    kind=node_to_insert.kind,
                    label=node_to_insert.label,
                    text=node_to_insert.text,
                    attrs=new_attrs,
                    children=node_to_insert.children,
                )
            children[i] = node_to_insert
            return
    if not node_to_insert.label:
        children.append(node_to_insert)
        return
    same_kind = [
        (i, child) for i, child in enumerate(children) if child.kind == node_to_insert.kind and child.label
    ]
    if not same_kind:
        children.append(node_to_insert)
        return

    new_label = node_to_insert.label or ""
    new_is_bare = not re.search(r"\d", new_label)
    if new_is_bare:
        for i, child in same_kind:
            child_label = child.label or ""
            if re.search(r"\d", child_label):
                children.insert(i, node_to_insert)
                return

    same_kind_labels = [child.label or "" for _, child in same_kind]
    new_key = _effective_insert_label_key(node_to_insert.label, peers=same_kind_labels, label_sort_key=label_sort_key)
    for i, child in same_kind:
        if _effective_insert_label_key(child.label, peers=same_kind_labels, label_sort_key=label_sort_key) > new_key:
            children.insert(i, node_to_insert)
            return
    children.insert(same_kind[-1][0] + 1, node_to_insert)


def uk_find_body_predecessor_parent(
    body_root: IRNode,
    node_kind: str,
    node_label: Optional[str],
    *,
    label_sort_key,
) -> UKBodyPredecessorParent:
    if not node_label:
        return UKBodyPredecessorParent(None, None, None)

    want_key = label_sort_key(node_label)
    best: _UKBodyPredecessorCandidate | None = None

    def _walk(parent: IRNode) -> None:
        nonlocal best
        for i, child in enumerate(parent.children):
            child_label = child.label or ""
            if str(child.kind).lower() == str(node_kind or "").lower() and child_label:
                child_key = label_sort_key(child_label)
                if child_key < want_key and (best is None or child_key > best.sort_key):
                    best = _UKBodyPredecessorCandidate(child_key, parent, i, child_label)
            _walk(child)

    _walk(body_root)
    if best is None:
        return UKBodyPredecessorParent(None, None, None)
    return UKBodyPredecessorParent(best.parent, best.index, best.label)


def _uk_parent_allows_child_kind(parent: IRNode, node_kind: str) -> bool:
    """Return True when *node_kind* is a structurally valid child of *parent*."""
    parent_kind_value = str(parent.kind or "").lower()
    allowed = _NESTING_ORDER.get(parent_kind_value)
    if allowed is None:
        return False
    return str(node_kind or "").lower() in {str(k).lower() for k in allowed}


_UK_SECTIONISH_LEAF_KINDS = frozenset({"section", "paragraph"})


def uk_agreeing_neighbor_container_for_section_insert(
    root_node: IRNode,
    section_label: Optional[str],
    *,
    label_sort_key,
) -> Optional[IRNode]:
    """Part/chapter a scope-less section INSERT should nest into, from its neighbours.

    A UK amendment often adds a lettered schedule/body section (``6A``, ``41ZA``)
    whose lowered target parent is the *schedule root* (``schedule:1/section:6A``
    → parent ``schedule:1``) or the *body root*.  When that root natively holds
    only ``part``/``chapter`` containers, planting the new section as a bare
    sibling of the parts produces the ``mixed_hierarchy_child`` structural defect
    (``direct section:6A alongside part:PART VI``): the section belongs *inside*
    the part whose numbered provisions bracket it, never at the root.

    Mirroring the Finnish agreeing-neighbour rule
    (``_agreeing_neighbor_chapter_for_unscoped_section_insert``): find the highest
    numbered live provision ordering *below* the new label and the lowest ordering
    *above* it; when BOTH exist and sit in the *same* top-level part/chapter, the
    gap being filled is interior to that container, so return it as the nesting
    parent.  Straddling neighbours (the new section falls on a part boundary) or a
    missing neighbour on either side (a leading/trailing tail) are genuinely
    ambiguous, so we decline (return ``None``) and leave the existing root
    fallback untouched rather than guess a container across a boundary.
    """
    if not section_label:
        return None
    top_containers = [
        child
        for child in root_node.children
        if str(child.kind or "").lower() in {"part", "chapter"}
    ]
    if not top_containers:
        return None

    target_key = label_sort_key(section_label)
    below_key = None
    below_container: Optional[IRNode] = None
    above_key = None
    above_container: Optional[IRNode] = None

    def _walk(node: IRNode, enclosing: Optional[IRNode]) -> None:
        nonlocal below_key, below_container, above_key, above_container
        for child in node.children:
            child_kind = str(child.kind or "").lower()
            next_enclosing = child if child_kind in {"part", "chapter"} else enclosing
            if (
                child_kind in _UK_SECTIONISH_LEAF_KINDS
                and child.label
                and enclosing is not None
            ):
                child_key = label_sort_key(child.label)
                if child_key < target_key:
                    if below_key is None or child_key > below_key:
                        below_key, below_container = child_key, enclosing
                elif child_key > target_key:
                    if above_key is None or child_key < above_key:
                        above_key, above_container = child_key, enclosing
            _walk(child, next_enclosing)

    _walk(root_node, None)
    if (
        below_container is not None
        and above_container is not None
        and below_container is above_container
    ):
        return below_container
    return None


def uk_resolve_insertion_parent(
    *,
    target: LegalAddress,
    body_root: IRNode,
    node_kind: str,
    node_label: Optional[str],
    preceding_eid: Optional[str],
    following_eid: Optional[str],
    find_node_by_target,
    find_node_and_parent_statute,
    label_sort_key,
) -> UKInsertionParentResolution:
    if preceding_eid:
        _, sib_p, sib_idx = find_node_and_parent_statute(preceding_eid)
        if sib_p and sib_idx is not None and _uk_parent_allows_child_kind(sib_p, node_kind):
            return UKInsertionParentResolution(sib_p, sib_idx + 1)
    if following_eid:
        _, sib_p, sib_idx = find_node_and_parent_statute(following_eid)
        if sib_p and sib_idx is not None and _uk_parent_allows_child_kind(sib_p, node_kind):
            return UKInsertionParentResolution(sib_p, sib_idx)

    parent_addr = target.parent() if len(target.path) > 1 else None
    if parent_addr is not None:
        p_node, _, _ = find_node_by_target(parent_addr)
        if p_node:
            # A schedule/body-descendant section INSERT whose lowered parent
            # resolves to a container that natively holds only parts/chapters
            # (``schedule:1/section:6A`` → parent ``schedule:1``) must not be
            # planted as a bare sibling of those parts — the
            # ``mixed_hierarchy_child`` defect.  Nest it into the enclosing
            # part/chapter when its live numeric neighbours agree on one; decline
            # to the root fallback when they straddle a boundary or are absent.
            if str(node_kind or "").lower() == "section":
                enclosing = uk_agreeing_neighbor_container_for_section_insert(
                    p_node,
                    node_label,
                    label_sort_key=label_sort_key,
                )
                if enclosing is not None:
                    return UKInsertionParentResolution(enclosing, None)
            return UKInsertionParentResolution(p_node, None)

    if uk_addr_container(target) == "schedule":
        schedule_node, _, _ = find_node_by_target(target)
        if schedule_node and str(node_kind or "").lower() in {"part", "chapter", "section"}:
            return UKInsertionParentResolution(schedule_node, None)

    if node_label and len(target.path) == 1 and uk_addr_container(target) != "schedule":
        # A scope-less top-level body section INSERT (``section:4A``) resolves
        # here.  When the body natively holds parts/chapters, prefer nesting the
        # new section into the enclosing part/chapter its numeric neighbours agree
        # on rather than after a loose body-level predecessor (which would leave
        # it hoisted alongside the parts — ``direct section:4A alongside
        # part:PART II``).
        if str(node_kind or "").lower() == "section":
            enclosing = uk_agreeing_neighbor_container_for_section_insert(
                body_root,
                node_label,
                label_sort_key=label_sort_key,
            )
            if enclosing is not None:
                return UKInsertionParentResolution(enclosing, None)
        p_node, p_idx, _ = uk_find_body_predecessor_parent(
            body_root,
            node_kind,
            node_label,
            label_sort_key=label_sort_key,
        )
        if p_node and p_idx is not None:
            return UKInsertionParentResolution(p_node, p_idx + 1)

    return UKInsertionParentResolution(None, None)


def uk_kind_matches(
    *,
    node_kind: str,
    target_kind: str,
    node_label: str = "",
    target_label: str = "",
) -> bool:
    nk = str(node_kind or "").lower()
    tk = str(target_kind or "").lower()
    if nk == tk:
        return True
    if nk in _UK_SECTIONLIKE_KINDS and tk in _UK_SECTIONLIKE_KINDS:
        return True
    if nk == "p1group" and tk in {"paragraph", "p1"}:
        return True
    if nk in _UK_SUBSECTIONLIKE_KINDS and tk in _UK_SUBSECTIONLIKE_KINDS:
        return True
    if nk in _UK_PARAGRAPHLIKE_KINDS and tk in _UK_PARAGRAPHLIKE_KINDS:
        return True
    if (
        nk in {"p3", "paragraph"}
        and tk == "subsection"
        and node_label
        and target_label
    ):
        return True
    if nk in {"item", "point"} and tk == "subparagraph" and node_label and target_label:
        return True
    if nk in _UK_ITEMLIKE_KINDS and tk in _UK_ITEMLIKE_KINDS:
        return True
    if nk == "table" and tk in {"paragraph", "table"}:
        return True
    if nk in _UK_CHAPTERLIKE_KINDS and tk in _UK_CHAPTERLIKE_KINDS:
        return True
    if nk == "recital" and tk == "division":
        return True
    if nk == "division" and tk == "recital":
        return True
    return False


def canonicalize_uk_address(addr: LegalAddress) -> LegalAddress:
    path = tuple(addr.path or ())
    if not path:
        return addr
    is_schedule = uk_addr_container(addr) == "schedule"
    # Stamp the schedules-compartment root selector on rootless schedule
    # addresses so the schedule lane is driven by the typed ``root`` (§5.3 /
    # §7 delta #6), not a path-shape sniff. An explicit root is authoritative;
    # preserve it even when its path is inconsistent so the replay root guard
    # can reject the address rather than silently rerouting it. Body addresses
    # keep ``root=None``. ``root`` participates in equality/hash but never
    # appears in the UK replay *product* (the materialized statute IR) — it is
    # an internal dispatch selector — so this is byte-identical to the
    # pre-migration schedule address for replay output.
    # An explicit root is authoritative.  Only a rootless legacy schedule
    # address receives the supplements stamp; never erase ``body`` or an
    # unknown/foreign root merely because its path begins with ``schedule``.
    target_root = (
        addr.root
        if addr.root is not None
        else UK_SUPPLEMENTS_ROOT
        if is_schedule
        else None
    )
    normalized: list[tuple[str, str]] = []
    if is_schedule:
        schedule_depth = 0
        for idx, (kind, label) in enumerate(path):
            if idx == 0 and kind == "schedule":
                normalized.append((kind, label))
                continue
            if kind in _UK_SCHEDULE_CONTAINER_KINDS:
                normalized.append((kind, label))
                continue
            if kind in _UK_SCHEDULE_SECTIONLIKE_KINDS:
                normalized.append(("section", label))
                continue
            if kind in _UK_SCHEDULE_DESCENDANT_KINDS:
                if schedule_depth == 0:
                    normalized.append(("paragraph", label))
                elif schedule_depth == 1:
                    if kind in {"item", "point"}:
                        normalized.append(("item", label))
                    else:
                        normalized.append(("subparagraph", label))
                else:
                    normalized.append(("item", label))
                schedule_depth += 1
                continue
            normalized.append((kind, label))
    else:
        body_depth = 0
        seen_section = False
        for kind, label in path:
            if kind in _UK_BODY_CONTAINER_KINDS:
                normalized.append((kind, label))
                continue
            if kind in _UK_BODY_SECTIONLIKE_KINDS:
                normalized.append(("section", label))
                seen_section = True
                continue
            if kind in _UK_BODY_DESCENDANT_KINDS:
                if not seen_section:
                    normalized.append(("section", label))
                    seen_section = True
                    continue
                if body_depth == 0:
                    normalized.append(("subsection", label))
                elif body_depth == 1:
                    normalized.append(("paragraph", label))
                elif body_depth == 2:
                    normalized.append(("subparagraph", label))
                else:
                    normalized.append(("item", label))
                body_depth += 1
                continue
            normalized.append((kind, label))

    normalized_path = tuple(normalized)
    if normalized_path == path and addr.root == target_root and not addr.ordinals:
        return addr
    return LegalAddress(
        path=normalized_path,
        special=addr.special,
        ordinals=addr.ordinals,
        root=target_root,
    )
