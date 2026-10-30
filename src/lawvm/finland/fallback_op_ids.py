"""Finland-local operation identity.

This module owns both deterministic IDs for admitted fallback operations and
the already-public ``lawvm.fi.legal_operation_intrinsic_id.v1`` evidence
algorithm.  Intrinsic v1 is not replay authority or a corpus-wide canonical
join key: it has no explicit source-artifact digest.
"""

import hashlib
import json
from dataclasses import replace as dc_replace

from lawvm.core.ir import LegalAddress, LegalOperation, TextOccurrenceSelection
from lawvm.core.semantic_types import StructuralAction
from lawvm.finland.ops import AmendmentOp

FI_INTRINSIC_OPERATION_ID_SCHEMA_V1 = (
    "lawvm.fi.legal_operation_intrinsic_id.v1"
)

def _address_identity(address: LegalAddress | None) -> object:
    if address is None:
        return None
    return {
        "path": address.path,
        "special": str(address.special) if address.special is not None else "",
        "ordinals": address.ordinals,
        "root": address.root,
    }


def intrinsic_operation_id_v1(
    lo: LegalOperation | None,
    *,
    source_statute: str,
) -> str:
    """Return FI's v1 source-local semantic op identity, or empty if unprovable."""
    if lo is None or lo.parse_witness is None:
        return ""
    witness = lo.parse_witness
    if witness.source_span is None:
        return ""
    resolution = witness.resolution
    text_patch = lo.text_patch
    text_patch_identity: dict[str, object] | None = None
    if text_patch is not None:
        # Same compatibility rule as operation identity: omit selection when
        # it is absent, and do not map the legacy integer onto a kind.
        selection = text_patch.selector.selection
        if selection is not None and type(selection) is not TextOccurrenceSelection:
            raise TypeError(
                "TextSelector.selection must be exactly TextOccurrenceSelection or None"
            )
        text_patch_identity = {
            "kind": text_patch.kind.value,
            "match_text": text_patch.selector.match_text,
            "occurrence": text_patch.selector.occurrence,
            "end_occurrence": text_patch.selector.end_occurrence,
            "end_match_text": text_patch.selector.end_match_text,
            "occurrence_mode": text_patch.selector.occurrence_mode,
            "replacement": text_patch.replacement,
        }
        if selection is not None:
            text_patch_identity["selection"] = selection.value
    identity_payload = {
        "schema": FI_INTRINSIC_OPERATION_ID_SCHEMA_V1,
        "source_statute": source_statute,
        "parse_witness": {
            "rule_id": witness.rule_id,
            "source_span": witness.source_span,
            "resolution": None
            if resolution is None
            else {
                "resolver_rule_id": resolution.resolver_rule_id,
                "antecedent_span": resolution.antecedent_span,
                "context": (
                    dict(resolution.context)
                    if resolution.context is not None
                    else None
                ),
            },
        },
        "action": lo.action.value,
        "target": _address_identity(lo.target),
        "anchor": _address_identity(lo.anchor),
        "destination": _address_identity(lo.destination),
        "move_destination": _address_identity(lo.move_destination),
        "payload": (
            lo.payload.to_jsonable_dict() if lo.payload is not None else None
        ),
        "text_patch": text_patch_identity,
        "applicability": tuple(
            {
                "dimension": predicate.dimension,
                "includes": tuple(sorted(predicate.includes)),
            }
            for predicate in lo.applicability
        ),
        "group_id": lo.group_id or "",
        "raw_text": lo.raw_text,
    }
    digest = hashlib.sha256(
        json.dumps(
            identity_payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    return f"fi-op:v1:sha256:{digest}"


def mint_fallback_op_id(scope_id: str, op: AmendmentOp, *, prefix: str = "fi") -> str:
    """Mint a deterministic fallback-op id from a scope id and op shape.

    The target selector is part of operation identity.  In particular, two
    item insertions under one subsection can have the same action, section and
    moment while still being distinct legal effects (``7 a`` versus ``9 a``).
    The former signature omitted the descendant columns and therefore minted
    one id for both operations, collapsing terminal-account rows and making
    timeline export report a duplicate amendment operation.  Keep the
    identity at this FI fallback seam and include every target-column
    discriminator, rather than asking a later replay/projection phase to
    recover the distinction from rendered text.
    """
    selector = op.target_selector
    target_part: str | None = None
    target_chapter: str | None = None
    for segment in selector.scope.path:
        if segment.kind == "part":
            target_part = segment.label
        elif segment.kind == "chapter":
            target_chapter = segment.label

    target_unit_kind: str | None = None
    target_section = ""
    target_paragraph: int | None = None
    target_item: str | None = None
    target_subitem: str | None = None
    for segment in selector.relative_path:
        if segment.kind in {"section", "chapter", "part"}:
            target_unit_kind = segment.kind
            target_section = segment.label
        elif segment.kind == "subsection":
            target_paragraph = int(segment.label)
        elif segment.kind == "item":
            target_item = segment.label
        elif segment.kind == "subitem":
            target_subitem = segment.label

    signature = "|".join(
        [
            scope_id,
            op.op_type,
            target_unit_kind or "",
            target_section,
            str(target_paragraph)
            if target_paragraph is not None
            else "",
            target_chapter or "",
            selector.special_raw or "",
            target_part or "",
            target_item or "",
            target_subitem or "",
        ]
    )
    digest = hashlib.sha1(signature.encode("utf-8")).hexdigest()[:12]
    return f"{prefix}:{scope_id}:{digest}"


def mint_addressed_recovery_op_id(
    *,
    scope_id: str,
    action: StructuralAction,
    target: LegalAddress,
    construction: str,
) -> str:
    """Mint a stable recovery identity from its full typed legal address."""

    identity_payload = {
        "scope_id": scope_id,
        "action": action.value,
        "target": _address_identity(target),
        "construction": construction,
    }
    digest = hashlib.sha256(
        json.dumps(
            identity_payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()[:20]
    return f"fi-recovery:{scope_id}:{digest}"


def stamp_fallback_op_ids(ops: list[AmendmentOp], scope_id: str, *, prefix: str = "fi") -> list[AmendmentOp]:
    """Ensure fallback ops carry deterministic ids instead of blank placeholders."""
    stamped: list[AmendmentOp] = []
    for op in ops:
        if op.op_id:
            stamped.append(op)
        else:
            stamped.append(dc_replace(op, op_id=mint_fallback_op_id(scope_id, op, prefix=prefix)))
    return stamped
