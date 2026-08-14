"""Swiss strict-mode gates.

Strict mode is a claim-scoped checker, not a permission object.  This module
records which source, policy, alignment, and replay prerequisites were checked;
the result is rebound at the phase-local apply seam and is never serialized as
a portable capability.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from lawvm.core.expression_policy import ExpressionRequirementResult, RequirementStatus
from lawvm.switzerland.cross_language_admission import CHAdmissionDisposition, CHCrossLanguageOperationAdmission
from lawvm.switzerland.source_dossier import CHSourceDossier


class CHStrictGateStatus(StrEnum):
    PASS = "pass"
    BLOCKED = "blocked"


@dataclass(frozen=True, slots=True)
class CHStrictGateResult:
    subject_id: str
    status: CHStrictGateStatus
    checked_gate_ids: tuple[str, ...]
    blocking_residual_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.subject_id.strip():
            raise ValueError("strict gate subject ID is required")
        if not isinstance(self.status, CHStrictGateStatus):
            raise TypeError("strict gate status must be CHStrictGateStatus")
        if len(set(self.checked_gate_ids)) != len(self.checked_gate_ids):
            raise ValueError("strict gate IDs must be unique")
        if len(set(self.blocking_residual_ids)) != len(self.blocking_residual_ids):
            raise ValueError("strict residual IDs must be unique")
        if self.status is CHStrictGateStatus.PASS and self.blocking_residual_ids:
            raise ValueError("a passing strict gate cannot carry residuals")

    @property
    def strict_allowed(self) -> bool:
        return self.status is CHStrictGateStatus.PASS and not self.blocking_residual_ids


def evaluate_strict_profile(
    dossier: CHSourceDossier,
    *,
    policy_results: tuple[ExpressionRequirementResult, ...] = (),
    admission: CHCrossLanguageOperationAdmission | None = None,
) -> CHStrictGateResult:
    """Evaluate the Swiss claim-scoped strict prerequisites fail-closed."""

    residuals: list[str] = list(dossier.residual_ids)
    gates = ["ch.strict.source_cells.v1", "ch.strict.policy_cells.v1"]
    if not dossier.source_complete:
        residuals.append("ch.strict.source_incomplete")
    if not dossier.profile_complete:
        residuals.append("ch.strict.source_profile_incomplete")
    if not policy_results:
        # Absence of policy evaluation is not equivalent to a clean policy
        # result.  Strict mode must see an explicit, claim-scoped result set.
        residuals.append("ch.strict.policy_cells_missing")
    policy_cells = {
        (result.work_id, result.expression_role, result.language.value)
        for result in policy_results
    }
    if len(policy_cells) != len(policy_results):
        residuals.append("ch.strict.policy_cells_duplicate")
    for result in policy_results:
        if result.requirement_status != RequirementStatus.REQUIRED.value:
            residuals.append(f"ch.strict.policy:{result.expression_role}:{result.language.value}:{result.requirement_status}")
    if admission is not None:
        gates.append("ch.strict.cross_language_admission.v1")
        if admission.disposition is not CHAdmissionDisposition.ADMITTED:
            residuals.extend(admission.blocking_reasons or (f"ch.strict.admission:{admission.disposition.value}",))
    return CHStrictGateResult(
        subject_id=dossier.transition.key.transition_id,
        status=CHStrictGateStatus.PASS if not residuals else CHStrictGateStatus.BLOCKED,
        checked_gate_ids=tuple(gates),
        blocking_residual_ids=tuple(sorted(set(residuals))),
    )


__all__ = ["CHStrictGateResult", "CHStrictGateStatus", "evaluate_strict_profile"]
