'Durable LawVM-owned full-operation claims for independently promoted HE cells.\n\nThe wire certifies declared-PDF-mapping payload codepoints; this record preserves\nthe stronger operation-tuple equality LawVM already proved internally. It has\nno replay-authority field that can be set true and stores no source payload text.\n'
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from lawvm.core.assessment_bundle import UnitRecord
from lawvm.core.source_document.disposition import ReferenceExact
from lawvm.finland.he_independent_lowering import (
    INDEPENDENT_AKN_LINEAGE,
    SOURCE_SHARED_PARSER_LINEAGE,
)

WIRE_PROJECTION = "declared_pdf_unicode_mapping"
VISIBLE_PDF_CAVEAT = "K-22A: declared /ToUnicode mapping, not visible glyph"
SCHEMA_ID = "lawvm.fi_he_operation_claim_overlay.v1"


class OperationClaimOverlayInvariantError(ValueError):
    """An internally exact unit cannot be serialized without changing its claim."""


@dataclass(frozen=True, slots=True)
class OperationReferenceExact:
    """A durable, non-replay claim that the full operation tuple was equal."""

    unit_id: str
    action: str
    target_reference: str
    payload_present: bool
    payload_equivalence_id: str
    operation_materiality_id: str
    source_lineage_id: str
    reference_lineage_id: str
    reference_id: str
    claim_id: str
    wire_projection: str = WIRE_PROJECTION
    visible_pdf_caveat: str = VISIBLE_PDF_CAVEAT
    effect_execution_authorization: bool = False

    def __post_init__(self) -> None:
        if self.action not in {"replace", "insert", "repeal"}:
            raise OperationClaimOverlayInvariantError(f"unsupported operation action {self.action!r}")
        if self.effect_execution_authorization:
            raise OperationClaimOverlayInvariantError(
                "operation-claim evidence cannot authorize replay"
            )
        for name in (
            "unit_id", "target_reference", "payload_equivalence_id",
            "operation_materiality_id", "source_lineage_id", "reference_lineage_id",
            "reference_id", "claim_id",
        ):
            if not getattr(self, name):
                raise OperationClaimOverlayInvariantError(f"{name} must be non-empty")



@dataclass(frozen=True, slots=True)
class OperationClaimOverlay:
    """The typed projection waist for one HE's operation-equality claims."""

    he_id: str
    claims: tuple[OperationReferenceExact, ...]
    schema: str = SCHEMA_ID
    effect_execution_authorization: bool = False

    def __post_init__(self) -> None:
        if not self.he_id:
            raise OperationClaimOverlayInvariantError("he_id must be non-empty")
        if self.schema != SCHEMA_ID:
            raise OperationClaimOverlayInvariantError(f"unsupported overlay schema {self.schema!r}")
        if self.effect_execution_authorization:
            raise OperationClaimOverlayInvariantError("operation overlay cannot authorize replay")


def _claim_json_record(claim: OperationReferenceExact) -> dict[str, object]:
    """Local JSON plumbing below the typed projection waist."""
    return {
        "claim_id": claim.claim_id,
        "unit_id": claim.unit_id,
        "action": claim.action,
        "target_reference": claim.target_reference,
        "payload_present": claim.payload_present,
        "payload_equivalence_id": claim.payload_equivalence_id,
        "operation_materiality_id": claim.operation_materiality_id,
        "source_lineage_id": claim.source_lineage_id,
        "reference_lineage_id": claim.reference_lineage_id,
        "reference_id": claim.reference_id,
        "wire_projection": claim.wire_projection,
        "visible_pdf_caveat": claim.visible_pdf_caveat,
        "effect_execution_authorization": False,
    }


def _claim_id(*, unit_id: str, action: str, target: str, equivalence_id: str) -> str:
    body = json.dumps(
        [SCHEMA_ID, unit_id, action, target, equivalence_id],
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(body).hexdigest()


def operation_overlay_for_unit(unit: UnitRecord) -> OperationReferenceExact | None:
    """Project one already-promoted unit; unresolved units produce no overlay."""
    disposition = unit.disposition
    if not isinstance(disposition, ReferenceExact):
        return None
    source = unit.source_occ
    if source is None:
        raise OperationClaimOverlayInvariantError(
            f"ReferenceExact unit {unit.unit_id!r} has no source occurrence"
        )
    if disposition.reference_id != source.raw_ref:
        raise OperationClaimOverlayInvariantError(
            f"ReferenceExact unit {unit.unit_id!r} reference/source target mismatch: "
            f"{disposition.reference_id!r} != {source.raw_ref!r}"
        )
    payload_present = source.payload is not None
    if source.action in {"replace", "insert"} and not payload_present:
        raise OperationClaimOverlayInvariantError(
            f"body-carrying ReferenceExact unit {unit.unit_id!r} has no payload"
        )
    equivalence_id = disposition.equivalence_id
    return OperationReferenceExact(
        unit_id=unit.unit_id,
        action=source.action,
        target_reference=source.raw_ref,
        payload_present=payload_present,
        payload_equivalence_id=equivalence_id,
        operation_materiality_id=f"lawvm.operation_tuple_equality.v1|{equivalence_id}",
        source_lineage_id=SOURCE_SHARED_PARSER_LINEAGE.lineage_id,
        reference_lineage_id=INDEPENDENT_AKN_LINEAGE.lineage_id,
        reference_id=disposition.reference_id,
        claim_id=_claim_id(
            unit_id=unit.unit_id,
            action=source.action,
            target=source.raw_ref,
            equivalence_id=equivalence_id,
        ),
    )


def operation_overlays(units: tuple[UnitRecord, ...]) -> tuple[OperationReferenceExact, ...]:
    """Total projection over the account; every internal RX yields exactly one claim."""
    overlays: list[OperationReferenceExact] = []
    for unit in units:
        overlay = operation_overlay_for_unit(unit)
        if overlay is not None:
            overlays.append(overlay)
    return tuple(overlays)


def canonical_overlay_json(overlay: OperationClaimOverlay) -> str:
    ''
    record = {
        "schema": overlay.schema,
        "he_id": overlay.he_id,
        "claim_count": len(overlay.claims),
        "claims": [_claim_json_record(claim) for claim in overlay.claims],
    }
    return json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
