"""Typed Japan temporal PIT selection over admitted commencement branches.

This module is deliberately an observation/evidence seam.  It selects among
already typed, independently admitted branch carriers; it never parses source
prose, infers a date from checkpoint metadata, or grants replay authority.
Pending and unresolved branches remain visible and block a single PIT answer.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import ClassVar, Literal

from lawvm.core.stage_result import CoverageCertificate, Residual, StageResult
from lawvm.japan.commencement import JPTemporalAssessment, JPTemporalBranch


JAPAN_TEMPORAL_PIT_SELECTION_RULE_ID = "japan.temporal.pit_selection.v1"
JAPAN_TEMPORAL_PRECEDENCE_RULE_ID = (
    "japan.temporal.same_date_precedence.source_witness.v1"
)

JPTemporalPITStatus = Literal[
    "before_first_admitted_branch",
    "selected",
    "selected_by_source_precedence",
    "same_date_unresolved",
    "pending_branch_unresolved",
    "no_admitted_branch",
]


@dataclass(frozen=True, slots=True)
class JPTemporalPrecedenceWitness:
    """Exact source ordering for one same-date temporal branch group."""

    effective_date: date
    branch_ids: tuple[str, ...]
    source_locator: str
    source_digest: str
    rule_id: str = JAPAN_TEMPORAL_PRECEDENCE_RULE_ID

    def __post_init__(self) -> None:
        if type(self.effective_date) is not date:
            raise TypeError("JPTemporalPrecedenceWitness.effective_date must be date")
        for name, value in (
            ("source_locator", self.source_locator),
            ("source_digest", self.source_digest),
            ("rule_id", self.rule_id),
        ):
            if type(value) is not str or not value.strip():
                raise ValueError(
                    f"JPTemporalPrecedenceWitness.{name} must be non-empty text"
                )
        object.__setattr__(self, "branch_ids", tuple(self.branch_ids))
        if len(self.branch_ids) < 2:
            raise ValueError(
                "JPTemporalPrecedenceWitness.branch_ids requires a competing group"
            )
        if any(type(item) is not str or not item.strip() for item in self.branch_ids):
            raise ValueError(
                "JPTemporalPrecedenceWitness.branch_ids must contain non-empty text"
            )
        if len(set(self.branch_ids)) != len(self.branch_ids):
            raise ValueError("JPTemporalPrecedenceWitness.branch_ids must be unique")

    def matches(self, effective_date: date, branch_ids: tuple[str, ...]) -> bool:
        return (
            self.effective_date == effective_date
            and len(self.branch_ids) == len(branch_ids)
            and set(self.branch_ids) == set(branch_ids)
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "effective_date": self.effective_date.isoformat(),
            "branch_ids": list(self.branch_ids),
            "source_locator": self.source_locator,
            "source_digest": self.source_digest,
            "rule_id": self.rule_id,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class JPTemporalPITSelection:
    """One date query over typed temporal branches.

    ``selected_branch_ids`` is empty for every unresolved/pending state.  A
    branch selected by source precedence is still only an observed temporal
    projection; the carrier intentionally has no portable execution permit.
    """

    as_of: date
    status: JPTemporalPITStatus
    selected_branch_ids: tuple[str, ...] = ()
    selected_revision_ids: tuple[str, ...] = ()
    candidate_branch_ids: tuple[str, ...] = ()
    pending_branch_ids: tuple[str, ...] = ()
    precedence_witness: JPTemporalPrecedenceWitness | None = None
    rule_id: str = JAPAN_TEMPORAL_PIT_SELECTION_RULE_ID
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.as_of) is not date:
            raise TypeError("JPTemporalPITSelection.as_of must be date")
        if type(self.rule_id) is not str or not self.rule_id.strip():
            raise ValueError("JPTemporalPITSelection.rule_id must be non-empty text")
        fields = (
            ("selected_branch_ids", self.selected_branch_ids),
            ("selected_revision_ids", self.selected_revision_ids),
            ("candidate_branch_ids", self.candidate_branch_ids),
            ("pending_branch_ids", self.pending_branch_ids),
        )
        for name, values in fields:
            normalized = tuple(values)
            object.__setattr__(self, name, normalized)
            if any(type(item) is not str or not item.strip() for item in normalized):
                raise ValueError(f"{name} must contain non-empty text")
            if len(set(normalized)) != len(normalized):
                raise ValueError(f"{name} must contain unique identifiers")
        if self.status in {"selected", "selected_by_source_precedence"}:
            if len(self.selected_branch_ids) != 1:
                raise ValueError("selected temporal PIT status requires one branch")
            if len(self.selected_revision_ids) != 1:
                raise ValueError("selected temporal PIT status requires one revision")
        elif self.selected_branch_ids or self.selected_revision_ids:
            raise ValueError("unresolved temporal PIT status cannot select a branch")

    def as_dict(self) -> dict[str, object]:
        return {
            "as_of": self.as_of.isoformat(),
            "status": self.status,
            "selected_branch_ids": list(self.selected_branch_ids),
            "selected_revision_ids": list(self.selected_revision_ids),
            "candidate_branch_ids": list(self.candidate_branch_ids),
            "pending_branch_ids": list(self.pending_branch_ids),
            "precedence_witness": (
                self.precedence_witness.as_dict()
                if self.precedence_witness is not None
                else None
            ),
            "rule_id": self.rule_id,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class _TemporalBranchCandidate:
    revision_id: str
    branch: JPTemporalBranch


@dataclass(frozen=True, slots=True)
class _AdmittedTemporalBranch:
    revision_id: str
    branch: JPTemporalBranch
    effective_date: date


def select_japan_temporal_branch(
    assessments: Sequence[JPTemporalAssessment],
    as_of: date,
    *,
    precedence_witness: JPTemporalPrecedenceWitness | None = None,
) -> StageResult[JPTemporalPITSelection]:
    """Select one known branch or retain an explicit temporal residual.

    The selector is intentionally conservative: one pending branch can still
    become the governing branch, so a known candidate is not selected while
    any competing branch is pending.  Same-date groups require an exact
    witness whose branch-id set and effective date match the group.
    """

    if type(as_of) is not date:
        raise TypeError("as_of must be date")
    candidates: list[_TemporalBranchCandidate] = []
    for assessment in assessments:
        if type(assessment) is not JPTemporalAssessment:
            raise TypeError("assessments must contain JPTemporalAssessment values")
        applicable = set(assessment.applicable_branch_ids)
        branches = (
            tuple(branch for branch in assessment.branches if branch.branch_id in applicable)
            if applicable
            else assessment.branches
        )
        for branch in branches:
            if type(branch) is not JPTemporalBranch:
                raise TypeError("temporal assessment branches must be typed")
            candidates.append(
                _TemporalBranchCandidate(
                    revision_id=assessment.revision_id,
                    branch=branch,
                )
            )

    seen_ids: set[str] = set()
    duplicate_id_set: set[str] = set()
    unique_candidate_list: list[_TemporalBranchCandidate] = []
    for item in candidates:
        branch_id = item.branch.branch_id
        if branch_id in seen_ids:
            duplicate_id_set.add(branch_id)
            continue
        seen_ids.add(branch_id)
        unique_candidate_list.append(item)
    duplicate_ids = tuple(sorted(duplicate_id_set))
    unique_candidates = tuple(unique_candidate_list)
    if duplicate_ids:
        selection = JPTemporalPITSelection(
            as_of=as_of,
            status="no_admitted_branch",
            candidate_branch_ids=tuple(item.branch.branch_id for item in unique_candidates),
            pending_branch_ids=duplicate_ids,
            precedence_witness=precedence_witness,
        )
        return _selection_result(
            selection,
            Residual(
                kind="japan_temporal_duplicate_branch_id",
                reason="temporal PIT input contains duplicate intrinsic branch IDs",
                scope=",".join(duplicate_ids),
                text=", ".join(duplicate_ids),
                blocking=True,
            ),
        )

    unresolved = tuple(
        item
        for item in unique_candidates
        if item.branch.status != "admitted" or item.branch.effective_date is None
    )
    if unresolved:
        pending_ids = tuple(item.branch.branch_id for item in unresolved)
        selection = JPTemporalPITSelection(
            as_of=as_of,
            status="pending_branch_unresolved",
            candidate_branch_ids=tuple(item.branch.branch_id for item in unique_candidates),
            pending_branch_ids=pending_ids,
            precedence_witness=precedence_witness,
        )
        return _selection_result(
            selection,
            Residual(
                kind="japan_temporal_pit_pending_branch",
                reason=(
                    "an admitted temporal PIT answer is unsafe while one or more "
                    "source branches remain pending or unresolved"
                ),
                scope=",".join(pending_ids)[:400],
                text=",".join(pending_ids)[:400],
                blocking=True,
            ),
        )

    admitted_items: list[_AdmittedTemporalBranch] = []
    for item in unique_candidates:
        if item.branch.status != "admitted":
            continue
        effective_date = item.branch.effective_date
        if effective_date is None:
            continue
        admitted_items.append(
            _AdmittedTemporalBranch(
                revision_id=item.revision_id,
                branch=item.branch,
                effective_date=effective_date,
            )
        )
    admitted = tuple(admitted_items)
    if not admitted:
        selection = JPTemporalPITSelection(
            as_of=as_of,
            status="no_admitted_branch",
            precedence_witness=precedence_witness,
        )
        return _selection_result(
            selection,
            Residual(
                kind="japan_temporal_pit_no_admitted_branch",
                reason="no source-backed temporal branch is available for PIT selection",
                scope=as_of.isoformat(),
                blocking=True,
            ),
        )

    eligible = tuple(item for item in admitted if item.effective_date <= as_of)
    if not eligible:
        selection = JPTemporalPITSelection(
            as_of=as_of,
            status="before_first_admitted_branch",
            candidate_branch_ids=tuple(item.branch.branch_id for item in admitted),
            precedence_witness=precedence_witness,
        )
        return _selection_result(
            selection,
            _unused_witness_residual(precedence_witness, as_of),
        )

    latest_date = max(item.effective_date for item in eligible)
    latest = tuple(item for item in eligible if item.effective_date == latest_date)
    latest_ids = tuple(item.branch.branch_id for item in latest)
    if len(latest) > 1:
        if precedence_witness is None:
            selection = JPTemporalPITSelection(
                as_of=as_of,
                status="same_date_unresolved",
                candidate_branch_ids=latest_ids,
            )
            return _selection_result(
                selection,
                Residual(
                    kind="japan_temporal_pit_same_date_unresolved",
                    reason=(
                        "multiple admitted temporal branches share the selected "
                        "effective date; no source ordering was supplied"
                    ),
                    scope=as_of.isoformat(),
                    text=", ".join(latest_ids),
                    blocking=True,
                ),
            )
        if not precedence_witness.matches(latest_date, latest_ids):
            selection = JPTemporalPITSelection(
                as_of=as_of,
                status="same_date_unresolved",
                candidate_branch_ids=latest_ids,
                precedence_witness=precedence_witness,
            )
            return _selection_result(
                selection,
                Residual(
                    kind="japan_temporal_pit_precedence_witness_mismatch",
                    reason="temporal precedence witness does not bind the selected branch group",
                    scope=as_of.isoformat(),
                    text=", ".join(latest_ids),
                    blocking=True,
                ),
            )
        selected_id = precedence_witness.branch_ids[-1]
        selected = next(item for item in latest if item.branch.branch_id == selected_id)
        selection = JPTemporalPITSelection(
            as_of=as_of,
            status="selected_by_source_precedence",
            selected_branch_ids=(selected.branch.branch_id,),
            selected_revision_ids=(selected.revision_id,),
            candidate_branch_ids=latest_ids,
            precedence_witness=precedence_witness,
        )
        return _selection_result(selection, None)

    selected = latest[0]
    selection = JPTemporalPITSelection(
        as_of=as_of,
        status="selected",
        selected_branch_ids=(selected.branch.branch_id,),
        selected_revision_ids=(selected.revision_id,),
        candidate_branch_ids=(selected.branch.branch_id,),
        precedence_witness=precedence_witness,
    )
    return _selection_result(
        selection,
        _unused_witness_residual(precedence_witness, as_of),
    )


def _selection_result(
    selection: JPTemporalPITSelection,
    residual: Residual | None,
) -> StageResult[JPTemporalPITSelection]:
    return StageResult(
        value=selection,
        residuals=(residual,) if residual is not None else (),
        coverage=CoverageCertificate(
            unit="japan_temporal_pit_selection",
            total=1,
            owned=1 if residual is None else 0,
            residual=0 if residual is None else 1,
            totality_claimed=True,
        ),
    )


def _unused_witness_residual(
    witness: JPTemporalPrecedenceWitness | None,
    as_of: date,
) -> Residual | None:
    if witness is None:
        return None
    return Residual(
        kind="japan_temporal_pit_precedence_witness_not_applicable",
        reason="temporal precedence witness does not bind a selected competing branch group",
        scope=as_of.isoformat(),
        text=", ".join(witness.branch_ids),
        blocking=True,
    )


__all__ = [
    "JAPAN_TEMPORAL_PIT_SELECTION_RULE_ID",
    "JAPAN_TEMPORAL_PRECEDENCE_RULE_ID",
    "JPTemporalPITSelection",
    "JPTemporalPITStatus",
    "JPTemporalPrecedenceWitness",
    "select_japan_temporal_branch",
]
