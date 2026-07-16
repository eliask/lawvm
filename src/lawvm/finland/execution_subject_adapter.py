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

    A `None` provenance is the LEGITIMATE no-recovery stamp of an ordinary
    grammar-parsed op (`serialize_provenance` returns None; strict apply admits
    Parsed OR None), so it projects an explicit closed absence variant
    ``{"variant": "none"}`` — NOT a fabricated Parsed and NOT a fail-closed block
    (sol 3.2b-i MED 6). ``serialize_provenance`` sorts recognizer ids and lists
    coverage spans (canonical-JSON safe) but emits the discriminant under ``kind``;
    the neutral carrier requires ``variant``, so rename it and guard a collision.
    """

    serialized = serialize_provenance(rop.provenance)
    if serialized is None:
        return {"variant": "none"}
    if "variant" in serialized:  # pragma: no cover - serializer emits kind, never variant
        raise _block("serialized provenance already carries a 'variant' key")
    projection: dict[str, JsonValue] = {}
    for key, value in serialized.items():
        projection["variant" if key == "kind" else key] = cast("JsonValue", value)
    if not isinstance(projection.get("variant"), str):  # pragma: no cover - kind is a str
        raise _block("serialized provenance is missing its variant discriminant")
    return projection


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


def _payload_materiality_kind(rop: ResolvedOp, selected_slot_ir: object) -> str:
    """Effective payload materiality over EVERY executable payload lane (sol MED 7)."""

    if rop.is_repeal_action:
        return "tombstone"
    if rop.muutos_ir is not None or rop.amend_sub_ir is not None or selected_slot_ir is not None:
        return "payload"
    return "no_payload"


# The v0 read set: ResolvedOp riders that ALTER the executed tree/timeline but that
# this narrow-but-sound v0 does not (yet) faithfully project. A POPULATED (non-default)
# rider blocks with EXECUTION_SUBJECT_UNPROJECTED_RUNNER_INPUT so a subject is never
# built for an op the projection cannot fully represent (sol 3.2b-i HIGH 3). The faithful
# fix (promote each to a projected typed subrecord) is a later, wider lane.
_V0_UNSUPPORTED_RIDERS: tuple[str, ...] = (
    "is_temporary",
    "temporal_activation",
    "post_repeal_item_shift_label",
    "body_chapter_move_from",
    "target_version_statute_id",
    "move_clause_target_unit_kind",
    "move_clause_target_chapter",
    "move_clause_target_part",
    "named_row_targets",
    "numbered_table_targets",
    "voimaantulo_repeal",
)


def _enforce_v0_read_set(rop: ResolvedOp) -> None:
    """Fail closed on any populated runner read this v0 cannot faithfully project.

    Makes the adapter a TOTAL, sound projector: an op either gets a faithful closed
    projection or a typed block — never a silently-degraded subject (sol 3.2b-i H1/H3/H4).
    """

    # H1: raw source text still drives apply lanes (live-heading carry suppression,
    # `muuttuvat kohdiksi` item relabel) that v0 does not project as typed results. An
    # EMPTY raw_text cannot reach any such lane; a non-empty one might, so block it.
    source = rop.resolved_op_source
    if source is not None and source.raw_text:
        raise _block(
            "OperationSource.raw_text is non-empty; v0 cannot project the raw-text-driven "
            "apply lanes (live-heading carry / item relabel) as typed results"
        )
    # H3: v0-unsupported tree/timeline riders.
    for name in _V0_UNSUPPORTED_RIDERS:
        if getattr(rop, name):
            raise _block(f"ResolvedOp.{name} is populated; a v0-unsupported runner read")
    # H4: slot-binding admissibility (has_owned_bound_payload_for_stable_op_id) is a runner
    # input, but the FROZEN neutral carrier's elaboration_bundle grammar has no slot for it,
    # so v0 cannot represent a slot-assigned op faithfully.
    if rop.slot_assignment is not None:
        raise _block(
            "ResolvedOp.slot_assignment is present; v0 cannot project slot-binding "
            "admissibility into the frozen carrier grammar"
        )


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
    # Fail closed on any populated runner read v0 cannot faithfully project (raw-text
    # lanes, unsupported tree/timeline riders, slot-binding admissibility). After this,
    # slot_assignment is None, so selected_slot_ir is None for every accepted op.
    _enforce_v0_read_set(rop)

    resolved_destination = rop.resolved_destination_address

    return {
        "projection_schema": _projection_schema(),
        "operation_identity": {"op_id": rop.op_id},
        # The EFFECTIVE FI runner action (resolved_action_type), not the lossy
        # compatibility-shell lo.action which folds HEADING_REPLACE/META/TEXT_PATCH into
        # REPLACE (sol 3.2b-i HIGH 2). Typed action<->intent<->claim reconciliation is 3.2b-ii.
        "execution_action": {"action": rop.resolved_action_type.value},
        "resolved_target": {
            "address": closed_address_projection(address),
            "target_unit_kind": rop.target_unit_kind,
            "effective_special_mode": rop.effective_target_special,
        },
        "resolved_relocation": {
            # The RESOLVED destination the runner reads (canonicalized override or
            # lo.destination|lo.anchor), not the unresolved lo.destination (sol HIGH 5).
            "destination_address": (
                closed_address_projection(resolved_destination)
                if resolved_destination is not None
                else None
            ),
            "move_destination": (
                closed_address_projection(lo.move_destination)
                if lo.move_destination is not None
                else None
            ),
        },
        "routing_intent": _project_routing_intent(intent),
        "elaboration_bundle": {
            "payload_materiality_kind": _payload_materiality_kind(rop, None),
            "primary_ir": closed_ir_projection(rop.muutos_ir),
            "cross_ir": closed_ir_projection(rop.cross_ir),
            "assigned_subsection_ir": closed_ir_projection(rop.amend_sub_ir),
            # slot_assignment is None here (blocked by _enforce_v0_read_set), so these
            # slot lanes are empty for every accepted op; they stay in the grammar for a
            # later slot-supporting version.
            "selected_slot_ir": None,
            "sparse_slot_bindings": [],
            "payload_completeness": (
                rop.payload_completeness.to_dict() if rop.payload_completeness is not None else None
            ),
        },
        "source_execution_slice": _project_source_slice(rop),
        "scope_confidence": _project_scope_confidence(rop),
        "execution_provenance": _project_execution_provenance(rop),
        "applicability": closed_scope_predicate_projection(lo.applicability),
    }
