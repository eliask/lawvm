"""Typed dependent-work commencement joins for the Japan temporal rail.

The Japan commencement parser can identify a date that depends on another
Act, but a witness on the dependent Act alone must not silently decide which
revision of the cited Act governed that date.  This module composes the
existing typed PIT selector twice: first for the dependent work at the query
date, then for the cited work at the dependent branch's effective date.  It
only emits an observation/evidence join; no carrier here authorizes replay.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import ClassVar, Literal

from lawvm.core.stage_result import CoverageCertificate, Residual, StageResult
from lawvm.japan.commencement import JPTemporalAssessment, JPTemporalBranch
from lawvm.japan.temporal_selection import (
    JPTemporalPrecedenceWitness,
    select_japan_temporal_branch,
)


JAPAN_TEMPORAL_DEPENDENCY_JOIN_RULE_ID = "japan.temporal.dependency_join.v1"
JPTemporalDependencyJoinStatus = Literal["joined", "blocked"]


@dataclass(frozen=True, slots=True)
class JPTemporalDependencyEdge:
    """Exact subject and branch identities for one dependent-work relation."""

    dependent_work_id: str
    dependency_work_id: str
    dependent_branch_id: str
    dependency_branch_id: str
    source_locator: str
    source_digest: str
    rule_id: str = JAPAN_TEMPORAL_DEPENDENCY_JOIN_RULE_ID

    def __post_init__(self) -> None:
        for name in (
            "dependent_work_id",
            "dependency_work_id",
            "dependent_branch_id",
            "dependency_branch_id",
            "source_locator",
            "source_digest",
            "rule_id",
        ):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"{name} must be non-empty text")
        if self.dependent_work_id == self.dependency_work_id:
            raise ValueError("a dependency edge cannot cite the same work")
        if self.rule_id != JAPAN_TEMPORAL_DEPENDENCY_JOIN_RULE_ID:
            raise ValueError("rule_id is not caller-selectable")

    def as_dict(self) -> dict[str, object]:
        return {
            "dependent_work_id": self.dependent_work_id,
            "dependency_work_id": self.dependency_work_id,
            "dependent_branch_id": self.dependent_branch_id,
            "dependency_branch_id": self.dependency_branch_id,
            "source_locator": self.source_locator,
            "source_digest": self.source_digest,
            "rule_id": self.rule_id,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class JPTemporalDependencyJoin:
    """Result of one exact dependent/cited-work PIT composition."""

    edge: JPTemporalDependencyEdge
    as_of: date
    status: JPTemporalDependencyJoinStatus
    dependent_effective_date: date | None = None
    selected_dependent_branch_id: str = ""
    selected_dependency_branch_id: str = ""
    dependency_selected_as_of: date | None = None
    reason_code: str = ""
    rule_id: str = JAPAN_TEMPORAL_DEPENDENCY_JOIN_RULE_ID
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.edge) is not JPTemporalDependencyEdge:
            raise TypeError("edge must be exactly JPTemporalDependencyEdge")
        if type(self.as_of) is not date:
            raise TypeError("as_of must be datetime.date")
        if self.status not in {"joined", "blocked"}:
            raise ValueError("status must be joined or blocked")
        for name in (
            "selected_dependent_branch_id",
            "selected_dependency_branch_id",
            "reason_code",
            "rule_id",
        ):
            value = getattr(self, name)
            if type(value) is not str:
                raise TypeError(f"{name} must be text")
        if self.status == "joined":
            if not self.selected_dependent_branch_id:
                raise ValueError("joined dependency result requires dependent branch")
            if not self.selected_dependency_branch_id:
                raise ValueError("joined dependency result requires dependency branch")
            if self.dependent_effective_date is None:
                raise ValueError("joined dependency result requires effective date")
            if self.dependency_selected_as_of is None:
                raise ValueError("joined dependency result requires dependency PIT date")
        if self.rule_id != JAPAN_TEMPORAL_DEPENDENCY_JOIN_RULE_ID:
            raise ValueError("rule_id is not caller-selectable")

    def as_dict(self) -> dict[str, object]:
        return {
            "edge": self.edge.as_dict(),
            "as_of": self.as_of.isoformat(),
            "status": self.status,
            "dependent_effective_date": (
                self.dependent_effective_date.isoformat()
                if self.dependent_effective_date is not None
                else None
            ),
            "selected_dependent_branch_id": self.selected_dependent_branch_id,
            "selected_dependency_branch_id": self.selected_dependency_branch_id,
            "dependency_selected_as_of": (
                self.dependency_selected_as_of.isoformat()
                if self.dependency_selected_as_of is not None
                else None
            ),
            "reason_code": self.reason_code,
            "rule_id": self.rule_id,
            "replay_authorized": False,
        }


def join_japan_temporal_dependency(
    dependent: JPTemporalAssessment,
    dependency: JPTemporalAssessment,
    edge: JPTemporalDependencyEdge,
    as_of: date,
    *,
    dependent_precedence_witness: JPTemporalPrecedenceWitness | None = None,
    dependency_precedence_witness: JPTemporalPrecedenceWitness | None = None,
) -> StageResult[JPTemporalDependencyJoin]:
    """Join one dependent branch to the cited work at the dependent date.

    ``edge`` is the only source of cross-work identity.  This function never
    derives a law number, branch, or date from rendered text or from Python
    iteration order.
    """

    for name, value in (
        ("dependent", dependent),
        ("dependency", dependency),
        ("edge", edge),
    ):
        expected = {
            "dependent": JPTemporalAssessment,
            "dependency": JPTemporalAssessment,
            "edge": JPTemporalDependencyEdge,
        }[name]
        if type(value) is not expected:
            raise TypeError(f"{name} has an unexpected type")
    if type(as_of) is not date:
        raise TypeError("as_of must be datetime.date")

    if dependent.revision_id != edge.dependent_work_id:
        return _blocked(
            edge,
            as_of,
            "japan_temporal_dependency_dependent_identity_mismatch",
            "dependent assessment identity does not match the typed edge",
        )
    if dependency.revision_id != edge.dependency_work_id:
        return _blocked(
            edge,
            as_of,
            "japan_temporal_dependency_cited_identity_mismatch",
            "cited assessment identity does not match the typed edge",
        )

    dependent_selection = select_japan_temporal_branch(
        (dependent,),
        as_of,
        precedence_witness=dependent_precedence_witness,
    )
    if dependent_selection.residuals:
        return _blocked(
            edge,
            as_of,
            "japan_temporal_dependency_dependent_selection_unresolved",
            "dependent work has no uniquely selected admitted branch",
            residuals=dependent_selection.residuals,
        )
    dependent_branch = _selected_branch(
        dependent,
        dependent_selection.value.selected_branch_ids,
    )
    if dependent_branch is None:
        return _blocked(
            edge,
            as_of,
            "japan_temporal_dependency_dependent_branch_missing",
            "dependent selector returned an unknown branch identity",
        )
    if dependent_branch.branch_id != edge.dependent_branch_id:
        return _blocked(
            edge,
            as_of,
            "japan_temporal_dependency_dependent_branch_mismatch",
            "selected dependent branch does not match the typed edge",
        )
    if dependent_branch.effective_date is None:
        return _blocked(
            edge,
            as_of,
            "japan_temporal_dependency_effective_date_missing",
            "selected dependent branch has no effective date",
        )

    dependency_selection = select_japan_temporal_branch(
        (dependency,),
        dependent_branch.effective_date,
        precedence_witness=dependency_precedence_witness,
    )
    if dependency_selection.residuals:
        dependency_pending = any(
            branch.status != "admitted" or branch.effective_date is None
            for branch in dependency.branches
        )
        cited_kind = (
            "japan_temporal_dependency_cited_selection_unresolved"
            if dependency_pending
            else "japan_temporal_dependency_date_mismatch"
        )
        cited_reason = (
            "cited work is not uniquely selected at the dependent effective date"
            if dependency_pending
            else "cited work has no admitted branch effective by the dependent date"
        )
        cited_residual = Residual(
            kind=cited_kind,
            reason=cited_reason,
            scope=edge.dependency_work_id,
            source_unit_id=edge.source_locator,
            text=edge.source_locator[:400],
            blocking=True,
        )
        return _blocked(
            edge,
            as_of,
            "japan_temporal_dependency_cited_selection_unresolved",
            "cited work is not uniquely selected at the dependent effective date",
            residuals=(*dependency_selection.residuals, cited_residual),
            dependent_effective_date=dependent_branch.effective_date,
            owned=1,
            residual_count=1,
        )
    dependency_branch = _selected_branch(
        dependency,
        dependency_selection.value.selected_branch_ids,
    )
    if dependency_branch is None:
        future_only = bool(dependency.branches) and all(
            branch.status == "admitted"
            and branch.effective_date is not None
            and branch.effective_date > dependent_branch.effective_date
            for branch in dependency.branches
        )
        if future_only:
            reason_code = "japan_temporal_dependency_date_mismatch"
            reason = "cited work has no admitted branch effective by the dependent date"
            residual = Residual(
                kind=reason_code,
                reason=reason,
                scope=edge.dependency_work_id,
                source_unit_id=edge.source_locator,
                text=edge.source_locator[:400],
                blocking=True,
            )
            return _blocked(
                edge,
                as_of,
                reason_code,
                reason,
                residuals=(residual,),
                dependent_effective_date=dependent_branch.effective_date,
                owned=1,
                residual_count=1,
            )
        return _blocked(
            edge,
            as_of,
            "japan_temporal_dependency_cited_branch_missing",
            "cited selector returned an unknown branch identity",
            dependent_effective_date=dependent_branch.effective_date,
            owned=1,
            residual_count=1,
        )
    if dependency_branch.branch_id != edge.dependency_branch_id:
        return _blocked(
            edge,
            as_of,
            "japan_temporal_dependency_cited_branch_mismatch",
            "selected cited branch does not match the typed edge",
            dependent_effective_date=dependent_branch.effective_date,
            owned=1,
            residual_count=1,
        )
    if dependency_branch.effective_date != dependent_branch.effective_date:
        return _blocked(
            edge,
            as_of,
            "japan_temporal_dependency_date_mismatch",
            "cited branch date does not equal the dependent branch date",
            dependent_effective_date=dependent_branch.effective_date,
            owned=1,
            residual_count=1,
        )

    joined = JPTemporalDependencyJoin(
        edge=edge,
        as_of=as_of,
        status="joined",
        dependent_effective_date=dependent_branch.effective_date,
        selected_dependent_branch_id=dependent_branch.branch_id,
        selected_dependency_branch_id=dependency_branch.branch_id,
        dependency_selected_as_of=dependent_branch.effective_date,
        reason_code="japan_temporal_dependency_subject_and_date_joined",
    )
    return StageResult(
        value=joined,
        coverage=CoverageCertificate(
            unit="japan_temporal_dependency_join",
            total=2,
            owned=2,
            totality_claimed=True,
        ),
    )


def _selected_branch(
    assessment: JPTemporalAssessment, branch_ids: tuple[str, ...]
) -> JPTemporalBranch | None:
    if len(branch_ids) != 1:
        return None
    selected_id = branch_ids[0]
    matches = tuple(
        branch for branch in assessment.branches if branch.branch_id == selected_id
    )
    return matches[0] if len(matches) == 1 else None


def _blocked(
    edge: JPTemporalDependencyEdge,
    as_of: date,
    reason_code: str,
    reason: str,
    *,
    residuals: tuple[Residual, ...] = (),
    dependent_effective_date: date | None = None,
    owned: int = 0,
    residual_count: int = 2,
) -> StageResult[JPTemporalDependencyJoin]:
    typed_residuals = tuple(residuals)
    if not typed_residuals:
        typed_residuals = (
            Residual(
                kind=reason_code,
                reason=reason,
                scope=edge.dependent_work_id,
                source_unit_id=edge.source_locator,
                text=edge.source_locator[:400],
                blocking=True,
            ),
        )
    value = JPTemporalDependencyJoin(
        edge=edge,
        as_of=as_of,
        status="blocked",
        dependent_effective_date=dependent_effective_date,
        reason_code=reason_code,
    )
    return StageResult(
        value=value,
        residuals=typed_residuals,
        coverage=CoverageCertificate(
            unit="japan_temporal_dependency_join",
            total=2,
            owned=owned,
            residual=residual_count,
            totality_claimed=True,
        ),
    )


__all__ = [
    "JAPAN_TEMPORAL_DEPENDENCY_JOIN_RULE_ID",
    "JPTemporalDependencyEdge",
    "JPTemporalDependencyJoin",
    "JPTemporalDependencyJoinStatus",
    "join_japan_temporal_dependency",
]
