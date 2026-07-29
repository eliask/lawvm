"""Evidence-only pre-apply occupancy assessments for FI promotion dry runs.

This is not replay authority and does not feed the legacy transition-account
draft.  For one successfully admitted invocation it returns one assessment on
normal return.  It does not establish an execution-subject population, atomic-
group completion, apply success, or a landed transition.  A later batch
finalizer must join these occurrence-log entries to the existing closed subject
denominator, apply dispositions, receipts, and before/after checkpoints.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import ClassVar, TypeAlias, cast

from lawvm.core.occupancy import (
    InvalidOccupancyTransition,
    OccupancyAction,
    OccupancyClass,
    OccupancyTransition,
    validate_transition,
)
from lawvm.core.promotion_chain_carriers.execution_subject import (
    ExecutionSubjectDescriptor,
    ExecutionSubjectMember,
)
from lawvm.core.promotion_chain_carriers.hashing import is_content_hash
from lawvm.core.promotion_chain_carriers.transition_account import (
    ResolverBindingAccountRecord,
    capture_resolver_binding_account_record,
)
from lawvm.finland._receipt_path_norm import (
    _strip_wrapper_root,
)
from lawvm.finland.apply_policy import (
    FiOccupancyPolicyEvaluationDisposition,
    evaluate_fi_occupancy_policy,
)
from lawvm.finland.execution_subject_reconcile import (
    ActionReconciliationError,
    FiClaimActionFamily,
    reconcile_action_family,
)
from lawvm.finland.ops import ResolvedOp
from lawvm.finland.statute import ReplayState
from lawvm.substrate.canonical_json import nfc


class FiPreApplyOccupancyAssessmentDisposition(StrEnum):
    """Closed outer sum for one pre-apply prediction."""

    ASSESSED = "assessed"
    NOT_APPLICABLE = "not_applicable"
    UNRESOLVED = "unresolved"


class FiPreApplyOccupancyAssessmentStatus(StrEnum):
    COMPATIBLE = "compatible"
    PREDICTED_INCOMPATIBLE = "predicted_incompatible"


class FiPreApplyOccupancyAssessmentReason(StrEnum):
    TRANSITION_VALIDATED = "fi_typed_occupancy_transition_validated"
    PREDICTED_TRANSITION_INCOMPATIBLE = (
        "fi_typed_occupancy_transition_predicted_incompatible"
    )


class FiPreApplyOccupancyNotApplicableReason(StrEnum):
    RELABEL_OWNED_BY_MIGRATION = "relabel_owned_by_migration"
    TARGET_OUTSIDE_SECTION_SLOT_MODEL = "target_outside_section_slot_model"


class FiPreApplyOccupancyUnresolvedReason(StrEnum):
    ACTION_RECONCILIATION_FAILED = "action_reconciliation_failed"
    RESOLVER_ENVELOPE_MISMATCH = "resolver_envelope_mismatch"
    RESOLVER_NOT_RESOLVED = "resolver_not_resolved"
    RESOLVER_TARGET_DIVERGENT = "resolver_target_divergent"
    OCCUPANCY_CONTRACT_DIVERGENT = "occupancy_contract_divergent"
    NAMED_POLICY_EXCEPTION_UNRESOLVED = "named_policy_exception_unresolved"


FI_PROMOTION_RESOLVER_LEGAL_PATH_EQUIVALENCE_RULE_ID = (
    "fi.promotion.resolver_legal_path_equivalence.v1"
)


_PRE_POLICY_UNRESOLVED_REASONS = frozenset(
    {
        FiPreApplyOccupancyUnresolvedReason.ACTION_RECONCILIATION_FAILED,
        FiPreApplyOccupancyUnresolvedReason.RESOLVER_ENVELOPE_MISMATCH,
        FiPreApplyOccupancyUnresolvedReason.RESOLVER_NOT_RESOLVED,
        FiPreApplyOccupancyUnresolvedReason.RESOLVER_TARGET_DIVERGENT,
    }
)
_NAMED_UNRESOLVED_RULES = frozenset(
    {
        "replace_installs_base_frame_section",
        "section_move_replace_destination_origin_unresolved",
        "temporal_insert_history_unavailable",
    }
)


@dataclass(frozen=True, slots=True)
class FiPromotionPreApplyOccupancyInput:
    """Exact member and detached resolver evidence bound to one apply pass."""

    member: ExecutionSubjectMember
    resolver_record: ResolverBindingAccountRecord
    sequencer: FiPromotionApplySequencer

    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.member) is not ExecutionSubjectMember:
            raise TypeError("member must be exactly ExecutionSubjectMember")
        if type(self.resolver_record) is not ResolverBindingAccountRecord:
            raise TypeError("resolver_record must be exactly ResolverBindingAccountRecord")
        if type(self.sequencer) is not FiPromotionApplySequencer:
            raise TypeError("sequencer must be exactly FiPromotionApplySequencer")


class FiPromotionApplySequencer:
    """Run-local owner of actual FI promotion apply order.

    The sequencer is bound to one live-recomputed execution-subject population.
    Calls mint contiguous ordinals in invocation order and reject duplicate or
    out-of-subject members.  It is process-local evidence, not a public root.
    """

    __slots__ = (
        "execution_subject_root",
        "_active",
        "_expected",
        "_next",
        "_seen",
    )

    authorizes_mutation: ClassVar[bool] = False

    def __init__(self, execution_subject: ExecutionSubjectDescriptor) -> None:
        if type(execution_subject) is not ExecutionSubjectDescriptor:
            raise TypeError("execution_subject must be exactly ExecutionSubjectDescriptor")
        live_root = execution_subject.recompute_root()
        if live_root != execution_subject.execution_subject_root:
            raise ValueError("execution_subject cached root is stale")
        expected = frozenset(member.member_leaf_hash for member in execution_subject.members)
        if len(expected) != len(execution_subject.members):
            raise ValueError("execution_subject contains duplicate member identities")
        self.execution_subject_root = live_root
        self._expected = expected
        self._next = 0
        self._seen: set[str] = set()
        self._active: dict[str, _FiPromotionApplySequenceToken] = {}

    def _claim_at_apply_boundary(
        self, member: ExecutionSubjectMember
    ) -> _FiPromotionApplySequenceToken:
        if type(member) is not ExecutionSubjectMember:
            raise TypeError("member must be exactly ExecutionSubjectMember")
        live_leaf = member.recompute_leaf_hash()
        if live_leaf != member.member_leaf_hash:
            raise ValueError("execution-subject member cached identity is stale")
        if live_leaf not in self._expected:
            raise ValueError("apply member is outside the sequencer execution subject")
        if live_leaf in self._seen:
            raise ValueError("apply member already claimed an invocation ordinal")
        ordinal = self._next
        self._next += 1
        self._seen.add(live_leaf)
        token = _FiPromotionApplySequenceToken(
            execution_subject_root=self.execution_subject_root,
            subject_leaf_hash=live_leaf,
            apply_sequence_ordinal=ordinal,
        )
        self._active[live_leaf] = token
        return token

    def _validate_active_claim(
        self,
        member: ExecutionSubjectMember,
        token: _FiPromotionApplySequenceToken,
    ) -> None:
        """Reject structurally valid but non-minted/forged tokens by identity."""

        if type(member) is not ExecutionSubjectMember:
            raise TypeError("member must be exactly ExecutionSubjectMember")
        if type(token) is not _FiPromotionApplySequenceToken:
            raise TypeError("token must be exactly _FiPromotionApplySequenceToken")
        live_leaf = member.recompute_leaf_hash()
        if self._active.get(live_leaf) is not token:
            raise ValueError("apply sequence token is not the active sequencer claim")

    def _complete_assessment_claim(
        self, token: _FiPromotionApplySequenceToken
    ) -> None:
        active = self._active.get(token.subject_leaf_hash)
        if active is not token:
            raise ValueError("assessment token is not the active sequencer claim")
        del self._active[token.subject_leaf_hash]

    def _rollback_failed_assessment(
        self, token: _FiPromotionApplySequenceToken
    ) -> None:
        """Reclaim only the latest claim when assessment never emitted."""

        if type(token) is not _FiPromotionApplySequenceToken:
            raise TypeError("token must be exactly _FiPromotionApplySequenceToken")
        if (
            token.execution_subject_root != self.execution_subject_root
            or token.apply_sequence_ordinal != self._next - 1
            or token.subject_leaf_hash not in self._seen
            or self._active.get(token.subject_leaf_hash) is not token
        ):
            raise ValueError("only the latest un-emitted assessment claim can roll back")
        self._seen.remove(token.subject_leaf_hash)
        del self._active[token.subject_leaf_hash]
        self._next -= 1


@dataclass(frozen=True, slots=True)
class _FiPromotionApplySequenceToken:
    """Private proof that the FI apply boundary minted this invocation order."""

    execution_subject_root: str
    subject_leaf_hash: str
    apply_sequence_ordinal: int

    def __post_init__(self) -> None:
        if not is_content_hash(self.execution_subject_root):
            raise ValueError("execution_subject_root must be a canonical content hash")
        if not is_content_hash(self.subject_leaf_hash):
            raise ValueError("subject_leaf_hash must be a canonical content hash")
        if (
            type(self.apply_sequence_ordinal) is not int
            or self.apply_sequence_ordinal < 0
        ):
            raise TypeError("apply_sequence_ordinal must be an exact non-negative int")


def _validate_header(
    member_ordinal: object,
    apply_sequence_ordinal: object,
    execution_subject_root: object,
    subject_leaf_hash: object,
    resolver_leaf: object,
) -> None:
    if type(member_ordinal) is not int or member_ordinal < 0:
        raise TypeError("member_ordinal must be an exact non-negative int")
    if type(apply_sequence_ordinal) is not int or apply_sequence_ordinal < 0:
        raise TypeError("apply_sequence_ordinal must be an exact non-negative int")
    for field_name, value in (
        ("execution_subject_root", execution_subject_root),
        ("subject_leaf_hash", subject_leaf_hash),
        ("resolver_binding_account_leaf_hash", resolver_leaf),
    ):
        if type(value) is not str or not is_content_hash(value):
            raise TypeError(f"{field_name} must be an exact canonical content hash")


def _validate_diagnostic(value: object) -> None:
    if (
        type(value) is not str
        or not value
        or value != value.strip()
        or value != nfc(value)
        or len(value) > 400
    ):
        raise ValueError("diagnostic must be non-empty canonical NFC text of at most 400 chars")


def _validate_exact_path(
    path: object,
    field_name: str,
) -> tuple[tuple[str, str], ...]:
    if type(path) is not tuple or not path:
        raise TypeError(f"{field_name} must be an exact non-empty tuple")
    for step in path:
        if (
            type(step) is not tuple
            or len(step) != 2
            or type(step[0]) is not str
            or not step[0]
            or type(step[1]) is not str
        ):
            raise TypeError(
                f"{field_name} steps must be exact (non-empty str, str) pairs"
            )
    return cast("tuple[tuple[str, str], ...]", path)


@dataclass(frozen=True, slots=True)
class FiResolverLegalPathEquivalenceWitness:
    """Owned proof of one FI structural-path/legal-address equivalence."""

    resolver_target_path: tuple[tuple[str, str], ...]
    legal_target_path: tuple[tuple[str, str], ...]
    normalized_resolver_path: tuple[tuple[str, str], ...] = field(init=False)
    normalized_legal_path: tuple[tuple[str, str], ...] = field(init=False)
    normalization_applied: bool = field(init=False)
    rule_id: str = field(
        init=False,
        default=FI_PROMOTION_RESOLVER_LEGAL_PATH_EQUIVALENCE_RULE_ID,
    )

    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if (
            type(self.rule_id) is not str
            or self.rule_id
            != FI_PROMOTION_RESOLVER_LEGAL_PATH_EQUIVALENCE_RULE_ID
        ):
            raise ValueError("resolver/legal path witness has an unknown rule id")
        resolver_path = _validate_exact_path(
            self.resolver_target_path,
            "resolver_target_path",
        )
        legal_path = _validate_exact_path(
            self.legal_target_path,
            "legal_target_path",
        )
        normalized_resolver = _strip_wrapper_root(resolver_path)
        normalized_legal = _strip_wrapper_root(legal_path)
        if normalized_resolver != normalized_legal:
            raise ValueError(
                "resolver and legal paths are not equivalent under the named FI rule"
            )
        object.__setattr__(
            self,
            "normalized_resolver_path",
            normalized_resolver,
        )
        object.__setattr__(
            self,
            "normalized_legal_path",
            normalized_legal,
        )
        object.__setattr__(
            self,
            "normalization_applied",
            (
                resolver_path != normalized_resolver
                or legal_path != normalized_legal
            ),
        )


@dataclass(frozen=True, slots=True)
class FiPreApplyOccupancyAssessed:
    member_ordinal: int
    apply_sequence_ordinal: int
    execution_subject_root: str
    subject_leaf_hash: str
    resolver_binding_account_leaf_hash: str
    action_family: FiClaimActionFamily
    target_path: tuple[tuple[str, str], ...]
    target_equivalence: FiResolverLegalPathEquivalenceWitness
    observed_before: OccupancyClass
    intended_action: OccupancyAction
    predicted_transition: OccupancyTransition | None
    assessment_status: FiPreApplyOccupancyAssessmentStatus
    reason: FiPreApplyOccupancyAssessmentReason
    diagnostic: str

    disposition: ClassVar[FiPreApplyOccupancyAssessmentDisposition] = (
        FiPreApplyOccupancyAssessmentDisposition.ASSESSED
    )
    phase: ClassVar[str] = "pre_apply_prediction"
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _validate_header(
            self.member_ordinal,
            self.apply_sequence_ordinal,
            self.execution_subject_root,
            self.subject_leaf_hash,
            self.resolver_binding_account_leaf_hash,
        )
        if type(self.action_family) is not FiClaimActionFamily:
            raise TypeError("action_family must be exactly FiClaimActionFamily")
        _validate_exact_path(self.target_path, "target_path")
        if type(self.target_equivalence) is not FiResolverLegalPathEquivalenceWitness:
            raise TypeError(
                "target_equivalence must be exactly "
                "FiResolverLegalPathEquivalenceWitness"
            )
        if self.target_path != self.target_equivalence.resolver_target_path:
            raise ValueError(
                "target_path must equal the witnessed resolver target path"
            )
        if type(self.observed_before) is not OccupancyClass:
            raise TypeError("observed_before must be exactly OccupancyClass")
        if type(self.intended_action) is not OccupancyAction:
            raise TypeError("intended_action must be exactly OccupancyAction")
        if type(self.assessment_status) is not FiPreApplyOccupancyAssessmentStatus:
            raise TypeError(
                "assessment_status must be exactly FiPreApplyOccupancyAssessmentStatus"
            )
        if type(self.reason) is not FiPreApplyOccupancyAssessmentReason:
            raise TypeError("reason must be exactly FiPreApplyOccupancyAssessmentReason")
        _validate_diagnostic(self.diagnostic)
        transition = self.predicted_transition
        if self.assessment_status is FiPreApplyOccupancyAssessmentStatus.COMPATIBLE:
            if type(transition) is not OccupancyTransition:
                raise ValueError("a clean check requires exactly OccupancyTransition")
            if self.reason is not FiPreApplyOccupancyAssessmentReason.TRANSITION_VALIDATED:
                raise ValueError("a clean check requires the validated reason")
            if (
                transition.from_state is not self.observed_before
                or transition.action is not self.intended_action
            ):
                raise ValueError("validated transition disagrees with the check inputs")
            if (
                transition.to_state
                is not validate_transition(self.intended_action, self.observed_before)
            ):
                raise ValueError("validated transition result disagrees with the typed table")
        else:
            if (
                transition is not None
                or self.reason
                is not FiPreApplyOccupancyAssessmentReason.PREDICTED_TRANSITION_INCOMPATIBLE
            ):
                raise ValueError(
                    "an incompatible assessment must have no prediction and its typed reason"
                )
            try:
                validate_transition(self.intended_action, self.observed_before)
            except InvalidOccupancyTransition:
                pass
            else:
                raise ValueError(
                    "an incompatible assessment requires an actually invalid typed transition"
                )
        expected_action = _FAMILY_TO_ACTION.get(self.action_family)
        if expected_action is not self.intended_action:
            raise ValueError("action_family disagrees with intended_action")


@dataclass(frozen=True, slots=True)
class FiPreApplyOccupancyNotApplicable:
    member_ordinal: int
    apply_sequence_ordinal: int
    execution_subject_root: str
    subject_leaf_hash: str
    resolver_binding_account_leaf_hash: str
    action_family: FiClaimActionFamily
    reason: FiPreApplyOccupancyNotApplicableReason
    target_equivalence: FiResolverLegalPathEquivalenceWitness | None = None

    disposition: ClassVar[FiPreApplyOccupancyAssessmentDisposition] = (
        FiPreApplyOccupancyAssessmentDisposition.NOT_APPLICABLE
    )
    phase: ClassVar[str] = "pre_apply_prediction"
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _validate_header(
            self.member_ordinal,
            self.apply_sequence_ordinal,
            self.execution_subject_root,
            self.subject_leaf_hash,
            self.resolver_binding_account_leaf_hash,
        )
        if type(self.action_family) is not FiClaimActionFamily:
            raise TypeError("action_family must be exactly FiClaimActionFamily")
        if type(self.reason) is not FiPreApplyOccupancyNotApplicableReason:
            raise TypeError(
                "reason must be exactly FiPreApplyOccupancyNotApplicableReason"
            )
        if (
            self.reason
            is FiPreApplyOccupancyNotApplicableReason.RELABEL_OWNED_BY_MIGRATION
            and (
                self.action_family is not FiClaimActionFamily.RELABEL
                or self.target_equivalence is not None
            )
        ):
            raise ValueError(
                "the relabel not-applicable reason requires fi.relabel "
                "and no resolver-path witness"
            )
        if (
            self.reason
            is FiPreApplyOccupancyNotApplicableReason.TARGET_OUTSIDE_SECTION_SLOT_MODEL
            and (
                self.action_family is FiClaimActionFamily.RELABEL
                or type(self.target_equivalence)
                is not FiResolverLegalPathEquivalenceWitness
            )
        ):
            raise ValueError(
                "a non-section-slot result requires a non-relabel family "
                "and an exact resolver-path witness"
            )


@dataclass(frozen=True, slots=True)
class FiPreApplyOccupancyUnresolved:
    member_ordinal: int
    apply_sequence_ordinal: int
    execution_subject_root: str
    subject_leaf_hash: str
    resolver_binding_account_leaf_hash: str
    reason: FiPreApplyOccupancyUnresolvedReason
    diagnostic: str
    policy_rule_id: str
    observed: OccupancyClass | None
    evaluated_path: tuple[tuple[str, str], ...] | None
    incoming_effective: str = ""
    incoming_expires: str = ""

    disposition: ClassVar[FiPreApplyOccupancyAssessmentDisposition] = (
        FiPreApplyOccupancyAssessmentDisposition.UNRESOLVED
    )
    phase: ClassVar[str] = "pre_apply_prediction"
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _validate_header(
            self.member_ordinal,
            self.apply_sequence_ordinal,
            self.execution_subject_root,
            self.subject_leaf_hash,
            self.resolver_binding_account_leaf_hash,
        )
        if type(self.reason) is not FiPreApplyOccupancyUnresolvedReason:
            raise TypeError("reason must be exactly FiPreApplyOccupancyUnresolvedReason")
        _validate_diagnostic(self.diagnostic)
        if (
            type(self.policy_rule_id) is not str
            or not self.policy_rule_id
            or self.policy_rule_id != self.policy_rule_id.strip()
            or self.policy_rule_id != nfc(self.policy_rule_id)
        ):
            raise ValueError("policy_rule_id must be non-empty canonical NFC text")
        if self.observed is not None and type(self.observed) is not OccupancyClass:
            raise TypeError("observed must be exactly OccupancyClass or None")
        if self.evaluated_path is not None:
            if type(self.evaluated_path) is not tuple or not self.evaluated_path:
                raise TypeError("evaluated_path must be an exact non-empty tuple or None")
            for step in self.evaluated_path:
                if (
                    type(step) is not tuple
                    or len(step) != 2
                    or type(step[0]) is not str
                    or not step[0]
                    or type(step[1]) is not str
                ):
                    raise TypeError(
                        "evaluated_path steps must be exact (non-empty str, str) pairs"
                    )
        for field_name, value in (
            ("incoming_effective", self.incoming_effective),
            ("incoming_expires", self.incoming_expires),
        ):
            if type(value) is not str or value != value.strip() or value != nfc(value):
                raise ValueError(f"{field_name} must be canonical NFC text")
        if bool(self.incoming_effective) != bool(self.incoming_expires):
            raise ValueError("incoming temporal evidence must be complete or absent")
        has_policy_evidence = self.observed is not None or self.evaluated_path is not None
        if self.reason in _PRE_POLICY_UNRESOLVED_REASONS:
            if (
                self.policy_rule_id != "not_evaluated"
                or has_policy_evidence
                or self.incoming_effective
            ):
                raise ValueError(
                    "pre-policy unresolved evidence must remain explicitly not evaluated"
                )
            return
        if self.reason is FiPreApplyOccupancyUnresolvedReason.OCCUPANCY_CONTRACT_DIVERGENT:
            if (
                self.policy_rule_id != "ordinary_typed_occupancy_contract"
                or self.observed is None
                or self.evaluated_path is None
                or self.incoming_effective
            ):
                raise ValueError(
                    "contract-divergent evidence requires the ordinary evaluated policy"
                )
            return
        if (
            self.reason
            is not FiPreApplyOccupancyUnresolvedReason.NAMED_POLICY_EXCEPTION_UNRESOLVED
            or self.policy_rule_id not in _NAMED_UNRESOLVED_RULES
        ):
            raise ValueError("named-policy unresolved evidence has an incoherent rule")
        if self.policy_rule_id == "replace_installs_base_frame_section":
            if (
                self.observed is not OccupancyClass.ABSENT
                or self.evaluated_path is None
                or self.incoming_effective
            ):
                raise ValueError("base-frame unresolved evidence requires an absent slot and path")
            return
        if self.policy_rule_id == "section_move_replace_destination_origin_unresolved":
            if (
                self.observed is not OccupancyClass.ABSENT
                or self.evaluated_path is None
                or self.incoming_effective
            ):
                raise ValueError("move-origin unresolved evidence requires an absent slot and path")
            return
        if (
            self.observed is not OccupancyClass.SUBSTANTIVE
            or self.evaluated_path is None
            or not self.incoming_effective
        ):
            raise ValueError(
                "temporal-history assessment requires substantive occupancy, path, and window"
            )
        effective = _require_canonical_iso_date(
            self.incoming_effective, "incoming_effective"
        )
        expires = _require_canonical_iso_date(self.incoming_expires, "incoming_expires")
        if effective >= expires:
            raise ValueError("incoming window requires effective < expires")


FiPreApplyOccupancyAssessment: TypeAlias = (
    FiPreApplyOccupancyAssessed
    | FiPreApplyOccupancyNotApplicable
    | FiPreApplyOccupancyUnresolved
)

_FAMILY_TO_ACTION: dict[FiClaimActionFamily, OccupancyAction] = {
    FiClaimActionFamily.REPLACE: OccupancyAction.REPLACE,
    FiClaimActionFamily.INSERT: OccupancyAction.INSERT,
    FiClaimActionFamily.REPEAL: OccupancyAction.REPEAL,
}


def _bounded_diagnostic(error: Exception) -> str:
    text = nfc(str(error).strip())
    return text[:400] if text else type(error).__name__


def _require_canonical_iso_date(value: str, field_name: str) -> date:
    try:
        parsed = date.fromisoformat(value)
    except ValueError as error:
        raise ValueError(f"{field_name} requires a canonical ISO date") from error
    if parsed.isoformat() != value:
        raise ValueError(f"{field_name} requires a canonical ISO date")
    return parsed


def _unresolved(
    promotion_input: FiPromotionPreApplyOccupancyInput,
    *,
    resolver_leaf: str,
    apply_sequence_ordinal: int,
    execution_subject_root: str,
    reason: FiPreApplyOccupancyUnresolvedReason,
    diagnostic: str,
    policy_rule_id: str = "not_evaluated",
    observed: OccupancyClass | None = None,
    evaluated_path: tuple[tuple[str, str], ...] | None = None,
    incoming_effective: str = "",
    incoming_expires: str = "",
) -> FiPreApplyOccupancyUnresolved:
    member = promotion_input.member
    return FiPreApplyOccupancyUnresolved(
        member_ordinal=member.member_ordinal,
        apply_sequence_ordinal=apply_sequence_ordinal,
        execution_subject_root=execution_subject_root,
        subject_leaf_hash=member.member_leaf_hash,
        resolver_binding_account_leaf_hash=resolver_leaf,
        reason=reason,
        diagnostic=diagnostic[:400],
        policy_rule_id=policy_rule_id,
        observed=observed,
        evaluated_path=evaluated_path,
        incoming_effective=incoming_effective,
        incoming_expires=incoming_expires,
    )


def _resolver_legal_path_equivalence(
    resolver_path: tuple[tuple[str, str], ...],
    legal_path: tuple[tuple[str, str], ...],
) -> FiResolverLegalPathEquivalenceWitness | None:
    if _strip_wrapper_root(resolver_path) != _strip_wrapper_root(legal_path):
        return None
    return FiResolverLegalPathEquivalenceWitness(
        resolver_target_path=resolver_path,
        legal_target_path=legal_path,
    )


def assess_fi_promotion_preapply_occupancy(
    state: ReplayState,
    rop: ResolvedOp,
    promotion_input: FiPromotionPreApplyOccupancyInput,
    *,
    _sequence_token: _FiPromotionApplySequenceToken,
) -> FiPreApplyOccupancyAssessment:
    """Return one pre-apply assessment on normal return for one admitted call.

    The function observes the actual pre-op state.  It never mutates state,
    authorizes replay, or asserts that the subsequent apply used the supplied
    resolver binding.
    """

    if type(state) is not ReplayState:
        raise TypeError("state must be exactly ReplayState")
    if type(rop) is not ResolvedOp:
        raise TypeError("rop must be exactly ResolvedOp")
    if type(promotion_input) is not FiPromotionPreApplyOccupancyInput:
        raise TypeError(
            "promotion_input must be exactly FiPromotionPreApplyOccupancyInput"
        )

    member = promotion_input.member
    if member.recompute_leaf_hash() != member.member_leaf_hash:
        raise ValueError("execution-subject member cached identity is stale")
    promotion_input.sequencer._validate_active_claim(member, _sequence_token)
    if (
        _sequence_token.execution_subject_root
        != promotion_input.sequencer.execution_subject_root
        or _sequence_token.subject_leaf_hash != member.member_leaf_hash
    ):
        raise ValueError("apply sequence token is outside this member-bound run")
    apply_sequence_ordinal = _sequence_token.apply_sequence_ordinal
    execution_subject_root = _sequence_token.execution_subject_root
    resolver = capture_resolver_binding_account_record(promotion_input.resolver_record)
    resolver_leaf = resolver.resolver_binding_account_leaf_hash
    if (
        resolver.member_ordinal != member.member_ordinal
        or resolver.subject_leaf_hash != member.member_leaf_hash
        or resolver.binding.binding_id != member.resolver_binding_id
    ):
        return _unresolved(
            promotion_input,
            resolver_leaf=resolver_leaf,
            apply_sequence_ordinal=apply_sequence_ordinal,
            execution_subject_root=execution_subject_root,
            reason=FiPreApplyOccupancyUnresolvedReason.RESOLVER_ENVELOPE_MISMATCH,
            diagnostic="resolver envelope does not bind the supplied execution member",
        )

    try:
        action_family = reconcile_action_family(
            rop,
            presented_projection=member.closed_executable_operation,
            presented_action_family=member.candidate_claim.action_family,
        )
    except ActionReconciliationError as error:
        return _unresolved(
            promotion_input,
            resolver_leaf=resolver_leaf,
            apply_sequence_ordinal=apply_sequence_ordinal,
            execution_subject_root=execution_subject_root,
            reason=FiPreApplyOccupancyUnresolvedReason.ACTION_RECONCILIATION_FAILED,
            diagnostic=_bounded_diagnostic(error),
        )

    if action_family is FiClaimActionFamily.RELABEL:
        return FiPreApplyOccupancyNotApplicable(
            member_ordinal=member.member_ordinal,
            apply_sequence_ordinal=apply_sequence_ordinal,
            execution_subject_root=execution_subject_root,
            subject_leaf_hash=member.member_leaf_hash,
            resolver_binding_account_leaf_hash=resolver_leaf,
            action_family=action_family,
            reason=FiPreApplyOccupancyNotApplicableReason.RELABEL_OWNED_BY_MIGRATION,
        )

    binding = resolver.binding
    if binding.binding_status != "resolved" or binding.target_path is None:
        return _unresolved(
            promotion_input,
            resolver_leaf=resolver_leaf,
            apply_sequence_ordinal=apply_sequence_ordinal,
            execution_subject_root=execution_subject_root,
            reason=FiPreApplyOccupancyUnresolvedReason.RESOLVER_NOT_RESOLVED,
            diagnostic="resolver binding has no resolved target path",
        )
    target_path = binding.target_path
    resolved_address = rop.resolved_target_address
    target_equivalence = (
        _resolver_legal_path_equivalence(
            target_path,
            tuple(resolved_address.path),
        )
        if resolved_address is not None
        else None
    )
    if target_equivalence is None:
        return _unresolved(
            promotion_input,
            resolver_leaf=resolver_leaf,
            apply_sequence_ordinal=apply_sequence_ordinal,
            execution_subject_root=execution_subject_root,
            reason=FiPreApplyOccupancyUnresolvedReason.RESOLVER_TARGET_DIVERGENT,
            diagnostic=(
                "resolver target path differs from the freshly reconciled "
                "operation target under "
                f"{FI_PROMOTION_RESOLVER_LEGAL_PATH_EQUIVALENCE_RULE_ID}"
            ),
        )
    if not rop.targets_whole_unit("section"):
        return FiPreApplyOccupancyNotApplicable(
            member_ordinal=member.member_ordinal,
            apply_sequence_ordinal=apply_sequence_ordinal,
            execution_subject_root=execution_subject_root,
            subject_leaf_hash=member.member_leaf_hash,
            resolver_binding_account_leaf_hash=resolver_leaf,
            action_family=action_family,
            reason=FiPreApplyOccupancyNotApplicableReason.TARGET_OUTSIDE_SECTION_SLOT_MODEL,
            target_equivalence=target_equivalence,
        )

    intent = rop.intent
    if intent is None:  # Defensive: reconciliation above rejects this typed absence.
        return _unresolved(
            promotion_input,
            resolver_leaf=resolver_leaf,
            apply_sequence_ordinal=apply_sequence_ordinal,
            execution_subject_root=execution_subject_root,
            reason=FiPreApplyOccupancyUnresolvedReason.ACTION_RECONCILIATION_FAILED,
            diagnostic="freshly reconciled operation unexpectedly has no typed intent",
        )
    evaluation = evaluate_fi_occupancy_policy(
        state,
        rop,
        intent,
        target_path,
        replay_history_ops=None,
        require_exception_closure=True,
    )
    if evaluation.disposition is FiOccupancyPolicyEvaluationDisposition.NOT_APPLICABLE:
        return FiPreApplyOccupancyNotApplicable(
            member_ordinal=member.member_ordinal,
            apply_sequence_ordinal=apply_sequence_ordinal,
            execution_subject_root=execution_subject_root,
            subject_leaf_hash=member.member_leaf_hash,
            resolver_binding_account_leaf_hash=resolver_leaf,
            action_family=action_family,
            reason=FiPreApplyOccupancyNotApplicableReason.TARGET_OUTSIDE_SECTION_SLOT_MODEL,
            target_equivalence=target_equivalence,
        )
    if evaluation.disposition in {
        FiOccupancyPolicyEvaluationDisposition.NAMED_EXCEPTION,
        FiOccupancyPolicyEvaluationDisposition.UNRESOLVED,
    }:
        return _unresolved(
            promotion_input,
            resolver_leaf=resolver_leaf,
            apply_sequence_ordinal=apply_sequence_ordinal,
            execution_subject_root=execution_subject_root,
            reason=FiPreApplyOccupancyUnresolvedReason.NAMED_POLICY_EXCEPTION_UNRESOLVED,
            diagnostic=f"FI occupancy policy rule remains unproved: {evaluation.rule_id}",
            policy_rule_id=evaluation.rule_id,
            observed=evaluation.observed,
            evaluated_path=evaluation.evaluated_path,
            incoming_effective=evaluation.incoming_effective,
            incoming_expires=evaluation.incoming_expires,
        )
    observed = evaluation.observed
    if observed is None:
        return _unresolved(
            promotion_input,
            resolver_leaf=resolver_leaf,
            apply_sequence_ordinal=apply_sequence_ordinal,
            execution_subject_root=execution_subject_root,
            reason=FiPreApplyOccupancyUnresolvedReason.NAMED_POLICY_EXCEPTION_UNRESOLVED,
            diagnostic="FI occupancy policy owner returned no observed slot state",
            policy_rule_id=evaluation.rule_id,
            observed=evaluation.observed,
            evaluated_path=evaluation.evaluated_path,
        )
    action = _FAMILY_TO_ACTION[action_family]
    contract = intent.contract
    try:
        resulting = validate_transition(action, observed)
    except InvalidOccupancyTransition as error:
        return FiPreApplyOccupancyAssessed(
            member_ordinal=member.member_ordinal,
            apply_sequence_ordinal=apply_sequence_ordinal,
            execution_subject_root=execution_subject_root,
            subject_leaf_hash=member.member_leaf_hash,
            resolver_binding_account_leaf_hash=resolver_leaf,
            action_family=action_family,
            target_path=target_path,
            target_equivalence=target_equivalence,
            observed_before=observed,
            intended_action=action,
            predicted_transition=None,
            assessment_status=(
                FiPreApplyOccupancyAssessmentStatus.PREDICTED_INCOMPATIBLE
            ),
            reason=(
                FiPreApplyOccupancyAssessmentReason.PREDICTED_TRANSITION_INCOMPATIBLE
            ),
            diagnostic=_bounded_diagnostic(error),
        )
    if observed not in contract.occupancy.allowed_from or resulting is not contract.occupancy.result:
        return _unresolved(
            promotion_input,
            resolver_leaf=resolver_leaf,
            apply_sequence_ordinal=apply_sequence_ordinal,
            execution_subject_root=execution_subject_root,
            reason=FiPreApplyOccupancyUnresolvedReason.OCCUPANCY_CONTRACT_DIVERGENT,
            diagnostic=(
                "typed intent occupancy contract disagrees with the observed transition table"
            ),
            policy_rule_id=evaluation.rule_id,
            observed=evaluation.observed,
            evaluated_path=evaluation.evaluated_path,
        )
    return FiPreApplyOccupancyAssessed(
        member_ordinal=member.member_ordinal,
        apply_sequence_ordinal=apply_sequence_ordinal,
        execution_subject_root=execution_subject_root,
        subject_leaf_hash=member.member_leaf_hash,
        resolver_binding_account_leaf_hash=resolver_leaf,
        action_family=action_family,
        target_path=target_path,
        target_equivalence=target_equivalence,
        observed_before=observed,
        intended_action=action,
        predicted_transition=OccupancyTransition(
            from_state=observed,
            to_state=resulting,
            action=action,
        ),
        assessment_status=FiPreApplyOccupancyAssessmentStatus.COMPATIBLE,
        reason=FiPreApplyOccupancyAssessmentReason.TRANSITION_VALIDATED,
        diagnostic="typed occupancy table and intent contract agree",
    )


def assess_fi_promotion_preapply_occupancy_at_apply_boundary(
    state: ReplayState,
    rop: ResolvedOp,
    promotion_input: FiPromotionPreApplyOccupancyInput,
) -> FiPreApplyOccupancyAssessment:
    """Mint, consume, and close one run-local assessment ordinal.

    This is the production owner of the sequencer lifecycle.  The lower-level
    assessor remains token-gated so a caller cannot choose an ordinal, while
    this boundary restores the ordinal only when assessment emitted no typed
    result.  A completed assessment remains consumed even if the later write
    fails.
    """

    if type(promotion_input) is not FiPromotionPreApplyOccupancyInput:
        raise TypeError(
            "promotion_input must be exactly FiPromotionPreApplyOccupancyInput"
        )
    token = promotion_input.sequencer._claim_at_apply_boundary(
        promotion_input.member
    )
    try:
        assessment = assess_fi_promotion_preapply_occupancy(
            state,
            rop,
            promotion_input,
            _sequence_token=token,
        )
    except Exception:
        promotion_input.sequencer._rollback_failed_assessment(token)
        raise
    promotion_input.sequencer._complete_assessment_claim(token)
    return assessment


__all__ = [
    "FI_PROMOTION_RESOLVER_LEGAL_PATH_EQUIVALENCE_RULE_ID",
    "FiPreApplyOccupancyAssessment",
    "FiPreApplyOccupancyAssessmentDisposition",
    "FiPreApplyOccupancyAssessmentReason",
    "FiPreApplyOccupancyAssessmentStatus",
    "FiPreApplyOccupancyAssessed",
    "FiPreApplyOccupancyNotApplicable",
    "FiPreApplyOccupancyNotApplicableReason",
    "FiPreApplyOccupancyUnresolved",
    "FiPreApplyOccupancyUnresolvedReason",
    "FiPromotionPreApplyOccupancyInput",
    "FiPromotionApplySequencer",
    "FiResolverLegalPathEquivalenceWitness",
    "assess_fi_promotion_preapply_occupancy",
    "assess_fi_promotion_preapply_occupancy_at_apply_boundary",
]
