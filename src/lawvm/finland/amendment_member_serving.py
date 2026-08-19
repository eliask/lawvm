"""Serving write for admitted selected-family CanonicalIntent.Replace bodies.

Activation binds the live amendment/parent ids to the typed source-formula
request route.  The write consumes ``member.action`` after an ``ADMITTED``
row and writes through ``tree_ops``.  It does not reconstruct the Replace
from late-waist intent or amendment ``lo`` action/target/payload fields.
The 2026/87 -> 2023/127 request remains the current qualified witness, not
a second serving-write dispatcher.
"""

from __future__ import annotations

import contextvars
from contextlib import contextmanager
from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum

from lawvm.core.canonical_intent import IntentKind, NodeTarget, Replace
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.tree_ops import replace_at_required, resolve
from lawvm.finland.amendment_member_admission import (
    FinlandMemberAdmissionAccount,
    FinlandMemberAdmissionDisposition,
)
from lawvm.finland.amendment_member_effect import (
    FinlandAmendmentMemberDisposition,
    FinlandAmendmentMemberEffect,
    FinlandAmendmentMemberEffectPopulation,
)
from lawvm.finland.amendment_member_prestate import (
    FinlandMemberPrestateDisposition,
    build_finland_member_exact_prestate,
)
from lawvm.finland.statute import ReplayState
from lawvm.finland.statute_id import engine_statute_id


class FinlandMemberServingDisposition(StrEnum):
    """One serving-write terminal for an admitted selected-family Replace."""

    APPLIED = "applied"
    IDEMPOTENT_NO_WRITE = "idempotent_no_write"
    FAILED_BEFORE_WRITE = "failed_before_write"
    FAILED_AFTER_WRITE = "failed_after_write"


@dataclass(frozen=True, slots=True)
class FinlandMemberServingWrite:
    """One selected-family serving-write account."""

    label: str
    disposition: FinlandMemberServingDisposition
    detail: str
    state: ReplayState
    landed_path: tuple[tuple[str, str], ...] | None
    legal_operation: LegalOperation | None

    def __post_init__(self) -> None:
        if type(self.detail) is not str or not self.detail.strip() or len(self.detail) > 400:
            raise ValueError("serving detail must be non-empty text of at most 400 characters")
        if self.disposition is FinlandMemberServingDisposition.APPLIED:
            if self.landed_path is None or self.legal_operation is None:
                raise ValueError("an applied serving write must name the landed Replace")
        elif self.disposition is FinlandMemberServingDisposition.IDEMPOTENT_NO_WRITE:
            if self.landed_path is None or self.legal_operation is not None:
                raise ValueError("an idempotent serving row names the slot and does not emit an operation")
        elif self.disposition is FinlandMemberServingDisposition.FAILED_BEFORE_WRITE:
            if self.legal_operation is not None:
                raise ValueError("a failed-before serving row cannot carry a landed operation")
        elif self.disposition is FinlandMemberServingDisposition.FAILED_AFTER_WRITE:
            if self.landed_path is None or self.legal_operation is None:
                raise ValueError("a failed-after serving row must keep the landed Replace")

    @property
    def wrote_serving_state(self) -> bool:
        return self.disposition in {
            FinlandMemberServingDisposition.APPLIED,
            FinlandMemberServingDisposition.FAILED_AFTER_WRITE,
        }

    @property
    def authorizes_mutation(self) -> bool:
        return False


@dataclass(frozen=True, slots=True)
class _FinlandSelectedFamilyServingScope:
    """Process-call serving activation. Apply request carriers cannot reconstruct it."""

    population: FinlandAmendmentMemberEffectPopulation
    admission: FinlandMemberAdmissionAccount


_SELECTED_FAMILY_SERVING_SCOPE: contextvars.ContextVar[_FinlandSelectedFamilyServingScope | None] = (
    contextvars.ContextVar(
        "lawvm_fi_selected_family_serving_scope",
        default=None,
    )
)


def selected_family_serving_is_active(
    *,
    amendment_id: str,
    target_statute_id: str,
    population: FinlandAmendmentMemberEffectPopulation | None,
    admission: FinlandMemberAdmissionAccount | None,
) -> bool:
    """True when the opted-in selected family may write at apply."""

    if population is None or admission is None:
        return False
    if not population.request.matches_route(
        amendment_id=engine_statute_id(amendment_id),
        parent_id=engine_statute_id(target_statute_id),
    ):
        return False
    if admission.population_root != population.population_root:
        return False
    expected = population.request.source_expression_request.expected_labels
    if type(expected) is not tuple or not expected:
        return False
    if admission.coverage_admitted != len(expected) or admission.coverage_residual != 0:
        return False
    admitted_labels = tuple(
        row.label for row in admission.rows if row.disposition is FinlandMemberAdmissionDisposition.ADMITTED
    )
    return admitted_labels == expected


@contextmanager
def _bind_selected_family_serving_scope(
    *,
    amendment_id: str,
    target_statute_id: str,
    population: FinlandAmendmentMemberEffectPopulation | None,
    admission: FinlandMemberAdmissionAccount | None,
) -> Iterator[_FinlandSelectedFamilyServingScope | None]:
    """Process-pipeline serving activation for this apply call only.

    This helper is not a public grant.  Saved admission accounts become
    serving input only if a caller imports this private binder.  The shipped
    ``process_muutoslaki`` path never rebinds caller-owned copies.
    """

    if selected_family_serving_is_active(
        amendment_id=amendment_id,
        target_statute_id=target_statute_id,
        population=population,
        admission=admission,
    ):
        assert population is not None
        assert admission is not None
        scope: _FinlandSelectedFamilyServingScope | None = _FinlandSelectedFamilyServingScope(
            population=population,
            admission=admission,
        )
    else:
        scope = None
    token = _SELECTED_FAMILY_SERVING_SCOPE.set(scope)
    try:
        yield scope
    finally:
        _SELECTED_FAMILY_SERVING_SCOPE.reset(token)


def current_selected_family_serving_scope() -> _FinlandSelectedFamilyServingScope | None:
    """Return the same-call serving scope, or None when serving is inactive."""

    return _SELECTED_FAMILY_SERVING_SCOPE.get()


def selected_family_serving_member(
    *,
    section_label: str,
    is_section_replace: bool,
    population: FinlandAmendmentMemberEffectPopulation,
    admission: FinlandMemberAdmissionAccount,
) -> FinlandAmendmentMemberEffect | None:
    """Return the admitted member for one serving section replace, or None."""

    if not is_section_replace or section_label not in population.request.source_expression_request.expected_labels:
        return None
    member = next(
        (item for item in population.members if item.label == section_label),
        None,
    )
    if member is None:
        return None
    if admission.population_root != population.population_root:
        return None
    if member.disposition is not FinlandAmendmentMemberDisposition.ACCEPTED:
        return None
    row = next((item for item in admission.rows if item.label == section_label), None)
    if row is None or row.member_identity != member.member_identity:
        return None
    if row.disposition is not FinlandMemberAdmissionDisposition.ADMITTED:
        return None
    return member


def apply_selected_family_serving_replace(
    state: ReplayState,
    member: FinlandAmendmentMemberEffect,
    *,
    op_id: str,
    sequence: int,
    affected_work_id: str,
) -> FinlandMemberServingWrite:
    """Write one admitted Replace onto the live tree from member action."""

    if type(state) is not ReplayState:
        raise TypeError("serving write requires ReplayState")
    action = member.action
    if (
        type(action) is not Replace
        or action.kind is not IntentKind.REPLACE
        or type(action.target) is not NodeTarget
        or action.target.address.leaf_kind() != "section"
        or action.target.address.leaf_label() != member.label
    ):
        raise ValueError("serving write requires a closed section CanonicalIntent.Replace")
    payload = action.payload
    if type(payload) is not IRNode:
        raise TypeError("serving Replace payload must be exactly IRNode")
    if payload.kind is not IRNodeKind.SECTION or str(payload.label or "") != member.label:
        raise ValueError("serving Replace payload does not match the admitted member")
    if member.correspondence is not None:
        digest = structural_subtree_hash(payload)
        expected = member.correspondence.semantic_ir_hash
        if expected.startswith("sha256:"):
            expected = expected[7:]
        if digest != expected:
            raise ValueError("serving Replace payload digest does not match correspondence")
    facts = build_finland_member_exact_prestate(
        member=member,
        affected_work_id=engine_statute_id(affected_work_id),
        affected_tree=state.ir,
    )
    if facts.disposition is not FinlandMemberPrestateDisposition.VERIFIED or facts.resolved_path is None:
        return FinlandMemberServingWrite(
            label=member.label,
            disposition=FinlandMemberServingDisposition.FAILED_BEFORE_WRITE,
            detail="serving write cannot resolve unique occupancy for the admitted member",
            state=state,
            landed_path=None,
            legal_operation=None,
        )
    landed_path = facts.resolved_path
    occupant = resolve(state.ir, landed_path)
    if occupant is not None and structural_subtree_hash(occupant) == structural_subtree_hash(payload):
        return FinlandMemberServingWrite(
            label=member.label,
            disposition=FinlandMemberServingDisposition.IDEMPOTENT_NO_WRITE,
            detail="admitted Replace payload already occupies the unique slot",
            state=state,
            landed_path=landed_path,
            legal_operation=None,
        )
    new_ir = replace_at_required(state.ir, landed_path, payload)
    new_state = state.with_ir(new_ir)
    legal_operation = LegalOperation(
        op_id=op_id,
        sequence=sequence,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=landed_path),
        payload=payload,
        snapshot_ownership="complete_subtree",
    )
    return FinlandMemberServingWrite(
        label=member.label,
        disposition=FinlandMemberServingDisposition.APPLIED,
        detail="wrote admitted CanonicalIntent.Replace at the unique occupied slot",
        state=new_state,
        landed_path=landed_path,
        legal_operation=legal_operation,
    )


def selected_family_serving_write_after_audit(
    write: FinlandMemberServingWrite,
    *,
    audit_violated: bool,
) -> FinlandMemberServingWrite:
    """Keep a landed Replace and retarget it when the post-write audit fails."""

    if not audit_violated:
        return write
    if write.disposition is not FinlandMemberServingDisposition.APPLIED:
        raise ValueError("only an applied serving write can fail after write")
    return FinlandMemberServingWrite(
        label=write.label,
        disposition=FinlandMemberServingDisposition.FAILED_AFTER_WRITE,
        detail="selected-family serving Replace failed audit after write",
        state=write.state,
        landed_path=write.landed_path,
        legal_operation=write.legal_operation,
    )
