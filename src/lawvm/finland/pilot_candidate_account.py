"""Pinned FI source-to-candidate account for amendment ``2000/1021``.

The account joins the already-owned source occurrence, the canonical
``ClauseParseResult``, the complete canonical-stage population, and the live
amendment temporal authority.  It captures the one interpretation the real
compiler actually produced and leaves population completeness unresolved.  It
does not invent rival operations, does not feed replay, and grants no authority.

AGENTS.md §2.6a lifecycle: this is a narrow production seam over existing
carriers.  Stop at ``SourceWitnessSet → CandidateSet → CandidateClaim``; retain
the real-corpus join and fail-closed tests; replace the pinned coordinator when
a qualified general candidate producer owns the same population.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import ClassVar, TypeAlias, cast

from lawvm.core.candidate_set_coverage import CANDIDATE_SET_PARTIAL, CandidateSetCoverage
from lawvm.core.filter_result import FilterResult
from lawvm.core.ir import LegalOperation
from lawvm.core.promotion_chain_carriers.candidate import CandidateClaim
from lawvm.core.promotion_chain_carriers.candidate_set import CandidateRecord, CandidateSet
from lawvm.core.promotion_chain_carriers.execution_subject import (
    UnrepresentableSubjectError,
    applicability_extent_commitment,
    closed_legal_operation_projection,
    closed_scope_predicate_projection,
    elaborated_payload_commitment,
)
from lawvm.core.promotion_chain_carriers.hashing import JsonValue, content_address, detail_commitment
from lawvm.core.promotion_chain_carriers.source_set import SourceWitnessSet
from lawvm.core.promotion_chain_carriers.types import (
    EffectiveTimeScope,
    PayloadMaterialityKind,
    PromotionResidual,
)
from lawvm.core.provenance import OperationSource
from lawvm.core.semantic_types import StructuralAction
from lawvm.core.stage_result import StageResult
from lawvm.finland.execution_subject_adapter import (
    extract_closed_executable_operation,
    project_closed_elaboration_bundle,
)
from lawvm.finland.effective_date_authority import FI_TYPED_ENTRY_INTO_FORCE_STEP
from lawvm.finland.effective_date_authority import (
    FixedEntryIntoForceAuthority,
    project_fixed_entry_into_force_authority,
)
from lawvm.finland.johtolause.api import ClauseParseResult
from lawvm.finland.johtolause.totality import ParseTotalityCoverageStatus
from lawvm.finland.ops import ResolvedOp
from lawvm.finland.pilot_text_occurrence import (
    FI_PILOT_AMENDING_WORK_ID,
    FI_PILOT_SOURCE_LANE,
    FI_PILOT_TARGET_WORK_ID,
    FiPilotOccurrenceResult,
    FiPilotOccurrenceScope,
)
from lawvm.finland.process_temporal_authority import AmendmentTemporalAuthority

_ACCOUNT_DOMAIN = "lawvm.fi.pilot_candidate_account.v2"
_CANDIDATE_ID_DOMAIN = "lawvm.fi.pilot_candidate_id.v2"
_GENERATOR_DOMAIN = "lawvm.fi.pilot_candidate_generator.v2"
_PARSER_OUTPUT_DOMAIN = "lawvm.fi.pilot_candidate_parser_output.v2"
_STAGE_OUTPUT_DOMAIN = "lawvm.fi.pilot_candidate_stage_output.v2"
_SOURCE_POLICY_DOMAIN = "lawvm.fi.pilot_candidate_source_policy.v1"
_RESIDUAL_DETAIL_DOMAIN = "lawvm.fi.pilot_candidate_residual_detail.v2"

FI_PILOT_CANDIDATE_GENERATOR_RULE_ID = "fi_2000_1021_compiler_candidate_capture_v2"
FI_CANDIDATE_POPULATION_COMPLETENESS_UNPROVED = (
    "fi_candidate_population_completeness_unproved"
)
FI_PILOT_PARSE_TOTALITY_UNCHECKED = "fi_pilot_parse_totality_unchecked"
FI_PILOT_SOURCE_COORDINATE_TRACE_INCOMPLETE = "fi_pilot_source_coordinate_trace_incomplete"
FI_PILOT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED = (
    "fi_pilot_execution_subject_compatibility_unproved"
)
FI_PILOT_TEMPORAL_AUTHORITY_ESTIMATED = "fi_pilot_temporal_authority_estimated"
FI_PILOT_DEFAULT_ENACTED_BRANCH_RULE_ID = "fi.promotion.default_enacted_branch.actual.v1"
FI_PILOT_SOURCE_STAMP_JOIN_RULE_ID = "fi.pilot.parser_operation_source_stamp_join.v1"


class FiPilotCandidateAccountError(ValueError):
    """The pinned source/parser/compiler join is malformed or inconsistent."""


@dataclass(frozen=True, slots=True)
class FiPilotCandidateAccountRejection:
    code: str
    source_root: str
    message: str
    source_snippet: str = ""

    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    effect_execution_authorization: ClassVar[bool] = False
    reliance_denominator_eligible: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for field_name in ("code", "source_root", "message"):
            value = getattr(self, field_name)
            if type(value) is not str or not value or value != value.strip():
                raise ValueError(f"{field_name} must be exact non-empty stripped text")
        if type(self.source_snippet) is not str or len(self.source_snippet) > 400:
            raise ValueError("source_snippet must be bounded exact text")


@dataclass(frozen=True, slots=True)
class FiPilotCandidateAccount:
    """Hash-bound, non-authorizing first-link account for the real FI pilot."""

    occurrence_account_root: str
    parser_output_root: str
    canonical_stage_root: str
    source_witness_set: SourceWitnessSet
    candidate_set: CandidateSet
    selected_claim: CandidateClaim
    temporal_authority: AmendmentTemporalAuthority
    account_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    effect_execution_authorization: ClassVar[bool] = False
    proves_candidate_population_complete: ClassVar[bool] = False
    reliance_denominator_eligible: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.source_witness_set) is not SourceWitnessSet:
            raise TypeError("source_witness_set must be exactly SourceWitnessSet")
        if type(self.candidate_set) is not CandidateSet:
            raise TypeError("candidate_set must be exactly CandidateSet")
        if type(self.selected_claim) is not CandidateClaim:
            raise TypeError("selected_claim must be exactly CandidateClaim")
        if type(self.temporal_authority) is not AmendmentTemporalAuthority:
            raise TypeError("temporal_authority must be exactly AmendmentTemporalAuthority")
        object.__setattr__(self, "account_root", self.recompute_account_root())

    def recompute_account_root(self) -> str:
        if self.source_witness_set.source_witness_set_id != self.source_witness_set.recompute_id():
            raise FiPilotCandidateAccountError("source witness set cached identity is stale")
        if self.candidate_set.candidate_set_hash != self.candidate_set.recompute_hash():
            raise FiPilotCandidateAccountError("candidate set cached identity is stale")
        if self.selected_claim.candidate_claim_id != self.selected_claim.recompute_id():
            raise FiPilotCandidateAccountError("selected claim cached identity is stale")
        if self.selected_claim.source_witness_set_id != self.source_witness_set.source_witness_set_id:
            raise FiPilotCandidateAccountError("selected claim is not bound to the source witness set")
        if self.selected_claim.candidate_set_hash != self.candidate_set.candidate_set_hash:
            raise FiPilotCandidateAccountError("selected claim is not bound to the candidate set")
        if self.candidate_set.coverage.selected_candidate_ids != (
            self.selected_claim.candidate_id,
        ):
            raise FiPilotCandidateAccountError("candidate coverage does not select exactly the claim")
        accepted = self.candidate_set.candidates.accepted_items
        if len(accepted) != 1 or accepted[0].candidate_id != self.selected_claim.candidate_id:
            raise FiPilotCandidateAccountError("selected candidate is not the sole accepted record")
        if (
            accepted[0].operation_materiality_commitment
            != self.selected_claim.operation_materiality_commitment
        ):
            raise FiPilotCandidateAccountError("selected record and claim materiality differ")
        expected_generator_fingerprint = content_address(
            _GENERATOR_DOMAIN,
            {
                "rule_id": FI_PILOT_CANDIDATE_GENERATOR_RULE_ID,
                "occurrence_account_root": self.occurrence_account_root,
                "parser_output_root": self.parser_output_root,
                "canonical_stage_root": self.canonical_stage_root,
                "captured_candidate_id": accepted[0].candidate_id,
                "branch_crosswalk_rule_id": FI_PILOT_DEFAULT_ENACTED_BRANCH_RULE_ID,
                "source_stamp_join_rule_id": FI_PILOT_SOURCE_STAMP_JOIN_RULE_ID,
                "temporal_authority": _temporal_authority_projection(
                    self.temporal_authority
                ),
            },
        )
        if self.candidate_set.generator_fingerprint != expected_generator_fingerprint:
            raise FiPilotCandidateAccountError(
                "candidate generator fingerprint disagrees with temporal authority"
            )
        return content_address(
            _ACCOUNT_DOMAIN,
            {
                "occurrence_account_root": self.occurrence_account_root,
                "parser_output_root": self.parser_output_root,
                "canonical_stage_root": self.canonical_stage_root,
                "source_witness_set_id": self.source_witness_set.recompute_id(),
                "candidate_set_hash": self.candidate_set.recompute_hash(),
                "selected_claim_id": self.selected_claim.recompute_id(),
                "temporal_authority": _temporal_authority_projection(
                    self.temporal_authority
                ),
                "residual_ids": [
                    item.residual_id for item in self.candidate_set.recompute_all_residuals()
                ],
            },
        )

    @property
    def supplied_account_reconciled(self) -> bool:
        try:
            return self.account_root == self.recompute_account_root()
        except (FiPilotCandidateAccountError, TypeError, ValueError):
            return False


FiPilotCandidateAccountResult: TypeAlias = (
    FiPilotCandidateAccount | FiPilotCandidateAccountRejection
)


def _rejection(
    code: str,
    message: str,
    source_root: str,
    snippet: str = "",
) -> FiPilotCandidateAccountRejection:
    return FiPilotCandidateAccountRejection(
        code=code,
        source_root=source_root or "source_unavailable",
        message=message,
        source_snippet=snippet[:400],
    )


def _parser_output_root(
    occurrence: FiPilotOccurrenceScope,
    parse_result: ClauseParseResult,
) -> tuple[str, LegalOperation]:
    if type(parse_result) is not ClauseParseResult:
        raise FiPilotCandidateAccountError("parse_result must be exactly ClauseParseResult")
    parser_text = occurrence.extraction.canonical_text.strip()
    if parse_result.clause_ast.source_text != parser_text:
        raise FiPilotCandidateAccountError("parse result source text differs from the pinned occurrence")
    if parse_result.parser_lane != "grammar_owned" or parse_result.used_legacy_fallback:
        raise FiPilotCandidateAccountError("pilot candidate account requires the grammar-owned lane")
    if parse_result.parse_error is not None:
        raise FiPilotCandidateAccountError("pilot parse result contains an internal parse error")
    if parse_result.residuals or parse_result.parse_totality_residuals:
        raise FiPilotCandidateAccountError("pilot parse result contains unowned parser residuals")

    from lawvm.finland.johtolause import extract_legal_ops_from_parse_result

    operations = tuple(extract_legal_ops_from_parse_result(parse_result))
    if len(operations) != 1 or type(operations[0]) is not LegalOperation:
        raise FiPilotCandidateAccountError("pilot parser must emit exactly one LegalOperation")
    operation = operations[0]
    if operation.action is not StructuralAction.REPLACE or operation.target.path != (("section", "2"),):
        raise FiPilotCandidateAccountError("pilot parser output is not REPLACE section:2")
    totality = parse_result.parse_totality_coverage
    if totality is None:
        raise FiPilotCandidateAccountError("pilot parse result has no typed totality coverage")
    operation_projection = closed_legal_operation_projection(operation)
    return (
        content_address(
            _PARSER_OUTPUT_DOMAIN,
            {
                "occurrence_account_root": occurrence.recompute_account_root(),
                "occurrence_text_hash": occurrence.extraction.canonical_text_hash,
                "parser_input_rule_id": "fi_pilot_substitutions_strip_outer_whitespace_v1",
                "parser_input_text_hash": content_address(
                    "lawvm.fi.pilot_parser_input_text.v1", parser_text
                ),
                "parser_lane": parse_result.parser_lane,
                "operation_population": [operation_projection],
                "parse_totality": totality.to_detail(),
            },
        ),
        operation,
    )


def _stage_output(
    stages: tuple[StageResult[list[ResolvedOp]], ...],
) -> tuple[str, ResolvedOp, dict[str, JsonValue], LegalOperation]:
    if len(stages) != 1:
        raise FiPilotCandidateAccountError(
            f"pilot canonical stage population must contain exactly one stage, got {len(stages)}"
        )
    stage = stages[0]
    if type(stage) is not StageResult or type(stage.value) is not list:
        raise FiPilotCandidateAccountError("canonical stage must be an exact StageResult[list]")
    if len(stage.value) != 1 or type(stage.value[0]) is not ResolvedOp:
        raise FiPilotCandidateAccountError("pilot canonical stage must own exactly one ResolvedOp")
    if stage.residuals or stage.has_blocking_residual:
        raise FiPilotCandidateAccountError("pilot canonical stage contains blocking residuals")
    if not stage.coverage.is_partition() or not stage.coverage.is_clean:
        raise FiPilotCandidateAccountError("pilot canonical stage coverage is not clean and total")
    if stage.coverage.total != 1 or stage.coverage.owned != 1:
        raise FiPilotCandidateAccountError("pilot canonical stage does not own its single operation")

    rop = stage.value[0]
    address = rop.resolved_target_address
    if rop.resolved_action_type.value != "REPLACE" or address is None:
        raise FiPilotCandidateAccountError("pilot resolved operation is not a resolved REPLACE")
    if address.path != (("section", "2"),):
        raise FiPilotCandidateAccountError("pilot resolved operation does not target section:2")
    operation = rop.op.lo
    if type(operation) is not LegalOperation:
        raise FiPilotCandidateAccountError("pilot ResolvedOp lost its exact LegalOperation")
    elaboration_bundle = project_closed_elaboration_bundle(rop)
    operation_projection = closed_legal_operation_projection(operation)
    finding_commitments = tuple(
        content_address(
            _STAGE_OUTPUT_DOMAIN,
            {
                "kind": finding.kind,
                "role": finding.role,
                "stage": finding.stage,
                "blocking": finding.blocking,
                "source_statute": finding.source_statute,
                "detail": detail_commitment(
                    _STAGE_OUTPUT_DOMAIN,
                    cast("dict[str, object]", finding.detail),
                ),
            },
        )
        for finding in stage.findings
    )
    root = content_address(
        _STAGE_OUTPUT_DOMAIN,
        {
            "resolved_action": rop.resolved_action_type.value,
            "resolved_target": [[kind, label] for kind, label in address.path],
            "resolved_source_statute": rop.resolved_source_statute,
            "resolved_operation_id": rop.op_id,
            "legal_operation": operation_projection,
            "elaboration_bundle": elaboration_bundle,
            "coverage": {
                "unit": stage.coverage.unit,
                "total": stage.coverage.total,
                "owned": stage.coverage.owned,
                "benign": stage.coverage.benign,
                "residual": stage.coverage.residual,
                "violation": stage.coverage.violation,
                "totality_claimed": stage.coverage.totality_claimed,
            },
            "finding_commitments": list(finding_commitments),
        },
    )
    return root, rop, elaboration_bundle, operation


def _effective_scope(
    temporal: AmendmentTemporalAuthority,
    source: OperationSource,
) -> tuple[EffectiveTimeScope, dict[str, JsonValue]]:
    if type(temporal) is not AmendmentTemporalAuthority:
        raise FiPilotCandidateAccountError(
            "candidate account requires exact AmendmentTemporalAuthority"
        )
    if temporal.typed_contingent or temporal.effective_date is None:
        raise FiPilotCandidateAccountError("pilot effective time is unresolved or contingent")
    valid_from = temporal.effective_date.isoformat()
    valid_to = temporal.expiry_date.isoformat() if temporal.expiry_date is not None else ""
    if source.effective and source.effective != valid_from:
        raise FiPilotCandidateAccountError("operation source effective date disagrees with authority")
    if source.expires and source.expires != valid_to:
        raise FiPilotCandidateAccountError("operation source expiry date disagrees with authority")
    if temporal.issue_date is not None and source.enacted:
        if source.enacted != temporal.issue_date.isoformat():
            raise FiPilotCandidateAccountError("operation source enactment date disagrees with authority")
    fixed_authority = temporal.fixed_entry_into_force_authority
    if (
        temporal.effective_step == FI_TYPED_ENTRY_INTO_FORCE_STEP
        and fixed_authority is None
    ):
        raise FiPilotCandidateAccountError(
            "typed effective-date step lost its source authority carrier"
        )
    if (
        fixed_authority is not None
        and temporal.effective_step != FI_TYPED_ENTRY_INTO_FORCE_STEP
    ):
        raise FiPilotCandidateAccountError(
            "typed source authority carrier has a non-typed effective-date step"
        )
    if fixed_authority is not None:
        if fixed_authority.source_ref != source.statute_id:
            raise FiPilotCandidateAccountError(
                "typed effective-date authority source disagrees with operation source"
            )
        if fixed_authority.effective_date != temporal.effective_date:
            raise FiPilotCandidateAccountError(
                "typed source authority date disagrees with temporal authority"
            )
        if fixed_authority.activation_rule != temporal.primary_activation_rule:
            raise FiPilotCandidateAccountError(
                "typed source activation rule disagrees with temporal authority"
            )
    temporal_projection = _temporal_authority_projection(temporal)
    return EffectiveTimeScope(valid_from=valid_from, valid_to=valid_to), temporal_projection


def _temporal_authority_projection(
    temporal: AmendmentTemporalAuthority,
) -> dict[str, JsonValue]:
    activation = temporal.primary_activation_rule
    valid_to = temporal.expiry_date.isoformat() if temporal.expiry_date is not None else ""
    return {
        "effective_step": temporal.effective_step,
        "effective_date": temporal.effective_date.isoformat() if temporal.effective_date else "",
        "expiry_date": valid_to,
        "issue_date": temporal.issue_date.isoformat() if temporal.issue_date else "",
        "typed_contingent": temporal.typed_contingent,
        "activation_rule": {
            "kind": activation.kind,
            "effective_date": activation.effective_date,
            "condition_ref": activation.condition_ref,
            "raw_text": activation.raw_text,
        },
        "fixed_entry_into_force_authority": _fixed_authority_projection(
            temporal.fixed_entry_into_force_authority
        ),
    }


def _fixed_authority_projection(
    authority: FixedEntryIntoForceAuthority | None,
) -> JsonValue:
    return cast(JsonValue, project_fixed_entry_into_force_authority(authority))


def _promotion_branch_id(source: OperationSource) -> str:
    if source.branch_id:
        return source.branch_id
    if (
        source.authority_layer == "enacted"
        and source.legal_status == "commenced"
        and not source.scenario_id
    ):
        # Promotion/substrate vocabulary names core's empty default-enacted branch
        # ``actual``.  This is an explicit representation crosswalk, not a fallback.
        return "actual"
    raise FiPilotCandidateAccountError(
        "operation source has no representable promotion branch identity"
    )


def _residual(code: str, occurrence_root: str, reason: str) -> PromotionResidual:
    return PromotionResidual(
        code=code,
        blocking=True,
        open=True,
        subject_id=occurrence_root,
        detail_hash=detail_commitment(
            _RESIDUAL_DETAIL_DOMAIN,
            {"reason": reason, "source_statute": FI_PILOT_AMENDING_WORK_ID},
        ),
    )


def build_fi_2000_1021_candidate_account(
    occurrence_result: FiPilotOccurrenceResult | None,
    parse_result: ClauseParseResult | None,
    canonical_stages: tuple[StageResult[list[ResolvedOp]], ...],
    temporal_authority: AmendmentTemporalAuthority | None,
) -> FiPilotCandidateAccountResult:
    """Join the real source/parser/compiler seam into the existing first link."""

    source_root = (
        occurrence_result.extraction.raw_xml_root
        if type(occurrence_result) is FiPilotOccurrenceScope
        else "source_unavailable"
    )
    if type(occurrence_result) is not FiPilotOccurrenceScope:
        return _rejection(
            "fi_pilot_candidate_occurrence_unavailable",
            "candidate account requires the reconciled pinned source occurrence",
            source_root,
        )
    occurrence = occurrence_result
    if not occurrence.supplied_occurrence_account_reconciled:
        return _rejection(
            "fi_pilot_candidate_occurrence_unreconciled",
            "candidate account source occurrence failed live reconciliation",
            source_root,
            occurrence.extraction.canonical_text,
        )
    try:
        if not isinstance(canonical_stages, tuple):
            raise FiPilotCandidateAccountError("canonical_stages must be an exact tuple")
        parser_root, parsed_operation = _parser_output_root(
            occurrence,
            cast(ClauseParseResult, parse_result),
        )
        stage_root, rop, elaboration_bundle, resolved_operation = _stage_output(
            canonical_stages
        )
        if parsed_operation != replace(resolved_operation, source=None):
            raise FiPilotCandidateAccountError(
                "canonical resolved operation changes parser-owned fields beyond the source stamp"
            )
        if rop.resolved_source_statute != FI_PILOT_AMENDING_WORK_ID:
            raise FiPilotCandidateAccountError("resolved operation has the wrong source statute")
        source = resolved_operation.source
        if type(source) is not OperationSource:
            raise FiPilotCandidateAccountError("resolved LegalOperation has no exact OperationSource")

        scope, temporal_projection = _effective_scope(
            cast(AmendmentTemporalAuthority, temporal_authority),
            source,
        )
        occurrence_root = occurrence.recompute_account_root()
        payload_commitment = elaborated_payload_commitment(elaboration_bundle)
        payload_kind_value = elaboration_bundle["payload_materiality_kind"]
        if payload_kind_value != PayloadMaterialityKind.PAYLOAD.value:
            raise FiPilotCandidateAccountError(
                "pinned whole-section replacement does not carry payload materiality"
            )
        payload_kind = PayloadMaterialityKind(payload_kind_value)
        extent_commitment = applicability_extent_commitment(
            closed_scope_predicate_projection(resolved_operation.applicability)
        )
        candidate_id = content_address(
            _CANDIDATE_ID_DOMAIN,
            {
                "occurrence_account_root": occurrence_root,
                "legal_operation": closed_legal_operation_projection(resolved_operation),
                "elaboration_bundle": elaboration_bundle,
                "effective_time_scope": scope.to_canonical_dict(),
                "temporal_authority": temporal_projection,
            },
        )
        primary = CandidateRecord(
            candidate_id=candidate_id,
            action_family="replace",
            target_address=(("section", "2"),),
            target_region=("section:2",),
            payload_materiality_kind=payload_kind,
            payload_materiality_commitment=payload_commitment,
            effective_time_scope=scope,
            extent_commitment=extent_commitment,
            branch_id=_promotion_branch_id(source),
            authority_regime=source.authority_layer,
            jurisdiction="fi",
        )

        compatibility_reason = "execution-subject compatibility has not been evaluated"
        try:
            extract_closed_executable_operation(rop)
        except UnrepresentableSubjectError as exc:
            compatibility_reason = f"{exc.code.value}: {str(exc)[:240]}"
        else:
            compatibility_reason = (
                "closed projection exists, but claim/member reconciliation is not yet proved"
            )

        residuals = [
            _residual(
                FI_CANDIDATE_POPULATION_COMPLETENESS_UNPROVED,
                occurrence_root,
                "the canonical compiler candidate is captured; no exhaustive legal interpretation proof exists",
            ),
            _residual(
                FI_PILOT_SOURCE_COORDINATE_TRACE_INCOMPLETE,
                occurrence_root,
                "ParseWitness carries filtered-token coordinates, not an exact occurrence crosswalk",
            ),
            _residual(
                FI_PILOT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED,
                occurrence_root,
                compatibility_reason,
            ),
        ]
        if cast(AmendmentTemporalAuthority, temporal_authority).effective_step not in {
            "metadata",
            "separate_commencement_law",
            FI_TYPED_ENTRY_INTO_FORCE_STEP,
        }:
            residuals.append(
                _residual(
                    FI_PILOT_TEMPORAL_AUTHORITY_ESTIMATED,
                    occurrence_root,
                    "effective time uses an unqualified derivation step: "
                    f"{cast(AmendmentTemporalAuthority, temporal_authority).effective_step}",
                )
            )
        totality = cast(ClauseParseResult, parse_result).parse_totality_coverage
        if totality is None:
            raise FiPilotCandidateAccountError("parse totality carrier disappeared")
        if (
            totality.coverage_status is not ParseTotalityCoverageStatus.CHECKED_CLEAN
            or not totality.checked
        ):
            residuals.append(
                _residual(
                    FI_PILOT_PARSE_TOTALITY_UNCHECKED,
                    occurrence_root,
                    "production parse totality policy did not independently check this occurrence",
                )
            )

        source_set = SourceWitnessSet(
            records=(occurrence.source_witness_record,),
            source_policy_fingerprint=content_address(
                _SOURCE_POLICY_DOMAIN,
                {
                    "policy_id": "fi.pilot.enacted_amendment_source.v1",
                    "required_source_role": "amendment",
                    "required_source_lane": FI_PILOT_SOURCE_LANE,
                    "target_work_id": FI_PILOT_TARGET_WORK_ID,
                },
            ),
        )
        generator_fingerprint = content_address(
            _GENERATOR_DOMAIN,
            {
                "rule_id": FI_PILOT_CANDIDATE_GENERATOR_RULE_ID,
                "occurrence_account_root": occurrence_root,
                "parser_output_root": parser_root,
                "canonical_stage_root": stage_root,
                "captured_candidate_id": primary.candidate_id,
                "branch_crosswalk_rule_id": FI_PILOT_DEFAULT_ENACTED_BRANCH_RULE_ID,
                "source_stamp_join_rule_id": FI_PILOT_SOURCE_STAMP_JOIN_RULE_ID,
                "temporal_authority": temporal_projection,
            },
        )
        blocker_families = [
            "candidate_population",
            "execution_subject",
            "source_coordinates",
        ]
        if any(item.code == FI_PILOT_TEMPORAL_AUTHORITY_ESTIMATED for item in residuals):
            blocker_families.append("temporal_authority")
        if any(item.code == FI_PILOT_PARSE_TOTALITY_UNCHECKED for item in residuals):
            blocker_families.append("parse_totality")
        coverage = CandidateSetCoverage(
            scope_id=occurrence.binding.occurrence.occurrence_id,
            candidate_set_kind="compiler_emitted_interpretations",
            phase="elaborate",
            rule_id=FI_PILOT_CANDIDATE_GENERATOR_RULE_ID,
            reason=(
                "captured the sole canonical compiler interpretation for the exact occurrence; "
                "legal interpretation-space exhaustiveness remains unproved"
            ),
            completeness_status=CANDIDATE_SET_PARTIAL,
            candidate_count=1,
            candidate_ids=(primary.candidate_id,),
            missing_candidate_count=0,
            selected_candidate_ids=(primary.candidate_id,),
            blocker_counts={item.code: 1 for item in residuals},
            blocker_families=tuple(blocker_families),
            next_promotion_allowed=False,
            next_promotion_requires=tuple(item.code for item in residuals),
        )
        candidate_set = CandidateSet(
            construction_family="fi_whole_section_replace_interpretation",
            scope_id=occurrence.binding.occurrence.occurrence_id,
            candidates=FilterResult(accepted_items=(primary,)),
            coverage=coverage,
            generator_fingerprint=generator_fingerprint,
            residuals=tuple(residuals),
        )
        claim = CandidateClaim(
            source_witness_set_id=source_set.source_witness_set_id,
            candidate_set_hash=candidate_set.candidate_set_hash,
            candidate_id=primary.candidate_id,
            action_family=primary.action_family,
            target_address=primary.target_address,
            target_region=primary.target_region,
            payload_materiality_kind=primary.payload_materiality_kind,
            payload_materiality_commitment=primary.payload_materiality_commitment,
            effective_time_scope=primary.effective_time_scope,
            extent_commitment=primary.extent_commitment,
            branch_id=primary.branch_id,
            authority_regime=primary.authority_regime,
            jurisdiction=primary.jurisdiction,
            parser_lineage_id="finland.johtolause.parse_clause:grammar_owned",
            elaborator_lineage_id="finland.compile_group.elaborate_group",
            lowerer_lineage_id="finland.compile_group.lower_group",
            residual_ids=tuple(item.residual_id for item in candidate_set.all_residuals),
            forbidden_shortcuts=(
                "candidate_account_as_replay_authorization",
                "canonical_parser_selection_as_population_completeness_proof",
                "filtered_token_span_as_exact_source_coordinate",
                "official_oracle_overlap_as_candidate_authority",
            ),
        )
        return FiPilotCandidateAccount(
            occurrence_account_root=occurrence_root,
            parser_output_root=parser_root,
            canonical_stage_root=stage_root,
            source_witness_set=source_set,
            candidate_set=candidate_set,
            selected_claim=claim,
            temporal_authority=cast(
                AmendmentTemporalAuthority,
                temporal_authority,
            ),
        )
    except (FiPilotCandidateAccountError, TypeError, ValueError) as exc:
        return _rejection(
            "fi_pilot_candidate_join_rejected",
            f"source/parser/compiler candidate join rejected: {str(exc)[:240]}",
            source_root,
            occurrence.extraction.canonical_text,
        )


__all__ = [
    "FI_CANDIDATE_POPULATION_COMPLETENESS_UNPROVED",
    "FI_PILOT_CANDIDATE_GENERATOR_RULE_ID",
    "FI_PILOT_DEFAULT_ENACTED_BRANCH_RULE_ID",
    "FI_PILOT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED",
    "FI_PILOT_PARSE_TOTALITY_UNCHECKED",
    "FI_PILOT_SOURCE_COORDINATE_TRACE_INCOMPLETE",
    "FI_PILOT_SOURCE_STAMP_JOIN_RULE_ID",
    "FI_PILOT_TEMPORAL_AUTHORITY_ESTIMATED",
    "FiPilotCandidateAccount",
    "FiPilotCandidateAccountError",
    "FiPilotCandidateAccountRejection",
    "FiPilotCandidateAccountResult",
    "build_fi_2000_1021_candidate_account",
]
