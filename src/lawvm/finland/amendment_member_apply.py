"""Selected-family apply consumer for closed Finland member Replace bodies.

The consumer reads ``CanonicalIntent.Replace`` directly.  It refuses to write
unless the matching admission row is ``ADMITTED``.  Serving remains withheld
because admission currently never emits that terminal.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from lawvm.core.canonical_intent import IntentKind, NodeTarget, Replace
from lawvm.finland.amendment_member_admission import (
    FinlandMemberAdmissionAccount,
    FinlandMemberAdmissionDisposition,
)
from lawvm.finland.amendment_member_effect import FinlandAmendmentMemberEffect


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

    def __post_init__(self) -> None:
        if type(self.detail) is not str or not self.detail.strip() or len(self.detail) > 400:
            raise ValueError("apply detail must be non-empty text of at most 400 characters")

    @property
    def authorizes_mutation(self) -> bool:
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
    ):
        return FinlandMemberApplyResult(
            label=member.label,
            disposition=FinlandMemberApplyDisposition.UNAVAILABLE,
            detail="member does not carry a closed CanonicalIntent.Replace",
        )
    return FinlandMemberApplyResult(
        label=member.label,
        disposition=FinlandMemberApplyDisposition.ADMISSION_REJECTED,
        detail=(
            "ADMITTED rows are not yet consumed by source-order apply; "
            "serving activation remains withheld"
        ),
    )
