"""Read-only source-history qualification for Finland replay products.

The Finnish replay product currently carries a source/oracle checkpoint
summary, but not the substrate source-history account required to answer
historical selection or currentness questions.  In particular,
``SourceAdjudication.commensurability.source_account_head`` is a statute-id
label for a checkpoint; it is not a :class:`SourceAccountHead` root.

This module makes that boundary explicit.  It retains the labels as evidence
and emits one typed owner requirement for every missing source-history seam.
It never constructs a ``SourceAccount`` from labels, replay timelines, or raw
bytes, and its result cannot authorize replay, promotion, or mutation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar, TYPE_CHECKING, TypeAlias

from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash

if TYPE_CHECKING:
    from lawvm.finland.statute import ReplayResult


FI_REPLAY_SOURCE_HISTORY_RULE_ID = "fi.replay.source_history_current_head.v1"


class FiReplaySourceHistoryQualificationStatus(StrEnum):
    """Evidence-only status for the FI source-history seam."""

    NOT_COMPUTED = "not_computed"


class FiReplaySourceHistoryCommitment(StrEnum):
    """Independent source-owner commitments absent from FI replay products."""

    SOURCE_ACCOUNT = "source_account"
    SOURCE_ACCOUNT_HEAD = "source_account_head"
    SOURCE_ACCOUNT_EXPECTED_UNIVERSE = "source_account_expected_universe"
    SOURCE_MANIFESTATION_POPULATION = "source_manifestation_population"
    SOURCE_UNIT_REVISION_POPULATION = "source_unit_revision_population"
    SOURCE_DELTA_ACCOUNT = "source_delta_account"
    SOURCE_CORRECTION_CLOSURE = "source_correction_closure"
    SOURCE_POLICY_SELECTION = "source_policy_selection"
    HISTORICAL_SELECTION = "historical_selection"
    CURRENT_HEAD = "current_head"
    CURRENTNESS_COMPARISON = "currentness_comparison"


class FiReplaySourceHistoryQualificationCode(StrEnum):
    """Typed qualification findings; none grants execution authority."""

    INPUT_TYPE = "fi_replay_source_history_input_type"
    SOURCE_ACCOUNT_UNAVAILABLE = "fi_replay_source_history_source_account_unavailable"
    SOURCE_UNIVERSE_UNAVAILABLE = "fi_replay_source_history_source_universe_unavailable"
    OWNER_COMMITMENT_MISSING = "fi_replay_source_history_owner_commitment_missing"


class FiReplaySourceHistoryQualificationError(ValueError):
    """Malformed qualification input or carrier."""


class FiReplaySourceLabelKind(StrEnum):
    """A source/checkpoint label retained without semantic promotion."""

    REPLAY_WORK_ID = "replay_work_id"
    SOURCE_ADJUDICATION_STATUTE_ID = "source_adjudication_statute_id"
    EFFECT_EVENT_ID = "effect_event_id"
    CURRENT_SOURCE_HEAD_LABEL = "source_account_head_label"
    # Compatibility spelling for callers that mirror the upstream field path.
    SOURCE_ACCOUNT_HEAD_LABEL = "source_account_head_label"
    INCLUDED_AMENDMENT_ROOT_LABEL = "included_amendment_root_label"
    OBSERVED_MANIFESTATION_LABEL = "observed_manifestation_label"
    KEEPER_VERSION_LABEL = "keeper_version_label"


def _text(value: str, field_name: str) -> str:
    if type(value) is not str or not value.strip() or value != value.strip():
        raise FiReplaySourceHistoryQualificationError(
            f"{field_name} must be non-empty stripped text"
        )
    return value


@dataclass(frozen=True, slots=True)
class FiReplaySourceLabel:
    """One observed label, explicitly marked as non-durable evidence."""

    kind: FiReplaySourceLabelKind
    value: str
    evidence_path: str

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.kind, FiReplaySourceLabelKind):
            raise FiReplaySourceHistoryQualificationError(
                "source label kind is not registered"
            )
        _text(self.value, "source label value")
        _text(self.evidence_path, "source label evidence_path")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "kind": self.kind.value,
            "value": self.value,
            "evidence_path": self.evidence_path,
            "durable_source_account_fact": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class FiReplaySourceHistoryObservation:
    """The narrow source evidence actually exposed by one FI replay."""

    replay_work_id: str
    materialization_as_of: str | None
    labels: tuple[FiReplaySourceLabel, ...] = ()

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _text(self.replay_work_id, "replay_work_id")
        if self.materialization_as_of is not None:
            _text(self.materialization_as_of, "materialization_as_of")
        if type(self.labels) is not tuple or any(
            type(item) is not FiReplaySourceLabel for item in self.labels
        ):
            raise FiReplaySourceHistoryQualificationError(
                "labels must be tuple[FiReplaySourceLabel, ...]"
            )

    @property
    def has_durable_source_account(self) -> bool:
        """Whether a substrate ``SourceAccount`` is actually carried."""

        return False

    @property
    def source_head_label(self) -> FiReplaySourceLabel | None:
        """Return the retained checkpoint label, never a source-account root.

        ``ReplayProducts`` currently exposes a statute-id-shaped checkpoint
        value under ``commensurability.source_account_head``.  Naming this
        value as a label at the adapter boundary prevents callers from
        mistaking it for :class:`SourceAccountHead` or using it as a source
        universe.
        """

        return next(
            (
                item
                for item in self.labels
                if item.kind is FiReplaySourceLabelKind.CURRENT_SOURCE_HEAD_LABEL
            ),
            None,
        )

    @property
    def has_source_universe(self) -> bool:
        """Whether an independently owned source population is carried."""

        return False

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.fi_replay_source_history_observation.internal.v1",
            "replay_work_id": self.replay_work_id,
            "materialization_as_of": self.materialization_as_of,
            "labels": [item.to_canonical_dict() for item in self.labels],
            "has_durable_source_account": False,
            "has_source_universe": False,
            "source_head_label": (
                self.source_head_label.to_canonical_dict()
                if self.source_head_label is not None
                else None
            ),
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class FiReplaySourceHistoryOwnerRequirement:
    """One concrete source-owner commitment needed for qualification."""

    commitment: FiReplaySourceHistoryCommitment
    owner_role: str
    subject: str
    detail: str
    requirement_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.commitment, FiReplaySourceHistoryCommitment):
            raise FiReplaySourceHistoryQualificationError(
                "requirement.commitment is not registered"
            )
        _text(self.owner_role, "requirement.owner_role")
        _text(self.subject, "requirement.subject")
        _text(self.detail, "requirement.detail")
        object.__setattr__(
            self,
            "requirement_id",
            ":".join(
                (
                    "fi_replay_source_history",
                    self.commitment.value,
                    self.subject,
                )
            ),
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "commitment": self.commitment.value,
            "owner_role": self.owner_role,
            "subject": self.subject,
            "detail": self.detail,
            "requirement_id": self.requirement_id,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class FiReplaySourceHistoryQualificationIssue:
    """One retained source-history qualification finding."""

    code: FiReplaySourceHistoryQualificationCode
    subject: str
    detail: str
    commitment: FiReplaySourceHistoryCommitment | None = None

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.code, FiReplaySourceHistoryQualificationCode):
            raise FiReplaySourceHistoryQualificationError(
                "issue.code is not registered"
            )
        _text(self.subject, "issue.subject")
        _text(self.detail, "issue.detail")
        if self.commitment is not None and not isinstance(
            self.commitment, FiReplaySourceHistoryCommitment
        ):
            raise FiReplaySourceHistoryQualificationError(
                "issue.commitment is not registered"
            )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "code": self.code.value,
            "subject": self.subject,
            "detail": self.detail,
            "commitment": self.commitment.value if self.commitment else None,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class FiReplaySourceHistoryQualification:
    """Non-authorizing FI source-history qualification result."""

    status: FiReplaySourceHistoryQualificationStatus
    observation: FiReplaySourceHistoryObservation
    issues: tuple[FiReplaySourceHistoryQualificationIssue, ...]
    missing_owner_commitments: tuple[FiReplaySourceHistoryOwnerRequirement, ...]
    rule_id: str = FI_REPLAY_SOURCE_HISTORY_RULE_ID
    qualification_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.status, FiReplaySourceHistoryQualificationStatus):
            raise FiReplaySourceHistoryQualificationError(
                "status is not registered"
            )
        if type(self.observation) is not FiReplaySourceHistoryObservation:
            raise FiReplaySourceHistoryQualificationError(
                "observation must be exactly FiReplaySourceHistoryObservation"
            )
        if type(self.issues) is not tuple or any(
            type(item) is not FiReplaySourceHistoryQualificationIssue
            for item in self.issues
        ):
            raise FiReplaySourceHistoryQualificationError(
                "issues must be typed"
            )
        if type(self.missing_owner_commitments) is not tuple or any(
            type(item) is not FiReplaySourceHistoryOwnerRequirement
            for item in self.missing_owner_commitments
        ):
            raise FiReplaySourceHistoryQualificationError(
                "missing_owner_commitments must be typed"
            )
        _text(self.rule_id, "rule_id")
        object.__setattr__(
            self,
            "qualification_id",
            leaf_hash(
                "fi_replay_source_history_qualification",
                self._body(include_id=False),
            ),
        )

    @property
    def valid(self) -> bool:
        return False

    def has_commitment(
        self, commitment: FiReplaySourceHistoryCommitment
    ) -> bool:
        return any(
            item.commitment is commitment for item in self.missing_owner_commitments
        )

    def _body(self, *, include_id: bool) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": "lawvm.fi_replay_source_history_qualification.internal.v1",
            "status": self.status.value,
            "rule_id": self.rule_id,
            "observation": self.observation.to_canonical_dict(),
            "issues": [item.to_canonical_dict() for item in self.issues],
            "missing_owner_commitments": [
                item.to_canonical_dict() for item in self.missing_owner_commitments
            ],
            "authorizes_mutation": False,
            "replay_authorized": False,
            "grants_execution_permit": False,
        }
        if include_id:
            body["qualification_id"] = self.qualification_id
        return body

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return self._body(include_id=True)


_OWNER_REQUIREMENT_SHAPES: tuple[
    tuple[FiReplaySourceHistoryCommitment, str, str], ...
] = (
    (
        FiReplaySourceHistoryCommitment.SOURCE_ACCOUNT,
        "source-account owner",
        "the append-only SourceAccount rows and event envelope for this FI work",
    ),
    (
        FiReplaySourceHistoryCommitment.SOURCE_ACCOUNT_HEAD,
        "source-account owner",
        "the independently derived SourceAccountHead roots and event sequence",
    ),
    (
        FiReplaySourceHistoryCommitment.SOURCE_ACCOUNT_EXPECTED_UNIVERSE,
        "source-account checker owner",
        "an independently supplied expected source-account universe for population checking",
    ),
    (
        FiReplaySourceHistoryCommitment.SOURCE_MANIFESTATION_POPULATION,
        "source-manifestation owner",
        "the exact SourceRecord/SourceManifestation population and raw-byte availability",
    ),
    (
        FiReplaySourceHistoryCommitment.SOURCE_UNIT_REVISION_POPULATION,
        "source-unit owner",
        "stable SourceUnitCoordinate and SourceUnitRevision populations",
    ),
    (
        FiReplaySourceHistoryCommitment.SOURCE_DELTA_ACCOUNT,
        "source-delta owner",
        "exact old/new revision correspondence accounts for every transition",
    ),
    (
        FiReplaySourceHistoryCommitment.SOURCE_CORRECTION_CLOSURE,
        "source-correction owner",
        "complete adjacent correction closure, including official/keeper/extraction events",
    ),
    (
        FiReplaySourceHistoryCommitment.SOURCE_POLICY_SELECTION,
        "source-policy owner",
        "the policy id/root and selected manifestation/revision membership",
    ),
    (
        FiReplaySourceHistoryCommitment.HISTORICAL_SELECTION,
        "source-policy owner",
        "historical selection checkability and the pinned source-account horizon",
    ),
    (
        FiReplaySourceHistoryCommitment.CURRENT_HEAD,
        "source-policy owner",
        "a latest-designated source selection at an explicitly queried current head",
    ),
    (
        FiReplaySourceHistoryCommitment.CURRENTNESS_COMPARISON,
        "source-policy owner",
        "the typed historical-versus-current currentness result (including history advanced)",
    ),
)


def _labels_from_replay(replay: ReplayResult) -> tuple[FiReplaySourceLabel, ...]:
    """Retain typed checkpoint labels; never promote them to source objects."""

    products = replay.products
    labels: list[FiReplaySourceLabel] = [
        FiReplaySourceLabel(
            FiReplaySourceLabelKind.REPLAY_WORK_ID,
            replay.id,
            "ReplayResult.id",
        )
    ]
    adjudication = products.source_adjudication
    if adjudication is None:
        return tuple(labels)
    labels.append(
        FiReplaySourceLabel(
            FiReplaySourceLabelKind.SOURCE_ADJUDICATION_STATUTE_ID,
            adjudication.statute_id,
            "ReplayProducts.source_adjudication.statute_id",
        )
    )
    commensurability = adjudication.commensurability
    if commensurability is None:
        return tuple(labels)
    for kind, value, path in (
        (
            FiReplaySourceLabelKind.EFFECT_EVENT_ID,
            commensurability.effect_event_id,
            "ReplayProducts.source_adjudication.commensurability.effect_event_id",
        ),
        (
            FiReplaySourceLabelKind.SOURCE_ACCOUNT_HEAD_LABEL,
            commensurability.source_account_head,
            "ReplayProducts.source_adjudication.commensurability.source_account_head",
        ),
        (
            FiReplaySourceLabelKind.INCLUDED_AMENDMENT_ROOT_LABEL,
            commensurability.included_amendment_root,
            "ReplayProducts.source_adjudication.commensurability.included_amendment_root",
        ),
        (
            FiReplaySourceLabelKind.OBSERVED_MANIFESTATION_LABEL,
            commensurability.observed_manifestation_id,
            "ReplayProducts.source_adjudication.commensurability.observed_manifestation_id",
        ),
        (
            FiReplaySourceLabelKind.KEEPER_VERSION_LABEL,
            commensurability.keeper_version_tag,
            "ReplayProducts.source_adjudication.commensurability.keeper_version_tag",
        ),
    ):
        if value:
            labels.append(FiReplaySourceLabel(kind, value, path))
    return tuple(labels)


def _requirements(subject: str) -> tuple[FiReplaySourceHistoryOwnerRequirement, ...]:
    return tuple(
        FiReplaySourceHistoryOwnerRequirement(
            commitment=commitment,
            owner_role=owner_role,
            subject=subject,
            detail=detail,
        )
        for commitment, owner_role, detail in _OWNER_REQUIREMENT_SHAPES
    )


def qualify_fi_replay_source_history(
    replay: ReplayResult,
) -> FiReplaySourceHistoryQualification:
    """Qualify the FI replay's source-history/current-head prerequisites.

    The current production path has no durable source-account carrier.  This
    function therefore returns ``NOT_COMPUTED`` and all missing owner
    commitments.  It deliberately has no constructor that derives an account
    from ``ReplayResult`` or from checkpoint labels.
    """

    # Import locally to keep the ReplayResult -> adapter cycle out of module
    # import time while still rejecting look-alike objects at the seam.
    from lawvm.finland.statute import ReplayResult

    if type(replay) is not ReplayResult:
        raise FiReplaySourceHistoryQualificationError(
            "replay must be exactly ReplayResult"
        )
    from lawvm.finland.replay_products import ReplayProducts

    if type(replay.products) is not ReplayProducts:
        raise FiReplaySourceHistoryQualificationError(
            "replay.products must be exactly ReplayProducts"
        )
    observation = FiReplaySourceHistoryObservation(
        replay_work_id=replay.id,
        materialization_as_of=(
            replay.products.materialization_spec.as_of
            if replay.products.materialization_spec is not None
            else None
        ),
        labels=_labels_from_replay(replay),
    )
    subject = f"fi:replay:{replay.id}"
    requirements = _requirements(subject)
    issues = (
        FiReplaySourceHistoryQualificationIssue(
            code=FiReplaySourceHistoryQualificationCode.SOURCE_ACCOUNT_UNAVAILABLE,
            subject=subject,
            detail=(
                "FI ReplayProducts exposes a source-head label and replay-owned "
                "lineage, but the label is not a SourceAccountHead and no durable "
                "SourceAccount is carried."
            ),
        ),
        FiReplaySourceHistoryQualificationIssue(
            code=FiReplaySourceHistoryQualificationCode.SOURCE_UNIVERSE_UNAVAILABLE,
            subject=subject,
            detail=(
                "FI ReplayProducts carries no independently supplied source "
                "universe for population checking; source history and "
                "currentness are therefore not computed."
            ),
        ),
        *tuple(
            FiReplaySourceHistoryQualificationIssue(
                code=FiReplaySourceHistoryQualificationCode.OWNER_COMMITMENT_MISSING,
                subject=subject,
                detail=(
                    f"{requirement.owner_role} has not supplied "
                    f"{requirement.commitment.value}: {requirement.detail}"
                ),
                commitment=requirement.commitment,
            )
            for requirement in requirements
        ),
    )
    return FiReplaySourceHistoryQualification(
        status=FiReplaySourceHistoryQualificationStatus.NOT_COMPUTED,
        observation=observation,
        issues=issues,
        missing_owner_commitments=requirements,
    )


FiReplaySourceHistoryQualificationResult: TypeAlias = (
    FiReplaySourceHistoryQualification
)


__all__ = [
    "FI_REPLAY_SOURCE_HISTORY_RULE_ID",
    "FiReplaySourceHistoryCommitment",
    "FiReplaySourceHistoryObservation",
    "FiReplaySourceHistoryOwnerRequirement",
    "FiReplaySourceHistoryQualification",
    "FiReplaySourceHistoryQualificationCode",
    "FiReplaySourceHistoryQualificationError",
    "FiReplaySourceHistoryQualificationResult",
    "FiReplaySourceHistoryQualificationStatus",
    "FiReplaySourceLabel",
    "FiReplaySourceLabelKind",
    "qualify_fi_replay_source_history",
]
