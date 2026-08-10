"""Payload conversion helpers for the UK replay frontend.

Historically this module bridged dict-shaped payloads and the frozen core
``IRNode`` to the UK-local ``UKMutableNode`` workspace (mutable copy-on-write
shadow). The frozen ``IRNode`` migration (mutable_ir Wave N3d) retired that
shadow: these helpers now return frozen ``IRNode`` directly (an identity for
``IRNode`` inputs, a recursive dict→``IRNode`` builder for the legacy
dict-shaped source-payload case). The function names are preserved so existing
call sites continue to read naturally; only the implementation moved to the
frozen boundary.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from lawvm.core.ir import IRNode
from lawvm.core.ir_helpers import irnode_from_dict
from lawvm.uk_legislation.apply_rebuild import uk_ir_node_kind


UK_PAYLOAD_MAPPING_RULE_ID = "uk.payload_ir.mapping_shape"


def _to_mutable_node(node: IRNode | Mapping[str, Any]) -> IRNode:
    """Convert a payload into a frozen ``IRNode`` workspace.

    Pre-Wave-N3d this returned a ``UKMutableNode``; it now returns the frozen
    ``IRNode`` directly. Accepts either an ``IRNode`` (identity) or a dict
    payload shaped as ``{"kind", "label", "text", "attrs", "children"}``.
    """
    if isinstance(node, IRNode):
        return node
    if isinstance(node, Mapping):
        return _irnode_from_dict(node)
    raise TypeError(
        "UK IRNode payload must be a string-key mapping; "
        f"got {type(node).__name__}; rule_id={UK_PAYLOAD_MAPPING_RULE_ID}"
    )


def _irnode_from_dict(data: Mapping[str, Any]) -> IRNode:
    """Build a frozen ``IRNode`` tree, preserving UK kind aliases.

    Core owns the canonical IR JSON shape validation.  This adapter only
    normalizes UK-local ``point``/``article`` kind aliases before delegating;
    it never supplies a missing kind, coerces scalar fields, or silently turns
    malformed children into an empty payload.
    """

    normalized = _normalize_uk_kind_aliases(data)
    return irnode_from_dict(normalized)


def _normalize_uk_kind_aliases(
    data: Mapping[str, Any], *, path: str = "UK IRNode payload"
) -> dict[str, Any]:
    """Normalize UK kind aliases without changing the core payload grammar."""

    if not isinstance(data, Mapping) or any(not isinstance(key, str) for key in data):
        raise TypeError(
            f"{path} must be a string-key mapping; "
            f"rule_id={UK_PAYLOAD_MAPPING_RULE_ID}"
        )
    if "kind" not in data:
        raise ValueError(
            f"{path} missing required field 'kind'; "
            f"rule_id={UK_PAYLOAD_MAPPING_RULE_ID}"
        )
    kind = data["kind"]
    # ``uk_ir_node_kind`` is the single UK alias authority.  It also rejects
    # non-string/non-enum kinds rather than letting a defaulted empty string
    # drift into a generic enum failure.
    canonical_kind = uk_ir_node_kind(kind).value
    normalized = dict(data)
    normalized["kind"] = canonical_kind
    if "children" in data:
        children = data["children"]
        if isinstance(children, (str, bytes, bytearray)) or not isinstance(
            children, (list, tuple)
        ):
            # Leave the precise field-shape diagnostic to the shared core
            # decoder; do not iterate a scalar here.
            return normalized
        normalized["children"] = tuple(
            _normalize_uk_kind_aliases(child, path=f"{path}.children[{index}]")
            for index, child in enumerate(children)
        )
    return normalized
