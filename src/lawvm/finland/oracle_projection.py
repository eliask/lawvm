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
from typing import Any, Callable

from lxml import etree

from lawvm.semantic.model import SemanticStructureFacet, SemanticStructureNode
from lawvm.semantic.projection import semantic_structure_from_oracle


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
