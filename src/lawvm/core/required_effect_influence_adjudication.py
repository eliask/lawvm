"""Source-bound adjudication discharge for unresolved required-effect influences.

This receiver is deliberately narrow.  It checks one manual claim and one
phase-local replay gate against one exact unresolved influence, then returns a
typed discharge that the selected-state owner may consume.  It does not erase
the influence account, lower a claim into an operation, or create a second
history compiler.
"""

from dataclasses import dataclass, field
from enum import StrEnum
from collections.abc import Mapping

from lawvm.core.certificate_hashing import leaf_hash
from lawvm.core.execution_authorization import AssessmentVerdict
from lawvm.core.evidence_kernel import AuthorizationResult
from lawvm.core.frontier_work_item import FrontierWorkItem
from lawvm.core.manual_claims.native import manual_claim_lifecycle_status
from lawvm.core.phase_replay_gate import PhaseLocalReplayGate
from lawvm.core.provenance_graph import (
    ArtifactRef,
    ProvenanceAssertion,
    ProvenanceAttestation,
)
from lawvm.core.timeline_results import (
    ExactInfluenceScope,
    TimelineRequiredEffectInfluence,
    UnknownInfluenceScope,
)
from lawvm.substrate.canonical_json import JsonValue

REQUIRED_EFFECT_INFLUENCE_DISCHARGE_CLAIM_KIND = (
    "fi.v1.FAILED_OPERATION_RESOLUTION"
)
REQUIRED_EFFECT_INFLUENCE_DISCHARGE_OWNER_PHASE = "selected_legal_state"
REQUIRED_EFFECT_INFLUENCE_DISCHARGE_RULE_ID = (
    "fi.selected_cut.required_effect_influence_discharge.v1"
)
REQUIRED_EFFECT_INFLUENCE_FRONTIER_FAMILY = "fi_required_effect_influence"
REQUIRED_EFFECT_INFLUENCE_FRONTIER_SAFE_DEFAULT = (
    "withhold_selected_state_until_source_bound_adjudication_is_authorized"
)
REQUIRED_EFFECT_INFLUENCE_FRONTIER_FORBIDDEN_SHORTCUT = (
    "influence_adjudication_as_replay_authorization"
)
_DISCHARGE_DOMAIN = "required-effect-influence-discharge-v1"
_SOURCE_DOMAIN = "required-effect-influence-adjudication-source-v1"
_DISCHARGING_RESOLUTIONS = frozenset(
    {
        "influence_inapplicable",
        "effect_not_required",
    }
)


class InfluenceDischargeRefusalCode(StrEnum):
    """Closed reasons one adjudication cannot discharge the named influence."""

    CLAIM_KIND = "claim_kind_mismatch"
    CLAIM_LAYER = "claim_layer_mismatch"
    SUBJECT = "subject_mismatch"
    INFLUENCE = "influence_mismatch"
    ACCOUNT = "influence_account_mismatch"
    HISTORY = "history_input_mismatch"
    REASON = "failure_reason_mismatch"
    SCOPE = "scope_mismatch"
    RESOLUTION = "resolution_not_discharging"
    LIFECYCLE = "lifecycle_not_accepted"
    POLICY = "policy_not_authorized"
    GATE = "phase_gate_not_authorized"
    FRONTIER = "frontier_work_item_mismatch"
    MALFORMED_CLAIM = "malformed_claim"
    SOURCE = "source_binding_missing"
    CONFLICT = "conflicting_discharges"


class _ClaimFieldError(ValueError):
    """A claim mapping omits or mistypes a required field."""


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class RequiredEffectInfluenceDischargeRefusal:
    """One named reason the adjudication did not discharge its influence."""

    influence_root: str | None
    claim_id: str
    code: InfluenceDischargeRefusalCode
    detail: str

    def __post_init__(self) -> None:
        if type(self.code) is not InfluenceDischargeRefusalCode:
            raise TypeError("discharge refusal code must be exact")
        if self.influence_root is not None:
            _require_text(self.influence_root, "influence_root")
        _require_text(self.claim_id, "claim_id")
        if (
            self.influence_root is None
            and self.code is not InfluenceDischargeRefusalCode.MALFORMED_CLAIM
        ):
            raise ValueError(
                "an unnameable influence may only have a malformed-claim refusal"
            )
        _require_text(self.detail, "detail")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class RequiredEffectInfluenceDischarge:
    """One verified adjudication that removes an influence from a query.

    The discharge binds the exact influence, the complete influence account,
    the history input, the claim, the evidence-policy result, the phase-local
    gate, and the source subject.  It carries no legal value and no mutation
    authority.
    """

    influence_root: str
    influence_account_root: str
    history_input_root: str
    claim_id: str
    claim_kind: str
    frontier_ref: str
    gate_id: str
    authorization_evidence_hash: str
    source_subject_root: str
    resolution: str
    discharge_root: str = field(init=False)

    def __post_init__(self) -> None:
        for name, value in (
            ("influence_root", self.influence_root),
            ("influence_account_root", self.influence_account_root),
            ("history_input_root", self.history_input_root),
            ("claim_id", self.claim_id),
            ("claim_kind", self.claim_kind),
            ("frontier_ref", self.frontier_ref),
            ("gate_id", self.gate_id),
            ("authorization_evidence_hash", self.authorization_evidence_hash),
            ("source_subject_root", self.source_subject_root),
            ("resolution", self.resolution),
        ):
            _require_text(value, name)
        if self.resolution not in _DISCHARGING_RESOLUTIONS:
            raise ValueError("discharge resolution is outside the closed set")
        object.__setattr__(
            self,
            "discharge_root",
            leaf_hash(
                _DISCHARGE_DOMAIN,
                {
                    "influence_root": self.influence_root,
                    "influence_account_root": self.influence_account_root,
                    "history_input_root": self.history_input_root,
                    "claim_id": self.claim_id,
                    "claim_kind": self.claim_kind,
                    "frontier_ref": self.frontier_ref,
                    "gate_id": self.gate_id,
                    "authorization_evidence_hash": (
                        self.authorization_evidence_hash
                    ),
                    "source_subject_root": self.source_subject_root,
                    "resolution": self.resolution,
                    "rule_id": REQUIRED_EFFECT_INFLUENCE_DISCHARGE_RULE_ID,
                },
            ),
        )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class RequiredEffectInfluenceAdjudication:
    """The exact claim, lifecycle, authorization and gate offered at the cut."""

    assertion: ProvenanceAssertion
    attestations: tuple[ProvenanceAttestation, ...]
    authorization_result: AuthorizationResult
    phase_gate: PhaseLocalReplayGate
    frontier_work_item: FrontierWorkItem
    influence_account_root: str
    history_input_root: str

    def __post_init__(self) -> None:
        if type(self.assertion) is not ProvenanceAssertion:
            raise TypeError("influence adjudication requires an exact assertion")
        if type(self.attestations) is not tuple or any(
            type(attestation) is not ProvenanceAttestation
            for attestation in self.attestations
        ):
            raise TypeError(
                "influence adjudication requires exact attestation objects"
            )
        if type(self.authorization_result) is not AuthorizationResult:
            raise TypeError(
                "influence adjudication requires an exact AuthorizationResult"
            )
        if type(self.phase_gate) is not PhaseLocalReplayGate:
            raise TypeError("influence adjudication requires an exact phase gate")
        if type(self.frontier_work_item) is not FrontierWorkItem:
            raise TypeError(
                "influence adjudication requires the exact frontier work item"
            )
        _require_text(self.influence_account_root, "influence_account_root")
        _require_text(self.history_input_root, "history_input_root")


def verify_required_effect_influence_discharge(
    *,
    influence: TimelineRequiredEffectInfluence,
    adjudication: RequiredEffectInfluenceAdjudication,
    expected_influence_account_root: str,
    expected_history_input_root: str,
) -> (
    RequiredEffectInfluenceDischarge
    | RequiredEffectInfluenceDischargeRefusal
):
    """Check one offer against one influence and the actual request roots.

    The expected roots are supplied by the selected-state owner, not read
    back from the offered adjudication.  This keeps a coherent foreign
    account/history context from becoming its own authority.
    """

    if type(influence) is not TimelineRequiredEffectInfluence:
        raise TypeError("discharge requires an exact influence")
    if type(adjudication) is not RequiredEffectInfluenceAdjudication:
        raise TypeError("discharge requires an exact adjudication")
    _require_text(
        expected_influence_account_root,
        "expected_influence_account_root",
    )
    _require_text(expected_history_input_root, "expected_history_input_root")
    try:
        return _verify_required_effect_influence_discharge(
            influence=influence,
            adjudication=adjudication,
            expected_influence_account_root=expected_influence_account_root,
            expected_history_input_root=expected_history_input_root,
        )
    except _ClaimFieldError as exc:
        return RequiredEffectInfluenceDischargeRefusal(
            influence_root=influence.influence_root,
            claim_id=adjudication.assertion.assertion_id,
            code=InfluenceDischargeRefusalCode.MALFORMED_CLAIM,
            detail=str(exc),
        )


def _verify_required_effect_influence_discharge(
    *,
    influence: TimelineRequiredEffectInfluence,
    adjudication: RequiredEffectInfluenceAdjudication,
    expected_influence_account_root: str,
    expected_history_input_root: str,
) -> (
    RequiredEffectInfluenceDischarge
    | RequiredEffectInfluenceDischargeRefusal
):
    """Implementation of the public discharge check."""

    assertion = adjudication.assertion

    def refuse(
        code: InfluenceDischargeRefusalCode,
        detail: str,
    ) -> RequiredEffectInfluenceDischargeRefusal:
        return RequiredEffectInfluenceDischargeRefusal(
            influence_root=influence.influence_root,
            claim_id=assertion.assertion_id,
            code=code,
            detail=detail,
        )

    if assertion.kind != REQUIRED_EFFECT_INFLUENCE_DISCHARGE_CLAIM_KIND:
        return refuse(
            InfluenceDischargeRefusalCode.CLAIM_KIND,
            f"claim kind {assertion.kind!r} is not the influence-resolution kind",
        )
    if assertion.layer != "adjudication":
        return refuse(
            InfluenceDischargeRefusalCode.CLAIM_LAYER,
            f"claim layer {assertion.layer!r} is not adjudication",
        )
    if _text(assertion.scope, "statute_id") != influence.affected_work_id:
        return refuse(
            InfluenceDischargeRefusalCode.SUBJECT,
            "claim statute scope does not name the influence's affected work",
        )
    if _text(assertion.target, "influence_root") != influence.influence_root:
        return refuse(
            InfluenceDischargeRefusalCode.INFLUENCE,
            "claim does not name the exact influence root",
        )
    if (
        adjudication.influence_account_root
        != expected_influence_account_root
    ):
        return refuse(
            InfluenceDischargeRefusalCode.ACCOUNT,
            "offered adjudication names a different influence account",
        )
    if (
        _text(assertion.target, "influence_account_root")
        != expected_influence_account_root
    ):
        return refuse(
            InfluenceDischargeRefusalCode.ACCOUNT,
            "claim does not name the requested influence account",
        )
    if adjudication.history_input_root != expected_history_input_root:
        return refuse(
            InfluenceDischargeRefusalCode.HISTORY,
            "offered adjudication names a different history input",
        )
    if _text(assertion.target, "history_input_root") != expected_history_input_root:
        return refuse(
            InfluenceDischargeRefusalCode.HISTORY,
            "claim does not name the requested history input",
        )
    dependency_refs = {
        (ref.artifact_type, ref.artifact_id)
        for ref in assertion.dependency_refs
    }
    if ("influence", influence.influence_root) not in dependency_refs:
        return refuse(
            InfluenceDischargeRefusalCode.INFLUENCE,
            "claim dependency refs do not bind the exact influence",
        )
    if (
        "history_input",
        expected_history_input_root,
    ) not in dependency_refs:
        return refuse(
            InfluenceDischargeRefusalCode.HISTORY,
            "claim dependency refs do not bind the exact history input",
        )
    if _text(assertion.target, "failure_reason_code") not in influence.reason_codes:
        return refuse(
            InfluenceDischargeRefusalCode.REASON,
            "claim failure reason is not one of the influence's reason codes",
        )
    if not _scope_matches(influence, _text(assertion.target, "affected_target")):
        return refuse(
            InfluenceDischargeRefusalCode.SCOPE,
            "claim affected target does not match the influence scope",
        )
    resolution = _text(assertion.value, "resolution_kind").lower()
    if resolution not in _DISCHARGING_RESOLUTIONS:
        return refuse(
            InfluenceDischargeRefusalCode.RESOLUTION,
            f"resolution {resolution!r} does not discharge the influence",
        )
    expected_subject = ArtifactRef(
        artifact_type="assertion",
        artifact_id=assertion.assertion_id,
        content_hash=assertion.assertion_id,
    )
    if any(
        attestation.subject != expected_subject
        for attestation in adjudication.attestations
    ):
        return refuse(
            InfluenceDischargeRefusalCode.LIFECYCLE,
            "claim lifecycle attestation does not bind the offered assertion",
        )
    if manual_claim_lifecycle_status(adjudication.attestations) != "accepted":
        return refuse(
            InfluenceDischargeRefusalCode.LIFECYCLE,
            "claim lifecycle is not accepted",
        )

    authorization = adjudication.authorization_result
    if (
        authorization.authorized is not True
        or authorization.subject != expected_subject
        or authorization.policy_id
        != f"{REQUIRED_EFFECT_INFLUENCE_DISCHARGE_CLAIM_KIND}.strict"
    ):
        return refuse(
            InfluenceDischargeRefusalCode.POLICY,
            "evidence policy did not authorize the exact claim",
        )

    gate = adjudication.phase_gate
    frontier_ref = _text(assertion.target, "frontier_ref")
    if (
        gate.claim_id != assertion.assertion_id
        or gate.claim_kind != assertion.kind
        or gate.frontier_ref != frontier_ref
        or gate.owner_phase != REQUIRED_EFFECT_INFLUENCE_DISCHARGE_OWNER_PHASE
    ):
        return refuse(
            InfluenceDischargeRefusalCode.GATE,
            "phase gate does not bind the exact claim, frontier and owner phase",
        )
    evaluation = gate.evaluate_for_claim(
        claim_id=assertion.assertion_id,
        claim_kind=assertion.kind,
        frontier_ref=frontier_ref,
    )
    if evaluation.assessment_verdict is not AssessmentVerdict.SATISFIED:
        return refuse(
            InfluenceDischargeRefusalCode.GATE,
            f"phase gate refused: {evaluation.reason_code}",
        )

    frontier = adjudication.frontier_work_item
    if (
        frontier.work_item_id != frontier_ref
        or frontier.jurisdiction != assertion.jurisdiction
        or frontier.source_artifact_id != influence.affected_work_id
        or frontier.owner_phase
        != REQUIRED_EFFECT_INFLUENCE_DISCHARGE_OWNER_PHASE
        or frontier.frontier_family
        != REQUIRED_EFFECT_INFLUENCE_FRONTIER_FAMILY
        or frontier.required_claim_kind != assertion.kind
        or frontier.safe_default
        != REQUIRED_EFFECT_INFLUENCE_FRONTIER_SAFE_DEFAULT
        or frontier.executable is not False
        or frontier.effect_execution_authorization is not False
        or REQUIRED_EFFECT_INFLUENCE_FRONTIER_FORBIDDEN_SHORTCUT
        not in frontier.forbidden_shortcuts
    ):
        return refuse(
            InfluenceDischargeRefusalCode.FRONTIER,
            "frontier work item does not bind the exact influence question",
        )
    if (
        _text(frontier.source_witness, "influence_root")
        != influence.influence_root
        or _text(frontier.source_witness, "history_input_root")
        != expected_history_input_root
        or _text(frontier.target_witness, "influence_root")
        != influence.influence_root
        or _text(frontier.target_witness, "affected_target")
        != _text(assertion.target, "affected_target")
        or _text(frontier.compare_witness, "history_input_root")
        != expected_history_input_root
    ):
        return refuse(
            InfluenceDischargeRefusalCode.FRONTIER,
            "frontier witnesses do not bind the exact influence and history",
        )
    if not set(frontier.required_proofs) <= set(gate.required_proofs):
        return refuse(
            InfluenceDischargeRefusalCode.FRONTIER,
            "phase gate does not require every frontier proof obligation",
        )

    try:
        source_subject_root = _source_subject_root(assertion)
    except ValueError as exc:
        return refuse(InfluenceDischargeRefusalCode.SOURCE, str(exc))

    return RequiredEffectInfluenceDischarge(
        influence_root=influence.influence_root,
        influence_account_root=expected_influence_account_root,
        history_input_root=expected_history_input_root,
        claim_id=assertion.assertion_id,
        claim_kind=assertion.kind,
        frontier_ref=frontier_ref,
        gate_id=gate.gate_id,
        authorization_evidence_hash=authorization.evidence_bundle_hash,
        source_subject_root=source_subject_root,
        resolution=resolution,
    )


def verify_required_effect_influence_discharges(
    *,
    influences: tuple[TimelineRequiredEffectInfluence, ...],
    adjudications: tuple[RequiredEffectInfluenceAdjudication, ...],
    expected_influence_account_root: str,
    expected_history_input_root: str,
) -> tuple[
    tuple[RequiredEffectInfluenceDischarge, ...],
    tuple[RequiredEffectInfluenceDischargeRefusal, ...],
]:
    """Verify offers against one account and the actual requested history.

    Rejected offers never replace accepted support.  The complete offer
    population is verified before aggregation, so offer order cannot decide
    which evidence is retained.  Incompatible accepted propositions withhold
    that influence; every accepted support for one exact proposition is
    retained as a canonical discharge, while conflicting accepted supports
    become canonical conflict refusals.  Every refusal keeps the exact claim
    identity that produced it.
    """

    by_root = {influence.influence_root: influence for influence in influences}
    if len(by_root) != len(influences):
        raise ValueError("influence population contains duplicate roots")
    _require_text(
        expected_influence_account_root,
        "expected_influence_account_root",
    )
    _require_text(expected_history_input_root, "expected_history_input_root")
    accepted: dict[str, list[RequiredEffectInfluenceDischarge]] = {}
    refusals: list[RequiredEffectInfluenceDischargeRefusal] = []
    for adjudication in adjudications:
        try:
            named_root = _text(adjudication.assertion.target, "influence_root")
        except _ClaimFieldError as exc:
            refusals.append(
                RequiredEffectInfluenceDischargeRefusal(
                    influence_root=None,
                    claim_id=adjudication.assertion.assertion_id,
                    code=InfluenceDischargeRefusalCode.MALFORMED_CLAIM,
                    detail=str(exc),
                )
            )
            continue
        influence = by_root.get(named_root)
        if influence is None:
            refusals.append(
                RequiredEffectInfluenceDischargeRefusal(
                    influence_root=named_root,
                    claim_id=adjudication.assertion.assertion_id,
                    code=InfluenceDischargeRefusalCode.INFLUENCE,
                    detail="adjudication names an influence outside the account",
                )
            )
            continue
        verified = verify_required_effect_influence_discharge(
            influence=influence,
            adjudication=adjudication,
            expected_influence_account_root=expected_influence_account_root,
            expected_history_input_root=expected_history_input_root,
        )
        if isinstance(verified, RequiredEffectInfluenceDischargeRefusal):
            refusals.append(verified)
            continue
        accepted.setdefault(verified.influence_root, []).append(verified)
    discharges: list[RequiredEffectInfluenceDischarge] = []
    for influence_root in sorted(accepted):
        offers = accepted[influence_root]
        propositions: dict[
            tuple[str, str, str, str], list[RequiredEffectInfluenceDischarge]
        ] = {}
        for offer in offers:
            propositions.setdefault(
                (
                    offer.influence_root,
                    offer.influence_account_root,
                    offer.history_input_root,
                    offer.resolution,
                ),
                [],
            ).append(offer)
        ordered_offers = sorted(
            offers,
            key=lambda offer: (
                offer.influence_root,
                offer.resolution,
                offer.claim_id,
                offer.authorization_evidence_hash,
                offer.discharge_root,
            ),
        )
        if len(propositions) == 1:
            discharges.extend(ordered_offers)
            continue
        for offer in ordered_offers:
            refusals.append(
                RequiredEffectInfluenceDischargeRefusal(
                    influence_root=offer.influence_root,
                    claim_id=offer.claim_id,
                    code=InfluenceDischargeRefusalCode.CONFLICT,
                    detail="incompatible accepted discharges are withheld",
                )
            )
    return (
        tuple(discharges),
        tuple(
            sorted(
                refusals,
                key=lambda refusal: (
                    refusal.influence_root or "",
                    refusal.claim_id,
                    refusal.code.value,
                    refusal.detail,
                ),
            )
        ),
    )


def _scope_matches(
    influence: TimelineRequiredEffectInfluence,
    affected_target: str,
) -> bool:
    scope = influence.scope
    if type(scope) is UnknownInfluenceScope:
        return affected_target == f"work:{influence.affected_work_id}"
    if type(scope) is ExactInfluenceScope:
        if scope.dependency_paths:
            return affected_target == f"work:{influence.affected_work_id}"
        return affected_target == _path_key(scope.write_region)
    raise TypeError("influence scope is outside the closed union")


def _path_key(path: tuple[tuple[str, str], ...]) -> str:
    return "/".join(f"{kind}:{label}" for kind, label in path)


def _source_subject_root(assertion: ProvenanceAssertion) -> str:
    if not assertion.source_refs:
        raise ValueError("adjudication has no source reference")
    if not _text(assertion.value, "source_quote").strip():
        raise ValueError("adjudication has no source quote")
    rows: list[dict[str, str | list[int]]] = []
    for source_ref in assertion.source_refs:
        if (
            not source_ref.artifact_digest.strip()
            or not source_ref.structural_locator.strip()
            or not source_ref.bounded_quote_hash.strip()
        ):
            raise ValueError("adjudication source reference is incomplete")
        rows.append(
            {
                "artifact_digest": source_ref.artifact_digest,
                "structural_locator": source_ref.structural_locator,
                "bounded_quote_hash": source_ref.bounded_quote_hash,
                "normalization_policy_id": source_ref.normalization_policy_id,
                "byte_range": list(source_ref.byte_range),
            }
        )
    return leaf_hash(_SOURCE_DOMAIN, {"source_refs": rows})


def _text(mapping: Mapping[str, JsonValue], key: str) -> str:
    if not isinstance(mapping, Mapping):
        raise _ClaimFieldError("claim field container must be a mapping")
    value = mapping.get(key)
    if not isinstance(value, str):
        raise _ClaimFieldError(f"claim field {key!r} must be text")
    if not value.strip():
        raise _ClaimFieldError(f"claim field {key!r} must be non-empty")
    return value


def _require_text(value: str, name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be non-empty text")
