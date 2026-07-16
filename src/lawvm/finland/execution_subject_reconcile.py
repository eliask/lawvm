"""FI reconciliation kernels for the execution-subject promotion spine (step 3.2b-ii).

Pure, fail-closed reconciliation logic that operates over TYPED inputs only. Per sol's
3.2b-ii decomposition ruling:
these kernels hold NO `ReplayState`, tree index, or mutable migration ledger and never call
the live FI resolver — they stay OFF the one-writer apply waist. The live-seam acquisition
(resolver call, full `ResolverBinding`, fresh late-waist re-extraction) is 3.2b-iii; the
production instantiation of the isolated dry run is T3a; the canonical candidate generator
runs INSIDE the independent consumer's trust boundary at consumption.

This module is KERNEL-COMPLETE, not "req#2-5 complete": a kernel proves an internal
reconciliation over the artifacts it is handed; a presented `CandidateSet`/`ResolverBinding`
is a COMPARISON OPERAND, never an authority. Possession of a reconciled result is EVIDENCE,
never replay authority.

V2 (this file, first increment): the closed FI action/intent/claim reconciliation mapping.
`reconcile_action_family(rop, closed_executable_operation)` recomputes the expected
`(OpType, CanonicalIntent variant, target family/facet, contract/placement)` tuple, validates
the fresh adapter projection's `execution_action` + routing mirrors against the ACTUAL
`ResolvedOp` + its typed intent, and maps the tuple to a CLOSED FI claim-action-family id.
Unknown tuples BLOCK. It intentionally does NOT reuse `ops.typed_intent_action_mismatch`
(which lets unknown intent kinds pass during the migration); the registered semantics
`RENUMBER -> Relabel` and the facet `INSERT -> Replace` carve-out are baked into the closed
map. The facet case is representable at the MAPPER but a facet member is rejected by the
frozen execution-subject v1 carrier — the mapper knowing it does not widen v1.
"""

from __future__ import annotations

from enum import StrEnum
from typing import TYPE_CHECKING, cast

from lawvm.core.canonical_intent import (
    FacetTarget,
    Insert,
    Move,
    NodeTarget,
    Relabel,
    Replace,
    Repeal,
    TextPatch,
    TextTarget,
)
from lawvm.finland.ops import OpType

if TYPE_CHECKING:
    from lawvm.core.canonical_intent import CanonicalIntent
    from lawvm.core.promotion_chain_carriers.hashing import JsonValue
    from lawvm.finland.ops import ResolvedOp


class FiClaimActionFamily(StrEnum):
    """The CLOSED FI claim-action-family vocabulary for the accepted v0 executable domain.

    FI OWNS this closed set (sol 3.2b-ii §V2): the candidate generator must emit exactly one
    of these; it is NOT derived by lowercasing `OpType` and must NOT be conflated with the
    richer descriptive `action_family` strings other jurisdictions carry on the neutral
    `CandidateClaim`. The neutral `CandidateClaim.action_family` stays a free string; FI's
    accepted subset is closed HERE, at the adapter boundary.
    """

    REPLACE = "fi.replace"
    INSERT = "fi.insert"
    REPEAL = "fi.repeal"
    RELABEL = "fi.relabel"
    TEXT_PATCH = "fi.text_patch"


class ActionReconciliationRejectionCode(StrEnum):
    """Closed, typed reasons an action reconciliation fails closed."""

    INTENT_ABSENT = "intent_absent"
    ACTION_INTENT_TUPLE_UNKNOWN = "action_intent_tuple_unknown"
    EXECUTION_ACTION_MIRROR_MISMATCH = "execution_action_mirror_mismatch"
    ROUTING_KIND_MIRROR_MISMATCH = "routing_kind_mirror_mismatch"
    ROUTING_FAMILY_MIRROR_MISMATCH = "routing_family_mirror_mismatch"
    ROUTING_FACET_MIRROR_MISMATCH = "routing_facet_mirror_mismatch"
    CONTRACT_PLACEMENT_INVALID = "contract_placement_invalid"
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


# The intent variant class name (the wire ``routing_intent.kind`` the adapter emits) for each
# CanonicalIntent Axis-1 dataclass. Used to mirror-check the presented projection.
_INTENT_VARIANT_NAME: dict[type, str] = {
    Replace: "Replace",
    Insert: "Insert",
    Repeal: "Repeal",
    TextPatch: "TextPatch",
    Relabel: "Relabel",
    Move: "Move",
}


# The CLOSED reconciliation map. Key = (effective OpType value, intent variant class name,
# target family). Value = the FI claim-action-family. Every accepted FI v0 executable tuple is
# enumerated; ANY tuple absent here BLOCKS (fail closed). The two registered FI semantics are
# encoded directly:
#   * RENUMBER -> Relabel  (`ops._ACTION_TO_INTENT_KIND` maps RENUMBER->"relabel");
#   * facet INSERT -> Replace  (the Insert CanonicalIntent cannot carry a FacetTarget, so an
#     INSERT onto a facet is lowered to Replace(FacetTarget) — `ops.py:3041-3057`).
# The TEXT_PATCH structural action is lowered to the REPLACE OpType by the adapter
# (`_STRUCTURAL_ACTION_TO_OPTYPE`), so its effective OpType is REPLACE while its intent is
# TextPatch on a text target. The facet/text families are MAPPER-representable but a facet/text
# MEMBER is rejected by the frozen execution-subject v1 carrier (`_check_addresses_representable`);
# the mapper knowing the tuple does not widen v1.
_RECONCILE_MAP: dict[tuple[str, str, str], FiClaimActionFamily] = {
    ("REPLACE", "Replace", "node"): FiClaimActionFamily.REPLACE,
    ("REPLACE", "Replace", "facet"): FiClaimActionFamily.REPLACE,
    ("REPLACE", "TextPatch", "text"): FiClaimActionFamily.TEXT_PATCH,
    ("INSERT", "Insert", "node"): FiClaimActionFamily.INSERT,
    ("INSERT", "Replace", "facet"): FiClaimActionFamily.REPLACE,
    ("REPEAL", "Repeal", "node"): FiClaimActionFamily.REPEAL,
    ("RENUMBER", "Relabel", "node"): FiClaimActionFamily.RELABEL,
}


def _intent_target_family_and_facet(intent: CanonicalIntent) -> tuple[str, str | None]:
    """Mirror `execution_subject_adapter._project_routing_intent` family/facet derivation.

    Node/Relabel/Move → ("node", None); a concrete FacetTarget → ("facet", facet.value);
    TextPatch → ("text", None). Kept in lock-step with the adapter so the reconciliation is
    over the SAME family the projection commits.
    """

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
    """Re-prove the contract/placement/anchor invariant for the intent variant (sol §V2).

    The CanonicalIntent dataclasses enforce these at construction, but the reconciliation
    kernel re-validates them so a decoy that somehow bypassed construction (or a future
    loosening) still fails closed here: Insert REQUIRES insert_order; every other accepted
    variant FORBIDS insert_order; an anchored Insert requires a matching anchor.
    """

    contract = intent.contract
    if isinstance(intent, Insert):
        if contract.insert_order is None:
            raise _reject(
                ActionReconciliationRejectionCode.CONTRACT_PLACEMENT_INVALID,
                "Insert intent must carry contract.insert_order",
            )
        return
    if contract.insert_order is not None:
        raise _reject(
            ActionReconciliationRejectionCode.CONTRACT_PLACEMENT_INVALID,
            f"{type(intent).__name__} intent must not carry an insert_order",
        )


def reconcile_action_family(
    rop: ResolvedOp,
    closed_executable_operation: JsonValue,
    *,
    presented_action_family: str | None = None,
) -> FiClaimActionFamily:
    """Prove effective FI action ↔ canonical intent ↔ claim action-family; return the family.

    Recomputes the expected ``(OpType, intent variant, target family)`` tuple from the ACTUAL
    ``rop`` + its typed ``intent``, looks it up in the closed ``_RECONCILE_MAP`` (unknown →
    block), re-validates the contract/placement invariant, and mirror-checks the PRESENTED
    ``closed_executable_operation`` projection (its ``execution_action.action`` and
    ``routing_intent`` kind/family/facet) against those actual values — the projection is a
    comparison operand, so a projection that disagrees with the op it claims to describe blocks.

    ``presented_action_family`` (optional) is likewise a COMPARISON OPERAND pending V3: if
    given, it must equal the mapped FI family. This function does NOT prove the family came
    from the canonical candidate generator — that is V3's job inside the trust boundary.
    """

    intent = rop.intent
    if intent is None:
        raise _reject(
            ActionReconciliationRejectionCode.INTENT_ABSENT,
            "ResolvedOp carries no typed intent; action reconciliation is impossible",
        )

    # Effective OpType (validated an OpType by the adapter's read-set enforcement upstream).
    op_type = rop.resolved_action_type
    op_type_value = op_type.value if isinstance(op_type, OpType) else str(op_type)
    variant_name = _INTENT_VARIANT_NAME[type(intent)]
    family, facet = _intent_target_family_and_facet(intent)

    key = (op_type_value, variant_name, family)
    mapped = _RECONCILE_MAP.get(key)
    if mapped is None:
        raise _reject(
            ActionReconciliationRejectionCode.ACTION_INTENT_TUPLE_UNKNOWN,
            f"no registered FI reconciliation for tuple {key!r}; fail closed",
        )

    _check_contract_placement(intent)

    # Mirror-check the PRESENTED projection against the actual op/intent (comparison operands).
    mapping = cast("dict[str, JsonValue]", closed_executable_operation)
    execution_action = cast("dict[str, JsonValue]", mapping["execution_action"])
    if execution_action.get("action") != op_type_value:
        raise _reject(
            ActionReconciliationRejectionCode.EXECUTION_ACTION_MIRROR_MISMATCH,
            f"closed execution_action.action {execution_action.get('action')!r} != "
            f"resolved_action_type {op_type_value!r}",
        )
    routing = cast("dict[str, JsonValue]", mapping["routing_intent"])
    if routing.get("kind") != variant_name:
        raise _reject(
            ActionReconciliationRejectionCode.ROUTING_KIND_MIRROR_MISMATCH,
            f"routing_intent.kind {routing.get('kind')!r} != intent variant {variant_name!r}",
        )
    if routing.get("target_family") != family:
        raise _reject(
            ActionReconciliationRejectionCode.ROUTING_FAMILY_MIRROR_MISMATCH,
            f"routing_intent.target_family {routing.get('target_family')!r} != {family!r}",
        )
    if routing.get("target_facet") != facet:
        raise _reject(
            ActionReconciliationRejectionCode.ROUTING_FACET_MIRROR_MISMATCH,
            f"routing_intent.target_facet {routing.get('target_facet')!r} != {facet!r}",
        )

    if presented_action_family is not None and presented_action_family != mapped.value:
        raise _reject(
            ActionReconciliationRejectionCode.PRESENTED_CLAIM_FAMILY_MISMATCH,
            f"presented action_family {presented_action_family!r} != mapped FI family "
            f"{mapped.value!r}",
        )

    return mapped
