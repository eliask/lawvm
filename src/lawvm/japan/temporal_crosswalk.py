"""Source-backed crosswalk for Act 46's Act-70 dependent branch.

The Gazette names ``令和元年法律第七十号`` while the e-Gov history that
materializes that work is the Companies Act revision whose amendment component
is ``501AC0000000070``.  This module keeps that identity join explicit and
composes it with the existing typed dependent-work PIT join.  Nothing here is
an execution permit; the caller still has to pass the resulting operation-local
assessment through the normal lower/replay seams.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import ClassVar

from lawvm.core.stage_result import CoverageCertificate, Residual, StageResult
from lawvm.japan.amendment_ast import JPSourceSpan
from lawvm.japan.commencement import (
    JPCommencementParse,
    JPCommencementSourceFact,
    JPDependentCommencementWitness,
    JPTemporalAssessment,
    admit_dependent_commencement,
    admit_external_evidence_appointed_branch,
    assess_revision_commencement,
)
from lawvm.japan.external_sources import (
    JPArchivedExternalSourcePageSet,
    JPExternalSourceEvidenceRecord,
)
from lawvm.japan.models import (
    JPRevisionRecord,
    JPRevisionId,
    JPWorkAlias,
    JPWorkCrosswalk,
    JPWorkIdentity,
    revision_xml_locator,
)
from lawvm.japan.temporal_join import (
    JPTemporalDependencyEdge,
    JPTemporalDependencyJoin,
    join_japan_temporal_dependency,
)
from lawvm.japan.temporal_scope import (
    JPTemporalScopeDecision,
    admit_japan_temporal_scope,
)


JAPAN_ACT70_SUBJECT_CROSSWALK_RULE_ID = (
    "japan.act46.act70.subject_crosswalk.v1"
)
JAPAN_ACT70_SUBJECT_ID = "501AC0000000070"
JAPAN_ACT70_CITATION = "令和元年法律第七十号"
JAPAN_ACT70_CITED_REVISION_ID = (
    "417AC0000000086_20210301_501AC0000000070"
)


@dataclass(frozen=True, slots=True)
class JPAct70TemporalAdmission:
    """One exact Act-70 identity/date join for an Act-46 clause."""

    crosswalk: JPWorkCrosswalk
    edge: JPTemporalDependencyEdge
    dependent_assessment: JPTemporalAssessment
    dependency_assessment: JPTemporalAssessment
    join: JPTemporalDependencyJoin
    rule_id: str = JAPAN_ACT70_SUBJECT_CROSSWALK_RULE_ID
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.crosswalk, JPWorkCrosswalk):
            raise TypeError("crosswalk must be JPWorkCrosswalk")
        if not isinstance(self.edge, JPTemporalDependencyEdge):
            raise TypeError("edge must be JPTemporalDependencyEdge")
        if not isinstance(self.dependent_assessment, JPTemporalAssessment):
            raise TypeError("dependent_assessment must be JPTemporalAssessment")
        if not isinstance(self.dependency_assessment, JPTemporalAssessment):
            raise TypeError("dependency_assessment must be JPTemporalAssessment")
        if not isinstance(self.join, JPTemporalDependencyJoin):
            raise TypeError("join must be JPTemporalDependencyJoin")
        if self.rule_id != JAPAN_ACT70_SUBJECT_CROSSWALK_RULE_ID:
            raise ValueError("rule_id is not caller-selectable")

    def as_dict(self) -> dict[str, object]:
        return {
            "crosswalk": self.crosswalk.as_dict(),
            "edge": self.edge.as_dict(),
            "dependent_assessment": self.dependent_assessment.as_dict(),
            "dependency_assessment": self.dependency_assessment.as_dict(),
            "join": self.join.as_dict(),
            "rule_id": self.rule_id,
            "replay_authorized": False,
        }


def build_japan_act70_crosswalk(
    evidence: JPExternalSourceEvidenceRecord,
    cited_revision: JPRevisionRecord,
) -> StageResult[JPWorkCrosswalk | None]:
    """Bind the Japanese citation to one canonical e-Gov subject identity."""

    if not isinstance(evidence, JPExternalSourceEvidenceRecord):
        raise TypeError("evidence must be JPExternalSourceEvidenceRecord")
    if not isinstance(cited_revision, JPRevisionRecord):
        raise TypeError("cited_revision must be JPRevisionRecord")
    residuals: list[Residual] = []
    if evidence.subject_id != JAPAN_ACT70_SUBJECT_ID:
        residuals.append(
            Residual(
                kind="japan_act70_subject_crosswalk_subject_mismatch",
                reason="Act-70 evidence subject is not the exact cited law ID",
                scope=JAPAN_ACT70_CITATION,
                source_unit_id=evidence.page_set_receipt_locator,
                text=evidence.subject_id[:400],
                blocking=True,
            )
        )
    if JAPAN_ACT70_CITATION not in evidence.subject_witness.binding.text:
        residuals.append(
            Residual(
                kind="japan_act70_subject_crosswalk_citation_missing",
                reason="publisher subject span does not contain the exact cited law number",
                scope=JAPAN_ACT70_CITATION,
                source_unit_id=evidence.subject_witness.binding.locator,
                text=evidence.subject_witness.binding.text[:400],
                blocking=True,
            )
        )
    if cited_revision.revision_id.raw != JAPAN_ACT70_CITED_REVISION_ID:
        residuals.append(
            Residual(
                kind="japan_act70_subject_crosswalk_revision_mismatch",
                reason="cited work is not the exact archived Companies Act revision",
                scope=JAPAN_ACT70_SUBJECT_ID,
                source_unit_id=revision_xml_locator(cited_revision.revision_id),
                text=cited_revision.revision_id.raw[:400],
                blocking=True,
            )
        )
    if cited_revision.amendment_law_id != JAPAN_ACT70_SUBJECT_ID:
        residuals.append(
            Residual(
                kind="japan_act70_subject_crosswalk_amender_mismatch",
                reason="cited revision amendment identity disagrees with Act-70 subject",
                scope=JAPAN_ACT70_SUBJECT_ID,
                source_unit_id=revision_xml_locator(cited_revision.revision_id),
                text=str(cited_revision.amendment_law_id)[:400],
                blocking=True,
            )
        )
    if residuals:
        return StageResult(
            value=None,
            residuals=tuple(residuals),
            coverage=CoverageCertificate(
                unit=JAPAN_ACT70_SUBJECT_CROSSWALK_RULE_ID,
                total=1,
                residual=1,
                totality_claimed=True,
            ),
        )
    canonical = JPWorkIdentity(
        canonical_id=f"jp:egov:{JAPAN_ACT70_SUBJECT_ID}",
        work_kind="amending_act",
        source_id=JAPAN_ACT70_SUBJECT_ID,
    )
    aliases = (
        JPWorkAlias(
            provider="japanese.law_number",
            value=JAPAN_ACT70_CITATION,
            locator=evidence.subject_witness.binding.locator,
            relation="publisher_subject_citation",
        ),
        JPWorkAlias(
            provider="gazette.subject_id",
            value=evidence.subject_id,
            locator=evidence.page_set_receipt_locator,
            relation="publisher_subject_id",
        ),
        JPWorkAlias(
            provider="egov.cited_revision",
            value=cited_revision.revision_id.raw,
            locator=revision_xml_locator(cited_revision.revision_id),
            relation="effect_revision",
        ),
    )
    crosswalk = JPWorkCrosswalk(
        canonical=canonical,
        aliases=aliases,
        status="consistent",
        findings=(),
    )
    return StageResult(
        value=crosswalk,
        coverage=CoverageCertificate(
            unit=JAPAN_ACT70_SUBJECT_CROSSWALK_RULE_ID,
            total=1,
            owned=1,
            totality_claimed=True,
        ),
    )


def admit_japan_act70_dependency(
    dependent: JPTemporalAssessment,
    scope: JPTemporalScopeDecision,
    archived: JPArchivedExternalSourcePageSet,
    evidence: JPExternalSourceEvidenceRecord,
    cited_revision: JPRevisionRecord,
) -> StageResult[JPAct70TemporalAdmission | None]:
    """Admit Act-46 item 3 only after exact subject/date PIT composition."""

    for name, value, expected in (
        ("dependent", dependent, JPTemporalAssessment),
        ("scope", scope, JPTemporalScopeDecision),
        ("archived", archived, JPArchivedExternalSourcePageSet),
        ("evidence", evidence, JPExternalSourceEvidenceRecord),
        ("cited_revision", cited_revision, JPRevisionRecord),
    ):
        if not isinstance(value, expected):
            raise TypeError(f"{name} must be {expected.__name__}")
    if scope.status not in {"selected_witness_pending", "selected_admitted"}:
        return _blocked(
            "japan_act70_dependency_scope_unresolved",
            "Act-70 dependency requires one selected Act-46 numbered scope",
            dependent.revision_id,
        )
    if len(scope.selected_branch_ids) != 1:
        return _blocked(
            "japan_act70_dependency_scope_unresolved",
            "Act-70 dependency requires exactly one selected branch",
            dependent.revision_id,
        )
    selected_id = scope.selected_branch_ids[0]
    selected = next(
        (branch for branch in dependent.branches if branch.branch_id == selected_id),
        None,
    )
    if selected is None or selected.source_fact.kind != "dependent_date":
        return _blocked(
            "japan_act70_dependency_branch_unresolved",
            "selected Act-46 scope is not a dependent-date branch",
            dependent.revision_id,
        )
    crosswalk = build_japan_act70_crosswalk(evidence, cited_revision)
    if crosswalk.value is None:
        return StageResult(
            value=None,
            residuals=crosswalk.residuals,
            coverage=crosswalk.coverage,
        )
    source_binding = evidence.instrument_binding
    cited_fact = JPCommencementSourceFact(
        kind="appointed_date",
        effective_date=None,
        source_span=JPSourceSpan(
            source_binding.locator,
            source_binding.char_start,
            source_binding.char_end,
        ),
        source_text=source_binding.text,
        appointed_by=evidence.appointed_by,
    )
    cited_source = JPCommencementParse(
        manifestation_id=evidence.page_set_receipt_locator,
        facts=(cited_fact,),
    )
    cited_assessment = assess_revision_commencement(cited_revision, cited_source)
    cited_branch = cited_assessment.value.branches[0]
    admitted_cited = admit_external_evidence_appointed_branch(
        cited_assessment.value,
        archived,
        evidence,
        branch_id=cited_branch.branch_id,
        expected_subject_id=JAPAN_ACT70_SUBJECT_ID,
        expected_instrument_id=evidence.instrument_id,
    )
    if admitted_cited.value is None:
        return StageResult(
            value=None,
            residuals=(*cited_assessment.residuals, *admitted_cited.residuals),
            coverage=CoverageCertificate(
                unit=JAPAN_ACT70_SUBJECT_CROSSWALK_RULE_ID,
                total=2,
                residual=1,
                totality_claimed=True,
            ),
        )
    witness = JPDependentCommencementWitness(
        dependency_id=selected.source_fact.dependency_hint,
        source_locator=evidence.page_set_receipt_locator,
        source_digest=evidence.page_set_digest,
        effective_date=evidence.effective_date,
    )
    admitted_dependent = admit_dependent_commencement(
        dependent,
        witness,
        branch_id=selected_id,
    )
    # ``admit_dependent_commencement`` owns the independent Act-70 witness and
    # therefore upgrades this exact branch to ``admitted``.  The original
    # clause-local scope was necessarily pending before that witness existed;
    # carry the same exact branch identity across the promotion boundary rather
    # than asking a late raw-text fallback to choose it again.
    admitted_scope = replace(scope, status="selected_admitted")
    scoped = admit_japan_temporal_scope(admitted_dependent.value, admitted_scope)
    residuals = (
        *crosswalk.residuals,
        *cited_assessment.residuals,
        *admitted_cited.residuals,
        *admitted_dependent.residuals,
        *scoped.residuals,
    )
    if scoped.value is None:
        return StageResult(value=None, residuals=residuals)
    dependency_branch = admitted_cited.value.branches[0]
    edge = JPTemporalDependencyEdge(
        dependent_work_id=dependent.revision_id,
        dependency_work_id=cited_revision.revision_id.raw,
        dependent_branch_id=selected_id,
        dependency_branch_id=dependency_branch.branch_id,
        source_locator=evidence.page_set_receipt_locator,
        source_digest=evidence.page_set_digest,
    )
    dependent_as_of = JPRevisionId.parse(dependent.revision_id).effective_date
    joined = join_japan_temporal_dependency(
        scoped.value,
        admitted_cited.value,
        edge,
        dependent_as_of,
    )
    residuals = (*residuals, *joined.residuals)
    if joined.value is None or joined.value.status != "joined":
        return StageResult(value=None, residuals=residuals)
    admission = JPAct70TemporalAdmission(
        crosswalk=crosswalk.value,
        edge=edge,
        dependent_assessment=scoped.value,
        dependency_assessment=admitted_cited.value,
        join=joined.value,
    )
    return StageResult(
        value=admission,
        residuals=residuals,
        coverage=CoverageCertificate(
            unit=JAPAN_ACT70_SUBJECT_CROSSWALK_RULE_ID,
            total=2,
            owned=2,
            residual=0,
            totality_claimed=True,
        ),
    )


def _blocked(
    kind: str,
    reason: str,
    scope: str,
) -> StageResult[JPAct70TemporalAdmission | None]:
    residual = Residual(
        kind=kind,
        reason=reason,
        scope=scope,
        source_unit_id=scope,
        text=scope[:400],
        blocking=True,
    )
    return StageResult(
        value=None,
        residuals=(residual,),
        coverage=CoverageCertificate(
            unit=JAPAN_ACT70_SUBJECT_CROSSWALK_RULE_ID,
            total=1,
            residual=1,
            totality_claimed=True,
        ),
    )


__all__ = [
    "JAPAN_ACT70_CITATION",
    "JAPAN_ACT70_CITED_REVISION_ID",
    "JAPAN_ACT70_SUBJECT_CROSSWALK_RULE_ID",
    "JAPAN_ACT70_SUBJECT_ID",
    "JPAct70TemporalAdmission",
    "admit_japan_act70_dependency",
    "build_japan_act70_crosswalk",
]
