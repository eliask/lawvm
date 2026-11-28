"""Shared non-executable frontier work-item projection contract."""

from dataclasses import dataclass, field
from lawvm.substrate.canonical_json import JsonValue
from typing import TYPE_CHECKING, TypedDict
from collections.abc import Mapping, Iterable, Sequence

from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.core.execution_authorization import AssessmentVerdict
from lawvm.core.evidence_surface_report import EvidenceSurfaceReport
from lawvm.core.frozen_values import FrozenDict, freeze_mapping
from lawvm.core.phase_replay_gate import PhaseLocalReplayGate
from lawvm.core.population_admission import require_unique_element
from lawvm.core.frontier_obligation_cycles import (
    ObligationCycleAccount,
    detect_obligation_dependency_cycles,
    progress_obligation_from_frontier_fields,
)
from lawvm.core.projection_rows import (
    require_mapping_string,
    require_string_sequence,
    require_string_tuple,
    require_typed_rows,
)
if TYPE_CHECKING:
    from lawvm.core.manual_claims.kind_registry import ClaimKindSpec

from lawvm.core.typed_carrier_protocols import (
    coerce_assertion,
    coerce_authorization_result,
)

from lawvm.core.typed_carrier_protocols import (
    ClaimAssertion,
    ExecutionAuthorizationResult,
)

_FRONTIER_WORK_ITEM_REPORT_FORBIDDEN_SHORTCUTS: tuple[str, ...] = (
    "frontier_work_item_as_replay_authorization",
    "frontier_work_item_as_canonical_operation",
    "frontier_work_item_as_mutation_boundary_proof",
)

_FRONTIER_CLAIM_CLOSURE_FORBIDDEN_SHORTCUTS: tuple[str, ...] = (
    "frontier_claim_closure_as_replay_authorization",
    "evidence_policy_satisfaction_as_mutation_boundary_proof",
    "claim_kind_match_as_target_resolution_proof",
)

_FRONTIER_CLAIM_TEMPLATE_FORBIDDEN_SHORTCUTS: tuple[str, ...] = (
    "frontier_claim_template_as_replay_authorization",
    "frontier_claim_template_as_canonical_operation",
    "frontier_claim_template_as_validator_result",
)

FRONTIER_WORK_ITEM_STRING_SEQUENCE_RULE_ID = "frontier_work_item.string_sequence"


class FrontierWorkItemWire(TypedDict):
    work_item_id: str
    jurisdiction: str
    source_artifact_id: str
    source_unit_id: str
    source_witness: dict[str, WireValue]
    target_witness: dict[str, WireValue]
    compare_witness: dict[str, WireValue]
    owner_phase: str
    frontier_family: str
    frontier_status: str
    candidate_operation_family: str
    candidate_targets: list[str]
    guidance_refs: list[str]
    required_claim_kind: str
    required_validator_checks: list[str]
    required_proofs: list[str]
    safe_default: str
    forbidden_shortcuts: list[str]
    executable: bool
    effect_execution_authorization: bool
    authorization_status: str
    suggested_claim_template_status: str
    suggested_claim_template: dict[str, WireValue]
    detail: dict[str, WireValue]


class FrontierClaimTemplateWire(TypedDict):
    """Fixed passive claim-template projection; never a replay operation."""

    schema: str
    template_id: str
    frontier_ref: str
    claim_target_seed: dict[str, WireValue]
    jurisdiction: str
    claim_kind: str
    claim_layer: str
    claim_description: str
    registered_claim_kind: bool
    semantic_compilation_claim: bool
    source_witness: dict[str, WireValue]
    target_witness: dict[str, WireValue]
    compare_witness: dict[str, WireValue]
    candidate_operation_family: str
    candidate_targets: list[str]
    required_target_fields: list[str]
    required_value_fields: list[str]
    required_validator_checks: list[str]
    required_proofs: list[str]
    safe_default: str
    forbidden_shortcuts: list[str]
    executable: bool
    effect_execution_authorization: bool
    authorization_status: str
    detail: dict[str, WireValue]


_FRONTIER_WORK_ITEM_FIELD_NAMES = frozenset(
    {
        "work_item_id",
        "jurisdiction",
        "source_artifact_id",
        "source_unit_id",
        "owner_phase",
        "frontier_family",
        "frontier_status",
        "required_claim_kind",
        "safe_default",
        "source_witness",
        "target_witness",
        "compare_witness",
        "candidate_operation_family",
        "candidate_targets",
        "guidance_refs",
        "required_validator_checks",
        "required_proofs",
        "forbidden_shortcuts",
        "executable",
        "effect_execution_authorization",
        "authorization_status",
        "suggested_claim_template_status",
        "suggested_claim_template",
        "detail",
    }
)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FrontierWorkItem:
    """Describe useful non-executable work without promoting it to replay."""

    work_item_id: str
    jurisdiction: str
    source_artifact_id: str
    source_unit_id: str
    owner_phase: str
    frontier_family: str
    frontier_status: str
    required_claim_kind: str
    safe_default: str
    source_witness: Mapping[str, JsonValue] = field(default_factory=FrozenDict)
    target_witness: Mapping[str, JsonValue] = field(default_factory=FrozenDict)
    compare_witness: Mapping[str, JsonValue] = field(default_factory=FrozenDict)
    candidate_operation_family: str = ""
    candidate_targets: tuple[str, ...] = ()
    guidance_refs: tuple[str, ...] = ()
    required_validator_checks: tuple[str, ...] = ()
    required_proofs: tuple[str, ...] = ()
    forbidden_shortcuts: tuple[str, ...] = ()
    executable: bool = False
    effect_execution_authorization: bool = False
    authorization_status: str = ""
    suggested_claim_template_status: str = ""
    suggested_claim_template: Mapping[str, JsonValue] = field(default_factory=FrozenDict)
    detail: Mapping[str, JsonValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "work_item_id",
            _required_string("work_item_id", self.work_item_id),
        )
        object.__setattr__(
            self,
            "jurisdiction",
            _required_string("jurisdiction", self.jurisdiction),
        )
        object.__setattr__(
            self,
            "source_artifact_id",
            _required_string("source_artifact_id", self.source_artifact_id),
        )
        object.__setattr__(
            self,
            "source_unit_id",
            _required_string("source_unit_id", self.source_unit_id),
        )
        object.__setattr__(
            self,
            "owner_phase",
            _required_string("owner_phase", self.owner_phase),
        )
        object.__setattr__(
            self,
            "frontier_family",
            _required_string("frontier_family", self.frontier_family),
        )
        object.__setattr__(
            self,
            "frontier_status",
            _required_string("frontier_status", self.frontier_status),
        )
        object.__setattr__(
            self,
            "required_claim_kind",
            _required_string("required_claim_kind", self.required_claim_kind),
        )
        object.__setattr__(
            self,
            "safe_default",
            _required_string("safe_default", self.safe_default),
        )
        object.__setattr__(
            self,
            "candidate_operation_family",
            _optional_string("candidate_operation_family", self.candidate_operation_family),
        )
        object.__setattr__(
            self,
            "authorization_status",
            _optional_string("authorization_status", self.authorization_status),
        )
        object.__setattr__(
            self,
            "suggested_claim_template_status",
            _optional_string(
                "suggested_claim_template_status",
                self.suggested_claim_template_status,
            ),
        )
        object.__setattr__(
            self,
            "candidate_targets",
            _string_tuple("candidate_targets", self.candidate_targets),
        )
        object.__setattr__(
            self,
            "guidance_refs",
            _string_tuple("guidance_refs", self.guidance_refs),
        )
        object.__setattr__(
            self,
            "required_validator_checks",
            _string_tuple(
                "required_validator_checks",
                self.required_validator_checks,
            ),
        )
        object.__setattr__(
            self,
            "required_proofs",
            _string_tuple("required_proofs", self.required_proofs),
        )
        object.__setattr__(
            self,
            "forbidden_shortcuts",
            _string_tuple("forbidden_shortcuts", self.forbidden_shortcuts),
        )
        if not isinstance(self.source_witness, Mapping):
            raise ValueError("FrontierWorkItem.source_witness must be a mapping")
        if not isinstance(self.target_witness, Mapping):
            raise ValueError("FrontierWorkItem.target_witness must be a mapping")
        if not isinstance(self.compare_witness, Mapping):
            raise ValueError("FrontierWorkItem.compare_witness must be a mapping")
        if not isinstance(self.suggested_claim_template, Mapping):
            raise ValueError("FrontierWorkItem.suggested_claim_template must be a mapping")
        if not isinstance(self.detail, Mapping):
            raise ValueError("FrontierWorkItem.detail must be a mapping")
        object.__setattr__(self, "source_witness", freeze_mapping(self.source_witness))
        object.__setattr__(self, "target_witness", freeze_mapping(self.target_witness))
        object.__setattr__(
            self,
            "compare_witness",
            freeze_mapping(self.compare_witness),
        )
        object.__setattr__(
            self,
            "suggested_claim_template",
            freeze_mapping(self.suggested_claim_template),
        )
        object.__setattr__(self, "detail", freeze_mapping(self.detail))
        issues = validate_frontier_work_item(_frontier_work_item_validation_row(self))
        if issues:
            raise ValueError("; ".join(issues))

    def to_dict(self) -> FrontierWorkItemWire:
        return {
            "work_item_id": self.work_item_id,
            "jurisdiction": self.jurisdiction,
            "source_artifact_id": self.source_artifact_id,
            "source_unit_id": self.source_unit_id,
            "source_witness": _wire_mapping(
                self.source_witness,
                path="FrontierWorkItem.source_witness",
            ),
            "target_witness": _wire_mapping(
                self.target_witness,
                path="FrontierWorkItem.target_witness",
            ),
            "compare_witness": _wire_mapping(
                self.compare_witness,
                path="FrontierWorkItem.compare_witness",
            ),
            "owner_phase": self.owner_phase,
            "frontier_family": self.frontier_family,
            "frontier_status": self.frontier_status,
            "candidate_operation_family": self.candidate_operation_family,
            "candidate_targets": list(self.candidate_targets),
            "guidance_refs": list(self.guidance_refs),
            "required_claim_kind": self.required_claim_kind,
            "required_validator_checks": list(self.required_validator_checks),
            "required_proofs": list(self.required_proofs),
            "safe_default": self.safe_default,
            "forbidden_shortcuts": list(self.forbidden_shortcuts),
            "executable": self.executable,
            "effect_execution_authorization": self.effect_execution_authorization,
            "authorization_status": self.authorization_status,
            "suggested_claim_template_status": self.suggested_claim_template_status,
            "suggested_claim_template": _wire_mapping(
                self.suggested_claim_template,
                path="FrontierWorkItem.suggested_claim_template",
            ),
            "detail": _wire_mapping(self.detail, path="FrontierWorkItem.detail"),
        }


def validate_frontier_work_item(row: Mapping[str, JsonValue]) -> tuple[str, ...]:
    """Validate the shared non-executable frontier work-item projection."""
    issues: list[str] = []
    for key in (
        "work_item_id",
        "jurisdiction",
        "source_artifact_id",
        "source_unit_id",
        "owner_phase",
        "frontier_family",
        "frontier_status",
        "required_claim_kind",
        "safe_default",
    ):
        value = row.get(key)
        if not isinstance(value, str):
            issues.append(f"{key} must be a string")
        elif not value:
            issues.append(f"{key} is required")
    if row.get("executable") is not False:
        issues.append("frontier work items must be non-executable")
    if row.get("effect_execution_authorization") is not False:
        issues.append("frontier work items must not be replay-authorized")
    for key in ("source_witness", "target_witness", "compare_witness"):
        witness = row.get(key)
        if witness is None:
            witness = {}
        if not isinstance(witness, Mapping):
            issues.append(f"{key} must be a mapping")
    suggested_claim_template = row.get("suggested_claim_template")
    if suggested_claim_template is None:
        suggested_claim_template = {}
    if not isinstance(suggested_claim_template, Mapping):
        issues.append("suggested_claim_template must be a mapping")
    for key in (
        "candidate_operation_family",
        "authorization_status",
        "suggested_claim_template_status",
    ):
        value = row.get(key)
        if value is not None and not isinstance(value, str):
            issues.append(f"{key} must be a string")
    template_status = str(row.get("suggested_claim_template_status") or "")
    template = row.get("suggested_claim_template") or {}
    if template_status == "available" and not template:
        issues.append("available suggested_claim_template_status requires suggested_claim_template")
    if isinstance(template, Mapping):
        if template.get("executable") is True:
            issues.append("suggested_claim_template must be non-executable")
        if template.get("effect_execution_authorization") is True:
            issues.append("suggested_claim_template must not authorize replay")
    for key in (
        "candidate_targets",
        "guidance_refs",
        "required_validator_checks",
        "required_proofs",
        "forbidden_shortcuts",
    ):
        values = row.get(key)
        if values is None:
            values = ()
        issues.extend(_string_sequence_issues(key, values))
    if not row.get("authorization_status"):
        issues.append("authorization_status is required")
    if not row.get("required_proofs"):
        issues.append("required_proofs is required")
    if not row.get("forbidden_shortcuts"):
        issues.append("forbidden_shortcuts is required")
    detail = row.get("detail")
    if detail is None:
        detail = {}
    if not isinstance(detail, Mapping):
        issues.append("detail must be a mapping")
    return tuple(issues)


def _frontier_work_item_validation_row(work_item: FrontierWorkItem) -> Mapping[str, JsonValue]:
    return {
        "work_item_id": work_item.work_item_id,
        "jurisdiction": work_item.jurisdiction,
        "source_artifact_id": work_item.source_artifact_id,
        "source_unit_id": work_item.source_unit_id,
        "source_witness": work_item.source_witness,
        "target_witness": work_item.target_witness,
        "compare_witness": work_item.compare_witness,
        "owner_phase": work_item.owner_phase,
        "frontier_family": work_item.frontier_family,
        "frontier_status": work_item.frontier_status,
        "candidate_targets": work_item.candidate_targets,
        "guidance_refs": work_item.guidance_refs,
        "required_claim_kind": work_item.required_claim_kind,
        "required_validator_checks": work_item.required_validator_checks,
        "required_proofs": work_item.required_proofs,
        "safe_default": work_item.safe_default,
        "forbidden_shortcuts": work_item.forbidden_shortcuts,
        "executable": work_item.executable,
        "effect_execution_authorization": work_item.effect_execution_authorization,
        "authorization_status": work_item.authorization_status,
        "suggested_claim_template_status": work_item.suggested_claim_template_status,
        "suggested_claim_template": work_item.suggested_claim_template,
        "detail": work_item.detail,
    }


def frontier_work_item_claim_template(
    work_item: FrontierWorkItem | Mapping[str, JsonValue],
) -> FrontierClaimTemplateWire:
    """Return a passive manual-claim template for a frontier work item.

    The template is review scaffolding only.  It names the claim kind, target
    and value fields, witnesses, validator checks, and proof obligations that a
    future claim must satisfy, without validating the claim or authorizing
    replay.
    """

    row = _frontier_mapping(work_item)
    claim_kind = str(row.get("required_claim_kind") or "")
    spec = _registered_claim_kind_spec(claim_kind)
    target_fields = tuple(spec.target_fields) if spec is not None else ()
    value_fields = tuple(spec.value_fields) if spec is not None else ()
    layer = spec.layer if spec is not None else ""
    description = spec.description if spec is not None else ""
    semantic = spec.is_semantic_compilation_claim if spec is not None else False
    forbidden_shortcuts = tuple(
        dict.fromkeys(
            (
                *tuple(str(item) for item in _sequence(row.get("forbidden_shortcuts"))),
                *_FRONTIER_CLAIM_TEMPLATE_FORBIDDEN_SHORTCUTS,
            )
        )
    )
    target_seed, affected_target_seed_disposition = _claim_target_seed(row, target_fields)
    return {
        "schema": "lawvm.frontier_work_item_claim_template.v1",
        "template_id": f"{row.get('work_item_id')}:claim-template",
        "frontier_ref": str(row.get("work_item_id") or ""),
        "claim_target_seed": _wire_mapping(
            target_seed,
            path="FrontierWorkItem.claim_template.claim_target_seed",
        ),
        "jurisdiction": str(row.get("jurisdiction") or ""),
        "claim_kind": claim_kind,
        "claim_layer": layer,
        "claim_description": description,
        "registered_claim_kind": spec is not None,
        "semantic_compilation_claim": semantic,
        "source_witness": _wire_mapping(
            row.get("source_witness") or {},
            path="FrontierWorkItem.claim_template.source_witness",
        ),
        "target_witness": _wire_mapping(
            row.get("target_witness") or {},
            path="FrontierWorkItem.claim_template.target_witness",
        ),
        "compare_witness": _wire_mapping(
            row.get("compare_witness") or {},
            path="FrontierWorkItem.claim_template.compare_witness",
        ),
        "candidate_operation_family": str(row.get("candidate_operation_family") or ""),
        "candidate_targets": list(_sequence(row.get("candidate_targets"))),
        "required_target_fields": list(target_fields),
        "required_value_fields": list(value_fields),
        "required_validator_checks": list(_sequence(row.get("required_validator_checks"))),
        "required_proofs": list(_sequence(row.get("required_proofs"))),
        "safe_default": str(row.get("safe_default") or ""),
        "forbidden_shortcuts": list(forbidden_shortcuts),
        "executable": False,
        "effect_execution_authorization": False,
        "authorization_status": "claim_template_not_replay_authority",
        "detail": _wire_mapping(
            {
                "frontier_family": str(row.get("frontier_family") or ""),
                "frontier_status": str(row.get("frontier_status") or ""),
                "owner_phase": str(row.get("owner_phase") or ""),
                "source_artifact_id": str(row.get("source_artifact_id") or ""),
                "source_unit_id": str(row.get("source_unit_id") or ""),
                "claim_target_seed_status": "partial_review_seed",
                "affected_target_seed_disposition": affected_target_seed_disposition,
            },
            path="FrontierWorkItem.claim_template.detail",
        ),
    }


def frontier_work_item_claim_template_status(
    template: Mapping[str, JsonValue],
) -> str:
    """Return availability status for a passive frontier claim template."""

    if not template:
        return "not_available"
    if template.get("registered_claim_kind") is True:
        return "available"
    return "unregistered_claim_kind"


def frontier_work_item_with_claim_template(
    work_item: FrontierWorkItem | Mapping[str, JsonValue],
) -> FrontierWorkItem:
    """Attach a passive claim template to a frontier work item."""

    row = dict(_frontier_mapping(work_item))
    template = frontier_work_item_claim_template(row)
    status = frontier_work_item_claim_template_status(template)
    row["suggested_claim_template_status"] = status
    row["suggested_claim_template"] = template
    for field_name in (
        "candidate_targets",
        "guidance_refs",
        "required_validator_checks",
        "required_proofs",
        "forbidden_shortcuts",
    ):
        row[field_name] = _mapping_string_tuple(
            field_name,
            row[field_name] if field_name in row else (),
        )
    return FrontierWorkItem(
        **{
            key: value
            for key, value in row.items()
            if key in _FRONTIER_WORK_ITEM_FIELD_NAMES
        }
    )


def frontier_work_item_evidence_report(
    work_items: (
        FrontierWorkItem
        | Mapping[str, JsonValue]
        | tuple[FrontierWorkItem | Mapping[str, JsonValue], ...]
    ),
    *,
    jurisdiction: str = "",
    report_kind: str = "frontier_work_item",
) -> EvidenceSurfaceReport:
    """Project non-executable frontier work items into a shared report envelope.

    This adapter is deliberately passive.  It gives frontends a common
    report/read-model shape for manual or blocked work without turning those
    rows into operations, dry-runs, or replay authority.
    """

    rows = tuple(_frontier_mapping(row) for row in _frontier_sequence(work_items))
    report_rows = tuple(_frontier_report_row(row) for row in rows)
    family_counts = _counts(str(row.get("frontier_family") or "") for row in rows)
    status_counts = _counts(str(row.get("frontier_status") or "") for row in rows)
    owner_phase_counts = _counts(str(row.get("owner_phase") or "") for row in rows)
    authorization_status_counts = _counts(
        str(row.get("authorization_status") or "")
        for row in rows
    )
    required_claim_kind_counts = _counts(
        str(row.get("required_claim_kind") or "")
        for row in rows
    )
    candidate_operation_family_counts = _counts(
        str(row.get("candidate_operation_family") or "__blank__")
        for row in rows
    )
    required_validator_check_counts = _counts(
        str(check)
        for row in rows
        for check in _sequence(row.get("required_validator_checks"))
    )
    suggested_claim_template_status_counts = _counts(
        str(row.get("suggested_claim_template_status") or "__none__")
        for row in rows
    )
    suggested_claim_template_kind_counts = _counts(
        str(_template_claim_kind(row) or "__none__")
        for row in rows
    )
    summary = {
        "frontier_work_item_count": len(rows),
        "frontier_family_counts": family_counts,
        "frontier_status_counts": status_counts,
        "owner_phase_counts": owner_phase_counts,
        "authorization_status_counts": authorization_status_counts,
        "required_claim_kind_counts": required_claim_kind_counts,
        "candidate_operation_family_counts": candidate_operation_family_counts,
        "required_validator_check_counts": required_validator_check_counts,
        "suggested_claim_template_status_counts": suggested_claim_template_status_counts,
        "suggested_claim_template_kind_counts": suggested_claim_template_kind_counts,
        "effect_execution_authorization_count": 0,
        "executable_count": 0,
        "claim_flags": {
            "replay_claims": False,
            "canonical_effect_claims": False,
            "candidate_effect_claims": False,
            "dry_run_claims": False,
            "agreement_claims": False,
        },
    }
    return EvidenceSurfaceReport(
        jurisdiction=jurisdiction or _report_jurisdiction(rows),
        report_kind=report_kind,
        schema="lawvm.frontier_work_item_report.v1",
        truth_claim="non-executable frontier work item projections",
        replay_claims=False,
        canonical_effect_claims=False,
        candidate_effect_claims=False,
        dry_run_claims=False,
        agreement_claims=False,
        summary=summary,
        filters={"report_kind": report_kind},
        filtered_summary=summary,
        rows=report_rows,
        rows_truncated=False,
        detail={
            "safe_default": "treat_frontier_work_items_as_blocked_non_executable_work",
            "forbidden_shortcuts": _FRONTIER_WORK_ITEM_REPORT_FORBIDDEN_SHORTCUTS,
            "included_surfaces": ("frontier_work_item",),
        },
    )


def frontier_work_item_claim_closure_report(
    work_item: FrontierWorkItem | Mapping[str, JsonValue],
    *,
    assertion: ClaimAssertion | Mapping[str, JsonValue],
    authorization_result: ExecutionAuthorizationResult | Mapping[str, JsonValue],
    phase_replay_gate: PhaseLocalReplayGate | None = None,
    jurisdiction: str = "",
    report_kind: str = "frontier_work_item_claim_closure",
) -> EvidenceSurfaceReport:
    """Report whether one authorized claim matches one frontier item.

    Without an explicit ``PhaseLocalReplayGate`` this is a passive closure/read
    model: evidence-policy success only means the phase gate is required.  With
    a matching gate, the report may surface replay authorization for the exact
    assertion/kind/frontier tuple.  It still does not lower the claim into an
    operation.
    """

    frontier = _frontier_mapping(work_item)
    claim = _claim_assertion_mapping(assertion)
    authorization = _authorization_result_mapping(authorization_result)
    row = _frontier_claim_closure_row(
        frontier=frontier,
        claim=claim,
        authorization=authorization,
        phase_replay_gate=phase_replay_gate,
    )
    closure_status = str(row.get("closure_status") or "")
    effect_execution_authorization = bool(row["effect_execution_authorization"])
    assessment_satisfied = effect_execution_authorization
    summary = {
        "frontier_claim_closure_count": 1,
        "closure_status_counts": _counts((closure_status,)),
        "policy_authorized_count": 1 if row["policy_authorized"] else 0,
        "claim_kind_match_count": 1 if row["claim_kind_matches"] else 0,
        "frontier_ref_match_count": 1 if row["frontier_ref_matches"] else 0,
        "authorization_subject_match_count": 1 if row["authorization_subject_matches"] else 0,
        "phase_gate_required_count": 1 if row["phase_gate_required"] else 0,
        "phase_gate_authorized_count": 1 if row["phase_gate_authorized"] else 0,
        "effect_execution_authorization_count": 1 if effect_execution_authorization else 0,
        "assessment_satisfied_count": 1 if assessment_satisfied else 0,
        "assessment_nonsatisfied_count": 0 if assessment_satisfied else 1,
        "claim_flags": {
            "replay_claims": effect_execution_authorization,
            "canonical_effect_claims": False,
            "candidate_effect_claims": False,
            "dry_run_claims": False,
            "agreement_claims": False,
        },
    }
    return EvidenceSurfaceReport(
        jurisdiction=jurisdiction or str(frontier.get("jurisdiction") or claim.get("jurisdiction") or ""),
        report_kind=report_kind,
        schema="lawvm.frontier_work_item_claim_closure_report.v1",
        truth_claim="manual-claim authorization matched to frontier work item",
        replay_claims=effect_execution_authorization,
        canonical_effect_claims=False,
        candidate_effect_claims=False,
        dry_run_claims=False,
        agreement_claims=False,
        summary=summary,
        filters={"report_kind": report_kind},
        filtered_summary=summary,
        rows=(row,),
        rows_truncated=False,
        detail={
            "safe_default": "treat_frontier_claim_closure_as_phase_gate_evidence_not_replay_authority",
            "forbidden_shortcuts": _FRONTIER_CLAIM_CLOSURE_FORBIDDEN_SHORTCUTS,
            "included_surfaces": ("frontier_work_item_claim_closure",),
        },
    )


def _frontier_claim_closure_row(
    *,
    frontier: Mapping[str, JsonValue],
    claim: Mapping[str, JsonValue],
    authorization: Mapping[str, JsonValue],
    phase_replay_gate: PhaseLocalReplayGate | None = None,
) -> Mapping[str, JsonValue]:
    frontier_ref = str(frontier.get("work_item_id") or "")
    required_claim_kind = str(frontier.get("required_claim_kind") or "")
    claim_kind = str(claim.get("kind") or "")
    assertion_id = str(claim.get("assertion_id") or "")
    claim_frontier_ref = _claim_frontier_ref(claim)
    subject_id = str(authorization.get("subject_id") or "")
    policy_authorized = bool(authorization.get("authorized"))
    claim_kind_matches = bool(claim_kind and claim_kind == required_claim_kind)
    frontier_ref_matches = bool(claim_frontier_ref and claim_frontier_ref == frontier_ref)
    authorization_subject_matches = bool(subject_id and subject_id == assertion_id)
    closure_status = _frontier_claim_closure_status(
        policy_authorized=policy_authorized,
        claim_kind_matches=claim_kind_matches,
        frontier_ref_matches=frontier_ref_matches,
        authorization_subject_matches=authorization_subject_matches,
    )
    phase_gate_evaluation = (
        phase_replay_gate.evaluate_for_claim(
            claim_id=assertion_id,
            claim_kind=claim_kind,
            frontier_ref=frontier_ref,
        )
        if phase_replay_gate is not None
        and closure_status == "evidence_policy_satisfied_phase_gate_required"
        else None
    )
    phase_gate_authorized = bool(
        phase_gate_evaluation is not None
        and phase_gate_evaluation.assessment_verdict is AssessmentVerdict.SATISFIED
    )
    if phase_gate_authorized:
        closure_status = "phase_replay_gate_authorized"
    elif phase_gate_evaluation is not None:
        closure_status = phase_gate_evaluation.reason_code
    phase_gate_required = closure_status == "evidence_policy_satisfied_phase_gate_required" or (
        phase_gate_evaluation is not None and not phase_gate_authorized
    )
    effect_execution_authorization = phase_gate_authorized
    required_proofs = (
        []
        if effect_execution_authorization
        else list(_sequence(frontier.get("required_proofs"))) + [
            "phase_local_replay_authorization",
        ]
    )
    return {
        "surface": "frontier_work_item_claim_closure",
        "row_id": f"{frontier_ref}:{assertion_id}:claim-closure",
        "frontier_ref": frontier_ref,
        "assertion_id": assertion_id,
        "authorization_subject_id": subject_id,
        "required_claim_kind": required_claim_kind,
        "claim_kind": claim_kind,
        "claim_frontier_ref": claim_frontier_ref,
        "policy_id": str(authorization.get("policy_id") or ""),
        "policy_authorized": policy_authorized,
        "claim_kind_matches": claim_kind_matches,
        "frontier_ref_matches": frontier_ref_matches,
        "authorization_subject_matches": authorization_subject_matches,
        "closure_status": closure_status,
        "phase_gate_required": phase_gate_required,
        "phase_gate_authorized": phase_gate_authorized,
        "executable": effect_execution_authorization,
        "effect_execution_authorization": effect_execution_authorization,
        "required_proofs": required_proofs,
        "safe_default": (
            "execute_only_after_frontier_claim_and_phase_replay_gate"
            if effect_execution_authorization
            else "do_not_replay_manual_claim_from_closure_report"
        ),
        "forbidden_shortcuts": list(
            dict.fromkeys(
                (
                    *tuple(str(item) for item in _sequence(frontier.get("forbidden_shortcuts"))),
                    *_FRONTIER_CLAIM_CLOSURE_FORBIDDEN_SHORTCUTS,
                )
            )
        ),
        "detail": {
            "frontier_family": str(frontier.get("frontier_family") or ""),
            "frontier_status": str(frontier.get("frontier_status") or ""),
            "owner_phase": str(frontier.get("owner_phase") or ""),
            "evidence_bundle_hash": str(authorization.get("evidence_bundle_hash") or ""),
            "satisfied_clauses": list(_sequence(authorization.get("satisfied_clauses"))),
            "unsatisfied_clauses": list(_sequence(authorization.get("unsatisfied_clauses"))),
            "forbidden_present": list(_sequence(authorization.get("forbidden_present"))),
            "phase_replay_gate": (
                phase_replay_gate.to_dict()
                if phase_replay_gate is not None
                else None
            ),
            "phase_replay_gate_evaluation": (
                {
                    "effect_execution_authorization": (
                        phase_gate_evaluation.assessment_verdict is AssessmentVerdict.SATISFIED
                    ),
                    "reason_code": phase_gate_evaluation.reason_code,
                    "missing_proofs": list(phase_gate_evaluation.missing_proofs),
                    "blocked_proofs": list(phase_gate_evaluation.blocked_proofs),
                    "forbidden_present": list(phase_gate_evaluation.forbidden_present),
                }
                if phase_gate_evaluation is not None
                else None
            ),
        },
    }


def _frontier_claim_closure_status(
    *,
    policy_authorized: bool,
    claim_kind_matches: bool,
    frontier_ref_matches: bool,
    authorization_subject_matches: bool,
) -> str:
    if not claim_kind_matches:
        return "claim_kind_mismatch"
    if not frontier_ref_matches:
        return "frontier_ref_mismatch"
    if not authorization_subject_matches:
        return "authorization_subject_mismatch"
    if not policy_authorized:
        return "evidence_policy_unsatisfied"
    return "evidence_policy_satisfied_phase_gate_required"


def _frontier_sequence(
    value: (
        FrontierWorkItem
        | Mapping[str, JsonValue]
        | tuple[FrontierWorkItem | Mapping[str, JsonValue], ...]
    ),
) -> tuple[FrontierWorkItem | Mapping[str, JsonValue], ...]:
    return require_typed_rows(
        value,
        owner="FrontierWorkItem",
        field_name="work_items",
        row_types=(FrontierWorkItem,),
        row_description="frontier work item",
    )


def _frontier_mapping(value: FrontierWorkItem | Mapping[str, JsonValue]) -> Mapping[str, JsonValue]:
    if isinstance(value, FrontierWorkItem):
        return value.to_dict()
    row = dict(value)
    issues = validate_frontier_work_item(row)
    if issues:
        raise ValueError("; ".join(issues))
    return row


def _frontier_report_row(row: Mapping[str, JsonValue]) -> Mapping[str, JsonValue]:
    return {
        **dict(row),
        "surface": "frontier_work_item",
        "row_id": str(row.get("work_item_id") or ""),
        "subject_id": str(row.get("source_artifact_id") or ""),
        "row_status": str(row.get("frontier_status") or ""),
        "frontier_ref": str(row.get("work_item_id") or ""),
        "forbidden_shortcuts": tuple(
            dict.fromkeys(
                (
                    *tuple(str(item) for item in _sequence(row.get("forbidden_shortcuts"))),
                    *_FRONTIER_WORK_ITEM_REPORT_FORBIDDEN_SHORTCUTS,
                )
            )
        ),
    }


def _report_jurisdiction(rows: tuple[Mapping[str, JsonValue], ...]) -> str:
    jurisdictions = tuple(
        dict.fromkeys(str(row.get("jurisdiction") or "") for row in rows if row.get("jurisdiction"))
    )
    if len(jurisdictions) == 1:
        return jurisdictions[0]
    if len(jurisdictions) > 1:
        return "mixed"
    return ""


def _template_claim_kind(row: Mapping[str, JsonValue]) -> str:
    template = row.get("suggested_claim_template") or {}
    if isinstance(template, Mapping):
        return str(template.get("claim_kind") or "")
    return ""


def _claim_target_seed(
    row: Mapping[str, JsonValue],
    target_fields: tuple[str, ...],
) -> tuple[Mapping[str, JsonValue], str]:
    seed: dict[str, JsonValue] = {"frontier_ref": str(row.get("work_item_id") or "")}
    affected_value, affected_target_seed_disposition = _affected_target_claim_seed(row)
    for field_name in target_fields:
        if field_name == "affected_target":
            value: JsonValue | None = affected_value
        else:
            value = _claim_target_seed_value(row, field_name)
        if value not in ("", None):
            seed[field_name] = value
    return seed, affected_target_seed_disposition


def _affected_target_claim_seed(
    row: Mapping[str, JsonValue],
) -> tuple[JsonValue | None, str]:
    """Seed affected_target without first/last soft-pick among candidates.

    zero candidates -> absent from the candidate path (optional source_unit fallback);
    one candidate -> that target;
    many -> omit scalar (retain full set on template.candidate_targets).
    """

    target_witness = _mapping(row.get("target_witness"))
    explicit = (
        target_witness.get("affected_target")
        or target_witness.get("target_label")
        or target_witness.get("target")
    )
    if explicit not in ("", None):
        return explicit, "explicit_witness"
    candidate_targets = tuple(
        item
        for item in _sequence(row.get("candidate_targets"))
        if isinstance(item, str) and item.strip()
    )
    if len(candidate_targets) > 1:
        return None, "ambiguous_candidates"
    if not candidate_targets:
        source_unit_id = row.get("source_unit_id")
        if source_unit_id not in ("", None):
            return source_unit_id, "source_unit_fallback"
        return None, "absent"
    return (
        require_unique_element(
            candidate_targets,
            subject="FrontierWorkItem.claim_template.candidate_targets",
        ),
        "unique_candidate",
    )


def _claim_target_seed_value(row: Mapping[str, JsonValue], field_name: str) -> JsonValue | None:
    source_witness = _mapping(row.get("source_witness"))
    target_witness = _mapping(row.get("target_witness"))
    detail = _mapping(row.get("detail"))
    if field_name == "source_statute":
        return (
            source_witness.get("source_statute")
            or detail.get("source_statute")
            or row.get("source_artifact_id")
            or source_witness.get("artifact_id")
        )
    if field_name == "affected_target":
        value, _disposition = _affected_target_claim_seed(row)
        return value
    if field_name == "source_pathology_code":
        pathology = _mapping(detail.get("source_pathology"))
        return (
            target_witness.get("source_pathology_code")
            or source_witness.get("source_pathology_code")
            or pathology.get("code")
        )
    if field_name == "failure_reason_code":
        failed_operation = _mapping(detail.get("failed_operation"))
        return (
            target_witness.get("failure_reason_code")
            or source_witness.get("failure_reason_code")
            or failed_operation.get("reason_code")
        )
    if field_name == "unsupported_reason_code":
        return (
            target_witness.get("unsupported_reason_code")
            or source_witness.get("unsupported_reason_code")
            or detail.get("reason")
        )
    if field_name == "source_locator":
        return source_witness.get("locator") or source_witness.get("source_path")
    return ""


def _mapping(value: JsonValue | None) -> Mapping[str, JsonValue]:
    return value if isinstance(value, Mapping) else {}


def _claim_assertion_mapping(assertion: JsonValue | Mapping[str, JsonValue]) -> Mapping[str, JsonValue]:
    from lawvm.core.provenance_graph import ProvenanceAssertion

    typed_assertion = coerce_assertion(assertion)
    if isinstance(typed_assertion, ProvenanceAssertion):
        return {
            "assertion_id": typed_assertion.assertion_id,
            "jurisdiction": typed_assertion.jurisdiction,
            "kind": typed_assertion.kind,
            "scope": typed_assertion.scope,
            "target": typed_assertion.target,
            "value": typed_assertion.value,
        }
    if isinstance(typed_assertion, Mapping):
        row = dict(typed_assertion)
        row["assertion_id"] = require_mapping_string(
            row.get("assertion_id"),
            owner="ClaimAssertion",
            field_name="assertion_id",
            required=True,
        )
        row["kind"] = require_mapping_string(
            row.get("kind"),
            owner="ClaimAssertion",
            field_name="kind",
            required=True,
        )
        if "jurisdiction" in row:
            row["jurisdiction"] = require_mapping_string(
                row.get("jurisdiction"),
                owner="ClaimAssertion",
                field_name="jurisdiction",
                required=False,
            )
        for field_name in ("scope", "target", "value"):
            nested = row.get(field_name)
            if nested is not None and not isinstance(nested, Mapping):
                raise TypeError(f"ClaimAssertion.{field_name} must be a mapping")
        return row
    raise TypeError("assertion must be a ProvenanceAssertion or mapping")


def _authorization_result_mapping(result: JsonValue | Mapping[str, JsonValue]) -> Mapping[str, JsonValue]:
    from lawvm.core.evidence_kernel import AuthorizationResult

    typed_result = coerce_authorization_result(result)
    if isinstance(typed_result, AuthorizationResult):
        return {
            "subject_id": typed_result.subject.artifact_id,
            "policy_id": typed_result.policy_id,
            "profile_name": typed_result.profile_name,
            "authorized": typed_result.authorized,
            "satisfied_clauses": typed_result.satisfied_clauses,
            "unsatisfied_clauses": typed_result.unsatisfied_clauses,
            "forbidden_present": typed_result.forbidden_present,
            "evidence_bundle_hash": typed_result.evidence_bundle_hash,
        }
    if isinstance(typed_result, Mapping):
        row = dict(typed_result)
        if "subject_id" in row:
            row["subject_id"] = require_mapping_string(
                row.get("subject_id"),
                owner="AuthorizationResult",
                field_name="subject_id",
                required=False,
            )
        if "authorized" not in row:
            raise ValueError("AuthorizationResult.authorized is required")
        if not isinstance(row["authorized"], bool):
            raise TypeError("AuthorizationResult.authorized must be a boolean")
        for field_name in ("policy_id", "profile_name", "evidence_bundle_hash"):
            if field_name in row:
                row[field_name] = require_mapping_string(
                    row.get(field_name),
                    owner="AuthorizationResult",
                    field_name=field_name,
                    required=False,
                )
        for field_name in (
            "satisfied_clauses",
            "unsatisfied_clauses",
            "forbidden_present",
        ):
            if field_name in row:
                row[field_name] = require_string_sequence(
                    row.get(field_name),
                    owner="AuthorizationResult",
                    field_name=field_name,
                    allow_none=False,
                )
        return row
    raise TypeError("authorization_result must be an AuthorizationResult or mapping")


def _claim_frontier_ref(claim: Mapping[str, JsonValue]) -> str:
    for field_name in ("target", "scope", "value"):
        value = claim.get(field_name)
        if isinstance(value, Mapping):
            frontier_ref = require_mapping_string(
                value.get("frontier_ref"),
                owner="ClaimAssertion",
                field_name=f"{field_name}.frontier_ref",
                required=False,
            )
            if frontier_ref:
                return frontier_ref
    return ""


def _sequence(value: JsonValue | None) -> tuple[JsonValue, ...]:
    if isinstance(value, str):
        return (value,) if value else ()
    if isinstance(value, list | tuple):
        return tuple(value)
    return ()


def _required_string(field_name: str, value: JsonValue | None) -> str:
    if not isinstance(value, str):
        raise TypeError(f"FrontierWorkItem.{field_name} must be a string")
    text = value.strip()
    if not text:
        raise ValueError(f"FrontierWorkItem.{field_name} is required")
    return text


def _optional_string(field_name: str, value: JsonValue | None) -> str:
    if not isinstance(value, str):
        raise TypeError(f"FrontierWorkItem.{field_name} must be a string")
    return value


def _string_tuple(field_name: str, value: JsonValue | None) -> tuple[str, ...]:
    return require_string_tuple(
        value,
        subject=f"FrontierWorkItem.{field_name}",
        rule_id=FRONTIER_WORK_ITEM_STRING_SEQUENCE_RULE_ID,
    )


def _mapping_string_tuple(field_name: str, value: JsonValue | None) -> tuple[str, ...]:
    """Normalize mapping rows before they cross the typed frontier carrier."""
    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        raise ValueError(
            f"FrontierWorkItem.{field_name} must be a sequence; "
            f"rule_id={FRONTIER_WORK_ITEM_STRING_SEQUENCE_RULE_ID}"
        )
    return require_string_tuple(
        tuple(value),
        subject=f"FrontierWorkItem.{field_name}",
        rule_id=FRONTIER_WORK_ITEM_STRING_SEQUENCE_RULE_ID,
    )


def _string_sequence_issues(field_name: str, value: JsonValue | None) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        return (
            f"{field_name} must be a sequence; "
            f"rule_id={FRONTIER_WORK_ITEM_STRING_SEQUENCE_RULE_ID}",
        )
    issues: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str):
            issues.append(
                f"{field_name} must contain strings; invalid index={index}; "
                f"rule_id={FRONTIER_WORK_ITEM_STRING_SEQUENCE_RULE_ID}"
            )
            continue
        if not item.strip():
            issues.append(
                f"{field_name}[{index}] must be non-blank; "
                f"rule_id={FRONTIER_WORK_ITEM_STRING_SEQUENCE_RULE_ID}"
            )
    return tuple(issues)


def _registered_claim_kind_spec(claim_kind: str) -> ClaimKindSpec | None:
    if not claim_kind:
        return None
    from lawvm.core.manual_claims.kind_registry import get_claim_kind_spec

    return get_claim_kind_spec(claim_kind)


def _counts(values: Iterable[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for value in values:
        key = str(value or "__blank__")
        counts[key] = (counts[key] if key in counts else 0) + 1
    return counts


def _wire_mapping(value: Mapping[str, JsonValue] | JsonValue, *, path: str) -> dict[str, WireValue]:
    encoded = to_wire_jsonable(value, path=path)
    if not isinstance(encoded, dict):
        raise TypeError(f"{path} must encode as a mapping")
    return encoded


def frontier_work_item_obligation_cycle_account(
    work_items: Sequence[FrontierWorkItem],
    *,
    depends_on_by_work_item_id: Mapping[str, Sequence[str]],
) -> ObligationCycleAccount:
    """Project frontier rows + explicit waits into an obligation-cycle account.

    Evidence only: does not close claims, invalidate artifacts, authorize
    mutation, or clear blocking findings.  ``depends_on_by_work_item_id`` is
    the sole edge source — shared missing-proof labels never invent waits.
    """
    if not isinstance(depends_on_by_work_item_id, Mapping):
        raise TypeError("depends_on_by_work_item_id must be a mapping")
    obligations = []
    for item in work_items:
        if type(item) is not FrontierWorkItem:
            raise TypeError("work_items must contain FrontierWorkItem")
        deps = (
            depends_on_by_work_item_id[item.work_item_id]
            if item.work_item_id in depends_on_by_work_item_id
            else ()
        )
        if isinstance(deps, str) or not isinstance(deps, Sequence):
            raise TypeError(
                "depends_on_by_work_item_id values must be string sequences"
            )
        obligations.append(
            progress_obligation_from_frontier_fields(
                work_item_id=item.work_item_id,
                depends_on=tuple(deps),
                owner_phase=item.owner_phase,
                missing_proofs=item.required_proofs,
                frontier_family=item.frontier_family,
            )
        )
    return detect_obligation_dependency_cycles(obligations)
