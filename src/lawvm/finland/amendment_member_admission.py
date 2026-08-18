"""Phase-local admission for a closed Finland member-effect population.

This checker validates an already-closed member-effect population against
exact subject, occupancy, and selected-binding facts.  It does not choose
the candidate, call the executor, accept a portable permit, or reparse
source.  An ADMITTED row authorizes the selected-family apply consumer to
read ``CanonicalIntent.Replace``; it does not authorize serving mutation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from lawvm.core.canonical_intent import CoverageMode, IntentKind, NodeTarget, Replace
from lawvm.core.occupancy import OccupancyClass, OccupancyPolicy
from lawvm.finland.amendment_member_effect import (
    SEEDED_MEMBER_LABELS,
    FinlandAmendmentMemberDisposition,
    FinlandAmendmentMemberEffect,
    FinlandAmendmentMemberEffectPopulation,
)
from lawvm.finland.amendment_member_effect_check import (
    check_finland_amendment_member_effect_population,
)
from lawvm.finland.amendment_member_prestate import (
    FinlandMemberExactPrestateFacts,
    FinlandMemberPrestateDisposition,
    occupancy_root_from_fields,
    selected_binding_root_from_fields,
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


def _prestate_by_label(
    prestates: tuple[FinlandMemberExactPrestateFacts, ...] | None,
) -> dict[str, FinlandMemberExactPrestateFacts] | None:
    if prestates is None:
        return None
    if type(prestates) is not tuple or len(prestates) != 2:
        raise ValueError("admission prestates must account for exactly two members")
    if tuple(item.label for item in prestates) != SEEDED_MEMBER_LABELS:
        raise ValueError("admission prestates must follow seeded source order")
    return {item.label: item for item in prestates}


def _replace_contract_is_same_slot(member: FinlandAmendmentMemberEffect) -> bool:
    action = member.action
    return (
        type(action) is Replace
        and action.kind is IntentKind.REPLACE
        and type(action.target) is NodeTarget
        and action.target.address.leaf_kind() == "section"
        and action.target.address.leaf_label() == member.label
        and action.contract.occupancy == OccupancyPolicy.same_slot_replace()
        and action.contract.coverage is CoverageMode.EXACT
    )


def _facts_rejection(
    member: FinlandAmendmentMemberEffect,
    facts: FinlandMemberExactPrestateFacts,
    *,
    affected_work_id: str,
) -> tuple[FinlandMemberAdmissionDisposition, str] | None:
    if (
        facts.label != member.label
        or facts.member_identity != member.member_identity
        or facts.affected_work_id != affected_work_id
    ):
        return (
            FinlandMemberAdmissionDisposition.BINDING_REJECTED,
            "exact prestate facts are not bound to this member and affected work",
        )
    if facts.disposition is not FinlandMemberPrestateDisposition.VERIFIED:
        return (
            FinlandMemberAdmissionDisposition.PRESTATE_UNAVAILABLE,
            "exact prestate, occupancy, or selected binding is not verified",
        )
    if occupancy_root_from_fields(
        label=facts.label,
        affected_work_id=facts.affected_work_id,
        occupancy_class=facts.occupancy_class,
        resolved_path=facts.resolved_path,
    ) != facts.occupancy_root:
        return (
            FinlandMemberAdmissionDisposition.BINDING_REJECTED,
            "occupancy root does not close the occupancy fields",
        )
    if selected_binding_root_from_fields(
        label=facts.label,
        affected_work_id=facts.affected_work_id,
        declared_target_path=facts.declared_target_path,
        resolved_path=facts.resolved_path,
        target_subtree_hash=facts.target_subtree_hash,
    ) != facts.selected_binding_root:
        return (
            FinlandMemberAdmissionDisposition.BINDING_REJECTED,
            "selected binding root does not close the binding fields",
        )
    if facts.occupancy_class is not OccupancyClass.SUBSTANTIVE:
        return (
            FinlandMemberAdmissionDisposition.BINDING_REJECTED,
            "exact occupancy is not a substantive same-slot occupant",
        )
    action = member.action
    if (
        type(action) is not Replace
        or type(action.target) is not NodeTarget
        or tuple(action.target.address.path) != facts.declared_target_path
    ):
        return (
            FinlandMemberAdmissionDisposition.BINDING_REJECTED,
            "selected binding is not the closed Replace target",
        )
    return None


def check_finland_member_effect_admission(
    population: FinlandAmendmentMemberEffectPopulation | None,
    *,
    subject_work_id: str,
    affected_work_id: str,
    prestates: tuple[FinlandMemberExactPrestateFacts, ...] | None = None,
    prestate_root: str | None = None,
    occupancy_root: str | None = None,
    selected_binding_root: str | None = None,
) -> FinlandMemberAdmissionAccount:
    """Admit only a closed population bound to exact subject and prestate facts."""

    del prestate_root, occupancy_root, selected_binding_root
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
    facts_by_label = _prestate_by_label(prestates)
    if facts_by_label is None:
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
    verified_roots = {
        facts_by_label[label].prestate_root
        for label in SEEDED_MEMBER_LABELS
        if facts_by_label[label].disposition is FinlandMemberPrestateDisposition.VERIFIED
    }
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
        if not _replace_contract_is_same_slot(member):
            rows_out.append(
                FinlandMemberAdmissionRow(
                    label=member.label,
                    member_identity=member.member_identity,
                    member_effect_root=member.effect_root,
                    disposition=FinlandMemberAdmissionDisposition.ADMISSION_REJECTED,
                    detail="accepted member is not a same-slot section Replace",
                )
            )
            continue
        facts = facts_by_label[member.label]
        rejection = _facts_rejection(
            member,
            facts,
            affected_work_id=affected_work_id,
        )
        if rejection is not None:
            disposition, detail = rejection
            rows_out.append(
                FinlandMemberAdmissionRow(
                    label=member.label,
                    member_identity=member.member_identity,
                    member_effect_root=member.effect_root,
                    disposition=disposition,
                    detail=detail,
                )
            )
            continue
        if len(verified_roots) > 1:
            rows_out.append(
                FinlandMemberAdmissionRow(
                    label=member.label,
                    member_identity=member.member_identity,
                    member_effect_root=member.effect_root,
                    disposition=FinlandMemberAdmissionDisposition.BINDING_REJECTED,
                    detail="verified members do not share one immediate prestate root",
                )
            )
            continue
        rows_out.append(
            FinlandMemberAdmissionRow(
                label=member.label,
                member_identity=member.member_identity,
                member_effect_root=member.effect_root,
                disposition=FinlandMemberAdmissionDisposition.ADMITTED,
                detail="accepted Replace is bound to exact prestate, occupancy, and selected binding",
            )
        )
    admitted = sum(
        1
        for row in rows_out
        if row.disposition is FinlandMemberAdmissionDisposition.ADMITTED
    )
    return FinlandMemberAdmissionAccount(
        population_root=population.population_root,
        rows=tuple(rows_out),
        coverage_total=2,
        coverage_admitted=admitted,
        coverage_residual=2 - admitted,
    )
