"""FI reconciliation kernels for the execution-subject promotion spine (step 3.2b-ii).

Pure, fail-closed reconciliation logic that operates over TYPED inputs only. Per sol's
3.2b-ii decomposition ruling:
these kernels hold NO `ReplayState`, tree index, or mutable migration ledger and never call
the live FI resolver — they stay OFF the one-writer apply waist. The live-seam acquisition
(resolver call, full `ResolverBinding`, fresh late-waist re-extraction) is 3.2b-iii; the
production instantiation of the isolated dry run is T3a; the canonical candidate generator
runs INSIDE the independent consumer's trust boundary at consumption.

This module is KERNEL-COMPLETE, not "req#2-5 complete": a kernel proves an internal
reconciliation over the artifacts it derives; a presented projection/claim-family is a
COMPARISON OPERAND, never an authority. Possession of a reconciled result is EVIDENCE,
never replay authority.

V2 (this file): the closed FI action/intent/claim reconciliation. `reconcile_action_family`
FRESHLY re-extracts the closed projection from the actual `ResolvedOp` (so acceptance rides
on the adapter's fail-closed read-set proof, not on a caller-supplied mapping), requires any
PRESENTED projection to equal that fresh one byte-for-byte, reconciles the concrete intent
variant + exact `IntentKind` + the typed target/relocation addresses against the op, re-proves
the contract/placement/anchor invariant, and maps the tuple to a CLOSED FI claim-action-family.

The accepted map is keyed on MEMBER-representability (sol pass-1 HIGH 4): only NODE-family
REPLACE/INSERT/REPEAL/RELABEL are accepted executable members. A facet or text tuple is
RECOGNIZED (so it is never mis-reported as an unknown tuple) but blocks as
`MEMBER_UNREPRESENTABLE_V1` — it can never become an accepted execution-subject member under
the frozen v1 carrier, and (for TextPatch) FI apply is non-executable (`textpatch_unsupported`).
The registered semantics `RENUMBER -> Relabel` and the facet `INSERT -> Replace` carve-out
(`ops.py:3041-3057`) are encoded directly; this module does NOT reuse
`ops.typed_intent_action_mismatch` (which lets unknown intent kinds pass during the migration).
"""

from __future__ import annotations

from enum import StrEnum
from typing import TYPE_CHECKING

from lawvm.core.canonical_intent import (
    FacetTarget,
    Insert,
    InsertOrder,
    IntentKind,
    Move,
    NodeTarget,
    Relabel,
    Replace,
    Repeal,
    TextPatch,
    TextTarget,
)
from lawvm.core.promotion_chain_carriers.hashing import canonical_json_hash
from lawvm.finland.execution_subject_adapter import extract_closed_executable_operation
from lawvm.finland.ops import OpType

if TYPE_CHECKING:
    from lawvm.core.canonical_intent import CanonicalIntent
    from lawvm.core.promotion_chain_carriers.hashing import JsonValue
    from lawvm.finland.ops import ResolvedOp


class FiClaimActionFamily(StrEnum):
    """The CLOSED FI claim-action-family vocabulary for the accepted v0 MEMBER domain.

    FI OWNS this closed set (sol 3.2b-ii §V2): the candidate generator must emit exactly one
    of these; it is NOT derived by lowercasing `OpType` and must NOT be conflated with the
    richer descriptive `action_family` strings other jurisdictions carry on the neutral
    `CandidateClaim`. The accepted member domain is node-family only — facet/text tuples are
    recognized but member-unrepresentable, so there is deliberately no facet/text family here.
    """

    REPLACE = "fi.replace"
    INSERT = "fi.insert"
    REPEAL = "fi.repeal"
    RELABEL = "fi.relabel"


class ActionReconciliationRejectionCode(StrEnum):
    """Closed, typed reasons an action reconciliation fails closed.

    The API is typed-total: every rejection this authority kernel emits is one of these codes,
    including an unknown intent variant and a malformed comparison operand.
    """

    INTENT_ABSENT = "intent_absent"
    INTENT_VARIANT_UNKNOWN = "intent_variant_unknown"
    INTENT_KIND_INCOHERENT = "intent_kind_incoherent"
    CONTRACT_PLACEMENT_INVALID = "contract_placement_invalid"
    TARGET_ADDRESS_DIVERGENT = "target_address_divergent"
    RELOCATION_ENDPOINT_DIVERGENT = "relocation_endpoint_divergent"
    ACTION_INTENT_TUPLE_UNKNOWN = "action_intent_tuple_unknown"
    MEMBER_UNREPRESENTABLE_V1 = "member_unrepresentable_v1"
    PRESENTED_PROJECTION_MISMATCH = "presented_projection_mismatch"
    MALFORMED_PRESENTED_PROJECTION = "malformed_presented_projection"
    PRESENTED_CLAIM_FAMILY_MISMATCH = "presented_claim_family_mismatch"


class ActionReconciliationError(Exception):
    """Raised when the FI action/intent/claim reconciliation cannot be proved.

    Carries the typed rejection ``code`` so a caller never has to string-match the message.
    """

    def __init__(self, code: ActionReconciliationRejectionCode, message: str) -> None:
        super().__init__(f"{code.value}: {message}")
        self.code = code


def _reject(code: ActionReconciliationRejectionCode, message: str) -> ActionReconciliationError:
    return ActionReconciliationError(code, message)


# The intent variant class name (the wire ``routing_intent.kind`` the adapter emits) + its
# canonically-required `IntentKind` for each CanonicalIntent Axis-1 dataclass.
_INTENT_VARIANT_NAME: dict[type, str] = {
    Replace: "Replace",
    Insert: "Insert",
    Repeal: "Repeal",
    TextPatch: "TextPatch",
    Relabel: "Relabel",
    Move: "Move",
}

_VARIANT_EXPECTED_KIND: dict[str, IntentKind] = {
    "Replace": IntentKind.REPLACE,
    "Insert": IntentKind.INSERT,
    "Repeal": IntentKind.REPEAL,
    "TextPatch": IntentKind.TEXT_PATCH,
    "Relabel": IntentKind.RELABEL,
    "Move": IntentKind.MOVE,
}


# ACCEPTED executable members: node-family only. Key = (effective OpType value, intent variant
# class name, target family). RENUMBER -> Relabel is the registered FI lowering (`ops.py:3101`).
_ACCEPTED_MAP: dict[tuple[str, str, str], FiClaimActionFamily] = {
    ("REPLACE", "Replace", "node"): FiClaimActionFamily.REPLACE,
    ("INSERT", "Insert", "node"): FiClaimActionFamily.INSERT,
    ("REPEAL", "Repeal", "node"): FiClaimActionFamily.REPEAL,
    ("RENUMBER", "Relabel", "node"): FiClaimActionFamily.RELABEL,
}

# RECOGNIZED but MEMBER-UNREPRESENTABLE under frozen execution-subject v1: a facet or text
# target. The facet `INSERT -> Replace` carve-out is recognized here (so it is never an
# unknown tuple); a TextPatch is additionally non-executable in FI apply
# (`apply_typed_dispatch.py` emits `textpatch_unsupported`). None of these can be an accepted
# member — the frozen v1 carrier rejects facet/text claims — so they block, never map.
_RECOGNIZED_MEMBER_UNREPRESENTABLE: frozenset[tuple[str, str, str]] = frozenset(
    {
        ("REPLACE", "Replace", "facet"),
        ("INSERT", "Replace", "facet"),
        ("REPLACE", "TextPatch", "text"),
    }
)


def _intent_target_family_and_facet(intent: CanonicalIntent) -> tuple[str, str | None]:
    """Mirror `execution_subject_adapter._project_routing_intent` family/facet derivation."""

    if isinstance(intent, (Replace, Insert, Repeal)):
        target = intent.target
        if isinstance(target, NodeTarget):
            return "node", None
        if isinstance(target, FacetTarget):
            return "facet", target.facet.value
        raise _reject(  # pragma: no cover - Replace/Insert/Repeal targets are Node|Facet
            ActionReconciliationRejectionCode.ACTION_INTENT_TUPLE_UNKNOWN,
            f"unsupported {type(intent).__name__} target {type(target).__name__}",
        )
    if isinstance(intent, TextPatch):
        if not isinstance(intent.target, TextTarget):  # pragma: no cover - typed invariant
            raise _reject(
                ActionReconciliationRejectionCode.ACTION_INTENT_TUPLE_UNKNOWN,
                f"TextPatch target must be a TextTarget, got {type(intent.target).__name__}",
            )
        return "text", None
    if isinstance(intent, (Relabel, Move)):
        return "node", None
    raise _reject(  # pragma: no cover - the CanonicalIntent union is closed
        ActionReconciliationRejectionCode.ACTION_INTENT_TUPLE_UNKNOWN,
        f"unknown CanonicalIntent variant {type(intent).__name__}",
    )


def _check_contract_placement(intent: CanonicalIntent) -> None:
    """Re-prove the contract/placement/anchor invariant BOTH directions (sol pass-1 HIGH 3).

    The CanonicalIntent dataclasses enforce these at construction, but the reconciliation
    kernel re-validates them so a decoy that bypassed construction (or a future loosening)
    still fails closed here: Insert REQUIRES insert_order; an anchored order
    (BEFORE_ANCHOR/AFTER_ANCHOR) REQUIRES a matching anchor and a non-anchored order FORBIDS
    one; every non-Insert accepted variant FORBIDS insert_order.
    """

    contract = intent.contract
    if isinstance(intent, Insert):
        order = contract.insert_order
        if order is None:
            raise _reject(
                ActionReconciliationRejectionCode.CONTRACT_PLACEMENT_INVALID,
                "Insert intent must carry contract.insert_order",
            )
        anchored = order in (InsertOrder.BEFORE_ANCHOR, InsertOrder.AFTER_ANCHOR)
        if anchored and intent.anchor is None:
            raise _reject(
                ActionReconciliationRejectionCode.CONTRACT_PLACEMENT_INVALID,
                f"Insert with anchored order {order.value!r} must carry an anchor",
            )
        if not anchored and intent.anchor is not None:
            raise _reject(
                ActionReconciliationRejectionCode.CONTRACT_PLACEMENT_INVALID,
                f"Insert with non-anchored order {order.value!r} must not carry an anchor",
            )
        return
    if contract.insert_order is not None:
        raise _reject(
            ActionReconciliationRejectionCode.CONTRACT_PLACEMENT_INVALID,
            f"{type(intent).__name__} intent must not carry an insert_order",
        )


def _reconcile_addresses(rop: ResolvedOp, intent: CanonicalIntent) -> None:
    """Reconcile the typed intent target/endpoint addresses against the resolved op (HIGH 2).

    The fresh projection makes routing (intent-derived) and resolved_target/relocation
    (rop-derived) both faithful, but routing only exposes the target LEAF kind, not the full
    intent target path. Using the typed intent directly, require the intent's node target (or
    Relabel source/destination) to equal the op's resolved target (and resolved destination),
    so a same-leaf-kind target decoy or a relabel-to-elsewhere decoy fails closed. Only node
    families reach here as accepted; facet/text block separately.
    """

    resolved_target = rop.resolved_target_address
    if isinstance(intent, (Replace, Insert, Repeal)):
        target = intent.target
        if isinstance(target, NodeTarget) and target.address != resolved_target:
            raise _reject(
                ActionReconciliationRejectionCode.TARGET_ADDRESS_DIVERGENT,
                f"intent target address {target.address} != resolved target {resolved_target}",
            )
        return
    if isinstance(intent, Relabel):
        if intent.source.address != resolved_target:
            raise _reject(
                ActionReconciliationRejectionCode.TARGET_ADDRESS_DIVERGENT,
                f"Relabel source {intent.source.address} != resolved target {resolved_target}",
            )
        resolved_destination = rop.resolved_destination_address
        if intent.destination.address != resolved_destination:
            raise _reject(
                ActionReconciliationRejectionCode.RELOCATION_ENDPOINT_DIVERGENT,
                f"Relabel destination {intent.destination.address} != resolved destination "
                f"{resolved_destination}",
            )


def reconcile_action_family(
    rop: ResolvedOp,
    *,
    presented_projection: JsonValue | None = None,
    presented_action_family: str | None = None,
) -> FiClaimActionFamily:
    """Prove effective FI action ↔ canonical intent ↔ claim action-family; return the family.

    Freshly re-extracts the closed projection from the ACTUAL ``rop`` (via the adapter's
    fail-closed read-set proof), so a caller cannot substitute a hand-built projection: any
    ``presented_projection`` must equal the fresh one. Reconciles the concrete intent variant,
    its exact ``IntentKind``, the typed target/relocation addresses, and the contract/placement
    invariant, then maps the ``(OpType, variant, family)`` tuple to a CLOSED FI family. Facet/
    text tuples are recognized but block as ``MEMBER_UNREPRESENTABLE_V1``; unknown tuples block.

    ``presented_action_family`` (optional) is a COMPARISON OPERAND pending V3: if given it must
    equal the mapped FI family. This function does NOT prove the family came from the canonical
    candidate generator — that is V3's job inside the consumer trust boundary. It returns only
    for an accepted node-family member; possession of the result is evidence, never authority.
    """

    intent = rop.intent
    if intent is None:
        raise _reject(
            ActionReconciliationRejectionCode.INTENT_ABSENT,
            "ResolvedOp carries no typed intent; action reconciliation is impossible",
        )

    variant_name = _INTENT_VARIANT_NAME.get(type(intent))
    if variant_name is None:
        raise _reject(
            ActionReconciliationRejectionCode.INTENT_VARIANT_UNKNOWN,
            f"unregistered CanonicalIntent variant {type(intent).__name__}",
        )

    # Exact IntentKind coherence: the instance's typed kind must match its variant's canonical
    # kind — a corrupted kind tag never rides through on the class name alone.
    expected_kind = _VARIANT_EXPECTED_KIND[variant_name]
    if not isinstance(intent.kind, IntentKind) or intent.kind != expected_kind:
        raise _reject(
            ActionReconciliationRejectionCode.INTENT_KIND_INCOHERENT,
            f"{variant_name} intent.kind {intent.kind!r} != canonical {expected_kind!r}",
        )

    _check_contract_placement(intent)

    family, _facet = _intent_target_family_and_facet(intent)
    op_type = rop.resolved_action_type
    op_type_value = op_type.value if isinstance(op_type, OpType) else str(op_type)
    key = (op_type_value, variant_name, family)

    if key in _RECOGNIZED_MEMBER_UNREPRESENTABLE:
        raise _reject(
            ActionReconciliationRejectionCode.MEMBER_UNREPRESENTABLE_V1,
            f"tuple {key!r} is a recognized but member-unrepresentable facet/text target under "
            "frozen execution-subject v1; it can never be an accepted member",
        )
    mapped = _ACCEPTED_MAP.get(key)
    if mapped is None:
        raise _reject(
            ActionReconciliationRejectionCode.ACTION_INTENT_TUPLE_UNKNOWN,
            f"no registered FI reconciliation for tuple {key!r}; fail closed",
        )

    # Freshly re-extract: acceptance rides on the adapter's read-set proof, not on any caller
    # mapping. UnrepresentableSubjectError (typed) propagates for an unprojectable op.
    fresh = extract_closed_executable_operation(rop)

    if presented_projection is not None:
        try:
            presented_hash = canonical_json_hash(presented_projection)
        except (TypeError, ValueError) as exc:
            raise _reject(
                ActionReconciliationRejectionCode.MALFORMED_PRESENTED_PROJECTION,
                f"presented projection is not canonical JSON: {exc}",
            ) from exc
        if presented_hash != canonical_json_hash(fresh):
            raise _reject(
                ActionReconciliationRejectionCode.PRESENTED_PROJECTION_MISMATCH,
                "presented projection does not equal the fresh adapter projection",
            )

    _reconcile_addresses(rop, intent)

    if presented_action_family is not None and presented_action_family != mapped.value:
        raise _reject(
            ActionReconciliationRejectionCode.PRESENTED_CLAIM_FAMILY_MISMATCH,
            f"presented action_family {presented_action_family!r} != mapped FI family "
            f"{mapped.value!r}",
        )

    return mapped
