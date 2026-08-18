"""Selected-family apply consumer for closed Finland member Replace bodies.

The consumer reads ``CanonicalIntent.Replace`` directly after a matching
``ADMITTED`` row.  It records a total apply account and does not write
serving legal state.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from lawvm.core.canonical_intent import IntentKind, NodeTarget, Replace
from lawvm.finland.amendment_member_admission import (
    FinlandMemberAdmissionAccount,
    FinlandMemberAdmissionDisposition,
)
from lawvm.finland.amendment_member_effect import (
    SEEDED_MEMBER_LABELS,
    FinlandAmendmentMemberEffect,
    FinlandAmendmentMemberEffectPopulation,
)
from lawvm.substrate.roots import leaf_hash


class FinlandMemberApplyDisposition(StrEnum):
    """Outcome of one selected-family apply attempt."""

    APPLIED = "applied"
    ADMISSION_REJECTED = "admission_rejected"
    BINDING_REJECTED = "binding_rejected"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class FinlandMemberApplyResult:
    """Non-authorizing apply account for one selected-family member."""

    label: str
    disposition: FinlandMemberApplyDisposition
    detail: str
    consumed_action_kind: str | None = None
    consumed_target_path: tuple[tuple[str, str], ...] | None = None

    def __post_init__(self) -> None:
        if type(self.detail) is not str or not self.detail.strip() or len(self.detail) > 400:
            raise ValueError("apply detail must be non-empty text of at most 400 characters")
        if self.disposition is FinlandMemberApplyDisposition.APPLIED:
            if self.consumed_action_kind != "replace" or self.consumed_target_path is None:
                raise ValueError("an applied row must name the consumed Replace target")
        elif self.consumed_action_kind is not None or self.consumed_target_path is not None:
            raise ValueError("a residual apply row cannot carry a consumed Replace")

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def wrote_serving_state(self) -> bool:
        return False


def apply_selected_family_replace(
    member: FinlandAmendmentMemberEffect,
    admission: FinlandMemberAdmissionAccount,
) -> FinlandMemberApplyResult:
    """Consume ``CanonicalIntent.Replace`` only after a matching ADMITTED row."""

    row = next((item for item in admission.rows if item.label == member.label), None)
    if row is None:
        return FinlandMemberApplyResult(
            label=member.label,
            disposition=FinlandMemberApplyDisposition.UNAVAILABLE,
            detail="admission account has no row for this member",
        )
    if row.member_identity != member.member_identity:
        return FinlandMemberApplyResult(
            label=member.label,
            disposition=FinlandMemberApplyDisposition.BINDING_REJECTED,
            detail="admission row is not bound to this member identity",
        )
    if row.disposition is not FinlandMemberAdmissionDisposition.ADMITTED:
        return FinlandMemberApplyResult(
            label=member.label,
            disposition=FinlandMemberApplyDisposition.ADMISSION_REJECTED,
            detail="selected-family apply remains withheld without an ADMITTED row",
        )
    action = member.action
    if (
        type(action) is not Replace
        or action.kind is not IntentKind.REPLACE
        or type(action.target) is not NodeTarget
        or action.target.address.leaf_kind() != "section"
        or action.target.address.leaf_label() != member.label
    ):
        return FinlandMemberApplyResult(
            label=member.label,
            disposition=FinlandMemberApplyDisposition.UNAVAILABLE,
            detail="member does not carry a closed CanonicalIntent.Replace",
        )
    _ = action.payload
    _ = action.contract
    return FinlandMemberApplyResult(
        label=member.label,
        disposition=FinlandMemberApplyDisposition.APPLIED,
        detail=(
            "consumed CanonicalIntent.Replace for the admitted member "
            "without writing serving legal state"
        ),
        consumed_action_kind=action.kind.value,
        consumed_target_path=tuple(action.target.address.path),
    )


@dataclass(frozen=True, slots=True)
class FinlandMemberApplyAccount:
    """Total source-order apply account for the two-member selected family."""

    population_root: str
    admission_root: str
    rows: tuple[FinlandMemberApplyResult, ...]
    coverage_total: int
    coverage_applied: int
    coverage_residual: int
    account_root: str = field(init=False)
    authorizes_mutation: bool = field(init=False, default=False)
    wrote_serving_state: bool = field(init=False, default=False)

    def __post_init__(self) -> None:
        if type(self.rows) is not tuple or len(self.rows) != 2:
            raise ValueError("apply account must cover exactly two members")
        if tuple(row.label for row in self.rows) != SEEDED_MEMBER_LABELS:
            raise ValueError("apply rows must follow seeded source order")
        if self.coverage_total != 2:
            raise ValueError("apply coverage total must be 2")
        applied = sum(
            1
            for row in self.rows
            if row.disposition is FinlandMemberApplyDisposition.APPLIED
        )
        if applied != self.coverage_applied:
            raise ValueError("applied coverage must match APPLIED rows")
        if self.coverage_applied + self.coverage_residual != 2:
            raise ValueError("apply coverage must partition the two members")
        object.__setattr__(self, "authorizes_mutation", False)
        object.__setattr__(self, "wrote_serving_state", False)
        object.__setattr__(
            self,
            "account_root",
            leaf_hash(
                "fi.amendment_member_apply.v1",
                {
                    "population_root": self.population_root,
                    "admission_root": self.admission_root,
                    "rows": [
                        {
                            "label": row.label,
                            "disposition": row.disposition.value,
                            "detail": row.detail,
                            "consumed_action_kind": row.consumed_action_kind,
                            "consumed_target_path": (
                                None
                                if row.consumed_target_path is None
                                else [list(step) for step in row.consumed_target_path]
                            ),
                        }
                        for row in self.rows
                    ],
                    "coverage_total": self.coverage_total,
                    "coverage_applied": self.coverage_applied,
                    "coverage_residual": self.coverage_residual,
                    "wrote_serving_state": False,
                },
            ),
        )


def apply_selected_family_in_source_order(
    population: FinlandAmendmentMemberEffectPopulation,
    admission: FinlandMemberAdmissionAccount,
) -> FinlandMemberApplyAccount:
    """Consume each member's Replace in seeded source order without a serving write."""

    rows = tuple(
        apply_selected_family_replace(member, admission) for member in population.members
    )
    applied = sum(
        1 for row in rows if row.disposition is FinlandMemberApplyDisposition.APPLIED
    )
    return FinlandMemberApplyAccount(
        population_root=population.population_root,
        admission_root=admission.account_root,
        rows=rows,
        coverage_total=2,
        coverage_applied=applied,
        coverage_residual=2 - applied,
    )
