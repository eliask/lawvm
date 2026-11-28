"""Typed pre-lowering closure for Finland whole-unit replacements.

This module owns the one proposition-specific payload closure shared by the
incumbent lowerer and the later source-effect observation seam.  The closure
is a detached value: it does not retain a live tree, an operation object, or a
late ``ResolvedOp``.  The incumbent projection below is the only compatibility
write-back to the mutable ``AmendmentOp`` shell.
"""

from dataclasses import dataclass, replace as dc_replace
from enum import StrEnum
from typing import cast

from lawvm.core.canonical_intent import (
    CoverageMode,
    ExecutionContract,
    IntentKind,
    NodeTarget,
    Replace,
    _IRNodeLike,
)
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.occupancy import OccupancyPolicy
from lawvm.core.payload_elaboration import PayloadCompletenessWitness
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.group_ops import _GroupTargetView
from lawvm.finland.helpers import _norm_num_token
from lawvm.finland.ops import AmendmentOp, OpType

_COMPLETE_PAYLOAD_AFTER_VACATING_RELABEL_RULE_ID = (
    "fi.elaboration.complete_payload_after_vacating_relabel.v1"
)


class FinlandPreLowerReplaceClosureStatus(StrEnum):
    """Disposition of the typed whole-unit payload closure."""

    CLOSED = "closed"
    NOT_APPLICABLE = "not_applicable"
    BLOCKED = "blocked"


class FinlandPreLowerReplaceClosureReason(StrEnum):
    """Stable reasons for a closure that cannot provide a complete payload."""

    MISSING_OPERATION = "missing_operation"
    COMPETING_WRITER = "competing_writer"
    OWNERSHIP_NOT_CLOSED = "ownership_not_closed"
    DUPLICATE_OWNERSHIP = "duplicate_ownership"
    AMBIGUOUS_OWNERSHIP = "ambiguous_ownership"
    UNSUPPORTED_TARGET = "unsupported_target"
    PAYLOAD_NOT_CLOSED = "payload_not_closed"
    CONFLICTING_PAYLOAD = "conflicting_payload"


class FinlandWholeUnitPayloadOwnershipDisposition(StrEnum):
    """Typed source/elaboration disposition for one payload owner."""

    SINGLE_OWNER = "single_owner"
    VACATING_RELABEL_OWNER = "vacating_relabel_owner"
    NOT_OWNER = "not_owner"
    DUPLICATE_OWNER = "duplicate_owner"
    AMBIGUOUS = "ambiguous"


@dataclass(frozen=True, slots=True)
class FinlandWholeUnitPayloadOwnership:
    """Detached ownership fact supplied by a typed relation producer."""

    disposition: FinlandWholeUnitPayloadOwnershipDisposition
    population_count: int
    owner_count: int

    def __post_init__(self) -> None:
        if not isinstance(
            self.disposition,
            FinlandWholeUnitPayloadOwnershipDisposition,
        ):
            raise TypeError(
                "payload ownership disposition must be "
                "FinlandWholeUnitPayloadOwnershipDisposition"
            )
        if type(self.population_count) is not int or self.population_count < 0:
            raise ValueError("payload ownership population_count must be a non-negative int")
        if type(self.owner_count) is not int or self.owner_count < 0:
            raise ValueError("payload ownership owner_count must be a non-negative int")
        if self.owner_count > self.population_count:
            raise ValueError(
                "payload ownership owner_count cannot exceed population_count"
            )
        if self.disposition is FinlandWholeUnitPayloadOwnershipDisposition.SINGLE_OWNER:
            if self.population_count != 1 or self.owner_count != 1:
                raise ValueError(
                    "single-owner payload ownership requires population_count=1 and "
                    "owner_count=1"
                )
        elif self.disposition is FinlandWholeUnitPayloadOwnershipDisposition.VACATING_RELABEL_OWNER:
            if self.population_count != 2 or self.owner_count != 1:
                raise ValueError(
                    "vacating-relabel ownership requires population_count=2 and "
                    "owner_count=1"
                )
        elif self.disposition is FinlandWholeUnitPayloadOwnershipDisposition.NOT_OWNER:
            if self.owner_count != 0:
                raise ValueError("not-owner payload ownership requires owner_count=0")
        elif self.disposition is FinlandWholeUnitPayloadOwnershipDisposition.DUPLICATE_OWNER:
            if self.population_count < 2 or self.owner_count < 2:
                raise ValueError(
                    "duplicate payload ownership requires at least two population and "
                    "owner members"
                )
        elif self.disposition is FinlandWholeUnitPayloadOwnershipDisposition.AMBIGUOUS:
            if self.population_count == 0 or self.owner_count != 0:
                raise ValueError(
                    "ambiguous payload ownership requires a non-empty population and "
                    "zero owner members"
                )

    @property
    def is_closed_owner(self) -> bool:
        """Whether this fact closes one admitted whole-unit payload owner."""

        return self.disposition in {
            FinlandWholeUnitPayloadOwnershipDisposition.SINGLE_OWNER,
            FinlandWholeUnitPayloadOwnershipDisposition.VACATING_RELABEL_OWNER,
        }


@dataclass(frozen=True, slots=True)
class FinlandPreLowerReplaceClosure:
    """Detached typed result of the Finland whole-unit payload closure.

    A closed ``INSERT`` result with no intent preserves the incumbent-only
    compatibility projection; a future source-effect consumer must require a
    real ``Replace`` intent rather than treating that insert shell as semantic
    authority.
    """

    disposition: FinlandPreLowerReplaceClosureStatus
    payload: IRNode | None = None
    target: LegalAddress | None = None
    intent: Replace | None = None
    provenance_rule_id: str | None = None
    reason: FinlandPreLowerReplaceClosureReason | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.disposition, FinlandPreLowerReplaceClosureStatus):
            raise TypeError("closure disposition must be FinlandPreLowerReplaceClosureStatus")
        if self.disposition is FinlandPreLowerReplaceClosureStatus.CLOSED:
            if type(self.payload) is not IRNode:
                raise TypeError("closed payload closure requires an IRNode")
            if type(self.target) is not LegalAddress:
                raise TypeError("closed payload closure requires a LegalAddress target")
            if self.intent is not None and type(self.intent) is not Replace:
                raise TypeError("closed payload closure intent must be Replace when present")
            if self.intent is not None:
                if self.intent.payload != self.payload:
                    raise ValueError(
                        "closed payload closure intent payload must equal closure payload"
                    )
                if type(self.intent.target) is not NodeTarget:
                    raise TypeError(
                        "closed payload closure Replace intent requires a NodeTarget"
                    )
                if self.intent.target.address != self.target:
                    raise ValueError(
                        "closed payload closure intent target must equal closure target"
                    )
                expected_contract = ExecutionContract(
                    occupancy=OccupancyPolicy.same_slot_replace(),
                    coverage=CoverageMode.EXACT,
                )
                if self.intent.contract != expected_contract:
                    raise ValueError(
                        "closed payload closure Replace intent contract is inconsistent"
                    )
            if self.reason is not None:
                raise ValueError("closed payload closure cannot carry a blocking reason")
        elif self.payload is not None or self.target is not None or self.intent is not None:
            raise ValueError("non-closed payload closure cannot carry semantic payload")
        if self.disposition is not FinlandPreLowerReplaceClosureStatus.CLOSED:
            if self.reason is None:
                raise ValueError("non-closed payload closure requires a stable reason")
            if self.provenance_rule_id is not None:
                raise ValueError("non-closed payload closure cannot carry provenance")
        if self.provenance_rule_id is not None:
            if type(self.provenance_rule_id) is not str:
                raise TypeError("provenance_rule_id must be a string when present")
            if not self.provenance_rule_id.strip():
                raise ValueError("provenance_rule_id must be non-blank when present")


def build_pre_lower_replace_closure(
    op: AmendmentOp,
    *,
    ownership: FinlandWholeUnitPayloadOwnership,
    muutos_ir: IRNode | None,
    payload_completeness: PayloadCompletenessWitness | None,
    target_unit_kind: str,
    target_norm: str,
) -> FinlandPreLowerReplaceClosure:
    """Build the shared pure closure used before incumbent lowering.

    Ownership is an explicit typed input from a source/elaboration relation.
    No group scan or object-identity classification occurs here.  No target
    lookup or semantic recovery occurs here; all other inputs are typed
    snapshots already produced by the Finland elaboration boundary.  A
    non-closed result leaves the incumbent operation untouched.
    """

    if type(ownership) is not FinlandWholeUnitPayloadOwnership:
        raise TypeError(
            "ownership must be FinlandWholeUnitPayloadOwnership"
        )
    lo = op.lo
    if lo is None:
        return FinlandPreLowerReplaceClosure(
            disposition=FinlandPreLowerReplaceClosureStatus.NOT_APPLICABLE,
            reason=FinlandPreLowerReplaceClosureReason.MISSING_OPERATION,
        )
    target_view = _GroupTargetView.from_amendment_op(op)
    expected_kind = {
        "section": IRNodeKind.SECTION,
        "chapter": IRNodeKind.CHAPTER,
        "part": IRNodeKind.PART,
    }.get(target_unit_kind)
    if not ownership.is_closed_owner:
        ownership_reason = {
            FinlandWholeUnitPayloadOwnershipDisposition.NOT_OWNER: (
                FinlandPreLowerReplaceClosureStatus.NOT_APPLICABLE,
                FinlandPreLowerReplaceClosureReason.OWNERSHIP_NOT_CLOSED,
            ),
            FinlandWholeUnitPayloadOwnershipDisposition.DUPLICATE_OWNER: (
                FinlandPreLowerReplaceClosureStatus.BLOCKED,
                FinlandPreLowerReplaceClosureReason.DUPLICATE_OWNERSHIP,
            ),
            FinlandWholeUnitPayloadOwnershipDisposition.AMBIGUOUS: (
                FinlandPreLowerReplaceClosureStatus.BLOCKED,
                FinlandPreLowerReplaceClosureReason.AMBIGUOUS_OWNERSHIP,
            ),
        }.get(
            ownership.disposition,
            (
                FinlandPreLowerReplaceClosureStatus.BLOCKED,
                FinlandPreLowerReplaceClosureReason.OWNERSHIP_NOT_CLOSED,
            ),
        )
        return FinlandPreLowerReplaceClosure(
            disposition=ownership_reason[0],
            reason=ownership_reason[1],
        )
    if (
        expected_kind is None
        or target_view.unit_kind != target_unit_kind
        or op.op_type not in {OpType.REPLACE, OpType.INSERT}
        or target_view.paragraph is not None
        or bool(target_view.item)
        or bool(target_view.subitem)
        or bool(target_view.special)
    ):
        return FinlandPreLowerReplaceClosure(
            disposition=FinlandPreLowerReplaceClosureStatus.NOT_APPLICABLE,
            reason=FinlandPreLowerReplaceClosureReason.UNSUPPORTED_TARGET,
        )
    if (
        muutos_ir is None
        or muutos_ir.kind is not expected_kind
        or _norm_num_token(muutos_ir.label or "") != _norm_num_token(target_norm)
        or payload_completeness is None
        or payload_completeness.kind != "complete"
        or payload_completeness.tail_policy != "replace_if_target_scope_requires"
    ):
        return FinlandPreLowerReplaceClosure(
            disposition=FinlandPreLowerReplaceClosureStatus.BLOCKED,
            reason=FinlandPreLowerReplaceClosureReason.PAYLOAD_NOT_CLOSED,
        )
    if lo.payload is not None and lo.payload != muutos_ir:
        return FinlandPreLowerReplaceClosure(
            disposition=FinlandPreLowerReplaceClosureStatus.BLOCKED,
            reason=FinlandPreLowerReplaceClosureReason.CONFLICTING_PAYLOAD,
        )

    provenance_rule_id: str | None = None
    if (
        ownership.disposition
        is FinlandWholeUnitPayloadOwnershipDisposition.VACATING_RELABEL_OWNER
    ):
        provenance_rule_id = _COMPLETE_PAYLOAD_AFTER_VACATING_RELABEL_RULE_ID

    intent = None
    if op.op_type is OpType.REPLACE:
        intent = Replace(
            kind=IntentKind.REPLACE,
            target=NodeTarget(lo.target),
            payload=cast(_IRNodeLike, muutos_ir),
            contract=ExecutionContract(
                occupancy=OccupancyPolicy.same_slot_replace(),
                coverage=CoverageMode.EXACT,
            ),
        )
    return FinlandPreLowerReplaceClosure(
        disposition=FinlandPreLowerReplaceClosureStatus.CLOSED,
        payload=muutos_ir,
        target=lo.target,
        intent=intent,
        provenance_rule_id=provenance_rule_id,
    )


def project_pre_lower_replace_closure(
    op: AmendmentOp,
    closure: FinlandPreLowerReplaceClosure,
    *,
    target_live_node: IRNode | None = None,
    target_unit_kind: str | None = None,
    target_norm: str | None = None,
    payload_completeness: PayloadCompletenessWitness | None = None,
) -> AmendmentOp:
    """Project a closed result into the incumbent compatibility shell.

    The optional live-target inputs are deliberately confined to this
    compatibility projection.  They preserve the incumbent section snapshot
    transport markers without making live prestate part of the detached source
    closure or its canonical intent.
    """

    if (
        closure.disposition is not FinlandPreLowerReplaceClosureStatus.CLOSED
        or closure.payload is None
        or op.lo is None
    ):
        return op
    transport_context = (target_unit_kind, target_norm, payload_completeness)
    if (
        target_live_node is not None
        or any(value is not None for value in transport_context)
    ) and not all(value is not None for value in transport_context):
        raise TypeError(
            "incumbent payload transport projection requires all target context inputs"
        )
    canonical_payload = closure.payload
    named_ownership = None
    if all(value is not None for value in transport_context):
        if target_unit_kind is None:
            raise AssertionError("invariant violated: target_unit_kind is not None")
        if target_norm is None:
            raise AssertionError("invariant violated: target_norm is not None")
        if payload_completeness is None:
            raise AssertionError("invariant violated: payload_completeness is not None")
        if target_live_node is not None:
            exact_occupied_section_replace = (
                target_unit_kind == "section"
                and op.op_type is OpType.REPLACE
                and target_live_node.kind is IRNodeKind.SECTION
                and _norm_num_token(target_live_node.label or "")
                == _norm_num_token(target_norm)
            )
        else:
            exact_occupied_section_replace = False
        if exact_occupied_section_replace:
            from lawvm.core.timeline_occurrence import name_timeline_snapshot_ownership

            named_ownership = name_timeline_snapshot_ownership(
                content=canonical_payload,
                completeness_kind=payload_completeness.kind,
                tail_policy=payload_completeness.tail_policy,
            )
    lo = op.lo
    if closure.provenance_rule_id is not None:
        lo = dc_replace(
            lo,
            provenance_tags=tuple(
                dict.fromkeys((*lo.provenance_tags, closure.provenance_rule_id))
            ),
        )
    if named_ownership is not None:
        lo = dc_replace(lo, snapshot_ownership=named_ownership.value)
    return dc_replace(op, lo=dc_replace(lo, payload=canonical_payload))


__all__ = [
    "FinlandPreLowerReplaceClosure",
    "FinlandPreLowerReplaceClosureReason",
    "FinlandPreLowerReplaceClosureStatus",
    "FinlandWholeUnitPayloadOwnership",
    "FinlandWholeUnitPayloadOwnershipDisposition",
    "build_pre_lower_replace_closure",
    "project_pre_lower_replace_closure",
]
