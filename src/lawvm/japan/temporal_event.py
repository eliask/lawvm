"""Promote fully witnessed Japan commencement branches to core events.

The Japan temporal selectors and dependency graph are intentionally
observation-only.  This module owns two narrow promotion seams: one for an
exactly one admitted, non-dependent branch, and one for a dependent branch
whose cited work has been joined at the exact effective date with an explicit
source witness for the edge and both selected branches.  Pending, competing,
identity-drifting or incompletely witnessed inputs remain typed residuals.
"""

from __future__ import annotations

from dataclasses import dataclass
from lawvm.core.provenance import OperationSource
from lawvm.core.source_witness import DigestWitness, SourceWitness
from lawvm.core.stage_result import (
    CoverageCertificate,
    EvidenceBundle,
    Residual,
    StageResult,
)
from lawvm.core.temporal import (
    FIXED_DATE_KIND,
    ActivationRule,
    TemporalEvent,
    TemporalEventBindingMode,
    TemporalOperationSelector,
    TemporalScope,
)
from lawvm.japan.commencement import (
    JPTemporalAssessment,
    JPTemporalBranch,
    temporal_admitted_for_operation,
    temporal_branch_for_operation,
)
from lawvm.japan.models import JPRevisionId, JapanRevisionIdError
from lawvm.japan.temporal_join import JPTemporalDependencyJoin


JAPAN_TEMPORAL_CORE_EVENT_RULE_ID = "japan.temporal.core_event_admission.v1"
JAPAN_TEMPORAL_DEPENDENCY_CORE_EVENT_RULE_ID = (
    "japan.temporal.dependency_core_event_admission.v1"
)


@dataclass(frozen=True, slots=True)
class JPTemporalEventAdmission:
    """A source-bound core ``TemporalEvent`` admission certificate."""

    event: TemporalEvent
    revision_id: str
    branch_id: str
    source_locator: str
    source_digest: str
    rule_id: str = JAPAN_TEMPORAL_CORE_EVENT_RULE_ID
    dependency_work_id: str = ""
    dependency_branch_id: str = ""
    dependency_source_locator: str = ""
    dependency_source_digest: str = ""
    dependent_branch_source_locator: str = ""
    dependent_branch_source_digest: str = ""

    def __post_init__(self) -> None:
        if type(self.event) is not TemporalEvent:
            raise TypeError("event must be exactly TemporalEvent")
        for name in (
            "revision_id",
            "branch_id",
            "source_locator",
            "source_digest",
            "rule_id",
        ):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"{name} must be non-empty text")
        if self.rule_id not in {
            JAPAN_TEMPORAL_CORE_EVENT_RULE_ID,
            JAPAN_TEMPORAL_DEPENDENCY_CORE_EVENT_RULE_ID,
        }:
            raise ValueError("rule_id is not caller-selectable")
        dependency_values = (
            self.dependency_work_id,
            self.dependency_branch_id,
            self.dependency_source_locator,
            self.dependency_source_digest,
            self.dependent_branch_source_locator,
            self.dependent_branch_source_digest,
        )
        if any(type(value) is not str for value in dependency_values):
            raise TypeError("dependency event fields must be text")
        if any(dependency_values) and not all(dependency_values):
            raise ValueError(
                "dependency event admission requires all dependency identity "
                "and witness fields together"
            )
        if self.rule_id == JAPAN_TEMPORAL_DEPENDENCY_CORE_EVENT_RULE_ID:
            if not all(dependency_values):
                raise ValueError(
                    "dependency core event admission requires edge, dependent-branch "
                    "and cited-branch witness fields"
                )
            if not all(
                _is_sha256(digest)
                for digest in (
                    self.source_digest,
                    self.dependency_source_digest,
                    self.dependent_branch_source_digest,
                )
            ):
                raise ValueError(
                    "dependency event edge, cited-branch and dependent-branch "
                    "source digests must be SHA-256 hex"
                )
        elif any(dependency_values):
            raise ValueError(
                "dependency witness fields require the dependency admission rule"
            )
        selector = self.event.target_operation
        if selector is None:
            raise ValueError(
                "admitted Japan temporal event requires exact operation binding"
            )
        if selector.source_statute != _expected_source_statute_id_text(
            self.revision_id
        ):
            raise ValueError("event source statute must match the admitted revision")

    def as_dict(self) -> dict[str, object]:
        selector = self.event.target_operation
        return {
            "event_id": self.event.event_id,
            "event_kind": self.event.kind,
            "effective": self.event.effective,
            "scope_target_statute": self.event.scope.target_statute,
            "operation_id": selector.operation_id if selector is not None else "",
            "operation_source_statute": selector.source_statute if selector is not None else "",
            "revision_id": self.revision_id,
            "branch_id": self.branch_id,
            "source_locator": self.source_locator,
            "source_digest": self.source_digest,
            "rule_id": self.rule_id,
            "dependency_work_id": self.dependency_work_id,
            "dependency_branch_id": self.dependency_branch_id,
            "dependency_source_locator": self.dependency_source_locator,
            "dependency_source_digest": self.dependency_source_digest,
            "dependent_branch_source_locator": self.dependent_branch_source_locator,
            "dependent_branch_source_digest": self.dependent_branch_source_digest,
            "portable_execution_authorization": False,
        }


def admit_japan_temporal_event(
    assessment: JPTemporalAssessment,
    *,
    operation_id: str,
    target_statute_id: str,
    source_statute_id: str,
    event_id: str,
    source_title: str = "",
    dependency_assessment: JPTemporalAssessment | None = None,
    dependency_join: JPTemporalDependencyJoin | None = None,
) -> StageResult[JPTemporalEventAdmission | None]:
    """Admit one exact Japan branch as a core operation-bound event.

    The source work identity, branch identity, witness pair and operation
    selector are all checked before construction.  A dependent-date branch
    stays blocked unless the caller supplies the separate exact dependency
    assessment/join seam below; a graph observation alone is never a legal
    commencement permit.
    """

    if type(assessment) is not JPTemporalAssessment:
        raise TypeError("assessment must be exactly JPTemporalAssessment")
    for name, value in (
        ("operation_id", operation_id),
        ("target_statute_id", target_statute_id),
        ("source_statute_id", source_statute_id),
        ("event_id", event_id),
    ):
        if type(value) is not str or not value.strip():
            raise ValueError(f"{name} must be non-empty text")
    if source_statute_id != _expected_source_statute_id(assessment):
        return _blocked(
            assessment,
            "japan_temporal_core_event_source_identity_mismatch",
            "core event source statute does not match the assessed revision",
        )
    if not temporal_admitted_for_operation(assessment):
        return _blocked(
            assessment,
            "japan_temporal_core_event_assessment_not_admitted",
            "temporal assessment is coordinate-only or has not passed source admission",
        )
    branch = temporal_branch_for_operation(assessment)
    if branch is None:
        return _blocked(
            assessment,
            "japan_temporal_core_event_branch_not_admitted",
            "core event admission requires an admitted temporal branch",
        )
    if branch.source_fact.kind == "dependent_date":
        if dependency_assessment is not None or dependency_join is not None:
            if dependency_assessment is None or dependency_join is None:
                return _blocked(
                    assessment,
                    "japan_temporal_core_event_dependency_context_incomplete",
                    "dependent core event admission requires both cited assessment and joined edge",
                )
            return admit_japan_dependent_temporal_event(
                assessment,
                dependency_assessment,
                dependency_join,
                operation_id=operation_id,
                target_statute_id=target_statute_id,
                source_statute_id=source_statute_id,
                event_id=event_id,
                source_title=source_title,
            )
        return _blocked(
            assessment,
            "japan_temporal_core_event_dependent_branch_unresolved",
            "a dependency graph observation cannot mint a core commencement event",
        )
    if branch.effective_date is None:
        return _blocked(
            assessment,
            "japan_temporal_core_event_effective_date_missing",
            "admitted temporal branch has no effective date",
        )
    if not branch.witness_source_locator or not _is_sha256(branch.witness_source_digest):
        return _blocked(
            assessment,
            "japan_temporal_core_event_witness_incomplete",
            "core event admission requires a source locator and sha256 witness digest",
        )

    effective = branch.effective_date.isoformat()
    source_witness = SourceWitness(
        source_role="japan.commencement",
        artifact_id=assessment.revision_id,
        source_unit_id=branch.source_fact.source_span.unit_id,
        locator=branch.witness_source_locator,
        digest=DigestWitness(
            digest_algorithm="sha256",
            digest=branch.witness_source_digest,
        ),
        source_lane="enacted",
        metadata={"branch_id": branch.branch_id, "rule_id": JAPAN_TEMPORAL_CORE_EVENT_RULE_ID},
    )
    event = TemporalEvent(
        event_id=event_id,
        kind="commence",
        scope=TemporalScope(target_statute=target_statute_id),
        effective=effective,
        source=OperationSource(
            statute_id=source_statute_id,
            title=source_title,
            effective=effective,
            raw_text=branch.source_fact.source_text,
            commencement_source=branch.witness_source_locator,
        ),
        activation_rule=ActivationRule(
            kind=FIXED_DATE_KIND,
            effective_date=effective,
            raw_text=branch.source_fact.source_text,
        ),
        target_operation=TemporalOperationSelector(
            source_statute=source_statute_id,
            operation_id=operation_id,
        ),
        binding_mode=TemporalEventBindingMode.EXACT_OPERATION,
        derived_from_effect_intent=f"japan.commencement:{branch.source_fact.kind}",
    )
    admission = JPTemporalEventAdmission(
        event=event,
        revision_id=assessment.revision_id,
        branch_id=branch.branch_id,
        source_locator=branch.witness_source_locator,
        source_digest=branch.witness_source_digest,
    )
    return StageResult(
        value=admission,
        evidence=EvidenceBundle(witnesses=(source_witness,)),
        coverage=CoverageCertificate(
            unit="japan_temporal_core_event_admission",
            total=1,
            owned=1,
            totality_claimed=True,
        ),
    )


def admit_japan_dependent_temporal_event(
    assessment: JPTemporalAssessment,
    dependency_assessment: JPTemporalAssessment,
    dependency_join: JPTemporalDependencyJoin,
    *,
    operation_id: str,
    target_statute_id: str,
    source_statute_id: str,
    event_id: str,
    source_title: str = "",
) -> StageResult[JPTemporalEventAdmission | None]:
    """Promote one source-witnessed dependent branch to a core event.

    The join is an evidence carrier, not a permit.  Promotion requires the
    exact dependent and cited assessments named by the join, one admitted
    branch on each side, equal effective dates, and SHA-256 witnesses for the
    dependency edge and both selected source branches.  The resulting event
    is still bound to one exact operation and is not portable authority.
    """

    for name, value, expected in (
        ("assessment", assessment, JPTemporalAssessment),
        ("dependency_assessment", dependency_assessment, JPTemporalAssessment),
        ("dependency_join", dependency_join, JPTemporalDependencyJoin),
    ):
        if type(value) is not expected:
            raise TypeError(f"{name} must be exactly {expected.__name__}")
    for name, value in (
        ("operation_id", operation_id),
        ("target_statute_id", target_statute_id),
        ("source_statute_id", source_statute_id),
        ("event_id", event_id),
    ):
        if type(value) is not str or not value.strip():
            raise ValueError(f"{name} must be non-empty text")

    edge = dependency_join.edge
    if (
        source_statute_id != _expected_source_statute_id(assessment)
        or edge.dependent_work_id != assessment.revision_id
    ):
        return _dependency_blocked(
            assessment,
            "japan_temporal_dependency_core_event_source_identity_mismatch",
            "dependent source statute does not match the assessed work and edge",
        )
    if edge.dependency_work_id != dependency_assessment.revision_id:
        return _dependency_blocked(
            assessment,
            "japan_temporal_dependency_core_event_cited_identity_mismatch",
            "cited assessment identity does not match the dependency edge",
        )
    if dependency_join.status != "joined":
        return _dependency_blocked(
            assessment,
            "japan_temporal_dependency_core_event_join_not_admitted",
            "a blocked dependency join cannot mint a core event",
        )
    if (
        dependency_join.selected_dependent_branch_id != edge.dependent_branch_id
        or dependency_join.selected_dependency_branch_id != edge.dependency_branch_id
    ):
        return _dependency_blocked(
            assessment,
            "japan_temporal_dependency_core_event_edge_selection_mismatch",
            "joined branch selections do not match the source dependency edge",
        )
    if not temporal_admitted_for_operation(assessment):
        return _dependency_blocked(
            assessment,
            "japan_temporal_dependency_core_event_dependent_not_admitted",
            "dependent assessment is coordinate-only or not source-admitted",
        )
    if not temporal_admitted_for_operation(dependency_assessment):
        return _dependency_blocked(
            assessment,
            "japan_temporal_dependency_core_event_cited_not_admitted",
            "cited assessment is coordinate-only or not source-admitted",
        )

    dependent_branch = _branch_by_id(
        assessment, dependency_join.selected_dependent_branch_id
    )
    cited_branch = _branch_by_id(
        dependency_assessment, dependency_join.selected_dependency_branch_id
    )
    if dependent_branch is None or cited_branch is None:
        return _dependency_blocked(
            assessment,
            "japan_temporal_dependency_core_event_branch_missing",
            "joined dependency result names an unknown selected branch",
        )
    selected_dependent = temporal_branch_for_operation(assessment)
    selected_cited = temporal_branch_for_operation(dependency_assessment)
    if (
        selected_dependent is None
        or selected_cited is None
        or selected_dependent.branch_id != dependent_branch.branch_id
        or selected_cited.branch_id != cited_branch.branch_id
    ):
        return _dependency_blocked(
            assessment,
            "japan_temporal_dependency_core_event_scope_selection_mismatch",
            "dependency join branches are not the operation-local admitted branches",
        )
    if dependent_branch.kind != "dependent_date":
        return _dependency_blocked(
            assessment,
            "japan_temporal_dependency_core_event_branch_kind_mismatch",
            "dependent core event requires a dependent-date source branch",
        )
    if dependent_branch.status != "admitted" or cited_branch.status != "admitted":
        return _dependency_blocked(
            assessment,
            "japan_temporal_dependency_core_event_branch_not_admitted",
            "both selected dependency branches must be admitted",
        )
    effective_date = dependency_join.dependent_effective_date
    if (
        effective_date is None
        or dependent_branch.effective_date != effective_date
        or cited_branch.effective_date != effective_date
        or dependency_join.dependency_selected_as_of != effective_date
    ):
        return _dependency_blocked(
            assessment,
            "japan_temporal_dependency_core_event_date_mismatch",
            "dependent join and both selected branches must carry one exact effective date",
        )
    witness_values = (
        edge.source_locator,
        edge.source_digest,
        dependent_branch.witness_source_locator,
        dependent_branch.witness_source_digest,
        cited_branch.witness_source_locator,
        cited_branch.witness_source_digest,
    )
    if not all(witness_values) or any(
        not _is_sha256(value)
        for value in (
            edge.source_digest,
            dependent_branch.witness_source_digest,
            cited_branch.witness_source_digest,
        )
    ):
        return _dependency_blocked(
            assessment,
            "japan_temporal_dependency_core_event_witness_incomplete",
            "dependency event admission requires edge and both branch SHA-256 witnesses",
        )

    effective = effective_date.isoformat()
    source_witnesses = (
        SourceWitness(
            source_role="japan.commencement.dependency_edge",
            artifact_id=assessment.revision_id,
            source_unit_id=dependent_branch.source_fact.source_span.unit_id,
            locator=edge.source_locator,
            digest=DigestWitness(
                digest_algorithm="sha256",
                digest=edge.source_digest,
            ),
            source_lane="enacted",
            metadata={
                "dependency_work_id": edge.dependency_work_id,
                "dependent_branch_id": dependent_branch.branch_id,
                "dependency_branch_id": cited_branch.branch_id,
                "rule_id": JAPAN_TEMPORAL_DEPENDENCY_CORE_EVENT_RULE_ID,
            },
        ),
        SourceWitness(
            source_role="japan.commencement.dependent_branch",
            artifact_id=assessment.revision_id,
            source_unit_id=dependent_branch.source_fact.source_span.unit_id,
            locator=dependent_branch.witness_source_locator,
            digest=DigestWitness(
                digest_algorithm="sha256",
                digest=dependent_branch.witness_source_digest,
            ),
            source_lane="enacted",
            metadata={"branch_id": dependent_branch.branch_id},
        ),
        SourceWitness(
            source_role="japan.commencement.dependency_branch",
            artifact_id=dependency_assessment.revision_id,
            source_unit_id=cited_branch.source_fact.source_span.unit_id,
            locator=cited_branch.witness_source_locator,
            digest=DigestWitness(
                digest_algorithm="sha256",
                digest=cited_branch.witness_source_digest,
            ),
            source_lane="enacted",
            metadata={"branch_id": cited_branch.branch_id},
        ),
    )
    event = TemporalEvent(
        event_id=event_id,
        kind="commence",
        scope=TemporalScope(target_statute=target_statute_id),
        effective=effective,
        source=OperationSource(
            statute_id=source_statute_id,
            title=source_title,
            effective=effective,
            raw_text=dependent_branch.source_fact.source_text,
            commencement_source=edge.source_locator,
        ),
        activation_rule=ActivationRule(
            kind=FIXED_DATE_KIND,
            effective_date=effective,
            raw_text=dependent_branch.source_fact.source_text,
        ),
        target_operation=TemporalOperationSelector(
            source_statute=source_statute_id,
            operation_id=operation_id,
        ),
        binding_mode=TemporalEventBindingMode.EXACT_OPERATION,
        derived_from_effect_intent=(
            "japan.dependent_commencement:" + edge.dependency_work_id
        ),
    )
    admission = JPTemporalEventAdmission(
        event=event,
        revision_id=assessment.revision_id,
        branch_id=dependent_branch.branch_id,
        source_locator=edge.source_locator,
        source_digest=edge.source_digest,
        rule_id=JAPAN_TEMPORAL_DEPENDENCY_CORE_EVENT_RULE_ID,
        dependency_work_id=edge.dependency_work_id,
        dependency_branch_id=cited_branch.branch_id,
        dependency_source_locator=cited_branch.witness_source_locator,
        dependency_source_digest=cited_branch.witness_source_digest,
        dependent_branch_source_locator=dependent_branch.witness_source_locator,
        dependent_branch_source_digest=dependent_branch.witness_source_digest,
    )
    return StageResult(
        value=admission,
        evidence=EvidenceBundle(witnesses=source_witnesses),
        coverage=CoverageCertificate(
            unit="japan_temporal_dependency_core_event_admission",
            total=3,
            owned=3,
            totality_claimed=True,
        ),
    )


def _branch_by_id(
    assessment: JPTemporalAssessment, branch_id: str
) -> JPTemporalBranch | None:
    matches = tuple(branch for branch in assessment.branches if branch.branch_id == branch_id)
    return matches[0] if len(matches) == 1 else None


def _dependency_blocked(
    assessment: JPTemporalAssessment,
    kind: str,
    reason: str,
) -> StageResult[JPTemporalEventAdmission | None]:
    return StageResult(
        value=None,
        residuals=(
            Residual(
                kind=kind,
                reason=reason,
                scope=assessment.revision_id,
                text=assessment.rule.source_text[:400],
                blocking=True,
            ),
        ),
        coverage=CoverageCertificate(
            unit="japan_temporal_dependency_core_event_admission",
            total=3,
            residual=3,
            totality_claimed=True,
        ),
    )


def _blocked(
    assessment: JPTemporalAssessment,
    kind: str,
    reason: str,
) -> StageResult[JPTemporalEventAdmission | None]:
    return StageResult(
        value=None,  # type: ignore[arg-type]
        residuals=(
            Residual(
                kind=kind,
                reason=reason,
                scope=assessment.revision_id,
                text=assessment.rule.source_text[:400],
                blocking=True,
            ),
        ),
        coverage=CoverageCertificate(
            unit="japan_temporal_core_event_admission",
            total=1,
            residual=1,
            totality_claimed=True,
        ),
    )


def _is_sha256(value: str) -> bool:
    return (
        type(value) is str
        and len(value) == 64
        and all(character in "0123456789abcdef" for character in value)
    )


def _expected_source_statute_id(assessment: JPTemporalAssessment) -> str:
    """Resolve the amending-law subject carried by a revision assessment.

    Production assessments use the lossless e-Gov revision id as their
    ``revision_id`` while operation/event sources use the amending-law id.  A
    validated revision id therefore binds the two subjects through its typed
    ``amendment_law_id`` component.  Small synthetic assessments in the test
    and exploration lanes intentionally use opaque ids; for those carriers,
    preserving the historical exact-id comparison is the conservative
    compatibility rule.
    """

    return _expected_source_statute_id_text(assessment.revision_id)


def _expected_source_statute_id_text(revision_id: str) -> str:
    try:
        return JPRevisionId.parse(revision_id).amendment_law_id
    except JapanRevisionIdError:
        return revision_id


__all__ = [
    "JAPAN_TEMPORAL_CORE_EVENT_RULE_ID",
    "JAPAN_TEMPORAL_DEPENDENCY_CORE_EVENT_RULE_ID",
    "JPTemporalEventAdmission",
    "admit_japan_dependent_temporal_event",
    "admit_japan_temporal_event",
]
