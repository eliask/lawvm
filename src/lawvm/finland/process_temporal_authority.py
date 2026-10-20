"""Amendment-level temporal authority derivation for ``process_muutoslaki``."""

import datetime as dt
import logging
from dataclasses import dataclass
from typing import cast
from collections.abc import Callable

from lawvm.core.temporal import ActivationRule
from lawvm.core.phase_result import Finding
from lawvm.core.semantic_types import MetaClauseKind
from lawvm.finland.johtolause import ClauseParseResult
from lawvm.finland.johtolause.surface_model import (
    MetaClauseScope,
    MetaClauseTemporalShape,
    SurfaceMetaClause,
)
from lawvm.finland.source_model import AmendmentSourceModel
from lawvm.finland.effective_date_authority import (
    FI_TYPED_CROSS_SOURCE_COMMENCEMENT_STEP,
    FI_TYPED_ENTRY_INTO_FORCE_STEP,
    CrossSourceCommencementTrigger,
    FixedEntryIntoForceAuthority,
    FixedEntryIntoForceQualificationStatus,
)
from lawvm.finland.temporal_lowering import (
    activation_rules_from_meta_clauses,
    classify_contingent,
    default_activation_rule,
)

RecordProcessFinding = Callable[..., Finding]

logger = logging.getLogger(__name__)


class ConflictingEffectiveDateAuthority(ValueError):
    """Two typed source loci claim incompatible amendment commencement."""

    def __init__(
        self,
        *,
        fixed_clause_text: str,
        competing_clause_texts: tuple[str, ...],
    ) -> None:
        self.fixed_clause_text = fixed_clause_text[:400]
        self.competing_clause_texts = tuple(
            text[:400] for text in competing_clause_texts
        )
        super().__init__(
            "typed amendment-wide commencement authorities conflict: "
            + " | ".join(
                (self.fixed_clause_text, *self.competing_clause_texts)
            )[:900]
        )


class UnresolvedAmendmentCommencementAuthority(ValueError):
    """A commencement clause cannot safely govern amendment-wide time."""

    def __init__(self, *, code: str, clause_texts: tuple[str, ...]) -> None:
        self.code = code
        self.clause_texts = tuple(text[:400] for text in clause_texts)
        super().__init__(code + ": " + " | ".join(self.clause_texts)[:900])


def _activation_semantic_key(rule: ActivationRule) -> tuple[str, str, str]:
    return (rule.kind, rule.effective_date, rule.condition_ref)


@dataclass(frozen=True, slots=True)
class AmendmentTemporalAuthority:
    effective_date: dt.date | None
    expiry_date: dt.date | None
    issue_date: dt.date | None
    effective_step: str
    primary_activation_rule: ActivationRule
    typed_contingent: bool
    fixed_entry_into_force_authority: FixedEntryIntoForceAuthority | None = None
    cross_source_commencement_trigger: CrossSourceCommencementTrigger | None = None

    def __post_init__(self) -> None:
        if self.primary_activation_rule.kind == "fixed_date":
            if self.effective_date is None:
                raise ValueError("fixed activation rule requires an effective date")
            if self.primary_activation_rule.effective_date != self.effective_date.isoformat():
                raise ValueError("fixed activation rule disagrees with effective date")
        authority = self.fixed_entry_into_force_authority
        trigger = self.cross_source_commencement_trigger
        if authority is not None and trigger is not None:
            raise ValueError(
                "temporal authority cannot carry two admitted date authorities"
            )
        if authority is not None:
            expected_step = FI_TYPED_ENTRY_INTO_FORCE_STEP
            admitted_date = authority.effective_date
            admitted_rule = authority.activation_rule
        elif trigger is not None:
            expected_step = FI_TYPED_CROSS_SOURCE_COMMENCEMENT_STEP
            admitted_date = trigger.effective_date
            admitted_rule = trigger.activation_rule
        else:
            if self.effective_step in {
                FI_TYPED_ENTRY_INTO_FORCE_STEP,
                FI_TYPED_CROSS_SOURCE_COMMENCEMENT_STEP,
            }:
                raise ValueError("typed temporal step requires admitted authority")
            return
        if self.effective_step != expected_step:
            raise ValueError("typed temporal authority requires its exact step")
        if self.effective_date != admitted_date:
            raise ValueError("typed temporal date disagrees with admitted authority")
        if self.primary_activation_rule != admitted_rule:
            raise ValueError("typed temporal rule disagrees with admitted authority")


@dataclass(slots=True)
class ProcessTemporalAuthorityContext:
    amendment_id: str
    parse_result: ClauseParseResult
    source_model: AmendmentSourceModel
    record_finding: RecordProcessFinding

    def derive(self) -> AmendmentTemporalAuthority:
        effective_date, effective_step = self.source_model.effective_date_with_step()
        expiry_date = self.source_model.expiry_date()
        issue_date = self.source_model.issue_date()
        qualification = self.source_model.effective_date_qualification()
        if (
            qualification is not None
            and qualification.qualification_status
            is FixedEntryIntoForceQualificationStatus.UNRESOLVED
        ):
            clause_texts = (
                (qualification.clause_snippet,)
                if qualification.clause_snippet
                else ()
            )
            if (
                qualification.reason_code
                == "fi_cross_act_commencement_pending_decree_unresolved"
            ):
                finding_code = "TIME.UNRESOLVED_COMMENCEMENT_TRIGGER"
                finding_message = (
                    "Commencement depends on an external trigger (decree/condition) "
                    "not yet resolved."
                )
            else:
                finding_code = "TIME.ENTRY_INTO_FORCE_AUTHORITY_UNRESOLVED"
                finding_message = (
                    "A source-present entry-into-force construction failed typed "
                    "qualification and cannot fall back to legacy text scanning."
                )
            self.record_finding(
                kind=finding_code,
                message=finding_message,
                source_statute=self.amendment_id,
                detail={
                    "reason_code": qualification.reason_code,
                    "clause_texts": clause_texts,
                },
                blocking=True,
            )
            raise UnresolvedAmendmentCommencementAuthority(
                code=finding_code,
                clause_texts=clause_texts,
            )
        if (
            qualification is not None
            and qualification.qualification_status
            is FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
        ):
            self.record_finding(
                kind="TIME.ENTRY_INTO_FORCE_LEGACY_COMPATIBILITY_DEFERRED",
                message=(
                    "Entry-into-force semantics remain on the explicitly maintained "
                    "legacy compatibility owner and are not source-qualified authority."
                ),
                source_statute=self.amendment_id,
                detail={
                    "reason_code": qualification.reason_code,
                    "source_snippet": qualification.clause_snippet,
                    "legacy_owner": "finland legacy metadata date-extraction lane",
                    "deletion_trigger": (
                        "canonical entry-into-force parsing owns every source unit, "
                        "scope, semantic conflict, and residual in this reason family"
                    ),
                },
                role="obligation",
                blocking=False,
            )

        if type(self.parse_result) is not ClauseParseResult:
            raise TypeError("temporal authority requires exact ClauseParseResult")
        if any(
            type(clause) is not SurfaceMetaClause
            for clause in self.parse_result.meta_clauses
        ):
            raise TypeError("temporal authority requires exact typed meta clauses")
        meta_clauses = cast(
            tuple[SurfaceMetaClause, ...],
            self.parse_result.meta_clauses,
        )
        fixed_authority = qualification.authority if qualification is not None else None
        cross_source_trigger = (
            qualification.cross_source_commencement_trigger
            if qualification is not None
            else None
        )
        source_context_exclusions = (
            fixed_authority.excluded_target_state_commencements
            if fixed_authority is not None
            else ()
        )
        if source_context_exclusions:
            self.record_finding(
                kind="TIME.TARGET_STATE_COMMENCEMENT_EXCLUDED",
                message=(
                    "Nonterminal flat-wrapper commencement text was proved by "
                    "the operative-formula context to govern target legal state."
                ),
                source_statute=self.amendment_id,
                detail={
                    "clause_texts": tuple(
                        exclusion.clause_text[:400]
                        for exclusion in source_context_exclusions
                    ),
                    "scopes": tuple(
                        exclusion.scope.value
                        for exclusion in source_context_exclusions
                    ),
                    "rule_ids": tuple(
                        exclusion.surface_rule_id
                        for exclusion in source_context_exclusions
                    ),
                    "source_locators": tuple(
                        exclusion.source_locator
                        for exclusion in source_context_exclusions
                    ),
                    "source_anchors": tuple(
                        exclusion.source_anchor.as_jsonable()
                        for exclusion in source_context_exclusions
                    ),
                    "qualification_rule_id": (
                        fixed_authority.rule_id
                        if fixed_authority is not None
                        else ""
                    ),
                },
                role="observation",
                blocking=False,
            )
        commencement_clauses = tuple(
            clause
            for clause in meta_clauses
            if clause.kind is MetaClauseKind.COMMENCEMENT
        )
        target_state_clauses = tuple(
            clause
            for clause in commencement_clauses
            if clause.scope
            in {
                MetaClauseScope.TARGET_PROVISION,
                MetaClauseScope.TARGET_INSTRUMENT,
            }
        )
        if target_state_clauses:
            self.record_finding(
                kind="TIME.TARGET_STATE_COMMENCEMENT_EXCLUDED",
                message=(
                    "Parser-owned commencement text governs target legal state and "
                    "is excluded from this amendment's temporal authority."
                ),
                source_statute=self.amendment_id,
                detail={
                    "clause_texts": tuple(
                        clause.text[:400] for clause in target_state_clauses
                    ),
                    "scopes": tuple(
                        clause.scope.value for clause in target_state_clauses
                    ),
                    "rule_ids": tuple(
                        clause.witness.rule_id
                        for clause in target_state_clauses
                        if clause.witness is not None
                    ),
                },
                role="observation",
                blocking=False,
            )
        unresolved_scope = tuple(
            clause
            for clause in commencement_clauses
            if clause.scope is MetaClauseScope.UNRESOLVED
        )
        if unresolved_scope:
            clause_texts = tuple(clause.text for clause in unresolved_scope)
            self.record_finding(
                kind="TIME.AMENDMENT_COMMENCEMENT_SCOPE_UNRESOLVED",
                message=(
                    "A typed commencement clause has unresolved scope and cannot "
                    "be used or excluded as amendment-wide temporal authority."
                ),
                source_statute=self.amendment_id,
                detail={"clause_texts": tuple(text[:400] for text in clause_texts)},
                blocking=True,
            )
            raise UnresolvedAmendmentCommencementAuthority(
                code="TIME.AMENDMENT_COMMENCEMENT_SCOPE_UNRESOLVED",
                clause_texts=clause_texts,
            )
        law_wide_commencement_clauses = tuple(
            clause
            for clause in commencement_clauses
            if clause.scope is MetaClauseScope.LAW_WIDE
        )
        complex_clauses = tuple(
            clause
            for clause in law_wide_commencement_clauses
            if clause.temporal_shape is MetaClauseTemporalShape.COMPLEX_OR_PHASED
        )
        if complex_clauses:
            clause_texts = tuple(clause.text for clause in complex_clauses)
            self.record_finding(
                kind="TIME.COMPLEX_AMENDMENT_COMMENCEMENT_UNRESOLVED",
                message=(
                    "A law-wide commencement clause is phased or otherwise complex "
                    "and cannot be reduced to its first date."
                ),
                source_statute=self.amendment_id,
                detail={"clause_texts": tuple(text[:400] for text in clause_texts)},
                blocking=True,
            )
            raise UnresolvedAmendmentCommencementAuthority(
                code="TIME.COMPLEX_AMENDMENT_COMMENCEMENT_UNRESOLVED",
                clause_texts=clause_texts,
            )
        comparable_clauses = tuple(
            clause
            for clause in law_wide_commencement_clauses
            if clause.temporal_shape
            in {
                MetaClauseTemporalShape.SIMPLE_FIXED_DATE,
                MetaClauseTemporalShape.NON_FIXED_LAW_WIDE,
            }
        )
        activation_rules = activation_rules_from_meta_clauses(comparable_clauses)
        if cross_source_trigger is not None:
            activation_rules = [cross_source_trigger.activation_rule]
        semantic_keys = tuple(
            _activation_semantic_key(rule) for rule in activation_rules
        )
        if (
            fixed_authority is None
            and cross_source_trigger is None
            and len(set(semantic_keys)) > 1
        ):
            clause_texts = tuple(clause.text for clause in comparable_clauses)
            self.record_finding(
                kind="TIME.CONFLICTING_EFFECTIVE_DATE_AUTHORITY",
                message="Multiple amendment-wide commencement clauses conflict.",
                source_statute=self.amendment_id,
                detail={"clause_texts": tuple(text[:400] for text in clause_texts)},
                blocking=True,
            )
            raise ConflictingEffectiveDateAuthority(
                fixed_clause_text=clause_texts[0],
                competing_clause_texts=clause_texts[1:],
            )
        if fixed_authority is not None:
            authority_key = _activation_semantic_key(
                fixed_authority.activation_rule
            )
            conflict_texts = tuple(
                clause.text
                for clause, rule in zip(
                    comparable_clauses,
                    activation_rules,
                    strict=True,
                )
                if _activation_semantic_key(rule) != authority_key
            )
            if conflict_texts:
                self.record_finding(
                    kind="TIME.CONFLICTING_EFFECTIVE_DATE_AUTHORITY",
                    message=(
                        "The structurally selected entry-into-force clause conflicts "
                        "with a typed commencement clause in the operative formula."
                    ),
                    source_statute=self.amendment_id,
                    detail={
                        "rule_id": fixed_authority.rule_id,
                        "entry_into_force_date": fixed_authority.effective_date.isoformat(),
                        "entry_into_force_clause_text": fixed_authority.clause_text[:400],
                        "operative_formula_clause_texts": tuple(
                            text[:400] for text in conflict_texts
                        ),
                    },
                    blocking=True,
                )
                raise ConflictingEffectiveDateAuthority(
                    fixed_clause_text=fixed_authority.clause_text,
                    competing_clause_texts=conflict_texts,
                )
            activation_rules = [fixed_authority.activation_rule]
            anchor = fixed_authority.source_anchor
            self.record_finding(
                kind="TIME.TYPED_EFFECTIVE_DATE_AUTHORITY",
                message=(
                    "Effective date derived from one parser-owned, byte-anchored "
                    "law-wide entry-into-force clause."
                ),
                source_statute=self.amendment_id,
                detail={
                    "rule_id": fixed_authority.rule_id,
                    "step": FI_TYPED_ENTRY_INTO_FORCE_STEP,
                    "effective_date": fixed_authority.effective_date.isoformat(),
                    "source_locator": fixed_authority.source_locator,
                    "source_anchor": anchor.as_jsonable(),
                },
                role="observation",
                blocking=False,
            )
            if issue_date is not None and fixed_authority.effective_date < issue_date:
                self.record_finding(
                    kind="TIME.RETROACTIVE_EFFECTIVE_DATE_AUTHORITY",
                    message=(
                        "The exact fixed commencement clause has retroactive effect "
                        "relative to the source act issue date."
                    ),
                    source_statute=self.amendment_id,
                    detail={
                        "effective_date": fixed_authority.effective_date.isoformat(),
                        "issue_date": issue_date.isoformat(),
                        "source_locator": fixed_authority.source_locator,
                        "source_anchor": fixed_authority.source_anchor.as_jsonable(),
                    },
                    role="observation",
                    blocking=False,
                )
        elif cross_source_trigger is not None:
            self.record_finding(
                kind="TIME.CROSS_SOURCE_COMMENCEMENT_TRIGGER_ADMITTED",
                message=(
                    "A later instrument exactly targeted this pending amendment "
                    "version and supplied its fixed commencement date."
                ),
                source_statute=self.amendment_id,
                detail={
                    "rule_id": cross_source_trigger.rule_id,
                    "step": FI_TYPED_CROSS_SOURCE_COMMENCEMENT_STEP,
                    "target_statute": cross_source_trigger.target_statute_id,
                    "target_instrument": (
                        cross_source_trigger.target_instrument_id
                    ),
                    "trigger_source": cross_source_trigger.trigger_source_ref,
                    "trigger_source_ref": (
                        cross_source_trigger.trigger_source_provision_ref
                    ),
                    "effective_date": (
                        cross_source_trigger.effective_date.isoformat()
                    ),
                    "source_anchor": (
                        cross_source_trigger.source_anchor.as_jsonable()
                    ),
                    "preserved_local_residual": (
                        qualification.cross_act_commencement_residual.reason_code
                        if (
                            qualification is not None
                            and qualification.cross_act_commencement_residual
                            is not None
                        )
                        else ""
                    ),
                },
                role="observation",
                blocking=False,
            )
        elif not activation_rules:
            activation_rules = [default_activation_rule()]

        primary_rule = activation_rules[0]
        independent_fixed_date_steps = {
            "metadata",
            "separate_commencement_law",
            FI_TYPED_CROSS_SOURCE_COMMENCEMENT_STEP,
        }
        legacy_compatibility_claims_fixed_date = (
            qualification is not None
            and qualification.qualification_status
            is FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
            and effective_step == "text_regex"
            and type(effective_date) is dt.date
        )
        if legacy_compatibility_claims_fixed_date and comparable_clauses and (
            primary_rule.kind != "fixed_date"
            or primary_rule.effective_date != effective_date.isoformat()
        ):
            clause_texts = tuple(clause.text for clause in comparable_clauses)
            self.record_finding(
                kind="TIME.CONFLICTING_EFFECTIVE_DATE_AUTHORITY",
                message=(
                    "The explicitly maintained legacy compatibility result "
                    "conflicts with the canonical typed commencement clause."
                ),
                source_statute=self.amendment_id,
                detail={
                    "effective_step": effective_step,
                    "effective_date": effective_date.isoformat(),
                    "activation_rule_kind": primary_rule.kind,
                    "activation_rule_date": primary_rule.effective_date,
                    "operative_formula_clause_texts": tuple(
                        text[:400] for text in clause_texts
                    ),
                },
                blocking=True,
            )
            raise ConflictingEffectiveDateAuthority(
                fixed_clause_text=clause_texts[0],
                competing_clause_texts=clause_texts[1:],
            )
        legacy_compatibility_owns_fixed_date = (
            legacy_compatibility_claims_fixed_date
            and bool(comparable_clauses)
            and primary_rule.kind == "fixed_date"
            and primary_rule.effective_date == effective_date.isoformat()
        )
        if (
            fixed_authority is None
            and comparable_clauses
            and primary_rule.kind == "fixed_date"
            and not legacy_compatibility_owns_fixed_date
            and (
                effective_date is None
                or effective_step not in independent_fixed_date_steps
            )
        ):
            clause_texts = tuple(clause.text for clause in comparable_clauses)
            self.record_finding(
                kind="TIME.AMENDMENT_EFFECTIVE_DATE_UNRESOLVED",
                message=(
                    "The canonical parser found a fixed commencement date, but "
                    "the source-model lane supplied no independent authority for "
                    "that date; raw-text and publication fallbacks cannot "
                    "corroborate the clause that produced them."
                ),
                source_statute=self.amendment_id,
                detail={
                    "effective_step": effective_step,
                    "effective_date": (
                        effective_date.isoformat()
                        if effective_date is not None
                        else ""
                    ),
                    "activation_rule_date": primary_rule.effective_date,
                    "accepted_independent_steps": tuple(
                        sorted(independent_fixed_date_steps)
                    ),
                    "operative_formula_clause_texts": tuple(
                        text[:400] for text in clause_texts
                    ),
                },
                blocking=True,
            )
            raise UnresolvedAmendmentCommencementAuthority(
                code="TIME.AMENDMENT_EFFECTIVE_DATE_UNRESOLVED",
                clause_texts=clause_texts,
            )
        if (
            fixed_authority is None
            and comparable_clauses
            and effective_date is not None
            and (
                (
                    primary_rule.kind == "fixed_date"
                    and primary_rule.effective_date != effective_date.isoformat()
                )
                or (
                    primary_rule.kind != "fixed_date"
                    and effective_step != "separate_commencement_law"
                )
            )
        ):
            clause_texts = tuple(clause.text for clause in comparable_clauses)
            self.record_finding(
                kind="TIME.CONFLICTING_EFFECTIVE_DATE_AUTHORITY",
                message=(
                    "The source-model effective date conflicts with the canonical "
                    "typed commencement clause."
                ),
                source_statute=self.amendment_id,
                detail={
                    "effective_step": effective_step,
                    "effective_date": effective_date.isoformat(),
                    "activation_rule_kind": primary_rule.kind,
                    "activation_rule_date": primary_rule.effective_date,
                    "operative_formula_clause_texts": tuple(
                        text[:400] for text in clause_texts
                    ),
                },
                blocking=True,
            )
            raise ConflictingEffectiveDateAuthority(
                fixed_clause_text=f"{effective_step}:{effective_date.isoformat()}",
                competing_clause_texts=clause_texts,
            )
        typed_contingent = classify_contingent(primary_rule)

        # Empty johtolause temporal info can still be detected by the legacy
        # body-level voimaantulo scanner. Preserve that as an explicit bridge.
        if not typed_contingent and effective_step == "contingent_text":
            typed_contingent = True

        if typed_contingent:
            self.record_finding(
                kind="TIME.CONTINGENT_EFFECTIVE_DATE",
                message=(
                    "Effective date is contingent or decree-set in voimaantulo text; "
                    "publication date is not a trustworthy legal PIT proxy."
                ),
                source_statute=self.amendment_id,
                detail={
                    "step": effective_step,
                    "activation_rule_kind": primary_rule.kind,
                },
            )
        elif effective_step == "separate_commencement_law":
            witness = self.source_model.separate_commencement_law_witness()
            self.record_finding(
                kind="TIME.RESOLVED_CONTINGENT_EFFECTIVE_DATE",
                message=(
                    "Contingent commencement was resolved from a separate "
                    "commencement-law list witness."
                ),
                source_statute=self.amendment_id,
                detail={
                    "step": effective_step,
                    "target_amendment": self.amendment_id,
                    "effective_date": effective_date.isoformat() if effective_date else "",
                    "witness_statute": witness.commencement_statute_id if witness else "",
                    "witness_ref": witness.source_provision_ref if witness else "",
                    "rule_id": witness.rule_id if witness else "fi_separate_commencement_law_list",
                },
                role="observation",
                blocking=False,
            )
        elif effective_step in ("text_regex", "publication_date"):
            self.record_finding(
                kind="TIME.ESTIMATED_EFFECTIVE_DATE",
                message=(
                    "Effective date estimated by voimaantulo text regex (step 2)."
                    if effective_step == "text_regex"
                    else "Effective date substituted by publication date - dateEntryIntoForce absent (step 3)."
                ),
                source_statute=self.amendment_id,
                detail={"step": effective_step},
                role="obligation",
                blocking=False,
            )
        elif effective_step == "absent":
            self.record_finding(
                kind="TIME.MISSING_EFFECTIVE_DATE",
                message=(
                    "No explicit effective date is available from entry-into-force "
                    "metadata, voimaantulo text, or publication metadata."
                ),
                source_statute=self.amendment_id,
                detail={"step": effective_step},
            )

        if typed_contingent and effective_step not in ("contingent_text",):
            logger.debug(
                "[%s] activation_rule=%s (contingent) but _eff_step=%s - typed model more specific",
                self.amendment_id,
                primary_rule.kind,
                effective_step,
            )
        elif not typed_contingent and effective_step == "contingent_text":
            logger.debug(
                "[%s] _eff_step=contingent_text but activation_rule=%s (not contingent) - legacy more specific",
                self.amendment_id,
                primary_rule.kind,
            )

        return AmendmentTemporalAuthority(
            effective_date=effective_date,
            expiry_date=expiry_date,
            issue_date=issue_date,
            effective_step=effective_step,
            primary_activation_rule=primary_rule,
            typed_contingent=typed_contingent,
            fixed_entry_into_force_authority=fixed_authority,
            cross_source_commencement_trigger=cross_source_trigger,
        )
