"""``op_dual_apply`` — a DERIVED operation-projection-consistency check (roadmap T3.2).

EPISTEMIC ROLE (review B1a — DEMOTED from "proof basis" to a derived consistency check)
---------------------------------------------------------------------------------------
The two-independent-paths ``REFERENCE_EXACT`` promotion rests on two DISTINCT-lowering-id paths
agreeing on the OPERATION TUPLE ``(action, target, payload)`` under the declared inert quotient.
This dual-apply is a DERIVED consistency check over that already-established operation equality,
NOT independent state evidence:

  once two ops are equal on the fields the pure apply consumes (action, target, payload), the
  applier is DETERMINISTIC, so ``F(o_src) == F(o_ref)`` holds BY CONSTRUCTION — a matching
  sentinel state + receipt then adds NO independent information.

It is retained (never deleted) as a cheap, deterministic guard that RE-EXPRESSES the same
operation-tuple equality as a state+receipt projection — labelled
:data:`DERIVED_OPERATION_PROJECTION_CONSISTENT`. It catches the same class of "wrong op, same
final text" pairing the operation-tuple check catches, but it is a CONSISTENCY re-derivation of
that check, not a second, independent proof:

  * an INSERT of a new ``5 §`` (the slot was empty) vs a REPLACE of an existing ``5 §`` (the
    slot was occupied) both leave "``5 § …``" as the final text, yet they are different acts;
  * a REPEAL of ``5 §`` and a REPLACE of ``5 §`` differ only in the final state.

Each op is applied to a canonical single-slot sentinel document reflecting the op's OWN declared
precondition; the two are ``equivalent`` iff they reach an IDENTICAL final state AND an IDENTICAL
mutation receipt. A different final state (wrong target / repeal-vs-replace) or a different
receipt (insert-vs-replace on the same target and payload) fails the projection consistency.

INDEPENDENCE IS BY LINEAGE (Sol §4.2), NOT BY id STRING
-------------------------------------------------------
``independently_lowered`` is decided by the TYPED lineage-disjointness predicate
:func:`lawvm.core.lowering_lineage.lineage_independent` over the two paths' DECLARED
engine-lineage component classes — NOT by comparing two ``lowering_id`` strings. Two arbitrary
unequal id strings no longer suffice: a pair that shares an acquisition/lowering component is a
typed :class:`~lawvm.core.lowering_lineage.LineageDependent` verdict, so ``independently_lowered``
is False even when the id strings differ. The full verdict is carried on the receipt so a caller
can fold it into evidence.

FIREWALL (do NOT relax)
-----------------------
This is a SELF-CONTAINED, second, independent applier. It imports ONLY the stdlib and the pure,
engine-free typed-lineage predicate (:mod:`lawvm.core.lowering_lineage`) — it NEVER calls lawvm's
amendment / PIT apply engine (calling the same engine twice is not two independent paths). It has
no floats in any hashed record (every carrier is strings/enums). It knows NOTHING of the
inert-encoding fold quotient: byte-exact payload comparison is the contract here, and the FI
promotion layer canonicalizes payloads through the declared ``text_equivalence`` quotient BEFORE
building the ops (keeping the fold reuse in one place).
"""
import hashlib
from collections.abc import Hashable
from dataclasses import dataclass
from typing import Protocol

from lawvm.core.lowering_lineage import (
    LineageIndependenceVerdict,
    LineageIndependent,
    LoweringLineage,
    lineage_independent,
)

__all__ = [
    "DERIVED_OPERATION_PROJECTION_CONSISTENT",
    "SUPPORTED_ACTIONS",
    "SupportedOp",
    "MutationReceipt",
    "SentinelState",
    "AppliedOp",
    "ResidualOutcome",
    "DualApplyReceipt",
    "apply_supported_op",
    "dual_apply_equivalent",
]

#: The EPISTEMIC ROLE LABEL of this check (review B1a): a deterministic projection-consistency
#: re-derivation over an ALREADY-established operation-tuple equality — NOT an independent
#: sentinel-state proof. A ``DualApplyReceipt.equivalent`` verdict means the source and reference
#: ops project to a consistent state+receipt, which (given they were already found equal on
#: action/target/payload) is a determinism corollary, not new evidence.
DERIVED_OPERATION_PROJECTION_CONSISTENT = "derived_operation_projection_consistent"

#: The op slice this pure applier supports. Anything else is a typed residual (never a
#: fallback into a richer engine — the WHOLE point is a small, auditable second applier).
SUPPORTED_ACTIONS: tuple[str, ...] = ("replace", "insert", "repeal")

class SupportedOp(Protocol):
    """Structural contract an op must satisfy to be dual-applied.

    Deliberately a ``Protocol`` (not a concrete import) so ``op_dual_apply`` stays in
    ``lawvm.core`` with ZERO dependency on any frontend's executable-op type — the FI
    ``ExecutableHEOp`` satisfies it structurally, and so may any future frontend's.
    ``target`` is any hashable legal-address value with a stable ``str()`` rendering.
    Declared as read-only properties so a frozen carrier whose ``target`` is a NARROWER type
    (e.g. the FI ``ExecutableHEOp``'s ``LegalAddress``) still satisfies the protocol.
    """

    @property
    def action(self) -> str: ...
    @property
    def target(self) -> Hashable: ...
    @property
    def payload(self) -> str | None: ...
    @property
    def lowering_id(self) -> str: ...


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MutationReceipt:
    """HOW a sentinel op reached its final state — the mutation's audit fingerprint.

    ``precondition``/``postcondition`` capture the slot occupancy the op DECLARES it acts on:
    a REPLACE overwrites an ``occupied`` slot, an INSERT fills an ``empty`` one, a REPEAL
    empties an ``occupied`` one. Two ops with the same final state but different receipts
    (insert-vs-replace) are NOT equivalent — the receipt is what catches "wrong verb, same
    final text".
    """

    action: str
    target: str
    precondition: str  # "occupied | empty"
    postcondition: str  # "present | absent"

    def render(self) -> str:
        return f"{self.action}|{self.target}|{self.precondition}->{self.postcondition}"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SentinelState:
    """The canonical final state of the sentinel document after an op — a sorted slot set.

    Each slot is ``(target, payload)``; a repealed slot is simply absent. Byte-exact payload
    identity is the contract (the fold quotient is applied upstream), so a payload difference
    the inert quotient did NOT close makes the states differ.
    """

    slots: tuple[tuple[str, str], ...]

    def render(self) -> str:
        return ";".join(f"{t}\x1f{p}" for t, p in self.slots)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AppliedOp:
    """The outcome of applying one supported op to its canonical precondition sentinel."""

    state: SentinelState
    receipt: MutationReceipt

    def digest(self) -> str:
        """A stable hash folding BOTH the final state and the mutation receipt.

        Two ops share a digest iff they reach the SAME final state via the SAME mutation
        receipt — the exact conjunction the promotion rule requires (identical canonical
        state AND identical mutation receipt).
        """
        blob = self.receipt.render() + "\x00" + self.state.render()
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ResidualOutcome:
    """A TYPED residual: an op could not be applied (unsupported / malformed).

    Carries a closed ``code`` instead of returning a bare ``str`` across the
    apply boundary — the residual is a typed carrier, not an untyped one.
    """

    code: str


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class DualApplyReceipt:
    """The verdict of dual-applying a source op and a reference op.

    ``source_result_digest`` / ``reference_result_digest`` are the per-op state+receipt
    digests (equal iff the two ops project consistently). ``independence_verdict`` is the TYPED
    lineage-disjointness verdict (Sol §4.2): the two paths are independent IFF their declared
    engine-lineage component-class sets are disjoint. ``independently_lowered`` is the boolean
    projection of that verdict (True iff :class:`LineageIndependent`) — a shared component makes
    it False even when the ``lowering_id`` strings differ, which is the whole point (two arbitrary
    unequal id strings no longer suffice). ``equivalent`` is the DERIVED projection-consistency
    verdict (see the module docstring: a determinism corollary of operation-tuple equality, not an
    independent proof); ``residual_code`` names the inconsistency (or a malformed op) when
    ``equivalent`` is False, else ``None``.
    """

    source_result_digest: str
    reference_result_digest: str
    independence_verdict: LineageIndependenceVerdict
    independently_lowered: bool
    equivalent: bool
    residual_code: str | None


#: Digest stand-in for an op that could not be applied at all (unsupported / malformed).
_NULL_DIGEST = hashlib.sha256(b"\x00op_dual_apply::inapplicable").hexdigest()


def apply_supported_op(op: SupportedOp) -> "AppliedOp | ResidualOutcome":  # pep649-forward-ref: runtime-name / icontract
    """Apply ONE supported op to its canonical precondition sentinel.

    Returns an :class:`AppliedOp` on success, or a typed :class:`ResidualOutcome` when the op is
    not in the supported ``replace`` / ``insert`` / ``repeal`` slice or is malformed (a
    replace/insert with no payload; a repeal carrying a body; an empty target). Never raises on
    odd input and never falls back to a richer engine.
    """
    action = op.action
    if action not in SUPPORTED_ACTIONS:
        return ResidualOutcome(code="unsupported_action")
    target = str(op.target)
    if not target:
        return ResidualOutcome(code="empty_target")
    payload = op.payload
    if action in ("replace", "insert"):
        if payload is None:
            return ResidualOutcome(code="missing_payload")
        precondition = "occupied" if action == "replace" else "empty"
        return AppliedOp(
            state=SentinelState(slots=((target, payload),)),
            receipt=MutationReceipt(action=action, target=target, precondition=precondition, postcondition="present"),
        )
    # repeal: no body; empties an occupied slot.
    if payload is not None:
        return ResidualOutcome(code="repeal_carries_payload")
    return AppliedOp(
        state=SentinelState(slots=()),
        receipt=MutationReceipt(action=action, target=target, precondition="occupied", postcondition="absent"),
    )


def dual_apply_equivalent(
    source_op: SupportedOp,
    reference_op: SupportedOp,
    *,
    source_lineage: LoweringLineage,
    reference_lineage: LoweringLineage,
) -> DualApplyReceipt:
    """Dual-apply a source op and a reference op; report structural equivalence + independence.

    Each op is applied INDEPENDENTLY to its own canonical precondition sentinel. The two are
    equivalent iff they reach the SAME final state AND the SAME mutation receipt (so
    insert-vs-replace, repeal-vs-replace, and wrong-target pairs all fail even when they would
    render the same final fragment). When either op is unsupported/malformed the pair is a
    typed residual carrying that op's code.

    Independence is decided by the TYPED lineage-disjointness predicate (Sol §4.2) over the two
    paths' DECLARED engine-lineage component classes (``source_lineage`` / ``reference_lineage``),
    NOT by comparing the ops' ``lowering_id`` strings: a pair sharing an acquisition/lowering
    component is ``independently_lowered = False`` even when the id strings differ.
    """
    independence_verdict = lineage_independent(source_lineage, reference_lineage)
    independently_lowered = isinstance(independence_verdict, LineageIndependent)
    src = apply_supported_op(source_op)
    ref = apply_supported_op(reference_op)
    if isinstance(src, ResidualOutcome) or isinstance(ref, ResidualOutcome):
        residual = src if isinstance(src, ResidualOutcome) else ref
        return DualApplyReceipt(
            source_result_digest=_NULL_DIGEST,
            reference_result_digest=_NULL_DIGEST,
            independence_verdict=independence_verdict,
            independently_lowered=independently_lowered,
            equivalent=False,
            residual_code=residual.code if isinstance(residual, ResidualOutcome) else "inapplicable",
        )
    equal_state = src.state == ref.state
    equal_receipt = src.receipt == ref.receipt
    equivalent = equal_state and equal_receipt
    residual_code: str | None
    if equivalent:
        residual_code = None
    elif not equal_state:
        residual_code = "final_state_disagreement"
    else:
        residual_code = "mutation_receipt_disagreement"
    return DualApplyReceipt(
        source_result_digest=src.digest(),
        reference_result_digest=ref.digest(),
        independence_verdict=independence_verdict,
        independently_lowered=independently_lowered,
        equivalent=equivalent,
        residual_code=residual_code,
    )
