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

from enum import StrEnum
from typing import TYPE_CHECKING

from lawvm.substrate.canonical_json import JsonValue
from lawvm.core.canonical_intent import (
    ExecutionContract,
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
from lawvm.core.ir import LegalAddress, LegalOperation
from lawvm.core.promotion_chain_carriers.execution_subject import (
    validate_closed_executable_projection,
)
from lawvm.core.promotion_chain_carriers.hashing import canonical_json_hash
from lawvm.core.semantic_types import FacetKind, StructuralAction
from lawvm.finland.execution_subject_adapter import extract_closed_executable_operation
from lawvm.finland.ops import AmendmentOp, OpType, ResolvedOp

if TYPE_CHECKING:
    from lawvm.core.canonical_intent import CanonicalIntent
    from lawvm.core.promotion_chain_carriers.hashing import JsonValue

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
    ACTION_OWNER_UNTYPED = "action_owner_untyped"
    MALFORMED_INTENT_TARGET = "malformed_intent_target"
    CONTRACT_PLACEMENT_INVALID = "contract_placement_invalid"
    UNSUPPORTED_PLACEMENT_PROFILE_V0 = "unsupported_placement_profile_v0"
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


def _intent_target_family_and_facet(intent: "CanonicalIntent") -> tuple[str, str | None]:
    """Mirror `execution_subject_adapter._project_routing_intent` family/facet derivation."""

    if isinstance(intent, (Replace, Insert, Repeal)):
        target = intent.target
        # EXACT target class (sol pass-9): the adapter later invokes the target address's virtual
        # `leaf_kind()`, so a NodeTarget/FacetTarget subclass overriding `.address`/`.facet` must not
        # ride through. A subclass falls to the unknown-tuple block below (a typed rejection).
        if type(target) is NodeTarget:
            return "node", None
        if type(target) is FacetTarget:
            if not isinstance(target.facet, FacetKind):
                raise _reject(
                    ActionReconciliationRejectionCode.MALFORMED_INTENT_TARGET,
                    f"FacetTarget.facet is not a FacetKind: {type(target.facet).__name__}",
                )
            return "facet", target.facet.value
        raise _reject(
            ActionReconciliationRejectionCode.ACTION_INTENT_TUPLE_UNKNOWN,
            f"unsupported {type(intent).__name__} target {type(target).__name__}",
        )
    if isinstance(intent, TextPatch):
        if type(intent.target) is not TextTarget:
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


def _check_contract_placement(intent: "CanonicalIntent") -> None:
    """Type-guard + re-prove the contract/placement profile against FI-v0 (sol pass-1/2 HIGH).

    Annotations are not runtime validation, so this validates exact carrier/enum/address types
    BEFORE any field access (a `None` contract or a raw-string `insert_order` must fail closed
    with a typed code, not a raw ``AttributeError``). It then restricts the accepted placement
    profile to what the current canonical FI-v0 producer actually emits: a node Insert uses
    ``SORTED_FAMILY`` with NO anchor (`ops.py:2726-2743`, `ops.py:2902-2912`); anchored insertion
    is not an FI-v0 producer output and is rejected as an unsupported profile until a registered
    producer + the V5 static anchor-containment proof exist. Every non-Insert accepted variant
    FORBIDS an insert_order. Occupancy/coverage/placeholder parity is a SEPARATE occupancy/account
    validator (sol ruling B) owned by member assembly — not this action-family kernel.
    """

    contract = intent.contract
    if type(contract) is not ExecutionContract:
        raise _reject(
            ActionReconciliationRejectionCode.CONTRACT_PLACEMENT_INVALID,
            f"intent.contract is not an ExecutionContract: {type(contract).__name__}",
        )
    if isinstance(intent, Insert):
        order = contract.insert_order
        if not isinstance(order, InsertOrder):
            raise _reject(
                ActionReconciliationRejectionCode.CONTRACT_PLACEMENT_INVALID,
                f"Insert contract.insert_order is not an InsertOrder: {type(order).__name__}",
            )
        if order is not InsertOrder.SORTED_FAMILY:
            raise _reject(
                ActionReconciliationRejectionCode.UNSUPPORTED_PLACEMENT_PROFILE_V0,
                f"FI-v0 accepts only SORTED_FAMILY inserts; {order.value!r} (anchored insertion) "
                "is not an FI-v0 producer output and awaits a registered producer + V5 anchor proof",
            )
        if intent.anchor is not None:
            raise _reject(
                ActionReconciliationRejectionCode.UNSUPPORTED_PLACEMENT_PROFILE_V0,
                "FI-v0 SORTED_FAMILY insert must not carry an anchor",
            )
        return
    if contract.insert_order is not None:
        raise _reject(
            ActionReconciliationRejectionCode.CONTRACT_PLACEMENT_INVALID,
            f"{type(intent).__name__} intent must not carry an insert_order",
        )


def _require_structural_node_address(value: object, label: str) -> None:
    """Fail closed (typed) unless ``value`` is a well-formed STRUCTURAL-node `LegalAddress`.

    Annotations are not runtime validation and `object.__setattr__` bypasses the frozen
    dataclass constructor, so the outer class check is insufficient (sol pass-3 HIGH 2): a
    real `LegalAddress` can carry a malformed `path`/`ordinals` (raw crash in the adapter) or a
    `special` facet on a node target (a FALSE node-family acceptance — FI derives
    `effective_target_special` from it and the canonical builder treats it as a FacetTarget).
    This validates the full owned carrier grammar before equality/adapter entry AND requires the
    structural-node condition (`special is None`) for the accepted node-family member domain.
    """

    if type(value) is not LegalAddress:
        raise _reject(
            ActionReconciliationRejectionCode.MALFORMED_INTENT_TARGET,
            f"{label} is not exactly a LegalAddress: {type(value).__name__}",
        )
    if not isinstance(value.path, tuple) or not value.path:
        raise _reject(
            ActionReconciliationRejectionCode.MALFORMED_INTENT_TARGET,
            f"{label}.path is not a non-empty tuple: {type(value.path).__name__}",
        )
    for element in value.path:
        if (
            not isinstance(element, tuple)
            or len(element) != 2
            or not isinstance(element[0], str)
            or not isinstance(element[1], str)
        ):
            raise _reject(
                ActionReconciliationRejectionCode.MALFORMED_INTENT_TARGET,
                f"{label}.path element is not a (str, str) pair (type {type(element).__name__})",
            )
    if not isinstance(value.ordinals, tuple):
        raise _reject(
            ActionReconciliationRejectionCode.MALFORMED_INTENT_TARGET,
            f"{label}.ordinals is not a tuple: {type(value.ordinals).__name__}",
        )
    for ordinal_pair in value.ordinals:
        if (
            not isinstance(ordinal_pair, tuple)
            or len(ordinal_pair) != 2
            or not isinstance(ordinal_pair[0], int)
            or not isinstance(ordinal_pair[1], int)
        ):
            raise _reject(
                ActionReconciliationRejectionCode.MALFORMED_INTENT_TARGET,
                f"{label}.ordinals element is not an (int, int) pair (type {type(ordinal_pair).__name__})",
            )
    if value.special is not None:
        raise _reject(
            ActionReconciliationRejectionCode.MALFORMED_INTENT_TARGET,
            f"{label} carries a facet special of type {type(value.special).__name__}; a node-family "
            "target must be structural (special is None) — a facet member is unrepresentable under "
            "frozen v1",
        )
    if value.root is not None and not isinstance(value.root, str):
        raise _reject(
            ActionReconciliationRejectionCode.MALFORMED_INTENT_TARGET,
            f"{label}.root is neither None nor a str: {type(value.root).__name__}",
        )


def _require_typed_action_owners(rop: ResolvedOp) -> None:
    """Type-guard every live FI action owner CARRIER the adapter re-reads (sol pass-3/4).

    `rop.resolved_action_type` is guarded separately; the adapter ALSO re-reads the nested
    `AmendmentOp` (its `op_type` drives the subsection-heading side effect) and, when present,
    the `LegalOperation` (`action`/`op_id`/`target`), comparing them string/equality-coercively.
    Proving only the enum SCALARS is not enough (sol pass-4 HIGH 3): a duck-typed `rop.op`/`lo`
    carrier, or a foreign-equality `lo.target` that claims equality to the resolved address, still
    rides through the adapter's `!=`/`.get()`, and a bare `object()` carrier raises a raw
    `AttributeError` at dereference. Prove the declared CARRIER types BEFORE dereference so those
    owners fail closed typed. (`op_id` scalars are additionally proved non-empty strings when the
    fresh projection is validated by the neutral grammar gate.)
    """

    op = rop.op
    if type(op) is not AmendmentOp:
        raise _reject(
            ActionReconciliationRejectionCode.ACTION_OWNER_UNTYPED,
            f"ResolvedOp.op is not an AmendmentOp: {type(op).__name__}",
        )
    if not isinstance(op.op_type, OpType):
        raise _reject(
            ActionReconciliationRejectionCode.ACTION_OWNER_UNTYPED,
            f"nested AmendmentOp.op_type is not an OpType: {type(op.op_type).__name__}",
        )
    lo = op.lo
    if lo is not None:
        if type(lo) is not LegalOperation:
            raise _reject(
                ActionReconciliationRejectionCode.ACTION_OWNER_UNTYPED,
                f"AmendmentOp.lo is not a LegalOperation: {type(lo).__name__}",
            )
        if not isinstance(lo.action, StructuralAction):
            raise _reject(
                ActionReconciliationRejectionCode.ACTION_OWNER_UNTYPED,
                f"LegalOperation.action is not a StructuralAction: {type(lo.action).__name__}",
            )
        if type(lo.target) is not LegalAddress:
            raise _reject(
                ActionReconciliationRejectionCode.ACTION_OWNER_UNTYPED,
                "LegalOperation.target (a landed-closure identity owner the adapter compares by "
                "equality, and whose `.path` FI apply reads live) is not EXACTLY a LegalAddress — a "
                f"subclass could lie via __eq__ / override .path: {type(lo.target).__name__}",
            )


def _reconcile_addresses(rop: ResolvedOp, intent: "CanonicalIntent") -> None:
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
        if type(target) is NodeTarget:
            _require_structural_node_address(target.address, "intent target address")
            _require_structural_node_address(resolved_target, "resolved target address")
            if target.address != resolved_target:
                raise _reject(
                    ActionReconciliationRejectionCode.TARGET_ADDRESS_DIVERGENT,
                    f"intent target address {target.address} != resolved target {resolved_target}",
                )
        return
    if isinstance(intent, Relabel):
        if type(intent.source) is not NodeTarget or type(intent.destination) is not NodeTarget:
            raise _reject(
                ActionReconciliationRejectionCode.TARGET_ADDRESS_DIVERGENT,
                "Relabel source/destination must be exactly NodeTargets (a subclass could override "
                ".address)",
            )
        _require_structural_node_address(intent.source.address, "Relabel source address")
        _require_structural_node_address(resolved_target, "resolved target address")
        if intent.source.address != resolved_target:
            raise _reject(
                ActionReconciliationRejectionCode.TARGET_ADDRESS_DIVERGENT,
                f"Relabel source {intent.source.address} != resolved target {resolved_target}",
            )
        resolved_destination = rop.resolved_destination_address
        _require_structural_node_address(intent.destination.address, "Relabel destination address")
        _require_structural_node_address(resolved_destination, "resolved destination address")
        if intent.destination.address != resolved_destination:
            raise _reject(
                ActionReconciliationRejectionCode.RELOCATION_ENDPOINT_DIVERGENT,
                f"Relabel destination {intent.destination.address} != resolved destination "
                f"{resolved_destination}",
            )


def reconcile_action_family(
    rop: ResolvedOp,
    *,
    presented_projection: "JsonValue | None" = None,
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

    # Prove the outer carrier is EXACTLY the canonical ResolvedOp BEFORE reading any of its
    # (subclass-overridable) properties (sol pass-9): a subclass overriding `resolved_action_type`,
    # `intent`, etc. would otherwise raw-raise or forge a value before any guard runs.
    if type(rop) is not ResolvedOp:
        raise _reject(
            ActionReconciliationRejectionCode.ACTION_OWNER_UNTYPED,
            f"rop is not exactly a ResolvedOp: {type(rop).__name__}",
        )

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
        # Render only the type name for the untrusted `intent.kind`: a non-IntentKind value (e.g.
        # an oversized int) reaches this diagnostic, and `{intent.kind!r}` would raw-raise before a
        # typed rejection can be built (sol V2-rework-12 R5.1). `expected_kind` is a genuine enum.
        raise _reject(
            ActionReconciliationRejectionCode.INTENT_KIND_INCOHERENT,
            f"{variant_name} intent.kind of type {type(intent.kind).__name__} != canonical "
            f"{expected_kind!r}",
        )

    _check_contract_placement(intent)

    family, _facet = _intent_target_family_and_facet(intent)
    # The accepted map is specified over the typed OpType owner (`ops.py:72-79`), so a foreign
    # same-spelling StrEnum or a raw string must NOT be normalized through `str` into an accepted
    # key — that would defeat OpType's member-vs-member guarantee and also raise a raw error at
    # fresh extraction. Require the typed owner (sol pass-3 HIGH 1).
    op_type = rop.resolved_action_type
    if not isinstance(op_type, OpType):
        raise _reject(
            ActionReconciliationRejectionCode.ACTION_OWNER_UNTYPED,
            f"rop.resolved_action_type is not an OpType: {type(op_type).__name__}",
        )
    # The adapter also re-reads the nested AmendmentOp.op_type + LegalOperation.action owners;
    # type-guard them here so a foreign same-value enum / unhashable action cannot pass its
    # string-coercive parity or crash it (sol pass-3 HIGH 1).
    _require_typed_action_owners(rop)
    op_type_value = op_type.value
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

    # Reconcile the typed intent target/endpoint addresses against the op FIRST — this also
    # type-guards the intent's structural endpoints, so a corrupted intent fails closed with a
    # typed code here rather than raising a raw error inside the adapter's fresh extraction.
    _reconcile_addresses(rop, intent)

    # Freshly re-extract: acceptance rides on the adapter's read-set proof, not on any caller
    # mapping. UnrepresentableSubjectError (typed) propagates for an unprojectable op.
    fresh = extract_closed_executable_operation(rop)
    # Extraction NOT raising is not proof of a closed v0 member (sol pass-4 HIGH 1/2/3): the
    # neutral grammar (full LegalAddress ordinal/root semantics, non-empty op_id) and the v0
    # member-representability rule (a facet execution mode via `effective_target_special`, a
    # rich address, a facet/text family) are otherwise enforced only later at member assembly.
    # Run the SAME neutral gate here so a structural-address op carrying an `otsikko` special
    # override, or a malformed/rich projected address, fails closed typed rather than returning
    # a family. Its typed UnrepresentableSubjectError propagates.
    validate_closed_executable_projection(fresh)

    if presented_projection is not None:
        try:
            presented_hash = canonical_json_hash(presented_projection)
        except Exception as exc:  # noqa: BLE001 - evidence-only operand: ANY canonicalization
            # failure (incl. a hostile mapping whose iterator raises RuntimeError, sol pass-9) is a
            # typed malformed-operand rejection, never a raw escape. This operand is evidence, not
            # authority, so a broad conversion to the typed code is the correct fail-closed behavior.
            raise _reject(
                ActionReconciliationRejectionCode.MALFORMED_PRESENTED_PROJECTION,
                f"presented projection is not canonical JSON: {type(exc).__name__}",
            ) from exc
        if presented_hash != canonical_json_hash(fresh):
            raise _reject(
                ActionReconciliationRejectionCode.PRESENTED_PROJECTION_MISMATCH,
                "presented projection does not equal the fresh adapter projection",
            )

    if presented_action_family is not None:
        # Prove the operand is a genuine str BEFORE the equality (sol pass-9): a `__eq__`-lying
        # object that compares equal to the mapped value would else be accepted.
        if not isinstance(presented_action_family, str):
            raise _reject(
                ActionReconciliationRejectionCode.PRESENTED_CLAIM_FAMILY_MISMATCH,
                f"presented action_family is not a str: {type(presented_action_family).__name__}",
            )
        if presented_action_family != mapped.value:
            raise _reject(
                ActionReconciliationRejectionCode.PRESENTED_CLAIM_FAMILY_MISMATCH,
                f"presented action_family {presented_action_family!r} != mapped FI family "
                f"{mapped.value!r}",
            )

    return mapped
