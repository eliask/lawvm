"""Typed phase-local replay gate.

This module represents the final proof boundary between an otherwise accepted
manual/evidence claim and replay authority.  It is intentionally separate from
claim validation and evidence-policy authorization: those surfaces may prove
that a claim is well-formed and reviewed, but they do not by themselves prove
that a legal-state mutation is safe to execute.
"""

from dataclasses import dataclass, field
from collections.abc import Mapping

from lawvm.core.execution_authorization import AssessmentVerdict, ExecutionAuthorization
from lawvm.core.frozen_values import FrozenDict, freeze_mapping
from lawvm.core.projection_rows import require_string_key_mapping
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.substrate.canonical_json import CanonicalJsonError, JsonValue, canonical_json_bytes

_PHASE_REPLAY_GATE_FORBIDDEN_SHORTCUTS: tuple[str, ...] = (
    "manual_claim_as_phase_replay_gate",
    "evidence_policy_result_as_phase_replay_gate",
    "frontier_closure_as_phase_replay_gate",
)
PHASE_REPLAY_GATE_DETAIL_RULE_ID = "phase_replay_gate.detail_mapping"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PhaseReplayGateEvaluation:
    """Result of checking a phase-local gate against one claim/frontier.

    ``assessment_verdict`` is ``SATISFIED`` or ``UNSATISFIED``; like every
    assessment it is a prerequisite, not a mutation permit.
    """

    assessment_verdict: AssessmentVerdict
    reason_code: str
    missing_proofs: tuple[str, ...] = ()
    blocked_proofs: tuple[str, ...] = ()
    forbidden_present: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PhaseLocalReplayGate:
    """A phase-owned proof that one matched claim may be replay-authorizing.

    The gate is not a general permission token.  It binds to exactly one claim
    id, claim kind, and frontier item, then records which promotion proofs were
    required and satisfied by the phase-local compiler/validator.
    """

    gate_id: str
    jurisdiction: str
    claim_id: str
    claim_kind: str
    frontier_ref: str
    owner_phase: str
    authorization_rule_id: str
    required_proofs: tuple[str, ...]
    satisfied_proofs: tuple[str, ...]
    candidate_operation_family: str = ""
    candidate_targets: tuple[str, ...] = ()
    blocked_proofs: tuple[str, ...] = ()
    forbidden_present: tuple[str, ...] = ()
    executable: bool = True
    strict_disposition: str = "record"
    quirks_disposition: QuirksDisposition = QuirksDisposition.RECORD
    validator_status: str = "phase_gate_validated"
    safe_default: str = "block_until_phase_local_replay_gate_is_satisfied"
    forbidden_shortcuts: tuple[str, ...] = _PHASE_REPLAY_GATE_FORBIDDEN_SHORTCUTS
    # Read-as-witness-only evidence.  Keep this boundary canonical so a
    # phase-local gate cannot smuggle arbitrary Python objects into the
    # authorization projection it is later embedded in.
    detail: Mapping[str, JsonValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "gate_id", _required_string("gate_id", self.gate_id))
        object.__setattr__(self, "jurisdiction", _required_string("jurisdiction", self.jurisdiction))
        object.__setattr__(self, "claim_id", _required_string("claim_id", self.claim_id))
        object.__setattr__(self, "claim_kind", _required_string("claim_kind", self.claim_kind))
        object.__setattr__(self, "frontier_ref", _required_string("frontier_ref", self.frontier_ref))
        object.__setattr__(self, "owner_phase", _required_string("owner_phase", self.owner_phase))
        object.__setattr__(
            self,
            "authorization_rule_id",
            _required_string("authorization_rule_id", self.authorization_rule_id),
        )
        object.__setattr__(self, "required_proofs", _string_tuple("required_proofs", self.required_proofs))
        object.__setattr__(self, "satisfied_proofs", _string_tuple("satisfied_proofs", self.satisfied_proofs))
        object.__setattr__(
            self,
            "candidate_targets",
            _string_tuple("candidate_targets", self.candidate_targets, allow_empty=True),
        )
        object.__setattr__(
            self,
            "blocked_proofs",
            _string_tuple("blocked_proofs", self.blocked_proofs, allow_empty=True),
        )
        object.__setattr__(
            self,
            "forbidden_present",
            _string_tuple("forbidden_present", self.forbidden_present, allow_empty=True),
        )
        if not self.required_proofs:
            raise ValueError("PhaseLocalReplayGate.required_proofs is required")
        if not isinstance(self.executable, bool):
            raise ValueError("PhaseLocalReplayGate.executable must be boolean")
        object.__setattr__(self, "strict_disposition", _required_string("strict_disposition", self.strict_disposition))
        object.__setattr__(self, "quirks_disposition", _required_string("quirks_disposition", self.quirks_disposition))
        object.__setattr__(self, "validator_status", _required_string("validator_status", self.validator_status))
        object.__setattr__(self, "safe_default", _required_string("safe_default", self.safe_default))
        object.__setattr__(
            self,
            "forbidden_shortcuts",
            _string_tuple("forbidden_shortcuts", self.forbidden_shortcuts),
        )
        detail = require_string_key_mapping(
            self.detail,
            owner="PhaseLocalReplayGate",
            field_name="detail",
            rule_id=PHASE_REPLAY_GATE_DETAIL_RULE_ID,
        )
        try:
            canonical_json_bytes(detail)
        except CanonicalJsonError as exc:
            raise ValueError(
                "PhaseLocalReplayGate.detail must be canonical JSON evidence"
            ) from exc
        object.__setattr__(self, "detail", freeze_mapping(detail))

    @property
    def missing_proofs(self) -> tuple[str, ...]:
        satisfied = frozenset(self.satisfied_proofs)
        return tuple(proof for proof in self.required_proofs if proof not in satisfied)

    @property
    def effect_execution_authorization(self) -> bool:
        return (
            self.executable
            and not self.missing_proofs
            and not self.blocked_proofs
            and not self.forbidden_present
        )

    def evaluate_for_claim(
        self,
        *,
        claim_id: str,
        claim_kind: str,
        frontier_ref: str,
    ) -> PhaseReplayGateEvaluation:
        """Return whether this gate authorizes replay for exactly this claim."""

        if claim_id != self.claim_id:
            return PhaseReplayGateEvaluation(assessment_verdict=AssessmentVerdict.UNSATISFIED, reason_code="rejected_phase_replay_gate_claim_mismatch")
        if claim_kind != self.claim_kind:
            return PhaseReplayGateEvaluation(assessment_verdict=AssessmentVerdict.UNSATISFIED, reason_code="rejected_phase_replay_gate_kind_mismatch")
        if frontier_ref != self.frontier_ref:
            return PhaseReplayGateEvaluation(assessment_verdict=AssessmentVerdict.UNSATISFIED, reason_code="rejected_phase_replay_gate_frontier_mismatch")
        if not self.executable:
            return PhaseReplayGateEvaluation(assessment_verdict=AssessmentVerdict.UNSATISFIED, reason_code="rejected_phase_replay_gate_non_executable")
        if self.forbidden_present:
            return PhaseReplayGateEvaluation(
                assessment_verdict=AssessmentVerdict.UNSATISFIED,
                reason_code="rejected_phase_replay_gate_forbidden_present",
                forbidden_present=self.forbidden_present,
            )
        if self.blocked_proofs:
            return PhaseReplayGateEvaluation(
                assessment_verdict=AssessmentVerdict.UNSATISFIED,
                reason_code="rejected_phase_replay_gate_blocked_proofs",
                blocked_proofs=self.blocked_proofs,
            )
        missing = self.missing_proofs
        if missing:
            return PhaseReplayGateEvaluation(
                assessment_verdict=AssessmentVerdict.UNSATISFIED,
                reason_code="rejected_phase_replay_gate_missing_proofs",
                missing_proofs=missing,
            )
        return PhaseReplayGateEvaluation(
            assessment_verdict=AssessmentVerdict.SATISFIED,
            reason_code="phase_replay_gate_authorized",
        )

    def to_execution_authorization(self) -> ExecutionAuthorization:
        """Project the gate into the shared non-granting assessment surface."""

        gate_ready = self.effect_execution_authorization
        verdict = (
            AssessmentVerdict.SATISFIED if gate_ready else AssessmentVerdict.UNSATISFIED
        )
        blocking_proofs = (
            self.missing_proofs
            or self.blocked_proofs
            or tuple(f"forbidden_present:{item}" for item in self.forbidden_present)
            or self.required_proofs
        )
        return ExecutionAuthorization(
            assessment_verdict=verdict,
            authorization_status=(
                "assessment_satisfied" if gate_ready else "phase_replay_gate_blocked"
            ),
            authorization_rule_id=self.authorization_rule_id,
            owner_phase=self.owner_phase,
            strict_disposition=self.strict_disposition,
            quirks_disposition=self.quirks_disposition,
            validator_status=self.validator_status,
            required_proofs=() if gate_ready else blocking_proofs,
            safe_default=(
                "execute_only_after_phase_local_replay_gate"
                if gate_ready
                else self.safe_default
            ),
            forbidden_shortcuts=self.forbidden_shortcuts,
            detail={
                **dict(self.detail),
                "phase_local_replay_gate": self.to_dict(),
            },
        )

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.phase_local_replay_gate.v1",
            "gate_id": self.gate_id,
            "jurisdiction": self.jurisdiction,
            "claim_id": self.claim_id,
            "claim_kind": self.claim_kind,
            "frontier_ref": self.frontier_ref,
            "owner_phase": self.owner_phase,
            "authorization_rule_id": self.authorization_rule_id,
            "required_proofs": list(self.required_proofs),
            "satisfied_proofs": list(self.satisfied_proofs),
            "missing_proofs": list(self.missing_proofs),
            "blocked_proofs": list(self.blocked_proofs),
            "forbidden_present": list(self.forbidden_present),
            "candidate_operation_family": self.candidate_operation_family,
            "candidate_targets": list(self.candidate_targets),
            "executable": self.executable,
            "effect_execution_authorization": self.effect_execution_authorization,
            "strict_disposition": self.strict_disposition,
            "quirks_disposition": self.quirks_disposition,
            "validator_status": self.validator_status,
            "safe_default": self.safe_default,
            "forbidden_shortcuts": list(self.forbidden_shortcuts),
            "detail": _plain_jsonable(self.detail),
        }


def _required_string(field_name: str, value: JsonValue) -> str:
    if not isinstance(value, str):
        raise TypeError(f"PhaseLocalReplayGate.{field_name} must be a string")
    text = value.strip()
    if not text:
        raise ValueError(f"PhaseLocalReplayGate.{field_name} is required")
    return text


def _string_tuple(field_name: str, values: JsonValue, *, allow_empty: bool = False) -> tuple[str, ...]:
    if isinstance(values, str) or not isinstance(values, tuple):
        raise TypeError(f"PhaseLocalReplayGate.{field_name} must be a tuple of strings")
    if not all(isinstance(value, str) for value in values):
        raise TypeError(f"PhaseLocalReplayGate.{field_name} must contain strings")
    if not allow_empty and not values:
        raise ValueError(f"PhaseLocalReplayGate.{field_name} is required")
    return values


def _plain_jsonable(value: JsonValue) -> JsonValue:
    if isinstance(value, Mapping):
        return {str(key): _plain_jsonable(inner) for key, inner in value.items()}
    if isinstance(value, list | tuple):
        return [_plain_jsonable(inner) for inner in value]
    if isinstance(value, set | frozenset):
        return sorted((_plain_jsonable(inner) for inner in value), key=repr)
    return value
