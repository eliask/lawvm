"""Finlex oracle structural projection for semantic comparison.

Finlex's consolidated XML is a publication surface, not the source IR used by
the replay compiler.  In both Finnish and Swedish expressions it can repeat a
transport ``<num>`` while leaving the printed ordinal in paragraph prose.  The
replay compiler already owns the FI structural grammar for this shape.  The
oracle seam therefore recovers only the *comparison representation* from the
typed semantic projection; it does not parse a second source language and it
never creates replay operations or addresses.

This module is deliberately comparison-only.  It works on a detached XML
clone, preserves every source node unless a bounded transport witness proves a
relabelling, and emits a named projection defect for each recovery family.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
import re
from typing import Any
from collections.abc import Callable

from lxml import etree

from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.semantic.model import SemanticStructureFacet, SemanticStructureNode
from lawvm.semantic.projection import semantic_structure_from_oracle
from lawvm.finland.labels import roman_to_arabic


# These are deliberately Finlex-neutral transport recognizers.  They are
# predicates over one already-projected wording/intro facet and have no replay
# authority (§1.11/§1.12).  Quantifiers are bounded by the source element's
# text; no per-provision regex compilation or unbounded dot-star is used.
_SIMPLE_PRINTED_ITEM_RE = re.compile(
    r"^\s*(?P<label>\d+)[.)]\s+(?P<body>.+?)\s*$", re.DOTALL
)
_DOTTED_PRINTED_ITEM_RE = re.compile(
    r"^\s*(?P<parent>\d+)\.(?P<label>\d+)[.)]?\s+(?P<body>.+?)\s*$",
    re.DOTALL,
)
_HEADING_PRINTED_RE = re.compile(
    r"^\s*(?P<outer>\d+)\.(?P<item>\d+)"
    r"(?:\.(?P<leaf>\d+))?\.\s*(?P<body>.*?)\s*$",
    re.DOTALL,
)
_LETTERED_OWNER_INTRO_RE = compile_classifier_regex(
    r"^\s*(?P<label>[a-zäöå])\)\s+(?P<body>\S.*)$",
    re.IGNORECASE | re.DOTALL,
    classifier_id="fi.oracle_projection.lettered_owner_intro_re",
)
_LETTER_LABEL_RE = compile_classifier_regex(
    r"^[a-zäöå]$",
    re.IGNORECASE,
    classifier_id="fi.oracle_projection.letter_label_re",
)
_LEADING_SUBSECTION_ORDINAL_RE = compile_classifier_regex(
    r"^\s*(?P<label>\d+[a-zäöå]?)\.\s+",
    re.IGNORECASE,
    classifier_id="fi.oracle_projection.leading_subsection_ordinal_re",
)


def _wording_text(node: SemanticStructureNode) -> str:
    for facet in node.facets:
        if facet.kind == "wording":
            return facet.text
    return node.text


def _replace_wording_text(
    node: SemanticStructureNode,
    text: str,
    *,
    label: str | None = None,
    label_basis: str | None = None,
) -> SemanticStructureNode:
    facets = tuple(
        replace(facet, text=text) if facet.kind == "wording" else facet
        for facet in node.facets
    )
    return replace(
        node,
        text=text,
        facets=facets,
        label=node.label if label is None else label,
        visible_label=node.visible_label if label is None else label,
        label_basis=node.label_basis if label_basis is None else label_basis,
    )


def _heading_marker(
    node: SemanticStructureNode,
) -> tuple[str, str, str | None, str] | None:
    """Return ``(outer, item, leaf, body)`` for a printed intro heading."""

    for facet in node.facets:
        if facet.kind != "intro":
            continue
        match = _HEADING_PRINTED_RE.match(facet.text)
        if match is None:
            continue
        return (
            match.group("outer"),
            match.group("item"),
            match.group("leaf"),
            match.group("body"),
        )
    return None


def _is_dash_item(node: SemanticStructureNode) -> bool:
    text = _wording_text(node).lstrip()
    return text.startswith(("–", "—", "―", "-"))


def _normalize_item_children(
    node: SemanticStructureNode,
) -> tuple[SemanticStructureNode, set[str]]:
    """Normalize dotted subitems under one printed heading.

    The oracle often carries a paragraph heading such as ``3.2.`` followed by
    subitems whose transport ``<num>`` is the outer paragraph label.  The
    printed ``2.2.``/``2.3.`` prefix is the only admissible evidence for the
    child labels here; a lone duplicate label is never enough.
    """

    marker = _heading_marker(node)
    if marker is None or marker[2] is not None:
        return node, set()
    expected_parent = marker[1]
    changed = False
    children: list[SemanticStructureNode] = []
    for child in node.children:
        if child.kind != "subitem":
            children.append(child)
            continue
        match = _DOTTED_PRINTED_ITEM_RE.match(_wording_text(child))
        if match is None or match.group("parent") != expected_parent:
            children.append(child)
            continue
        children.append(
            _replace_wording_text(
                child,
                match.group("body"),
                label=match.group("label"),
                label_basis="transport_recovery",
            )
        )
        changed = True
    if not changed:
        return node, set()
    return replace(node, children=tuple(children)), {
        "ORACLE_STRUCTURAL_TRANSPORT_NORMALIZED:finlex_dotted_subitem_v1"
    }


def _normalize_repeated_simple_children(
    node: SemanticStructureNode,
) -> tuple[SemanticStructureNode, set[str]]:
    """Recover simple printed item ordinals from repeated transport labels."""

    candidates: list[tuple[int, re.Match[str]]] = []
    for index, child in enumerate(node.children):
        if child.kind != "item":
            continue
        match = _SIMPLE_PRINTED_ITEM_RE.match(_wording_text(child))
        if match is not None:
            candidates.append((index, match))
    if len(candidates) < 2:
        return node, set()

    labels = [node.children[index].label for index, _match in candidates]
    # This rule is specifically for a repeated transport ``<num>``.  Explicit
    # labels are already authoritative in the oracle projection and must not be
    # rewritten merely because their prose happens to start with a number.
    if len(set(labels)) != 1:
        return node, set()
    transport_label = labels[0]
    if transport_label and node.label and transport_label != node.label:
        return node, set()

    rewritten = list(node.children)
    printed_labels: set[str] = set()
    for index, match in candidates:
        label = match.group("label")
        if label in printed_labels:
            # A duplicate printed ordinal is ambiguous; preserve the original
            # node and let the semantic diff expose it.
            return node, set()
        printed_labels.add(label)
        rewritten[index] = _replace_wording_text(
            rewritten[index],
            match.group("body"),
            label=label,
            label_basis="transport_recovery",
        )
    return replace(node, children=tuple(rewritten)), {
        "ORACLE_STRUCTURAL_TRANSPORT_NORMALIZED:finlex_repeated_num_v1"
    }


def _make_heading_node(
    node: SemanticStructureNode,
    *,
    children: tuple[SemanticStructureNode, ...],
    kind: str,
    label: str,
) -> SemanticStructureNode:
    return replace(
        node,
        kind=kind,
        label=label,
        visible_label=label,
        label_basis="transport_recovery",
        text="",
        # Keep the printed heading prefix as comparison text.  FI replay's
        # structural waist carries the same ``N.i.``/``N.i.j.`` witness in its
        # intro facet; only the semantic label is recovered here.
        facets=node.facets,
        children=children,
    )


def _canonicalize_heading_intro(
    node: SemanticStructureNode,
    marker: tuple[str, str, str | None, str],
    children: tuple[SemanticStructureNode, ...],
    *,
    has_nested_heading: bool = False,
) -> SemanticStructureNode:
    """Match FI replay's short heading form for a flat dotted transport run.

    In the publication XML, a paragraph-2/3 heading may be printed as
    ``2.2.``/``3.3.`` while the FI structural waist owns it as paragraph ``2.``
    / ``3.``.  The replay grammar retains the dotted form when a nested
    ``N.i.j.`` heading is present (the ``3.2`` witness), so only the flat run is
    shortened.  This changes comparison text, never source or legal state.
    """

    outer, item, leaf, body = marker
    if leaf is not None or item == "1":
        return node
    if has_nested_heading or any(_heading_marker(child) is not None for child in children):
        return node
    # Require at least one recovered dotted subitem; an empty heading does not
    # prove that the publisher's extra component is transport-only.
    if not children:
        return node
    facets = tuple(
        replace(facet, text=f"{outer}. {body}")
        if facet.kind == "intro"
        else facet
        for facet in node.facets
    )
    return replace(node, facets=facets)


def _normalize_subsection_children(
    node: SemanticStructureNode,
    editorial_slot_resolver: Callable[[SemanticStructureNode], tuple[str, ...]] | None,
) -> tuple[SemanticStructureNode, set[str]]:
    """Rebuild flattened ``N.i.`` runs under a subsection.

    A heading witness starts a group.  Only following children with a matching
    dotted printed prefix are admitted to that group; unrelated children remain
    siblings, so this projection cannot absorb a neighbouring legal unit.
    """

    simple_node, rules = _normalize_repeated_simple_children(node)
    children = list(simple_node.children)
    rewritten: list[SemanticStructureNode] = []
    index = 0
    while index < len(children):
        child = children[index]
        marker = _heading_marker(child)
        if marker is None:
            rewritten.append(child)
            index += 1
            continue

        outer, item, leaf, _body = marker
        if leaf is not None:
            # A three-level heading such as ``3.2.1.`` is transported after
            # its parent item's numbered children.  Its dash-list is the
            # parent's first subitem; attach it only when the typed parent
            # label matches exactly.
            if (
                rewritten
                and rewritten[-1].kind == "item"
                and rewritten[-1].label == item
                and child.children
                and all(_is_dash_item(grandchild) for grandchild in child.children)
            ):
                nested = _make_heading_node(
                    child,
                    children=child.children,
                    kind="subitem",
                    label=leaf,
                )
                parent = rewritten[-1]
                rewritten[-1] = replace(
                    parent,
                    # The oracle flattening places the parent's numbered
                    # children before the nested heading.  FI replay owns the
                    # heading as the first child and keeps those numbered
                    # children beneath it.
                    children=(
                        replace(nested, children=nested.children + parent.children),
                    ),
                )
                rules.add(
                    "ORACLE_STRUCTURAL_TRANSPORT_NORMALIZED:finlex_nested_heading_v1"
                )
                index += 1
                continue
            rewritten.append(child)
            index += 1
            continue

        # A heading-only dash list such as ``6.3.`` belongs to the immediately
        # preceding numbered item when that item's label is one less.  This is
        # a bounded Finlex transport repair, not a general target resolver.
        #
        # A separately transported paragraph can have the same visual shape
        # while remaining a peer: the publisher repeats the enclosing ``<num>``
        # on the paragraphs before and after it, and the following paragraph's
        # printed ordinal proves that the dotted heading is the missing item.
        # Preserve that peer here.  The check uses only the already typed
        # projected sibling labels/intro marker and the owned dash-list shape;
        # it never re-reads XML text or creates replay state.
        following_peer = (
            children[index + 1]
            if index + 1 < len(children)
            and children[index + 1].kind == "item"
            and children[index + 1].label.isdigit()
            and children[index + 1].label == str(int(item) + 1)
            and children[index + 1].label_basis == "transport_recovery"
            else None
        )
        dotted_peer = (
            child.label in {"", item}
            and child.label_basis in {"explicit", "ordinal_fallback"}
            and node.label == outer
            and following_peer is not None
        )
        if dotted_peer:
            rewritten.append(
                _make_heading_node(
                    child,
                    children=child.children,
                    kind="item",
                    label=item,
                )
            )
            rules.add(
                "ORACLE_STRUCTURAL_TRANSPORT_NORMALIZED:finlex_dotted_peer_v1"
            )
            index += 1
            continue
        if (
            rewritten
            and rewritten[-1].kind == "item"
            and child.children
            and all(_is_dash_item(grandchild) for grandchild in child.children)
            and rewritten[-1].label.isdigit()
            and int(item) == int(rewritten[-1].label) + 1
        ):
            parent = rewritten[-1]
            intro_facets = tuple(
                facet for facet in child.facets
            )
            rewritten[-1] = replace(
                parent,
                facets=intro_facets + parent.facets,
                children=parent.children + child.children,
            )
            rules.add(
                "ORACLE_STRUCTURAL_TRANSPORT_NORMALIZED:finlex_heading_continuation_v1"
            )
            index += 1
            continue

        # A two-level heading starts an item group.  Keep its own already
        # normalized children, then consume only dotted children whose first
        # printed component equals the heading item.
        grouped_children = list(child.children)
        detached: list[SemanticStructureNode] = []
        scan = index + 1
        while scan < len(children) and _heading_marker(children[scan]) is None:
            candidate = children[scan]
            editorial_labels = (
                editorial_slot_resolver(candidate)
                if editorial_slot_resolver is not None
                else ()
            )
            if editorial_labels:
                for editorial_label in editorial_labels:
                    grouped_children.append(
                        replace(
                            candidate,
                            kind="subitem",
                            label=editorial_label,
                            visible_label=editorial_label,
                            label_basis="editorial_repeal_notice",
                        )
                    )
                rules.add(
                    "ORACLE_STRUCTURAL_TRANSPORT_NORMALIZED:finlex_editorial_slot_v1"
                )
                scan += 1
                continue
            if candidate.kind == "item":
                match = _DOTTED_PRINTED_ITEM_RE.match(_wording_text(candidate))
                if match is not None and match.group("parent") == item:
                    grouped_children.append(
                        replace(
                            _replace_wording_text(
                                candidate,
                                match.group("body"),
                                label=match.group("label"),
                                label_basis="transport_recovery",
                            ),
                            kind="subitem",
                        )
                    )
                    rules.add(
                        "ORACLE_STRUCTURAL_TRANSPORT_NORMALIZED:finlex_dotted_group_v1"
                    )
                    scan += 1
                    continue
            detached.append(candidate)
            scan += 1
        next_marker = (
            _heading_marker(children[scan]) if scan < len(children) else None
        )
        heading_node = _make_heading_node(
            child,
            children=tuple(grouped_children),
            kind="item",
            label=item,
        )
        heading_node = _canonicalize_heading_intro(
            heading_node,
            marker,
            tuple(grouped_children),
            has_nested_heading=(
                next_marker is not None
                and next_marker[2] is not None
                and next_marker[0] == outer
                and next_marker[1] == item
            ),
        )
        rewritten.append(
            heading_node
        )
        # Preserve non-matching siblings in source order after the recovered
        # group.  They are not silently absorbed by a broad range heuristic.
        rewritten.extend(detached)
        index = scan

    if rewritten == list(node.children) and not rules:
        return node, set()
    return replace(simple_node, children=tuple(rewritten)), rules


def _lettered_owner_marker(node: SemanticStructureNode) -> tuple[str, str] | None:
    """Return a typed lettered-item owner and its intro body.

    Finlex's Swedish publication occasionally emits ``b)``/``d)`` as an
    intro marker on an ordinal-fallback item (or emits the body as a wording
    facet on an explicitly lettered item), then leaves the Roman children as
    direct item peers.  The marker and the typed label family are the source
    witness for this comparison projection; no raw XML is scanned here.
    """

    if node.kind != "item":
        return None
    if _LETTER_LABEL_RE.fullmatch(node.label or ""):
        body = _wording_text(node).strip()
        if body:
            return node.label.lower(), body
        for facet in node.facets:
            if facet.kind != "intro":
                continue
            body = facet.text.strip()
            if body:
                return node.label.lower(), body
        return None
    wording_match = _LETTERED_OWNER_INTRO_RE.fullmatch(_wording_text(node).strip())
    if wording_match is not None:
        return (
            wording_match.group("label").lower(),
            wording_match.group("body").strip(),
        )
    for facet in node.facets:
        if facet.kind != "intro":
            continue
        match = _LETTERED_OWNER_INTRO_RE.fullmatch(facet.text)
        if match is not None:
            return match.group("label").lower(), match.group("body").strip()
    return None


def _lettered_owner_body(node: SemanticStructureNode, body: str) -> SemanticStructureNode:
    """Move a lettered owner body into the typed intro facet."""

    facets: list[SemanticStructureFacet] = []
    intro_written = False
    for facet in node.facets:
        if facet.kind == "wording":
            continue
        if facet.kind == "intro":
            facets.append(replace(facet, text=body))
            intro_written = True
        else:
            facets.append(facet)
    if not intro_written:
        facets.insert(0, SemanticStructureFacet(kind="intro", text=body))
    return replace(node, text="", facets=tuple(facets))


def _normalize_lettered_subitem_peers(
    node: SemanticStructureNode,
) -> tuple[SemanticStructureNode, set[str]]:
    """Nest a proven Roman tail under its printed lettered owner.

    The rule is deliberately narrow: an owner must be a typed ``item`` with
    either a single-letter label or an intro whose printed marker is a single
    letter; its existing children (if any) must be a contiguous Roman run;
    following direct items must continue that run and carry their own text.
    This covers the bilingual 1992/1256 ``b)``/``d)`` shape without absorbing
    an unrelated sibling or changing replay state.
    """

    if node.kind != "subsection":
        return node, set()
    children = list(node.children)
    rewritten: list[SemanticStructureNode] = []
    rules: set[str] = set()
    index = 0
    while index < len(children):
        owner = children[index]
        marker = _lettered_owner_marker(owner)
        if marker is None:
            rewritten.append(owner)
            index += 1
            continue
        owner_label, owner_body = marker
        existing = list(owner.children)
        if existing and any(
            child.kind != "subitem"
            or roman_to_arabic(child.label) is None
            for child in existing
        ):
            rewritten.append(owner)
            index += 1
            continue
        existing_values = [roman_to_arabic(child.label) for child in existing]
        if any(value is None for value in existing_values):
            rewritten.append(owner)
            index += 1
            continue
        existing_numbers = [value for value in existing_values if value is not None]
        if existing_numbers and existing_numbers != list(
            range(existing_numbers[0], existing_numbers[0] + len(existing_numbers))
        ):
            rewritten.append(owner)
            index += 1
            continue
        expected = (existing_numbers[-1] + 1) if existing_numbers else 1
        tail: list[SemanticStructureNode] = []
        scan = index + 1
        while scan < len(children):
            candidate = children[scan]
            candidate_value = roman_to_arabic(candidate.label)
            if (
                candidate.kind != "item"
                or candidate_value != expected
                or candidate.children
                or not _wording_text(candidate).strip()
            ):
                break
            tail.append(replace(candidate, kind="subitem"))
            expected += 1
            scan += 1
        # A fresh owner needs two direct Roman peers to prove a list; an owner
        # with an existing contiguous run needs at least one continuation.
        if (not existing and len(tail) < 2) or (existing and not tail):
            rewritten.append(owner)
            index += 1
            continue
        normalized_owner = _lettered_owner_body(owner, owner_body)
        normalized_owner = replace(
            normalized_owner,
            label=owner_label,
            visible_label=owner_label,
            label_basis=(
                "transport_recovery"
                if owner_label != owner.label
                else normalized_owner.label_basis
            ),
            children=tuple(existing + tail),
        )
        rewritten.append(normalized_owner)
        rules.add("ORACLE_STRUCTURAL_TRANSPORT_NORMALIZED:finlex_lettered_subitem_peer_v1")
        index = scan
    if rewritten == children and not rules:
        return node, set()
    return replace(node, children=tuple(rewritten)), rules


def _leading_printed_subsection_ordinal(node: SemanticStructureNode) -> str | None:
    """Return the printed ordinal carried by a subsection's wording facet."""

    match = _LEADING_SUBSECTION_ORDINAL_RE.match(_wording_text(node))
    return None if match is None else match.group("label")


def _is_lettered_subsection_transport_slot(node: SemanticStructureNode) -> bool:
    """Recognize a shell carrying only a detached ``a)``…``z)`` item run."""

    if node.kind != "subsection" or node.text.strip() or any(
        facet.text.strip() for facet in node.facets
    ):
        return False
    labels = [child.label.casefold() for child in node.children]
    if len(labels) < 2 or any(_LETTER_LABEL_RE.fullmatch(label) is None for label in labels):
        return False
    return labels == [chr(ord("a") + index) for index in range(len(labels))]


def _normalize_sibling_lettered_subsection_transport(
    node: SemanticStructureNode,
) -> tuple[SemanticStructureNode, set[str]]:
    """Fold a proved detached lettered run into its printed owner subsection.

    A historical Finlex Swedish export can serialize ``3.``'s lead-in in one
    subsection, its ``a)``–``d)`` body in the next empty subsection shell, and
    the printed ``4.`` body in a third shell.  The adjacent printed ordinals
    prove the middle shell is transport, not a new legal subsection.  This is
    a comparison-only projection and never alters the cached XML or replay IR.
    """

    if node.kind != "section":
        return node, set()
    children = list(node.children)
    rewritten = list(children)
    rules: set[str] = set()
    index = 0
    while index + 2 < len(rewritten):
        owner = rewritten[index]
        transport = rewritten[index + 1]
        successor = rewritten[index + 2]
        if (
            owner.kind != "subsection"
            or transport.kind != "subsection"
            or successor.kind != "subsection"
            or owner.children
            or not _is_lettered_subsection_transport_slot(transport)
        ):
            index += 1
            continue
        owner_printed = _leading_printed_subsection_ordinal(owner)
        successor_printed = _leading_printed_subsection_ordinal(successor)
        if (
            owner_printed != owner.label
            or successor_printed != transport.label
            or not owner.label.isdigit()
            or not transport.label.isdigit()
            or not successor.label.isdigit()
            or int(transport.label) != int(owner.label) + 1
            or int(successor.label) != int(transport.label) + 1
        ):
            index += 1
            continue
        folded_owner = replace(owner, children=tuple(transport.children))
        folded_successor = replace(
            successor,
            label=successor_printed,
            visible_label=successor_printed,
            label_basis="transport_recovery",
        )
        rewritten[index] = folded_owner
        rewritten[index + 1] = folded_successor
        del rewritten[index + 2]
        rules.add(
            "ORACLE_STRUCTURAL_TRANSPORT_NORMALIZED:"
            "finlex_sibling_lettered_subsection_v1"
        )
        index += 1
    if rewritten == children and not rules:
        return node, set()
    return replace(node, children=tuple(rewritten)), rules


def _normalize_transport_node(
    node: SemanticStructureNode,
    editorial_slot_resolver: Callable[[SemanticStructureNode], tuple[str, ...]] | None,
) -> tuple[SemanticStructureNode, set[str]]:
    rules: set[str] = set()
    children: list[SemanticStructureNode] = []
    for child in node.children:
        normalized_child, child_rules = _normalize_transport_node(
            child, editorial_slot_resolver
        )
        children.append(normalized_child)
        rules.update(child_rules)
    current = replace(node, children=tuple(children)) if children != list(node.children) else node

    current, item_rules = _normalize_item_children(current)
    rules.update(item_rules)
    if current.kind == "subsection":
        current, subsection_rules = _normalize_subsection_children(
            current, editorial_slot_resolver
        )
        rules.update(subsection_rules)
        current, lettered_rules = _normalize_lettered_subitem_peers(current)
        rules.update(lettered_rules)
    return current, rules


def project_finlex_oracle_structure(
    node: Any,
    filtered_children: tuple[Any, ...],
    *,
    editorial_slot_resolver: Callable[[SemanticStructureNode], tuple[str, ...]] | None = None,
) -> SemanticStructureNode | None:
    """Project one detached Finlex oracle node through the FI structural waist.

    ``filtered_children`` is supplied by the shared oracle projector after
    jurisdiction-owned inline repeal stubs have been removed.  Both the root
    and children are cloned before parsing; the cached oracle element is never
    reparented or otherwise mutated.
    """

    if not isinstance(node, etree._Element):
        return None

    clone = deepcopy(node)
    # Rebuild the clone's child list from the already-filtered source children.
    # Appending the originals would reparent them, so each child is copied too.
    for child in list(clone):
        clone.remove(child)
    for child in filtered_children:
        if isinstance(child, etree._Element):
            clone.append(deepcopy(child))

    # The oracle is already a typed XML projection.  Reusing the source IR
    # normalizer here would apply source-tree ownership rules (including safe
    # duplicate dropping) to a publication tree and could erase siblings.  The
    # shared semantic projector retains those nodes; the bounded transport pass
    # below only changes comparison labels with a printed-prefix witness.
    projected = semantic_structure_from_oracle(
        clone,
        jurisdiction="sv",
        _use_registered_structural_projector=False,
    )
    if projected is None:
        return None

    projected, transport_rules = _normalize_transport_node(
        projected, editorial_slot_resolver
    )
    projected, sibling_rules = _normalize_sibling_lettered_subsection_transport(projected)
    transport_rules.update(sibling_rules)
    projected, editorial_restored = _restore_swedish_editorial_tail_slots(projected)

    # ``SemanticStructureNode.defects`` is the existing typed evidence carrier
    # for projection observations.  No token grants replay authority or changes
    # legal state.
    defects = list(projected.defects)
    for token in sorted(transport_rules):
        if token not in defects:
            defects.append(token)
    if editorial_restored:
        defects.append("ORACLE_EDITORIAL_SLOT_RESTORED:sv_tail_wrapup_v1")
    if not defects:
        return projected
    return replace(projected, defects=tuple(defects))


def _restore_swedish_editorial_tail_slots(
    node: SemanticStructureNode,
) -> tuple[SemanticStructureNode, bool]:
    """Undo FI tail-prose absorption for a typed Swedish oracle placeholder.

    The FI source normalizer correctly absorbs an unnumbered Finnish tail
    paragraph.  Swedish consolidated XML also uses an unnumbered paragraph for
    an editorial repeal slot, however, and the Swedish oracle recognizer owns
    that distinction.  When the recognizer proves the wrap-up text is such a
    slot, move it back to a comparison-only editorial item.  An existing label
    collision is left untouched and remains visible as a residual.
    """

    # Import lazily: the structural projector is registered by the FI module,
    # while this Swedish presentation recognizer is an optional frontend seam.
    from lawvm.sweden.inline_repeal_stub import (
        extract_swedish_repeal_target_range,
        is_swedish_editorial_repeal_text,
    )

    changed = False
    restored = False
    rewritten_children: list[SemanticStructureNode] = []
    existing_labels = {child.label for child in node.children if child.label}
    for original_child in node.children:
        child, child_restored = _restore_swedish_editorial_tail_slots(original_child)
        if child != original_child:
            changed = True
        if child_restored:
            restored = True

        tail_facets = tuple(
            facet
            for facet in child.facets
            if facet.kind == "wrapUp"
            and is_swedish_editorial_repeal_text(facet.text, child.kind)
        )
        if not tail_facets or child.kind != "item":
            rewritten_children.append(child)
            continue

        valid_slots: list[tuple[SemanticStructureFacet, str]] = []
        collision = False
        for facet in tail_facets:
            target_range = extract_swedish_repeal_target_range(facet.text)
            if not target_range:
                # The detector should make this unreachable, but preserving the
                # absorbed facet is safer than manufacturing an address.
                collision = True
                continue
            label = str(target_range[0])
            if label in existing_labels:
                # A duplicate label is not a licence to overwrite a live item.
                # Put the facet back and let the normal semantic diff expose it.
                collision = True
                continue
            valid_slots.append((facet, label))

        if collision or len(valid_slots) != len(tail_facets):
            rewritten_children.append(child)
            continue

        retained_facets = tuple(facet for facet in child.facets if facet not in tail_facets)
        rewritten_children.append(replace(child, facets=retained_facets))
        changed = True
        for facet, label in valid_slots:
            editorial = SemanticStructureNode(
                kind="item",
                label=label,
                visible_label=label,
                label_basis="editorial_repeal_notice",
                text=facet.text,
                facets=(SemanticStructureFacet(kind="wording", text=facet.text),),
            )
            rewritten_children.append(editorial)
            existing_labels.add(label)
            restored = True

    if not changed and not restored:
        return node, False
    if changed:
        node = replace(node, children=tuple(rewritten_children))
    return node, restored


__all__ = ["project_finlex_oracle_structure"]
