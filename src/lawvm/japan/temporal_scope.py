"""Typed applicability adjudication for staged Japanese commencement rules.

The source commencement parser owns numbered exception scopes.  This module
joins those typed scopes to the amending provision carried by one parsed
clause.  It is an evidence-plane assessment only: it never changes a branch
status or mints replay authority.  A later admission seam may consume a clean
assessment after every selected branch has an independent date witness.
"""

from dataclasses import dataclass, replace
from typing import Literal

from lawvm.core.stage_result import CoverageCertificate, Residual, StageResult
from lawvm.japan.amendment_ast import JPAmendmentClause
from lawvm.japan.commencement import (
    JPCommencementNestedReference,
    JPTemporalAssessment,
    JPTemporalBranch,
    temporal_branch_for_operation,
)

JAPAN_TEMPORAL_SCOPE_RULE_ID = "japan.commencement.scoped_applicability.v1"
JPTemporalScopeStatus = Literal[
    "selected_admitted",
    "selected_witness_pending",
    "scope_unresolved",
]


@dataclass(frozen=True, slots=True)
class JPTemporalScopeDecision:
    """One clause-local branch applicability account.

    ``selected_branch_ids`` identifies the branch whose scope covers the
    clause; all other branch IDs remain explicitly accounted for as excluded
    or unresolved.  The carrier is intentionally non-authorizing even when a
    selected branch has already been source-witnessed.
    """

    revision_id: str
    clause_id: str
    amending_root: str
    amending_article_label: str
    status: JPTemporalScopeStatus
    selected_branch_ids: tuple[str, ...] = ()
    excluded_branch_ids: tuple[str, ...] = ()
    unresolved_branch_ids: tuple[str, ...] = ()
    rule_id: str = JAPAN_TEMPORAL_SCOPE_RULE_ID
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        for name in (
            "revision_id",
            "clause_id",
            "amending_root",
            "amending_article_label",
            "rule_id",
        ):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"JPTemporalScopeDecision.{name} must be non-empty text")
        if self.status not in {
            "selected_admitted",
            "selected_witness_pending",
            "scope_unresolved",
        }:
            raise ValueError("JPTemporalScopeDecision.status is invalid")
        for name in (
            "selected_branch_ids",
            "excluded_branch_ids",
            "unresolved_branch_ids",
        ):
            values = tuple(getattr(self, name))
            if any(type(item) is not str or not item.strip() for item in values):
                raise ValueError(f"{name} must contain non-empty branch IDs")
            if len(set(values)) != len(values):
                raise ValueError(f"{name} must contain unique branch IDs")
            object.__setattr__(self, name, values)
        if self.replay_authorized:
            raise ValueError("temporal scope decisions are evidence-only")
        if self.status == "scope_unresolved" and self.selected_branch_ids:
            raise ValueError("unresolved temporal scope cannot select a branch")
        if self.status != "scope_unresolved" and len(self.selected_branch_ids) != 1:
            raise ValueError("resolved temporal scope requires exactly one branch")

    def as_dict(self) -> dict[str, object]:
        return {
            "revision_id": self.revision_id,
            "clause_id": self.clause_id,
            "amending_root": self.amending_root,
            "amending_article_label": self.amending_article_label,
            "status": self.status,
            "selected_branch_ids": list(self.selected_branch_ids),
            "excluded_branch_ids": list(self.excluded_branch_ids),
            "unresolved_branch_ids": list(self.unresolved_branch_ids),
            "rule_id": self.rule_id,
            "replay_authorized": self.replay_authorized,
        }


def assess_japan_temporal_scope(
    assessment: JPTemporalAssessment,
    clause: JPAmendmentClause,
) -> StageResult[JPTemporalScopeDecision]:
    """Join typed commencement scopes to one amending provision.

    A numbered scope with exact article precision can cover a clause.  A
    partial-article scope is safely excluded when its article differs, but it
    remains unresolved when the article matches because the nested provision
    set is not yet represented.  An unresolved article-range reference is not
    a closed inventory: every clause stays unresolved, including articles the
    broken range did not name.  The general unscoped branch is selected only
    after every numbered exception is proven disjoint.
    """

    if type(assessment) is not JPTemporalAssessment:
        raise TypeError("assessment must be exactly JPTemporalAssessment")
    if type(clause) is not JPAmendmentClause:
        raise TypeError("clause must be exactly JPAmendmentClause")
    context = clause.amending_provision
    if context is None:
        decision = JPTemporalScopeDecision(
            revision_id=assessment.revision_id,
            clause_id=clause.clause_id,
            amending_root="unresolved",
            amending_article_label="unresolved",
            status="scope_unresolved",
            unresolved_branch_ids=tuple(item.branch_id for item in assessment.branches),
        )
        return _scope_result(
            decision,
            Residual(
                kind="japan_temporal_scope_amending_provision_missing",
                reason=(
                    "the clause has no typed amending-article context; staged "
                    "commencement cannot be scoped by target text"
                ),
                scope=clause.clause_id,
                source_unit_id=clause.source_unit_id,
                text=clause.surface_text,
                blocking=True,
            ),
        )

    selected: list[JPTemporalBranch] = []
    excluded: list[JPTemporalBranch] = []
    unresolved: list[JPTemporalBranch] = []
    default_branches: list[JPTemporalBranch] = []
    for branch in assessment.branches:
        scope = branch.source_fact.scope
        if scope is None:
            default_branches.append(branch)
            continue
        if any(reference.precision == "unresolved" for reference in scope.references):
            unresolved.append(branch)
            continue
        matches = tuple(
            reference
            for reference in scope.references
            if reference.root == context.root
            and reference.article_label == context.label
        )
        if not matches:
            excluded.append(branch)
            continue
        if any(reference.precision != "article" for reference in matches):
            nested = tuple(
                item
                for reference in matches
                for item in scope.nested_references
                if _nested_scope_matches_clause(item, clause)
            )
            if len(nested) == 1:
                selected.append(branch)
            elif len(nested) > 1:
                unresolved.append(branch)
            elif scope.complete and scope.nested_references:
                excluded.append(branch)
            else:
                unresolved.append(branch)
        else:
            selected.append(branch)

    residuals: list[Residual] = []
    if unresolved:
        decision = JPTemporalScopeDecision(
            revision_id=assessment.revision_id,
            clause_id=clause.clause_id,
            amending_root=context.root,
            amending_article_label=context.label,
            status="scope_unresolved",
            excluded_branch_ids=tuple(item.branch_id for item in excluded),
            unresolved_branch_ids=tuple(item.branch_id for item in unresolved),
        )
        residuals.append(
            Residual(
                kind="japan_temporal_scope_partial_branch_unresolved",
                reason=(
                    "a numbered commencement exception names the amending "
                    "article but leaves nested provision scope unresolved"
                ),
                scope=clause.clause_id,
                source_unit_id=clause.source_unit_id,
                text="; ".join(item.source_fact.source_text for item in unresolved)[:400],
                blocking=True,
            )
        )
        return _scope_result(decision, *residuals)

    if not selected:
        selected.extend(default_branches)
    if len(selected) != 1:
        decision = JPTemporalScopeDecision(
            revision_id=assessment.revision_id,
            clause_id=clause.clause_id,
            amending_root=context.root,
            amending_article_label=context.label,
            status="scope_unresolved",
            excluded_branch_ids=tuple(item.branch_id for item in excluded),
            unresolved_branch_ids=tuple(item.branch_id for item in selected),
        )
        residuals.append(
            Residual(
                kind="japan_temporal_scope_branch_ambiguous",
                reason=(
                    "typed commencement scopes do not identify exactly one "
                    "governing branch for the amending provision"
                ),
                scope=clause.clause_id,
                source_unit_id=clause.source_unit_id,
                text="; ".join(item.branch_id for item in selected)[:400],
                blocking=True,
            )
        )
        return _scope_result(decision, *residuals)

    branch = selected[0]
    scope_status: JPTemporalScopeStatus = (
        "selected_admitted" if branch.status == "admitted" else "selected_witness_pending"
    )
    decision = JPTemporalScopeDecision(
        revision_id=assessment.revision_id,
        clause_id=clause.clause_id,
        amending_root=context.root,
        amending_article_label=context.label,
        status=scope_status,
        selected_branch_ids=(branch.branch_id,),
        excluded_branch_ids=tuple(item.branch_id for item in excluded),
    )
    if scope_status != "selected_admitted":
        residuals.append(
            Residual(
                kind="japan_temporal_scope_branch_witness_pending",
                reason="the scoped branch is identified but lacks an admitted source witness",
                scope=clause.clause_id,
                source_unit_id=branch.source_fact.source_span.unit_id,
                text=branch.source_fact.source_text,
                blocking=True,
            )
        )
    return _scope_result(decision, *residuals)


def _nested_scope_matches_clause(
    nested: JPCommencementNestedReference,
    clause: JPAmendmentClause,
) -> bool:
    """Compare a typed commencement-list member with one typed clause."""

    if type(nested) is not JPCommencementNestedReference:
        raise TypeError("nested scope inventory must contain typed references")
    context = clause.amending_provision
    if nested.amending_article_label:
        if context is None or context.label != nested.amending_article_label:
            return False
    if nested.kind == "table_of_contents":
        return (
            nested.relation == "amendment"
            and len(clause.target_path) == 1
            and clause.target_path[0].level == "table_of_contents"
            and clause.target_path[0].label == "contents"
        )
    clause_path = tuple(
        (item.level, item.label, item.root) for item in clause.target_path
    )
    nested_path = tuple(
        (item.level, item.label, item.root) for item in nested.path
    )
    if clause_path != nested_path:
        return False
    if nested.relation == "amendment":
        return True
    if clause.action != "insert" or clause.anchor_relation != "after":
        return False
    if nested.quantity is None:
        return False
    payload = clause.payload
    if payload is None:
        return False
    if nested.quantity == 1:
        return True
    # A multi-node insertion must carry an explicit compound payload.  The
    # current single-node carrier therefore remains safely unmatched until
    # that parser family is promoted.
    return False


def admit_japan_temporal_scope(
    assessment: JPTemporalAssessment,
    decision: JPTemporalScopeDecision,
) -> StageResult[JPTemporalAssessment]:
    """Expose one exact witnessed branch to an operation-local replay lane.

    The returned assessment retains every original branch and leaves the
    global ``admitted_for_replay`` flag untouched.  Only the typed
    ``applicable_branch_ids`` carrier changes, and only when the decision is
    exact, clause/revision-bound, and the selected branch is already admitted.
    """

    if type(assessment) is not JPTemporalAssessment:
        raise TypeError("assessment must be exactly JPTemporalAssessment")
    if type(decision) is not JPTemporalScopeDecision:
        raise TypeError("decision must be exactly JPTemporalScopeDecision")
    residuals: list[Residual] = []
    if decision.revision_id != assessment.revision_id:
        residuals.append(
            Residual(
                kind="japan_temporal_scope_revision_mismatch",
                reason="scope decision names a different assessed revision",
                scope=assessment.revision_id,
                text=(
                    f"assessment={assessment.revision_id}; decision={decision.revision_id}"
                )[:400],
                blocking=True,
            )
        )
    if decision.status != "selected_admitted":
        residuals.append(
            Residual(
                kind="japan_temporal_scope_not_admitted",
                reason="only an exact scope with an independently admitted branch may enter replay",
                scope=decision.clause_id,
                text=decision.status,
                blocking=True,
            )
        )
    if len(decision.selected_branch_ids) != 1:
        residuals.append(
            Residual(
                kind="japan_temporal_scope_selection_unresolved",
                reason="operation-local temporal admission requires exactly one selected branch",
                scope=decision.clause_id,
                text="; ".join(decision.selected_branch_ids),
                blocking=True,
            )
        )
    selected = (
        temporal_branch_for_operation(
            replace(
                assessment,
                applicable_branch_ids=decision.selected_branch_ids,
            )
        )
        if not residuals
        else None
    )
    if selected is None and not residuals:
        residuals.append(
            Residual(
                kind="japan_temporal_scope_branch_not_admitted",
                reason="selected scope branch is not admitted with an exact source witness",
                scope=decision.clause_id,
                text="; ".join(decision.selected_branch_ids),
                blocking=True,
            )
        )
    if residuals:
        return StageResult(
            value=assessment,
            residuals=tuple(residuals),
            coverage=CoverageCertificate(
                unit="japan_temporal_scope_admission",
                total=1,
                residual=1,
                totality_claimed=True,
            ),
        )
    updated = replace(
        assessment,
        applicable_branch_ids=decision.selected_branch_ids,
        coordinate_only=False,
    )
    return StageResult(
        value=updated,
        coverage=CoverageCertificate(
            unit="japan_temporal_scope_admission",
            total=1,
            owned=1,
            totality_claimed=True,
        ),
    )


def _scope_result(
    decision: JPTemporalScopeDecision,
    *residuals: Residual,
) -> StageResult[JPTemporalScopeDecision]:
    return StageResult(
        value=decision,
        residuals=tuple(residuals),
        coverage=CoverageCertificate(
            unit="japan_temporal_scope_branches",
            total=1,
            owned=1 if not residuals else 0,
            residual=0 if not residuals else 1,
            totality_claimed=True,
        ),
    )


__all__ = [
    "JAPAN_TEMPORAL_SCOPE_RULE_ID",
    "JPTemporalScopeDecision",
    "JPTemporalScopeStatus",
    "admit_japan_temporal_scope",
    "assess_japan_temporal_scope",
]
