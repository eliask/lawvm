"""Address/tree helper utilities for core timeline operations.

This module owns the low-level address traversal, label sorting, and migrated
root retargeting helpers used by timeline compilation and PIT materialization.
It is extracted from ``timeline.py`` as a low-risk first split step; the
legacy module re-exports these helpers for compatibility.
"""

from __future__ import annotations

import re as _re
from dataclasses import dataclass
from typing import Callable, Iterator, Optional, Tuple

from lawvm.core.ir import IRNode, IRStatute, LegalAddress, ProvisionVersion
from lawvm.core.ir_helpers import _kind_str, irnode_content_hash
from lawvm.core.semantic_types import IRNodeKind
from lawvm.roman import roman_to_arabic

_LETTER_SUFFIX_LABEL_RE = _re.compile(r"^(\d+)([a-z]+)$", _re.IGNORECASE)
STRUCTURAL_RENUMBER_SNAPSHOT_ATTR = "lawvm_structural_renumber_snapshot"


@dataclass(frozen=True, slots=True, order=True)
class LegalAddressSortKey:
    """Named ordering carrier for every identity axis of a legal address.

    The key is intentionally a record rather than an anonymous four-tuple:
    callers use it only for ordering, but the fields are semantic identity
    axes and must not become a positional carrier across the timeline seam.
    ``order=True`` preserves the historical lexicographic tuple ordering.
    """

    path: Tuple[Tuple[str, str], ...]
    ordinals: Tuple[Tuple[int, int], ...]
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


def legal_address_identity_token(address: LegalAddress) -> str:
    """Return a stable string token for an address-bearing event identity.

    The display form remains the legacy token for ordinary addresses so
    existing event IDs stay byte-compatible. Ordinal-bearing addresses add
    their sparse occurrence selectors; otherwise two distinct legal targets
    would share one event ID or de-duplication signature.
    """

    rendered = str(address)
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


def _sort_label_key(label: Optional[str]) -> Tuple[Tuple[int, int, str], ...]:
    """Sort key that orders labels in legal-family order."""
    if not label:
        return ((1, 0, ""),)
    parts = label.split("_")
    result = []
    for p in parts:
        try:
            result.append((0, int(p), ""))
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


def _iter_nodes_with_address(
    node: IRNode,
    current_path: Tuple[Tuple[str, str], ...] = (),
) -> Iterator[Tuple[LegalAddress, IRNode]]:
    """Recursively yield (address, node) for each addressable node in the tree."""
    if node.kind == IRNodeKind.BODY:
        for child in node.children:
            yield from _iter_nodes_with_address(child, current_path)
        return

    if node.label is not None:
        addr_path = current_path + ((_kind_str(node.kind), node.label),)
        address = LegalAddress(path=addr_path)
        yield address, node
        for child in node.children:
            yield from _iter_nodes_with_address(child, addr_path)
    else:
        for child in node.children:
            yield from _iter_nodes_with_address(child, current_path)


def _iter_statute_nodes_with_address(statute: IRStatute) -> Iterator[Tuple[LegalAddress, IRNode]]:
    """Yield addressable nodes from both statute body and top-level schedules."""
    yield from _iter_nodes_with_address(statute.body)
    for supplement in statute.supplements:
        yield from _iter_nodes_with_address(supplement)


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
    return IRNode(
        kind=kind_enum,
        label=label,
        text=node.text,
        attrs=dict(node.attrs),
        children=children,
    )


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
    return ProvisionVersion(
        effective=version.effective,
        enacted=version.enacted,
        expires=version.expires,
        variant_kind=version.variant_kind,
        content=content,
        source=version.source,
        applicability=list(version.applicability),
        content_hash=irnode_content_hash(content),
    )


def _address_prefix_matches(address: LegalAddress, prefix: LegalAddress) -> bool:
    """Return True when ``prefix`` matches the leading path of ``address``."""
    return address.has_prefix(prefix)
