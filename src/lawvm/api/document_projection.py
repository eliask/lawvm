"""Shared coordinate rules for document read projections.

The source adapter owns label normalization (for example ``3 Kap.`` and
``3 luku`` become the IR label ``3``).  This module owns only the later,
jurisdiction-neutral read-model rule that decides which IR nodes receive an
address and how a child's address prefix is extended.  Tree JSON, flat JSON,
text lookup, and the invariant auditor must use this one rule; otherwise a
projection can silently disagree with the audit that is meant to qualify it.

The raw ``NUM``/heading children remain source/presentation evidence and are
not consulted here.
"""

from __future__ import annotations

from collections.abc import MutableMapping

from lawvm.core.ir import IRNode


# These nodes carry source/presentation material or wrappers, not legal
# coordinates.  Keep this set deliberately small and explicit: adding a kind
# changes the public address universe and therefore needs a projection test.
DOCUMENT_NON_COORDINATE_KINDS: frozenset[str] = frozenset(
    {
        "content",
        "formula",
        "heading",
        "num",
        "intro",
        "wrapUp",
        "preface",
        "preamble",
        "signature",
        "person",
        "ref",
        "i",
        "crossheading",
    }
)


def document_address(
    node: IRNode,
    prefix: str = "",
    *,
    ordinal: int = 1,
) -> str | None:
    """Return the canonical read-model address for one already-parsed node.

    ``IRNode.label`` is assumed to have been normalized by the owning source
    adapter.  This helper intentionally does not strip punctuation, inspect
    raw text, or infer a missing label: such repairs belong to source ingest or
    its typed residuals, not to a late projection.  When a defective source
    repeats a ``(kind, label)`` among one address frame, the caller supplies
    its 1-indexed occurrence ordinal.  The first occurrence keeps the legacy
    address; later occurrences use the same sparse ordinal token as
    :class:`~lawvm.core.ir.LegalAddress` (for example
    ``section:17/subsection:1/paragraph:8[ordinals:2=2]``).
    """

    if ordinal < 1:
        raise ValueError(f"document address ordinal must be >= 1, got {ordinal}")
    kind = str(node.kind)
    if not node.label or kind in DOCUMENT_NON_COORDINATE_KINDS:
        return None
    segment = f"{kind}:{node.label}"
    address = f"{prefix}/{segment}" if prefix else segment
    if ordinal == 1:
        return address
    depth = prefix.count("/") + (1 if prefix else 0)
    return f"{address}[ordinals:{depth}={ordinal}]"


def document_child_prefix(
    node: IRNode,
    prefix: str = "",
    *,
    ordinal: int = 1,
) -> str:
    """Return the prefix inherited by a node's children."""

    return document_address(node, prefix, ordinal=ordinal) or prefix


def document_occurrence_ordinal(
    node: IRNode,
    prefix: str,
    seen: MutableMapping[tuple[str, str, str], int],
) -> int:
    """Return and record this node's ordinal within one document address frame.

    The caller owns the traversal-local ``seen`` map.  Non-coordinate wrappers
    do not consume an ordinal, while wrappers sharing one prefix still share
    the same counter so two sections hidden under separate presentation
    containers cannot silently collide.
    """

    kind = str(node.kind)
    if not node.label or kind in DOCUMENT_NON_COORDINATE_KINDS:
        return 1
    key = (prefix, kind, node.label)
    ordinal = seen.get(key, 0) + 1
    seen[key] = ordinal
    return ordinal


__all__ = [
    "DOCUMENT_NON_COORDINATE_KINDS",
    "document_address",
    "document_child_prefix",
    "document_occurrence_ordinal",
]
