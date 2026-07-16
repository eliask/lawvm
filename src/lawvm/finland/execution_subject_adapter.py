"""FI adapter: project one fully-elaborated `ResolvedOp` into the neutral
`closed_executable_operation` mapping the `ExecutionSubjectDescriptor` binds.

This is step 3.2b-i of the promotion-spine consolidation. The neutral carrier
(`lawvm.core.promotion_chain_carriers.execution_subject`) is a FROZEN v1 contract
(sol 2026-07-16, six adversarial passes); it validates the generic-typed lanes it
owns and delegates the FI-local subrecord grammar to the adapter named in the
projection's `projection_schema` tag — this module. `ResolvedOp` and every
frontend-private type stay on THIS side of the waist; only the closed canonical
mapping crosses.

SCOPE (3.2b-i): `extract_closed_executable_operation(rop)` — the self-contained
projection of one `ResolvedOp` into the closed mapping, plus the FI subrecord
projectors and a versioned read-set manifest. It is READ-ONLY over `rop` (and the
canonical descendant-scope grammar owner); it does NOT touch the apply/replay
waist. It FAILS CLOSED (typed `EXECUTION_SUBJECT_UNPROJECTED_RUNNER_INPUT`) when a
required runner read is absent/unprojectable, so an incomplete op can never yield a
silently-degraded subject.

DEFERRED to later 3.2b sub-steps (sol's frozen forward-requirements, NOT done here):
member/claim assembly + claim↔candidate-set membership + full `ResolverBinding`
recompute + region containment + typed action↔intent↔claim reconciliation
(3.2b-ii); the dry-run + immediate-pre-apply extraction seams and the three-way
re-elaboration equality (3.2b-iii). This module builds ONLY the closed projection;
possession of it is evidence, never authority.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from lawvm.core.canonical_intent import (
    FacetTarget,
    Insert,
    Move,
    NodeTarget,
    Relabel,
    Repeal,
    Replace,
    TextPatch,
    TextTarget,
)
from lawvm.core.promotion_chain_carriers.execution_subject import (
    ExecutionSubjectRejectionCode,
    UnrepresentableSubjectError,
    closed_address_projection,
    closed_ir_projection,
    closed_scope_predicate_projection,
)
from lawvm.core.promotion_chain_carriers.hashing import JsonValue
from lawvm.finland.op_provenance import serialize_provenance
from lawvm.finland.scope import source_names_descendant_scope_below_section

if TYPE_CHECKING:
    from lawvm.core.canonical_intent import CanonicalIntent
    from lawvm.finland.ops import ResolvedOp

# The pinned projection-schema identity the neutral carrier records so a consumer
# can tie the FI-local subrecords to THIS adapter grammar + read-set (sol req #1).
FI_EXECUTION_SUBJECT_ADAPTER_ID = "fi.execution_subject_adapter"
FI_EXECUTION_SUBJECT_ADAPTER_VERSION = "v0"
FI_EXECUTION_SUBJECT_READ_SET_MANIFEST_ID = "fi.execution_subject_read_set.v0"

_UNPROJECTED = ExecutionSubjectRejectionCode.EXECUTION_SUBJECT_UNPROJECTED_RUNNER_INPUT


def _block(message: str) -> UnrepresentableSubjectError:
    return UnrepresentableSubjectError(_UNPROJECTED, message)


def _project_routing_intent(intent: CanonicalIntent) -> dict[str, JsonValue]:
    """Project the `CanonicalIntent` variant + its target/relocation lanes.

    The variant TAG (Replace/Insert/Repeal/TextPatch/Relabel/Move — the capitalized
    class name) is the wire ``kind``. Target family/facet/leaf come from the Axis-2
    target union; relabel/move addresses come from the relocation variants.
    """

    relabel_source: JsonValue = None
    relabel_destination: JsonValue = None
    move_source: JsonValue = None
    move_destination_parent: JsonValue = None

    if isinstance(intent, (Replace, Insert, Repeal)):
        target = intent.target
        if isinstance(target, NodeTarget):
            family, address, facet = "node", target.address, None
        elif isinstance(target, FacetTarget):
            family, address, facet = "facet", target.host, target.facet.value
        else:  # pragma: no cover - Replace/Insert/Repeal targets are Node|Facet
            raise _block(f"unsupported {type(intent).__name__} target {type(target).__name__}")
    elif isinstance(intent, TextPatch):
        target = intent.target
        if not isinstance(target, TextTarget):  # pragma: no cover - typed invariant
            raise _block(f"TextPatch target must be a TextTarget, got {type(target).__name__}")
        family, address, facet = "text", target.host, None
    elif isinstance(intent, Relabel):
        family, address, facet = "node", intent.source.address, None
        relabel_source = closed_address_projection(intent.source.address)
        relabel_destination = closed_address_projection(intent.destination.address)
    elif isinstance(intent, Move):
        family, address, facet = "node", intent.source.address, None
        move_source = closed_address_projection(intent.source.address)
        move_destination_parent = closed_address_projection(intent.destination_parent)
    else:  # pragma: no cover - the union is closed
        raise _block(f"unknown CanonicalIntent variant {type(intent).__name__}")

    return {
        "kind": type(intent).__name__,
        "target_family": family,
        "target_leaf_kind": address.leaf_kind(),
        "target_facet": facet,
        "relabel_source": relabel_source,
        "relabel_destination": relabel_destination,
        "move_source": move_source,
        "move_destination_parent": move_destination_parent,
    }


def _project_scope_confidence(rop: ResolvedOp) -> JsonValue:
    """Project the FI `ScopeConfidence` (all-enum-value fields; no floats)."""

    scope = rop.resolved_scope_confidence
    if scope is None:
        return None
    return {
        "tag": scope.tag,
        "source": scope.source.value,
        "confidence": scope.confidence.value,
        "resolved_chapter": scope.resolved_chapter,
        "fallback_reason": None if scope.fallback_reason is None else scope.fallback_reason.value,
        "rung_id": scope.rung_id,
    }


def _project_execution_provenance(rop: ResolvedOp) -> dict[str, JsonValue]:
    """Project the typed `OpProvenance` sum via the canonical serializer.

    ``serialize_provenance`` already sorts recognizer ids and lists coverage spans
    (canonical-JSON safe), but emits the discriminant under key ``kind``; the neutral
    carrier requires ``variant``, so rename it.
    """

    serialized = serialize_provenance(rop.provenance)
    if serialized is None:
        raise _block("ResolvedOp.provenance is absent; a typed provenance is required")
    # ``serialize_provenance`` returns a canonical-JSON-safe dict typed as
    # ``dict[str, object]`` (it sorts recognizer ids and lists coverage spans); cast
    # its values to JsonValue as we rename the discriminant key.
    projection: dict[str, JsonValue] = {}
    for key, value in serialized.items():
        projection["variant" if key == "kind" else key] = cast("JsonValue", value)
    if "variant" not in projection:  # pragma: no cover - serializer always sets kind
        raise _block("serialized provenance is missing its variant discriminant")
    return projection


def _project_sparse_bindings(rop: ResolvedOp) -> list[JsonValue]:
    assignment = rop.slot_assignment
    if assignment is None:
        return []
    bindings: list[JsonValue] = []
    for binding in assignment.sparse_slot_bindings:
        bindings.append(
            {
                "op_description": binding.op_description,
                "op_type": binding.op_type,
                "target_paragraph": binding.target_paragraph,
                "target_item": binding.target_item,
                "target_special": binding.target_special,
                "payload_slot_index": binding.payload_slot_index,
                "payload_slot_label": binding.payload_slot_label,
            }
        )
    return bindings


def _project_source_slice(rop: ResolvedOp) -> dict[str, JsonValue]:
    source = rop.resolved_op_source
    source_statute = rop.resolved_source_statute
    if not source_statute:
        raise _block("ResolvedOp has no resolved source statute; cannot project the source slice")
    source_anchor: JsonValue = None
    enacted = ""
    effective = ""
    expires = ""
    if source is not None:
        enacted = source.enacted
        effective = source.effective
        expires = source.expires
        if source.source_anchor is not None:
            source_anchor = source.source_anchor.as_jsonable()
    descendant = source_names_descendant_scope_below_section(
        source.raw_text if source is not None else "", rop.target_norm
    )
    return {
        "source_statute": source_statute,
        "enacted": enacted,
        "effective": effective,
        "expires": expires,
        "source_anchor": source_anchor,
        "descendant_scope_result": {
            "matched": descendant.matched,
            "unparsed_cue": descendant.unparsed_cue,
        },
    }


def _payload_materiality_kind(rop: ResolvedOp) -> str:
    if rop.is_repeal_action:
        return "tombstone"
    if rop.muutos_ir is not None or rop.amend_sub_ir is not None:
        return "payload"
    return "no_payload"


def _projection_schema() -> dict[str, JsonValue]:
    return {
        "adapter_id": FI_EXECUTION_SUBJECT_ADAPTER_ID,
        "adapter_version": FI_EXECUTION_SUBJECT_ADAPTER_VERSION,
        "read_set_manifest_id": FI_EXECUTION_SUBJECT_READ_SET_MANIFEST_ID,
    }


def extract_closed_executable_operation(rop: ResolvedOp) -> dict[str, JsonValue]:
    """Project one fully-elaborated `ResolvedOp` into the closed executable mapping.

    Fails closed with ``EXECUTION_SUBJECT_UNPROJECTED_RUNNER_INPUT`` when a required
    runner read is absent (no typed intent, no `LegalOperation`, no source statute,
    no typed provenance) — an incomplete op yields no subject rather than a degraded
    one. The returned mapping is validated in full by the neutral carrier's
    `_validate_closed_operation`; representability/denotation are enforced there.
    """

    intent = rop.intent
    if intent is None:
        raise _block("ResolvedOp has no typed CanonicalIntent; cannot project routing")
    lo = rop.op.lo
    if lo is None:
        raise _block("ResolvedOp.op has no LegalOperation; cannot project action/applicability")
    address = rop.resolved_target_address
    if address is None:
        raise _block("ResolvedOp has no resolved target address")

    return {
        "projection_schema": _projection_schema(),
        "operation_identity": {"op_id": rop.op_id},
        "execution_action": {"action": lo.action.value},
        "resolved_target": {
            "address": closed_address_projection(address),
            "target_unit_kind": rop.target_unit_kind,
            "effective_special_mode": rop.effective_target_special,
        },
        "resolved_relocation": {
            "destination_address": (
                closed_address_projection(lo.destination) if lo.destination is not None else None
            ),
            "move_destination": (
                closed_address_projection(lo.move_destination)
                if lo.move_destination is not None
                else None
            ),
        },
        "routing_intent": _project_routing_intent(intent),
        "elaboration_bundle": {
            "payload_materiality_kind": _payload_materiality_kind(rop),
            "primary_ir": closed_ir_projection(rop.muutos_ir),
            "cross_ir": closed_ir_projection(rop.cross_ir),
            "assigned_subsection_ir": closed_ir_projection(rop.amend_sub_ir),
            "selected_slot_ir": closed_ir_projection(
                rop.slot_assignment.for_stable_op_id(rop.op_id)
                if rop.slot_assignment is not None
                else None
            ),
            "sparse_slot_bindings": _project_sparse_bindings(rop),
            "payload_completeness": (
                rop.payload_completeness.to_dict() if rop.payload_completeness is not None else None
            ),
        },
        "source_execution_slice": _project_source_slice(rop),
        "scope_confidence": _project_scope_confidence(rop),
        "execution_provenance": _project_execution_provenance(rop),
        "applicability": closed_scope_predicate_projection(lo.applicability),
    }
