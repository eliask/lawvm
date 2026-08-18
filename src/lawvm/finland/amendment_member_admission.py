"""Phase-local admission for a closed Finland member-effect population.

This checker validates an already-closed Packet 2 population against exact
subject and prestate facts.  It does not choose the candidate, call the
executor, accept a portable permit, or reparse source.  Serving remains
withheld until a later consumer cutover.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from lawvm.finland.amendment_member_effect import (
    SEEDED_MEMBER_LABELS,
    FinlandAmendmentMemberDisposition,
    FinlandAmendmentMemberEffectPopulation,
)
from lawvm.finland.amendment_member_effect_check import (
    check_finland_amendment_member_effect_population,
)
from lawvm.substrate.roots import leaf_hash


class FinlandMemberAdmissionDisposition(StrEnum):
    """One admission terminal for one already-closed member effect."""

    ADMITTED = "admitted"
    ADMISSION_REJECTED = "admission_rejected"
    BINDING_REJECTED = "binding_rejected"
    PRESTATE_UNAVAILABLE = "prestate_unavailable"
    POPULATION_UNAVAILABLE = "population_unavailable"


@dataclass(frozen=True, slots=True)
class FinlandMemberAdmissionRow:
    """Admission outcome for one seeded member."""

    label: str
    member_identity: str
    member_effect_root: str
    disposition: FinlandMemberAdmissionDisposition
    detail: str

    def __post_init__(self) -> None:
        if self.label not in SEEDED_MEMBER_LABELS:
            raise ValueError("admission row label is outside the seeded universe")
        if type(self.detail) is not str or not self.detail.strip() or len(self.detail) > 400:
            raise ValueError("admission detail must be non-empty text of at most 400 characters")


@dataclass(frozen=True, slots=True)
class FinlandMemberAdmissionAccount:
    """Total admission account for the two-member selected family."""

    population_root: str
    rows: tuple[FinlandMemberAdmissionRow, ...]
    coverage_total: int
    coverage_admitted: int
    coverage_residual: int
    account_root: str = field(init=False)
    authorizes_mutation: bool = field(init=False, default=False)

    def __post_init__(self) -> None:
        if type(self.rows) is not tuple or len(self.rows) != 2:
            raise ValueError("admission must account for exactly two members")
        if tuple(row.label for row in self.rows) != SEEDED_MEMBER_LABELS:
            raise ValueError("admission rows must follow seeded source order")
        if self.coverage_total != 2:
            raise ValueError("admission coverage total must be 2")
        admitted = sum(
            1
            for row in self.rows
            if row.disposition is FinlandMemberAdmissionDisposition.ADMITTED
        )
        if admitted != self.coverage_admitted:
            raise ValueError("admitted coverage must match ADMITTED rows")
        if self.coverage_admitted + self.coverage_residual != 2:
            raise ValueError("admission coverage must partition the two members")
        object.__setattr__(self, "authorizes_mutation", False)
        object.__setattr__(
            self,
            "account_root",
            leaf_hash(
                "fi.amendment_member_admission.v1",
                {
                    "population_root": self.population_root,
                    "rows": [
                        {
                            "label": row.label,
                            "member_identity": row.member_identity,
                            "member_effect_root": row.member_effect_root,
                            "disposition": row.disposition.value,
                            "detail": row.detail,
                        }
                        for row in self.rows
                    ],
                    "coverage_total": self.coverage_total,
                    "coverage_admitted": self.coverage_admitted,
                    "coverage_residual": self.coverage_residual,
                },
            ),
        )


def check_finland_member_effect_admission(
    population: FinlandAmendmentMemberEffectPopulation | None,
    *,
    subject_work_id: str,
    affected_work_id: str,
    prestate_root: str | None,
    occupancy_root: str | None,
    selected_binding_root: str | None,
) -> FinlandMemberAdmissionAccount:
    """Admit only a closed population bound to exact subject and prestate facts."""

    if population is None:
        rows = tuple(
            FinlandMemberAdmissionRow(
                label=label,
                member_identity="sha256:" + ("00" * 32),
                member_effect_root="sha256:" + ("00" * 32),
                disposition=FinlandMemberAdmissionDisposition.POPULATION_UNAVAILABLE,
                detail="no closed member-effect population was provided",
            )
            for label in SEEDED_MEMBER_LABELS
        )
        return FinlandMemberAdmissionAccount(
            population_root="sha256:" + ("00" * 32),
            rows=rows,
            coverage_total=2,
            coverage_admitted=0,
            coverage_residual=2,
        )
    check_finland_amendment_member_effect_population(population)
    if (
        subject_work_id != population.request.affecting_work_id
        or affected_work_id != population.request.affected_work_id
    ):
        rows = tuple(
            FinlandMemberAdmissionRow(
                label=member.label,
                member_identity=member.member_identity,
                member_effect_root=member.effect_root,
                disposition=FinlandMemberAdmissionDisposition.BINDING_REJECTED,
                detail="admission subject does not match the closed population request",
            )
            for member in population.members
        )
        return FinlandMemberAdmissionAccount(
            population_root=population.population_root,
            rows=rows,
            coverage_total=2,
            coverage_admitted=0,
            coverage_residual=2,
        )
    if (
        type(prestate_root) is not str
        or type(occupancy_root) is not str
        or type(selected_binding_root) is not str
    ):
        rows = tuple(
            FinlandMemberAdmissionRow(
                label=member.label,
                member_identity=member.member_identity,
                member_effect_root=member.effect_root,
                disposition=FinlandMemberAdmissionDisposition.PRESTATE_UNAVAILABLE,
                detail="exact prestate, occupancy, or selected binding is unavailable",
            )
            for member in population.members
        )
        return FinlandMemberAdmissionAccount(
            population_root=population.population_root,
            rows=rows,
            coverage_total=2,
            coverage_admitted=0,
            coverage_residual=2,
        )
    rows_out: list[FinlandMemberAdmissionRow] = []
    for member in population.members:
        if member.disposition is not FinlandAmendmentMemberDisposition.ACCEPTED:
            rows_out.append(
                FinlandMemberAdmissionRow(
                    label=member.label,
                    member_identity=member.member_identity,
                    member_effect_root=member.effect_root,
                    disposition=FinlandMemberAdmissionDisposition.ADMISSION_REJECTED,
                    detail="member effect is not an accepted Replace candidate",
                )
            )
            continue
        rows_out.append(
            FinlandMemberAdmissionRow(
                label=member.label,
                member_identity=member.member_identity,
                member_effect_root=member.effect_root,
                disposition=FinlandMemberAdmissionDisposition.ADMISSION_REJECTED,
                detail=(
                    "serving admission remains withheld until the selected-family "
                    "apply consumer and deletion checks pass"
                ),
            )
        )
    return FinlandMemberAdmissionAccount(
        population_root=population.population_root,
        rows=tuple(rows_out),
        coverage_total=2,
        coverage_admitted=0,
        coverage_residual=2,
    )
