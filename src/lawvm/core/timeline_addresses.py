"""Address/tree helper utilities for core timeline operations.

This module owns the low-level address traversal, label sorting, and migrated
root retargeting helpers used by timeline compilation and PIT materialization.
It is extracted from ``timeline.py`` as a low-risk first split step; the
legacy module re-exports these helpers for compatibility.
"""

import re as _re
from collections.abc import Callable
from dataclasses import replace
from typing import NamedTuple

from lawvm.core.ir import (
    CommittedContributionWriteOrigin,
    IRNode,
    IRStatute,
    LegalAddress,
    ProvisionVersion,
    ProvisionWriteOrigin,
    require_exact_legal_address_projection,
)
from lawvm.core.ir_helpers import _kind_str, irnode_content_hash
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.statute_tree_paths import STATUTE_SUPPLEMENTS_ROOT_LABEL
from lawvm.roman import roman_to_arabic

_LETTER_SUFFIX_LABEL_RE = compile_classifier_regex(r"^(\d+)([a-z]+)$", _re.IGNORECASE, classifier_id="core.timeline_addresses.letter_suffix_label_re", enable_prefilter=False)
STRUCTURAL_RENUMBER_SNAPSHOT_ATTR = "lawvm_structural_renumber_snapshot"


class LegalAddressSortKey(NamedTuple):
    """Named ordering carrier for every identity axis of a legal address.

    The key is intentionally a record rather than an anonymous four-tuple:
    callers use it only for ordering, but the fields are semantic identity
    axes and must not become a positional carrier across the timeline seam.
    """

    path: tuple[tuple[str, str], ...]
    ordinals: tuple[tuple[int, int], ...]
    special: str
    root: str


def legal_address_sort_key(
    address: LegalAddress,
) -> LegalAddressSortKey:
    """Return a deterministic ordering key that preserves address identity.

    ``LegalAddress.__str__`` is a display form and intentionally omits sparse
    ordinal occurrence selectors.  It is therefore unsuitable for ordering
    entries that may merge or otherwise make a semantic decision.  Keep the
    historical path-first order for ordinary addresses, then include every
    identity-bearing axis that the display form may omit.
    """

    return LegalAddressSortKey(
        path=address.path,
        ordinals=address.ordinals,
        special=address.special.value if address.special is not None else "",
        root=address.root or "",
    )


def legal_address_identity_token(
    address: LegalAddress,
    _validate_address: Callable[[LegalAddress], LegalAddress] = (
        require_exact_legal_address_projection
    ),
) -> str:
    """Return the legacy display/event token for an address identity.

    The display form remains the legacy token for ordinary addresses so
    existing event IDs stay byte-compatible. Ordinal-bearing addresses add
    their sparse occurrence selectors; otherwise two distinct legal targets
    would share one event ID or de-duplication signature. Labels may contain
    the ``:`` and ``/`` delimiters, so this token is not injective over exact
    addresses and must not be used as a validation or grouping key. Use the
    checked canonical address projection for decision-bearing comparisons.
    """

    _validate_address(address)
    rendered = "/".join(f"{kind}:{label}" for kind, label in address.path)
    if address.special is not None:
        rendered += f"/{address.special.value}"
    if address.root is not None:
        rendered = f"@{address.root} {rendered}"
    if not address.ordinals:
        return rendered
    ordinal_text = ",".join(
        f"{index}={ordinal}" for index, ordinal in address.ordinals
    )
    return f"{rendered}[ordinals:{ordinal_text}]"


def legal_address_prefix(address: LegalAddress, depth: int) -> LegalAddress:
    """Return an identity-preserving prefix of ``address``.

    Ancestor lookups must retain the ordinal selectors and compartment root
    that belong to the surviving prefix.  Rebuilding a prefix from ``path``
    alone silently turns a duplicate occurrence or supplement target into the
    body/default occurrence.
    """

    if depth < 0 or depth > len(address.path):
        raise ValueError(
            f"address prefix depth {depth} is outside path depth {len(address.path)}"
        )
    return LegalAddress(
        path=address.path[:depth],
        special=address.special if depth == len(address.path) else None,
        ordinals=tuple(
            (index, ordinal)
            for index, ordinal in address.ordinals
            if index < depth
        ),
        root=address.root,
    )


def _sort_label_key(label: str | None) -> tuple[tuple[int, int, str], ...]:
    """Sort key that orders labels in legal-family order."""
    if not label:
        return ((1, 0, ""),)
    parts = label.split("_")
    result = []
    for p in parts:
        try:
            digits = p
            result.append((0, int(digits), ""))
        except ValueError:
            # lawvm-regex: prefilter numeric+letter split of an already-typed structural label for sort ordering; not an IR/raw_text read
            m = _LETTER_SUFFIX_LABEL_RE.match(p)
            if m:
                result.append((0, int(m.group(1)), m.group(2).lower()))
            else:
                roman_val = roman_to_arabic(p)
                if roman_val is not None:
                    result.append((0, roman_val, ""))
                else:
                    result.append((1, 0, p))
    return tuple(result)


def _flatten_labeled_children(
    node_value: IRNode,
    *,
    through_transparent: bool = False,
) -> list[tuple[IRNode, bool]]:
    """Collect the next labelled descendants across transparent carriers."""

    children: list[tuple[IRNode, bool]] = []
    for child in node_value.children:
        if child.label is None:
            children.extend(
                _flatten_labeled_children(child, through_transparent=True)
            )
        else:
            children.append((child, through_transparent))
    return children


def iter_flattened_addressed_descendants(
    node: IRNode,
    parent_address: LegalAddress,
) -> tuple[tuple[LegalAddress, IRNode], ...]:
    """Return labelled descendants with duplicate ``(kind, label)`` ordinals.

    Transparent structural carriers are flattened into the parent address
    depth. Every member of a duplicate family receives a 1-based sparse
    ordinal whether the duplicates are direct siblings, separated by
    transparent carriers, or mixed. Unique labels remain ordinal-free.
    Payload seeding and base statute traversal both consume this owner.
    """

    labelled_children = _flatten_labeled_children(node)
    counts: dict[tuple[str, str], int] = {}
    for child, _is_transparent in labelled_children:
        key = (_kind_str(child.kind), child.label or "")
        if key in counts:
            counts[key] += 1
        else:
            counts[key] = 1
    seen: dict[tuple[str, str], int] = {}
    descendants: list[tuple[LegalAddress, IRNode]] = []
    for child, _is_transparent in labelled_children:
        kind = _kind_str(child.kind)
        label = child.label or ""
        key = (kind, label)
        if key in seen:
            seen[key] += 1
        else:
            seen[key] = 1
        ordinal = seen[key] if counts[key] > 1 else None
        child_address = LegalAddress(
            path=parent_address.path + ((kind, label),),
            ordinals=(
                (*parent_address.ordinals, (len(parent_address.path), ordinal))
                if ordinal is not None
                else parent_address.ordinals
            ),
            root=parent_address.root,
        )
        descendants.append((child_address, child))
        descendants.extend(
            iter_flattened_addressed_descendants(child, child_address)
        )
    return tuple(descendants)


def _iter_nodes_with_address(
    node: IRNode,
    current_path: tuple[tuple[str, str], ...] = (),
    *,
    root: str | None = None,
) -> tuple[tuple[LegalAddress, IRNode], ...]:
    """Recursively return addressable nodes, preserving flattened duplicates.

    Anonymous structural carriers do not appear in the canonical path.  When
    two labelled descendants sit below different anonymous carriers they still
    occupy the same flattened ``(kind, label)`` slot, so an ordinal is required
    to keep either node from being overwritten in timeline/consistency maps.
    Unique labels stay ordinal-free for byte compatibility.
    """
    entries: list[tuple[LegalAddress, IRNode]] = []
    root_address = LegalAddress(path=current_path, root=root)

    def _walk_children(
        node_value: IRNode,
        address: LegalAddress,
    ) -> None:
        for child_address, child in iter_flattened_addressed_descendants(
            node_value,
            address,
        ):
            entries.append((child_address, child))

    def _walk(
        node_value: IRNode,
        address: LegalAddress,
    ) -> None:
        if node_value.kind != IRNodeKind.BODY and node_value.label is not None:
            entries.append((address, node_value))
        _walk_children(node_value, address)

    if node.kind == IRNodeKind.BODY:
        _walk(node, root_address)
        return tuple(entries)

    node_address = (
        LegalAddress(
            path=root_address.path + ((_kind_str(node.kind), node.label),),
            ordinals=root_address.ordinals,
            root=root_address.root,
        )
        if node.label is not None
        else root_address
    )
    _walk(node, node_address)
    return tuple(entries)


def _iter_statute_nodes_with_address(
    statute: IRStatute,
    *,
    preserve_compartment_roots: bool = False,
) -> tuple[tuple[LegalAddress, IRNode], ...]:
    """Return addressable nodes from both statute body and top-level schedules.

    The legacy timeline seed keeps rootless supplement keys for compatibility.
    Evidence/checker consumers may opt into the lossless compartment-root form.
    """
    entries: list[tuple[LegalAddress, IRNode]] = []
    entries.extend(_iter_nodes_with_address(statute.body))
    for supplement in statute.supplements:
        entries.extend(
            _iter_nodes_with_address(
                supplement,
                root=STATUTE_SUPPLEMENTS_ROOT_LABEL if preserve_compartment_roots else None,
            )
        )
    return tuple(entries)


def _canonical_root_num_text(kind: IRNodeKind, label: str) -> str | None:
    """Return a neutral canonical num-child label for migrated root nodes."""
    kind_value = str(kind)
    if kind_value == IRNodeKind.SECTION.value:
        return f"{label} section"
    if kind_value == IRNodeKind.CHAPTER.value:
        return f"{label} chapter"
    if kind_value == IRNodeKind.PART.value:
        return f"{label} part"
    if kind_value == IRNodeKind.ITEM.value:
        return f"{label} item"
    return None


def _retarget_interstitially_spaced_label(
    surface: str,
    source_label: str,
    destination_label: str,
) -> str | None:
    """Replace one typed label prefix while preserving interstitial spacing."""

    if not source_label or len(source_label) != len(destination_label):
        return None
    surface_index = 0
    rewritten: list[str] = []
    for source_char, destination_char in zip(
        source_label,
        destination_label,
        strict=True,
    ):
        while (
            surface_index < len(surface)
            and surface[surface_index].isspace()
        ):
            rewritten.append(surface[surface_index])
            surface_index += 1
        if (
            surface_index >= len(surface)
            or surface[surface_index].casefold() != source_char.casefold()
        ):
            return None
        rewritten.append(destination_char)
        surface_index += 1
    return "".join(rewritten) + surface[surface_index:]


_SUBSECTION_LEADING_MARKER_RE = compile_classifier_regex(
    r"^(?P<lead>\s*)(?P<label>\d+\s*[a-z]?)(?P<separator>[.)])"
    r"(?P<space>\s+)",
    _re.IGNORECASE,
    classifier_id="core.timeline_addresses.subsection_leading_marker_re",
)


def _retarget_subsection_node(node: IRNode, new_label: str) -> IRNode:
    """Relabel a subsection and its directly-owned printed ordinal markers.

    A structural migration carries the subsection identity in the typed label,
    while a serialized body may repeat that identity as a leading ``N.``/``N)``
    marker.  Rewrite only direct intro/content markers that exactly match the
    old label; interior citations and unrelated leading numbers are untouched.
    This shared retargeting primitive is used by both live FI apply and core
    timeline snapshots, so a migration cannot leave two visible ordinals.
    """

    old_label = node.label or ""
    if old_label == new_label:
        return node

    def compact_label(value: str) -> str:
        return _re.sub(r"\s+", "", value).casefold()

    display_label_match = _re.fullmatch(r"(\d+)([a-z])", new_label, _re.IGNORECASE)
    display_label = (
        f"{display_label_match.group(1)} {display_label_match.group(2)}"
        if display_label_match is not None
        else new_label
    )

    def rewrite_marker(text: str) -> str:
        if not text:
            return text
        match = _SUBSECTION_LEADING_MARKER_RE.match(text)
        if match is None or compact_label(match.group("label")) != compact_label(old_label):
            return text
        return (
            f"{match.group('lead')}{display_label}"
            f"{match.group('separator')}{match.group('space')}"
            f"{text[match.end():]}"
        )

    rewritten_text = rewrite_marker(node.text)
    rewritten_children: list[IRNode] = []
    for child in node.children:
        if child.kind in {IRNodeKind.INTRO, IRNodeKind.CONTENT}:
            child_text = rewrite_marker(child.text)
            if child_text != child.text:
                child = IRNode(
                    kind=child.kind,
                    label=child.label,
                    text=child_text,
                    attrs=dict(child.attrs),
                    children=tuple(child.children),
                )
        rewritten_children.append(child)
    return IRNode(
        kind=node.kind,
        label=new_label,
        text=rewritten_text,
        attrs=dict(node.attrs),
        children=tuple(rewritten_children),
    )


def _retarget_root_node(
    node: IRNode,
    address: LegalAddress,
    *,
    root_num_text_fn: Callable[[IRNodeKind, str], str | None] | None = None,
) -> IRNode:
    """Copy a migrated node so its root kind/label matches the destination address."""
    if not address.path:
        return node
    kind, label = address.path[-1]
    kind_enum = IRNodeKind(kind)
    num_text_fn = root_num_text_fn or _canonical_root_num_text
    children = tuple(node.children)
    if children and children[0].kind == IRNodeKind.NUM:
        replacement_num_text = num_text_fn(kind_enum, label)
        existing_num_text = children[0].text or ""
        if root_num_text_fn is None and node.label and existing_num_text.startswith(node.label):
            replacement_num_text = f"{label}{existing_num_text[len(node.label):]}"
        elif root_num_text_fn is None and node.label:
            spaced_retarget = _retarget_interstitially_spaced_label(
                existing_num_text,
                node.label,
                label,
            )
            if spaced_retarget is not None:
                replacement_num_text = spaced_retarget
        if replacement_num_text is not None:
            children = (
                IRNode(
                    kind=children[0].kind,
                    label=children[0].label,
                    text=replacement_num_text,
                    attrs=dict(children[0].attrs),
                    children=tuple(children[0].children),
                ),
                *children[1:],
            )
    retargeted = IRNode(
        kind=kind_enum,
        # Keep the source label until the subsection helper has a typed
        # old→new pair with which to rewrite its directly-owned marker.
        label=node.label if kind_enum is IRNodeKind.SUBSECTION else label,
        text=node.text,
        attrs=dict(node.attrs),
        children=children,
    )
    if kind_enum is IRNodeKind.SUBSECTION:
        return _retarget_subsection_node(retargeted, label)
    return retargeted


def _retarget_version_content(
    version: ProvisionVersion,
    address: LegalAddress,
    *,
    root_num_text_fn: Callable[[IRNodeKind, str], str | None] | None = None,
) -> ProvisionVersion:
    """Copy a selected version so root content matches a migrated address."""
    content = version.content
    if content is not None:
        content = _retarget_root_node(
            content,
            address,
            root_num_text_fn=root_num_text_fn,
        )
    origin = version.replay_origin
    if type(origin) is CommittedContributionWriteOrigin:
        raise TypeError(
            "committed-contribution origins cannot be retargeted by the "
            "operation retarget boundary; refuse rather than erase provenance"
        )
    if origin is not None and type(origin) is not ProvisionWriteOrigin:
        raise TypeError(
            "replay origin must be exactly ProvisionWriteOrigin, "
            "CommittedContributionWriteOrigin, or None"
        )
    # Copy every semantic field, then retarget only content and its origin.
    # Rebuilding the version here used to drop snapshot_ownership, and the
    # default "unresolved" is read as node_only: a complete replacement then
    # keeps older children, and a sparse overlay drops base text it omitted.
    return replace(
        version,
        content=content,
        content_hash=irnode_content_hash(content),
        replay_origin=(
            origin._retarget_for_compilation(address) if origin is not None else None
        ),
    )


def _address_prefix_matches(address: LegalAddress, prefix: LegalAddress) -> bool:
    """Return True when ``prefix`` matches the leading path of ``address``."""
    return address.has_prefix(prefix)
