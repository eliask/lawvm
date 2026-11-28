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

from dataclasses import dataclass, field, replace
from enum import StrEnum
import hashlib
from typing import ClassVar, TYPE_CHECKING, TypeAlias

from lawvm.core.ir import LegalOperation
from lawvm.core.operation_calculus import project_operation_identity
from lawvm.core.provenance import SourceAnchor
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash
from lawvm.substrate.source import (
    Availability,
    LogicalKind,
    Locator,
    SourceManifestation,
    SourceRecord,
    SourceRole,
)
from lawvm.substrate.source_account_checker import (
    SourceAccountCheckResult,
    SourceAccountExpectedEvent,
    SourceAccountExpectedUniverse,
    SourceAccountCheckInput,
    check_source_account,
)
from lawvm.substrate.source_history import (
    EventEnvelope,
    ManifestationObservationEvent,
    PinnedSelection,
    RevisionMembership,
    SourceAccount,
    SourceAccountHead,
    SourceHistoryAccount,
    SourceHistoryBundle,
    SourceHistoryPolicy,
    SourceHistoryProductionAdapter,
    SourceSelectionResult,
    SourceSelectionStatus,
    SourceUnitCoordinate,
    SourceUnitRevision,
    SourcePolicyMode,
    SourceBundleCheckResult,
    SourceBundleCheckStatus,
    SourceMembership,
    build_source_history_production_adapter,
    check_bundle,
    derive_source_account_head,
    freeze_bundle,
    select_sources,
)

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


def _labels_from_replay(replay: "ReplayResult") -> tuple[FiReplaySourceLabel, ...]:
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
    replay: "ReplayResult",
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


# ---------------------------------------------------------------------------
# SM-H1 — one exact FI historical source bundle
# ---------------------------------------------------------------------------

# These are deliberately a *single witness*, not a general FI source
# ontology.  The source-history substrate already owns source identity and
# policy semantics; this adapter only supplies the two typed observations that
# the existing production source-anchor path can prove for the chosen
# amendment/parent pair.
FI_HISTORICAL_AFFECTING_WORK_ID = "2022/526"
FI_HISTORICAL_AFFECTED_WORK_ID = "2021/978"
FI_HISTORICAL_SOURCE_RULE_ID = "fi.source_history.historical_bundle.2021_978_2022_526.v1"
FI_HISTORICAL_SOURCE_POLICY_ID = "fi.source_history.archival_exact.2021_978_2022_526.v1"
FI_HISTORICAL_SOURCE_CORPUS_VERSION = "fi:historical:2021/978->2022/526"
FI_HISTORICAL_RAW_EXTRACTION_PROFILE = "fi.raw_xml_witness.v1"

# A second fixed witness is deliberately registered as a closed profile.  It
# is not a caller-selected source ontology: the profile is the named E1
# source-history question that the CO-R1 2026/87 packet is allowed to answer.
FI_2026_87_AFFECTING_WORK_ID = "2026/87"
FI_2026_87_AFFECTED_WORK_ID = "2023/127"
FI_2026_87_SOURCE_RULE_ID = "fi.source_history.historical_bundle.2026_87_2023_127.v1"
FI_2026_87_SOURCE_POLICY_ID = "fi.source_history.archival_exact.2026_87_2023_127.v1"
FI_2026_87_SOURCE_CORPUS_VERSION = "fi:historical:2026/87->2023/127"
FI_2026_87_AFFECTING_SOURCE_LOCATOR = "finlex://sd/2026/87/fin/main.xml"
FI_2026_87_AFFECTED_SOURCE_LOCATOR = "finlex://sd/2023/127/fin/main.xml"
FI_HISTORICAL_FETCHED_AT_NOT_RECORDED = "not_recorded_in_local_farchive"
# Raw-byte witness hashes for this deliberately fixed production profile.  The
# general A2 adapter remains reusable for synthetic/other registered profiles;
# only the A3b production wrapper pins these exact bytes.
FI_2026_87_AFFECTING_RAW_WITNESS_HASH = (
    "sha256:5945a7a544d7a9db67c4099a4712539d13c034eda8a5a1e23abefe8c2e3a23ae"
)
FI_2026_87_AFFECTED_RAW_WITNESS_HASH = (
    "sha256:7e63b4f72a67c55813208b51cb6af4e232a79d90d6e41188aa5f692957163c39"
)


@dataclass(frozen=True, slots=True)
class _FiHistoricalSourceProfile:
    """One closed FI historical-source witness profile.

    The substrate source-account and selection types remain the semantic
    owners.  This local carrier only fixes which two source observations and
    which policy/corpus identifiers a registered FI witness may consume.
    """

    affecting_work_id: str
    affected_work_id: str
    rule_id: str
    policy_id: str
    corpus_version: str
    extraction_profile_id: str = FI_HISTORICAL_RAW_EXTRACTION_PROFILE
    affecting_role: str = SourceRole.AMENDMENT.value
    affected_role: str = SourceRole.ENACTED.value

    def __post_init__(self) -> None:
        for name in (
            "affecting_work_id",
            "affected_work_id",
            "rule_id",
            "policy_id",
            "corpus_version",
            "extraction_profile_id",
            "affecting_role",
            "affected_role",
        ):
            value = getattr(self, name)
            if type(value) is not str or not value.strip() or value != value.strip():
                raise FiHistoricalSourceBundleError(
                    f"historical source profile {name} must be exact non-empty text"
                )


_FI_HISTORICAL_PROFILE = _FiHistoricalSourceProfile(
    affecting_work_id=FI_HISTORICAL_AFFECTING_WORK_ID,
    affected_work_id=FI_HISTORICAL_AFFECTED_WORK_ID,
    rule_id=FI_HISTORICAL_SOURCE_RULE_ID,
    policy_id=FI_HISTORICAL_SOURCE_POLICY_ID,
    corpus_version=FI_HISTORICAL_SOURCE_CORPUS_VERSION,
)
_FI_2026_87_PROFILE = _FiHistoricalSourceProfile(
    affecting_work_id=FI_2026_87_AFFECTING_WORK_ID,
    affected_work_id=FI_2026_87_AFFECTED_WORK_ID,
    rule_id=FI_2026_87_SOURCE_RULE_ID,
    policy_id=FI_2026_87_SOURCE_POLICY_ID,
    corpus_version=FI_2026_87_SOURCE_CORPUS_VERSION,
)


class FiHistoricalSourceBundleStatus(StrEnum):
    """Status of the bounded historical source witness."""

    CHECKED_HISTORICAL = "checked_historical"
    UNCHECKABLE = "uncheckable"
    BLOCKED = "blocked"


class FiHistoricalCurrentnessStatus(StrEnum):
    """Currentness is intentionally outside the SM-H1 historical claim."""

    NOT_COMPUTED = "not_computed"


class FiHistoricalCorrectionStatus(StrEnum):
    """Correction classification is retained as an explicit residual."""

    NOT_COMPUTED = "not_computed"


class FiHistoricalSourceResidualCode(StrEnum):
    """Typed FI adapter residuals; none authorizes selection or replay."""

    INPUT_TYPE = "fi_historical_source_input_type"
    INPUT_COUNT = "fi_historical_source_input_count"
    WORK_ID_MISMATCH = "fi_historical_source_work_id_mismatch"
    DUPLICATE_OBSERVATION = "fi_historical_source_duplicate_observation"
    SAME_BYTES_TWO_OBSERVATIONS = "fi_historical_source_same_bytes_two_observations"
    ROLE_MISSING = "fi_historical_source_role_missing"
    ROLE_MISMATCH = "fi_historical_source_role_mismatch"
    SOURCE_METADATA_MISSING = "fi_historical_source_metadata_missing"
    SOURCE_DIGEST_MISSING = "fi_historical_source_digest_missing"
    BYTE_DIGEST_MISMATCH = "fi_historical_source_byte_digest_mismatch"
    BYTES_UNAVAILABLE = "fi_historical_source_bytes_unavailable"
    ANCHOR_MISSING = "fi_historical_source_anchor_missing"
    ANCHOR_ARTIFACT_MISMATCH = "fi_historical_source_anchor_artifact_mismatch"
    ANCHOR_RANGE_INVALID = "fi_historical_source_anchor_range_invalid"
    ANCHOR_QUOTE_MISMATCH = "fi_historical_source_anchor_quote_mismatch"
    OCCURRENCE_ID_MISSING = "fi_historical_source_occurrence_id_missing"
    EFFECT_ID_MISSING = "fi_historical_source_effect_id_missing"
    FORGED_HEAD = "fi_historical_source_forged_head"
    EXPECTED_UNIVERSE_MISMATCH = "fi_historical_source_expected_universe_mismatch"
    ACCOUNT_CHECK_FAILED = "fi_historical_source_account_check_failed"
    BUNDLE_CHECK_FAILED = "fi_historical_source_bundle_check_failed"
    CURRENTNESS_NOT_COMPUTED = "fi_historical_source_currentness_not_computed"
    CORRECTION_NOT_COMPUTED = "fi_historical_source_correction_not_computed"


class FiHistoricalSourceBundleError(ValueError):
    """Malformed FI SM-H1 carrier or production operation input."""


def _fi_sha256(value: bytes) -> str:
    return "sha256:" + hashlib.sha256(value).hexdigest()


def _fi_role_value(value: SourceRole | str | None) -> str:
    if isinstance(value, SourceRole):
        return value.value
    if type(value) is str:
        return value.strip()
    return ""


def _fi_hash(value: str) -> bool:
    if type(value) is not str or not value.startswith("sha256:"):
        return False
    digest = value.removeprefix("sha256:")
    return len(digest) == 64 and all(char in "0123456789abcdef" for char in digest)


def _fi_unique_residuals(
    residuals: tuple[FiHistoricalSourceResidual, ...] | list[FiHistoricalSourceResidual],
) -> tuple[FiHistoricalSourceResidual, ...]:
    by_id = {item.residual_id: item for item in residuals}
    return tuple(sorted(by_id.values(), key=lambda item: item.residual_id))


@dataclass(frozen=True, slots=True)
class FiHistoricalSourceInput:
    """One caller-owned FI source observation.

    ``raw_bytes`` are never copied into a result projection and are never
    replaced by a normalized representation.  When bytes are unavailable, the
    caller may supply their previously committed ``raw_witness_hash`` and the
    result remains explicitly uncheckable.
    """

    work_id: str
    source_role: SourceRole | str | None
    raw_bytes: bytes | None
    locator: str
    fetched_at: str
    media_type: str = "application/xml"
    raw_witness_hash: str | None = None
    availability: Availability | str | None = None

    def __post_init__(self) -> None:
        if type(self.work_id) is not str or not self.work_id.strip():
            raise FiHistoricalSourceBundleError("source input work_id must be non-empty text")
        if self.raw_bytes is not None and type(self.raw_bytes) is not bytes:
            raise FiHistoricalSourceBundleError("source input raw_bytes must be bytes or None")
        for field_name in ("locator", "fetched_at", "media_type"):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise FiHistoricalSourceBundleError(
                    f"source input {field_name} must be non-empty text"
                )
        if self.raw_witness_hash is not None and not _fi_hash(self.raw_witness_hash):
            raise FiHistoricalSourceBundleError(
                "source input raw_witness_hash must be sha256: plus 64 lowercase hex"
            )
        if self.availability is not None and not isinstance(
            self.availability, (Availability, str)
        ):
            raise FiHistoricalSourceBundleError(
                "source input availability must be Availability, text, or None"
            )

    @property
    def role_value(self) -> str:
        return _fi_role_value(self.source_role)

    @property
    def observed_raw_witness_hash(self) -> str | None:
        if self.raw_bytes is not None:
            return _fi_sha256(self.raw_bytes)
        return self.raw_witness_hash

    @property
    def availability_value(self) -> str:
        if self.availability is not None:
            return (
                self.availability.value
                if isinstance(self.availability, Availability)
                else self.availability.strip()
            )
        return (
            Availability.AVAILABLE_IN_BUNDLE.value
            if self.raw_bytes is not None
            else Availability.DIGEST_ONLY.value
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.fi_historical_source_input.internal.v1",
            "work_id": self.work_id,
            "source_role": self.role_value,
            "locator": self.locator,
            "fetched_at": self.fetched_at,
            "media_type": self.media_type,
            "raw_witness_hash": self.observed_raw_witness_hash,
            "availability": self.availability_value,
            "bytes_present": self.raw_bytes is not None,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class FiHistoricalSourceOccurrence:
    """Existing production occurrence/effect identity plus its exact anchor."""

    occurrence_id: str
    effect_id: str
    source_anchor: SourceAnchor | None

    def __post_init__(self) -> None:
        if type(self.occurrence_id) is not str or not self.occurrence_id.strip():
            raise FiHistoricalSourceBundleError(
                "source occurrence_id must be non-empty text"
            )
        if type(self.effect_id) is not str or not self.effect_id.strip():
            raise FiHistoricalSourceBundleError("source effect_id must be non-empty text")
        if self.source_anchor is not None and type(self.source_anchor) is not SourceAnchor:
            raise FiHistoricalSourceBundleError(
                "source_anchor must be exactly SourceAnchor or None"
            )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.fi_historical_source_occurrence.internal.v1",
            "occurrence_id": self.occurrence_id,
            "effect_id": self.effect_id,
            "source_anchor": (
                self.source_anchor.as_jsonable()
                if self.source_anchor is not None
                else None
            ),
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class FiHistoricalSourceResidual:
    """One source-bundle disagreement retained by the FI adapter."""

    code: FiHistoricalSourceResidualCode
    subject: str
    detail: str
    blocking: bool = True
    evidence_refs: tuple[str, ...] = ()
    residual_id: str = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.code, FiHistoricalSourceResidualCode):
            raise FiHistoricalSourceBundleError("source residual code is not registered")
        for name, value in (("subject", self.subject), ("detail", self.detail)):
            if type(value) is not str or not value.strip():
                raise FiHistoricalSourceBundleError(
                    f"source residual {name} must be non-empty text"
                )
        if type(self.blocking) is not bool:
            raise FiHistoricalSourceBundleError("source residual blocking must be bool")
        if type(self.evidence_refs) is not tuple or any(
            type(item) is not str or not item.strip() for item in self.evidence_refs
        ):
            raise FiHistoricalSourceBundleError(
                "source residual evidence_refs must be tuple[str, ...]"
            )
        object.__setattr__(
            self,
            "residual_id",
            leaf_hash(
                "fi_historical_source_residual",
                {
                    "code": self.code.value,
                    "subject": self.subject,
                    "detail": self.detail,
                    "blocking": self.blocking,
                    "evidence_refs": list(sorted(self.evidence_refs)),
                },
            ),
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.fi_historical_source_residual.internal.v1",
            "code": self.code.value,
            "subject": self.subject,
            "detail": self.detail,
            "blocking": self.blocking,
            "evidence_refs": list(sorted(self.evidence_refs)),
            "residual_id": self.residual_id,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class FiSourceOccurrenceCrosswalk:
    """Exact occurrence/quote-to-manifestation crosswalk.

    The occurrence and effect ids are supplied by the existing operation
    identity producer.  This adapter only checks that its byte anchor belongs
    to the affecting manifestation and that the quote hash re-derives from the
    caller-owned bytes.
    """

    occurrence_id: str
    effect_id: str
    source_artifact_id: str
    manifestation_id: str
    source_unit_revision_id: str
    byte_offset: int
    byte_len: int
    quote_hash: str
    source_anchor: SourceAnchor

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for name, value in (
            ("occurrence_id", self.occurrence_id),
            ("effect_id", self.effect_id),
            ("source_artifact_id", self.source_artifact_id),
            ("manifestation_id", self.manifestation_id),
            ("source_unit_revision_id", self.source_unit_revision_id),
            ("quote_hash", self.quote_hash),
        ):
            if type(value) is not str or not value.strip():
                raise FiHistoricalSourceBundleError(
                    f"occurrence crosswalk {name} must be non-empty text"
                )
        if type(self.byte_offset) is not int or type(self.byte_len) is not int:
            raise FiHistoricalSourceBundleError(
                "occurrence crosswalk byte coordinates must be exact ints"
            )
        if self.byte_offset < 0 or self.byte_len <= 0:
            raise FiHistoricalSourceBundleError(
                "occurrence crosswalk byte coordinates must be non-negative/non-empty"
            )
        if not _fi_hash(self.quote_hash):
            raise FiHistoricalSourceBundleError(
                "occurrence crosswalk quote_hash must be sha256: plus 64 lowercase hex"
            )
        if type(self.source_anchor) is not SourceAnchor:
            raise FiHistoricalSourceBundleError(
                "occurrence crosswalk source_anchor must be exactly SourceAnchor"
            )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.fi_source_occurrence_crosswalk.internal.v1",
            "occurrence_id": self.occurrence_id,
            "effect_id": self.effect_id,
            "source_artifact_id": self.source_artifact_id,
            "manifestation_id": self.manifestation_id,
            "source_unit_revision_id": self.source_unit_revision_id,
            "byte_offset": self.byte_offset,
            "byte_len": self.byte_len,
            "quote_hash": self.quote_hash,
            "source_anchor": self.source_anchor.as_jsonable(),
            "authorizes_mutation": False,
            "replay_authorized": False,
        }

    @property
    def crosswalk_id(self) -> str:
        return leaf_hash(
            "fi_source_occurrence_crosswalk",
            self.to_canonical_dict(),
        )


@dataclass(frozen=True, slots=True)
class FiHistoricalSourceObservation:
    """Committed manifestation observation projected without raw bytes."""

    work_id: str
    source_role: str
    source_record_id: str
    manifestation_id: str
    raw_witness_hash: str
    availability: str
    locator: str
    fetched_at: str

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.fi_historical_source_observation.internal.v1",
            "work_id": self.work_id,
            "source_role": self.source_role,
            "source_record_id": self.source_record_id,
            "manifestation_id": self.manifestation_id,
            "raw_witness_hash": self.raw_witness_hash,
            "availability": self.availability,
            "locator": self.locator,
            "fetched_at": self.fetched_at,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class FiHistoricalSourceBundle:
    """SM-H1's checked historical source-account/bundle result.

    Optional owner fields are empty only for the explicit blocked/uncheckable
    paths.  A successful result carries both the event-only
    ``SourceHistoryAccount`` and the richer ``SourceAccount``/``SourceHistoryBundle``
    owners; no current selection is supplied and no correction semantics are
    guessed.
    """

    status: FiHistoricalSourceBundleStatus
    affecting_work_id: str
    affected_work_id: str
    affecting_role: str
    affected_role: str
    observations: tuple[FiHistoricalSourceObservation, ...]
    residuals: tuple[FiHistoricalSourceResidual, ...]
    source_history_account: SourceHistoryAccount | None = None
    source_account: SourceAccount | None = None
    source_account_head: SourceAccountHead | None = None
    source_account_expected: SourceAccountExpectedUniverse | None = None
    account_check: SourceAccountCheckResult | None = None
    policy: SourceHistoryPolicy | None = None
    selection: SourceSelectionResult | None = None
    historical_bundle: SourceHistoryBundle | None = None
    historical_check: SourceBundleCheckResult | None = None
    production_adapter: SourceHistoryProductionAdapter | None = None
    occurrence_crosswalk: FiSourceOccurrenceCrosswalk | None = None
    currentness: FiHistoricalCurrentnessStatus = (
        FiHistoricalCurrentnessStatus.NOT_COMPUTED
    )
    correction_semantics: FiHistoricalCorrectionStatus = (
        FiHistoricalCorrectionStatus.NOT_COMPUTED
    )
    declared_source_account_head: SourceAccountHead | None = None
    rule_id: str = FI_HISTORICAL_SOURCE_RULE_ID
    bundle_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.status, FiHistoricalSourceBundleStatus):
            raise FiHistoricalSourceBundleError("historical bundle status is not registered")
        if type(self.observations) is not tuple or any(
            type(item) is not FiHistoricalSourceObservation for item in self.observations
        ):
            raise FiHistoricalSourceBundleError("historical observations must be typed")
        if type(self.residuals) is not tuple or any(
            type(item) is not FiHistoricalSourceResidual for item in self.residuals
        ):
            raise FiHistoricalSourceBundleError("historical residuals must be typed")
        if not isinstance(self.currentness, FiHistoricalCurrentnessStatus):
            raise FiHistoricalSourceBundleError("currentness status is not registered")
        if not isinstance(
            self.correction_semantics, FiHistoricalCorrectionStatus
        ):
            raise FiHistoricalSourceBundleError(
                "correction semantics status is not registered"
            )
        if type(self.rule_id) is not str or not self.rule_id.strip():
            raise FiHistoricalSourceBundleError("historical bundle rule_id is required")
        object.__setattr__(self, "residuals", _fi_unique_residuals(self.residuals))
        object.__setattr__(
            self,
            "bundle_id",
            leaf_hash("fi_historical_source_bundle", self._body(include_id=False)),
        )

    @property
    def valid(self) -> bool:
        """Whether the bounded historical claim still verifies locally."""

        if self.status is not FiHistoricalSourceBundleStatus.CHECKED_HISTORICAL:
            return False
        if any(item.blocking for item in self.residuals):
            return False
        if self.source_account is None or self.source_account_head is None:
            return False
        if self.source_history_account is None or not self.source_history_account.valid():
            return False
        if self.source_account_head != derive_source_account_head(self.source_account):
            return False
        if self.account_check is None or not self.account_check.valid():
            return False
        if self.historical_bundle is None or self.historical_check is None:
            return False
        if self.historical_check.status is not SourceBundleCheckStatus.CHECKABLE:
            return False
        if self.production_adapter is None:
            return False
        if self.occurrence_crosswalk is None:
            return False
        return not any(
            item.blocking for item in verify_fi_historical_source_bundle(self)
        )

    @property
    def account_head(self) -> int | None:
        return (
            self.source_account_head.source_ledger_head
            if self.source_account_head is not None
            else None
        )

    @property
    def source_bundle(self) -> SourceHistoryBundle | None:
        """Compatibility alias for callers using the substrate shorthand."""

        return self.historical_bundle

    def _body(self, *, include_id: bool) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": "lawvm.fi_historical_source_bundle.internal.v1",
            "rule_id": self.rule_id,
            "status": self.status.value,
            "affecting_work_id": self.affecting_work_id,
            "affected_work_id": self.affected_work_id,
            "affecting_role": self.affecting_role,
            "affected_role": self.affected_role,
            "observations": [item.to_canonical_dict() for item in self.observations],
            "source_history_account": (
                {
                    "root": self.source_history_account.root,
                    "head_sequence": self.source_history_account.head_sequence(),
                    "events": [
                        event.to_canonical_dict()
                        for event in self.source_history_account.events
                    ],
                }
                if self.source_history_account is not None
                else None
            ),
            "source_account": (
                {
                    "account_head": self.source_account.head.to_canonical_dict(),
                    "source_record_ids": list(self.source_account.source_record_ids()),
                    "manifestation_ids": sorted(
                        item.manifestation_id() for item in self.source_account.manifestations
                    ),
                    "coordinate_ids": sorted(
                        item.coordinate_id() for item in self.source_account.coordinates
                    ),
                    "revision_ids": sorted(
                        item.revision_id() for item in self.source_account.revisions
                    ),
                    "event_ids": sorted(
                        item.event_id() for item in self.source_account.events
                    ),
                }
                if self.source_account is not None
                else None
            ),
            "source_account_head": (
                self.source_account_head.to_canonical_dict()
                if self.source_account_head is not None
                else None
            ),
            "source_account_expected": (
                self.source_account_expected.to_canonical_dict()
                if self.source_account_expected is not None
                else None
            ),
            "account_check": (
                self.account_check.to_canonical_dict()
                if self.account_check is not None
                else None
            ),
            "policy": self.policy.to_canonical_dict() if self.policy is not None else None,
            "selection": (
                self.selection.to_canonical_dict() if self.selection is not None else None
            ),
            "historical_bundle": (
                self.historical_bundle.to_canonical_dict()
                if self.historical_bundle is not None
                else None
            ),
            "historical_check": (
                self.historical_check.to_canonical_dict()
                if self.historical_check is not None
                else None
            ),
            "production_adapter": (
                self.production_adapter.to_canonical_dict()
                if self.production_adapter is not None
                else None
            ),
            "occurrence_crosswalk": (
                self.occurrence_crosswalk.to_canonical_dict()
                if self.occurrence_crosswalk is not None
                else None
            ),
            "currentness": self.currentness.value,
            "correction_semantics": self.correction_semantics.value,
            "declared_source_account_head": (
                self.declared_source_account_head.to_canonical_dict()
                if self.declared_source_account_head is not None
                else None
            ),
            "residuals": [item.to_canonical_dict() for item in self.residuals],
            "authorizes_mutation": False,
            "replay_authorized": False,
            "grants_execution_permit": False,
        }
        if include_id:
            body["bundle_id"] = self.bundle_id
        return body

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return self._body(include_id=True)


@dataclass(frozen=True, slots=True)
class FiHistoricalSourcePopulationQualification:
    """The fixed two-operation 2026/87 source-history population.

    One source account/head is shared by the two per-occurrence bundles.  The
    bundles differ only in their occurrence crosswalk, so a caller cannot
    qualify one cherry-picked operation or accidentally mint two semantic
    source accounts.  This is an evidence carrier and never replay authority.
    """

    profile_rule_id: str
    affecting_work_id: str
    affected_work_id: str
    occurrences: tuple[FiHistoricalSourceOccurrence, ...]
    bundles: tuple[FiHistoricalSourceBundle, ...]
    source_account: SourceAccount | None
    source_account_head: SourceAccountHead | None
    source_account_expected: SourceAccountExpectedUniverse | None
    account_check: SourceAccountCheckResult | None
    residuals: tuple[FiHistoricalSourceResidual, ...] = ()
    population_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for name in (
            "profile_rule_id",
            "affecting_work_id",
            "affected_work_id",
        ):
            value = getattr(self, name)
            if type(value) is not str or not value.strip() or value != value.strip():
                raise FiHistoricalSourceBundleError(
                    f"historical source population {name} must be exact non-empty text"
                )
        if type(self.occurrences) is not tuple or any(
            type(item) is not FiHistoricalSourceOccurrence for item in self.occurrences
        ):
            raise FiHistoricalSourceBundleError(
                "historical source population occurrences must be typed"
            )
        if type(self.bundles) is not tuple or any(
            type(item) is not FiHistoricalSourceBundle for item in self.bundles
        ):
            raise FiHistoricalSourceBundleError(
                "historical source population bundles must be typed"
            )
        if type(self.residuals) is not tuple or any(
            type(item) is not FiHistoricalSourceResidual for item in self.residuals
        ):
            raise FiHistoricalSourceBundleError(
                "historical source population residuals must be typed"
            )
        object.__setattr__(self, "residuals", _fi_unique_residuals(self.residuals))
        if self.source_account is not None:
            if any(
                bundle.source_account is not self.source_account
                for bundle in self.bundles
                if bundle.source_account is not None
            ):
                raise FiHistoricalSourceBundleError(
                    "population bundles must share one source-account owner"
                )
        if len({item.occurrence_id for item in self.occurrences}) != len(self.occurrences):
            raise FiHistoricalSourceBundleError(
                "historical source population occurrence ids must be unique"
            )
        object.__setattr__(
            self,
            "population_id",
            leaf_hash("fi_historical_source_population", self._body(include_id=False)),
        )

    @property
    def valid(self) -> bool:
        if len(self.occurrences) != 2 or len(self.bundles) != 2:
            return False
        if any(item.blocking for item in self.residuals):
            return False
        if self.source_account is None or self.source_account_head is None:
            return False
        if self.source_account_head != derive_source_account_head(self.source_account):
            return False
        if any(not bundle.valid for bundle in self.bundles):
            return False
        if any(bundle.source_account is not self.source_account for bundle in self.bundles):
            return False
        crosswalks = tuple(
            bundle.occurrence_crosswalk
            for bundle in self.bundles
            if bundle.occurrence_crosswalk is not None
        )
        return len(crosswalks) == 2 and {
            item.occurrence_id for item in crosswalks
        } == {item.occurrence_id for item in self.occurrences}

    def _body(self, *, include_id: bool) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": "lawvm.fi_historical_source_population.internal.v1",
            "profile_rule_id": self.profile_rule_id,
            "affecting_work_id": self.affecting_work_id,
            "affected_work_id": self.affected_work_id,
            "occurrences": [item.to_canonical_dict() for item in self.occurrences],
            "bundles": [
                {
                    "bundle_id": item.bundle_id,
                    "occurrence_crosswalk": (
                        item.occurrence_crosswalk.to_canonical_dict()
                        if item.occurrence_crosswalk is not None
                        else None
                    ),
                }
                for item in self.bundles
            ],
            "source_account": (
                self.source_account.account_head().to_canonical_dict()
                if self.source_account is not None
                else None
            ),
            "source_account_head": (
                self.source_account_head.to_canonical_dict()
                if self.source_account_head is not None
                else None
            ),
            "source_account_expected": (
                self.source_account_expected.to_canonical_dict()
                if self.source_account_expected is not None
                else None
            ),
            "account_check": (
                self.account_check.to_canonical_dict()
                if self.account_check is not None
                else None
            ),
            "residuals": [item.to_canonical_dict() for item in self.residuals],
            "authorizes_mutation": False,
            "replay_authorized": False,
            "grants_execution_permit": False,
        }
        if include_id:
            body["population_id"] = self.population_id
        return body

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return self._body(include_id=True)


def _fi_residual(
    code: FiHistoricalSourceResidualCode,
    subject: str,
    detail: str,
    *,
    blocking: bool = True,
    evidence_refs: tuple[str, ...] = (),
) -> FiHistoricalSourceResidual:
    return FiHistoricalSourceResidual(
        code=code,
        subject=subject,
        detail=detail,
        blocking=blocking,
        evidence_refs=tuple(sorted(evidence_refs)),
    )


def _fi_ordered_inputs(
    observations: tuple[FiHistoricalSourceInput, ...] | list[FiHistoricalSourceInput],
) -> tuple[FiHistoricalSourceInput, ...]:
    if type(observations) not in (tuple, list) or any(
        type(item) is not FiHistoricalSourceInput for item in observations
    ):
        raise FiHistoricalSourceBundleError(
            "observations must be tuple/list of exact FiHistoricalSourceInput values"
        )
    return tuple(
        sorted(
            observations,
            key=lambda item: (
                item.work_id,
                item.role_value,
                item.locator,
                item.fetched_at,
                item.observed_raw_witness_hash or "",
            ),
        )
    )


def _fi_manifestation_parts(
    item: FiHistoricalSourceInput,
    residuals: list[FiHistoricalSourceResidual],
) -> tuple[SourceRecord, SourceManifestation] | None:
    digest = item.observed_raw_witness_hash
    if digest is None:
        residuals.append(
            _fi_residual(
                FiHistoricalSourceResidualCode.SOURCE_DIGEST_MISSING,
                item.work_id,
                "raw bytes are unavailable and no committed raw_witness_hash was supplied",
            )
        )
        return None
    if item.raw_bytes is not None and item.raw_witness_hash is not None:
        if item.raw_witness_hash != digest:
            residuals.append(
                _fi_residual(
                    FiHistoricalSourceResidualCode.BYTE_DIGEST_MISMATCH,
                    item.work_id,
                    "supplied raw_witness_hash does not re-derive from caller-owned bytes",
                )
            )
    if not item.locator.strip() or not item.fetched_at.strip() or not item.media_type.strip():
        residuals.append(
            _fi_residual(
                FiHistoricalSourceResidualCode.SOURCE_METADATA_MISSING,
                item.work_id,
                "locator, fetched_at, and media_type are required source observations",
            )
        )
        return None
    record = SourceRecord(
        jurisdiction="fi",
        keeper="finlex",
        logical_kind=LogicalKind.ACT_XML,
        logical_key=item.work_id,
        work_id_hint=item.work_id,
    )
    manifestation = SourceManifestation(
        source_record_id=record.source_record_id(),
        raw_witness_hash=digest,
        media_type=item.media_type,
        fetched_at=item.fetched_at,
        locator=Locator(
            scheme="farchive",
            value=item.locator,
            byte_count=len(item.raw_bytes) if item.raw_bytes is not None else None,
        ),
        availability=item.availability_value,
    )
    return record, manifestation


def _fi_verify_occurrence_anchor(
    occurrence: FiHistoricalSourceOccurrence | None,
    affecting: FiHistoricalSourceInput,
    residuals: list[FiHistoricalSourceResidual],
) -> bool:
    if occurrence is None:
        residuals.append(
            _fi_residual(
                FiHistoricalSourceResidualCode.ANCHOR_MISSING,
                affecting.work_id,
                "the exact production occurrence/source anchor was not supplied",
            )
        )
        return False
    anchor = occurrence.source_anchor
    if anchor is None:
        residuals.append(
            _fi_residual(
                FiHistoricalSourceResidualCode.ANCHOR_MISSING,
                occurrence.occurrence_id,
                "the existing FI production operation has no byte source anchor",
            )
        )
        return False
    if anchor.source_artifact_id != affecting.work_id:
        residuals.append(
            _fi_residual(
                FiHistoricalSourceResidualCode.ANCHOR_ARTIFACT_MISMATCH,
                occurrence.occurrence_id,
                "source anchor artifact does not equal the affecting work id",
                evidence_refs=(anchor.source_artifact_id, affecting.work_id),
            )
        )
        return False
    if affecting.raw_bytes is None:
        residuals.append(
            _fi_residual(
                FiHistoricalSourceResidualCode.BYTES_UNAVAILABLE,
                occurrence.occurrence_id,
                "source anchor cannot be re-verified because affecting bytes are unavailable",
                blocking=False,
                evidence_refs=(affecting.work_id,),
            )
        )
        return False
    end = anchor.byte_offset + anchor.byte_len
    if anchor.byte_offset < 0 or anchor.byte_len <= 0 or end > len(affecting.raw_bytes):
        residuals.append(
            _fi_residual(
                FiHistoricalSourceResidualCode.ANCHOR_RANGE_INVALID,
                occurrence.occurrence_id,
                "source anchor byte span lies outside the affecting artifact",
            )
        )
        return False
    quote = affecting.raw_bytes[anchor.byte_offset:end]
    if _fi_sha256(quote) != anchor.quote_hash:
        residuals.append(
            _fi_residual(
                FiHistoricalSourceResidualCode.ANCHOR_QUOTE_MISMATCH,
                occurrence.occurrence_id,
                "source anchor quote_hash does not re-derive from exact affecting bytes",
                evidence_refs=(anchor.quote_hash, _fi_sha256(quote)),
            )
        )
        return False
    return True


def _fi_empty_bundle(
    *,
    profile: _FiHistoricalSourceProfile,
    observations: tuple[FiHistoricalSourceInput, ...],
    residuals: list[FiHistoricalSourceResidual],
    occurrence: FiHistoricalSourceOccurrence | None,
    declared_source_account_head: SourceAccountHead | None,
) -> FiHistoricalSourceBundle:
    projected = tuple(
        FiHistoricalSourceObservation(
            work_id=item.work_id,
            source_role=item.role_value,
            source_record_id="",
            manifestation_id="",
            raw_witness_hash=item.observed_raw_witness_hash or "",
            availability=item.availability_value,
            locator=item.locator,
            fetched_at=item.fetched_at,
        )
        for item in observations
    )
    return FiHistoricalSourceBundle(
        status=(
            FiHistoricalSourceBundleStatus.UNCHECKABLE
            if any(item.code is FiHistoricalSourceResidualCode.BYTES_UNAVAILABLE for item in residuals)
            else FiHistoricalSourceBundleStatus.BLOCKED
        ),
        affecting_work_id=profile.affecting_work_id,
        affected_work_id=profile.affected_work_id,
        affecting_role=(
            next((item.role_value for item in observations if item.work_id == profile.affecting_work_id), "")
        ),
        affected_role=(
            next((item.role_value for item in observations if item.work_id == profile.affected_work_id), "")
        ),
        observations=projected,
        residuals=tuple(residuals),
        occurrence_crosswalk=None,
        declared_source_account_head=declared_source_account_head,
        rule_id=profile.rule_id,
    )


def _build_fi_historical_source_bundle_for_profile(
    observations: tuple[FiHistoricalSourceInput, ...] | list[FiHistoricalSourceInput],
    *,
    profile: _FiHistoricalSourceProfile,
    occurrence: FiHistoricalSourceOccurrence | None,
    declared_source_account_head: SourceAccountHead | None = None,
    declared_source_account_expected: SourceAccountExpectedUniverse | None = None,
) -> FiHistoricalSourceBundle:
    """Build one exact, read-only FI historical source witness profile.

    This function consumes source bytes and the existing source-anchor
    occurrence; it does not parse legal prose, infer correction semantics, or
    select a current source.  Input order is not semantic: event sequence and
    all emitted roots are derived from stable source identities.
    """

    ordered = _fi_ordered_inputs(observations)
    residuals: list[FiHistoricalSourceResidual] = []
    expected = {
        profile.affecting_work_id: profile.affecting_role,
        profile.affected_work_id: profile.affected_role,
    }
    if len(ordered) != 2:
        residuals.append(
            _fi_residual(
                FiHistoricalSourceResidualCode.INPUT_COUNT,
                profile.rule_id,
                "the bounded witness requires exactly one affecting and one affected observation",
            )
        )
    seen_keys: set[tuple[str, str, str, str, str]] = set()
    seen_work_ids: set[str] = set()
    for item in ordered:
        key = (
            item.work_id,
            item.role_value,
            item.locator,
            item.fetched_at,
            item.observed_raw_witness_hash or "",
        )
        if key in seen_keys or item.work_id in seen_work_ids:
            residuals.append(
                _fi_residual(
                    FiHistoricalSourceResidualCode.DUPLICATE_OBSERVATION,
                    item.work_id,
                    "the same manifestation observation was supplied more than once",
                )
            )
        seen_keys.add(key)
        seen_work_ids.add(item.work_id)
        expected_role = expected.get(item.work_id)
        if expected_role is None:
            residuals.append(
                _fi_residual(
                    FiHistoricalSourceResidualCode.WORK_ID_MISMATCH,
                    item.work_id,
                    "source observation is outside the pinned FI historical witness profile",
                )
            )
        elif not item.role_value:
            residuals.append(
                _fi_residual(
                    FiHistoricalSourceResidualCode.ROLE_MISSING,
                    item.work_id,
                    "the source role is required and may not be inferred from the work id",
                )
            )
        elif item.role_value != expected_role:
            residuals.append(
                _fi_residual(
                    FiHistoricalSourceResidualCode.ROLE_MISMATCH,
                    item.work_id,
                    f"expected source role {expected_role!r}, observed {item.role_value!r}",
                )
            )
    by_work: dict[str, FiHistoricalSourceInput] = {}
    for item in ordered:
        if item.work_id in by_work:
            continue
        by_work[item.work_id] = item
    if set(by_work) != set(expected):
        residuals.append(
            _fi_residual(
                FiHistoricalSourceResidualCode.WORK_ID_MISMATCH,
                profile.rule_id,
                "both pinned affecting and affected work ids must be observed exactly once",
            )
        )
    affecting = by_work.get(profile.affecting_work_id)
    affected = by_work.get(profile.affected_work_id)
    if affecting is None or affected is None:
        return _fi_empty_bundle(
            profile=profile,
            observations=ordered,
            residuals=residuals,
            occurrence=occurrence,
            declared_source_account_head=declared_source_account_head,
        )
    if not affecting.role_value or not affected.role_value:
        # A missing role is a typed source-plane residual, not a reason to
        # invent a substrate role merely to make the account constructor run.
        return _fi_empty_bundle(
            profile=profile,
            observations=ordered,
            residuals=residuals,
            occurrence=occurrence,
            declared_source_account_head=declared_source_account_head,
        )
    if (
        affecting.raw_bytes is not None
        and affected.raw_bytes is not None
        and affecting.raw_bytes == affected.raw_bytes
    ):
        residuals.append(
            _fi_residual(
                FiHistoricalSourceResidualCode.SAME_BYTES_TWO_OBSERVATIONS,
                profile.rule_id,
                "distinct affecting/affected observations carry identical bytes; they are not deduplicated",
            )
        )
    if occurrence is None:
        residuals.append(
            _fi_residual(
                FiHistoricalSourceResidualCode.OCCURRENCE_ID_MISSING,
                profile.rule_id,
                "the existing operation occurrence/effect crosswalk is required",
            )
        )
    else:
        _fi_verify_occurrence_anchor(occurrence, affecting, residuals)

    parts: list[tuple[SourceRecord, SourceManifestation]] = []
    for item in (affecting, affected):
        part = _fi_manifestation_parts(item, residuals)
        if part is None:
            return _fi_empty_bundle(
                profile=profile,
                observations=ordered,
                residuals=residuals,
                occurrence=occurrence,
                declared_source_account_head=declared_source_account_head,
            )
        parts.append(part)
    affecting_record, affecting_manifestation = parts[0]
    affected_record, affected_manifestation = parts[1]

    anchor_ok = not any(
        item.code
        in {
            FiHistoricalSourceResidualCode.ANCHOR_MISSING,
            FiHistoricalSourceResidualCode.ANCHOR_ARTIFACT_MISMATCH,
            FiHistoricalSourceResidualCode.ANCHOR_RANGE_INVALID,
            FiHistoricalSourceResidualCode.ANCHOR_QUOTE_MISMATCH,
            FiHistoricalSourceResidualCode.BYTES_UNAVAILABLE,
        }
        for item in residuals
    )

    coordinates: list[SourceUnitCoordinate] = []
    revisions: list[SourceUnitRevision] = []
    manifestations = (affecting_manifestation, affected_manifestation)
    records = (affecting_record, affected_record)
    for record, manifestation, item in (
        (affecting_record, affecting_manifestation, affecting),
        (affected_record, affected_manifestation, affected),
    ):
        coordinate = SourceUnitCoordinate(
            source_record_id=record.source_record_id(),
            work_id=item.work_id,
            unit_kind="fi_xml_source",
            unit_key="whole-artifact",
            source_role=item.role_value,
        )
        coordinates.append(coordinate)
        source_anchor_hash = manifestation.raw_witness_hash
        if (
            item is affecting
            and occurrence is not None
            and occurrence.source_anchor is not None
            and anchor_ok
        ):
            source_anchor_hash = occurrence.source_anchor.quote_hash
        revisions.append(
            SourceUnitRevision(
                coordinate_id=coordinate.coordinate_id(),
                manifestation_id=manifestation.manifestation_id(),
                extraction_profile_id=profile.extraction_profile_id,
                semantic_text_hash=manifestation.raw_witness_hash,
                structure_root=leaf_hash(
                    "fi_source_structure_observation",
                    {"raw_witness_hash": manifestation.raw_witness_hash},
                ),
                semantic_metadata_root=leaf_hash(
                    "fi_source_metadata_observation",
                    {"work_id": item.work_id, "source_role": item.role_value},
                ),
                source_anchor_hash=source_anchor_hash,
                extraction_basis="raw_bytes_observation",
                source_evidence_refs=(record.source_record_id(), manifestation.manifestation_id()),
            )
        )

    event_rows: list[ManifestationObservationEvent] = []
    for sequence, (record, manifestation) in enumerate(
        sorted(zip(records, manifestations, strict=True), key=lambda pair: pair[0].source_record_id()),
        start=1,
    ):
        refs = (record.source_record_id(), manifestation.manifestation_id())
        event_rows.append(
            ManifestationObservationEvent(
                account_seq=sequence,
                source_record_id=record.source_record_id(),
                manifestation_id=manifestation.manifestation_id(),
                source_evidence_refs=refs,
            )
        )
    source_account = SourceAccount(
        records=tuple(sorted(records, key=lambda item: item.source_record_id())),
        manifestations=tuple(sorted(manifestations, key=lambda item: item.manifestation_id())),
        coordinates=tuple(sorted(coordinates, key=lambda item: item.coordinate_id())),
        revisions=tuple(sorted(revisions, key=lambda item: item.revision_id())),
        events=tuple(event_rows),
    )
    source_account_head = source_account.account_head()
    if declared_source_account_head is not None and declared_source_account_head != source_account_head:
        residuals.append(
            _fi_residual(
                FiHistoricalSourceResidualCode.FORGED_HEAD,
                profile.rule_id,
                "declared SourceAccountHead does not match the freshly derived source-account head",
                evidence_refs=(
                    declared_source_account_head.source_account_root,
                    source_account_head.source_account_root,
                ),
            )
        )

    # Keep the checker population as a separate declaration over the source
    # observations and their primitive projections.  It deliberately does not
    # read ``source_account.source_*_ids``; the checker therefore still detects
    # a future account-construction omission.  The retained expected head is a
    # comparison fact, not an authority-bearing permit.
    expected_universe = SourceAccountExpectedUniverse(
        source_record_ids=tuple(item.source_record_id() for item in sorted(records, key=lambda row: row.source_record_id())),
        manifestation_ids=tuple(item.manifestation_id() for item in sorted(manifestations, key=lambda row: row.manifestation_id())),
        coordinate_ids=tuple(item.coordinate_id() for item in sorted(coordinates, key=lambda row: row.coordinate_id())),
        revision_ids=tuple(item.revision_id() for item in sorted(revisions, key=lambda row: row.revision_id())),
        delta_account_ids=(),
        correction_event_ids=(),
        events=tuple(
            SourceAccountExpectedEvent(event.account_seq, event.event_id())
            for event in event_rows
        ),
        expected_head=source_account_head,
    )
    if (
        declared_source_account_expected is not None
        and declared_source_account_expected != expected_universe
    ):
        residuals.append(
            _fi_residual(
                FiHistoricalSourceResidualCode.EXPECTED_UNIVERSE_MISMATCH,
                profile.rule_id,
                "declared SourceAccountExpectedUniverse does not match the exact source population",
                evidence_refs=(
                    leaf_hash("fi_expected_source_universe", declared_source_account_expected.to_canonical_dict()),
                    leaf_hash("fi_expected_source_universe", expected_universe.to_canonical_dict()),
                ),
            )
        )
    account_check = check_source_account(
        SourceAccountCheckInput(account=source_account, expected=expected_universe)
    )
    if not account_check.valid():
        residuals.append(
            _fi_residual(
                FiHistoricalSourceResidualCode.ACCOUNT_CHECK_FAILED,
                profile.rule_id,
                "independent source-account checker did not verify the declared primitive population",
                evidence_refs=tuple(item.residual_id for item in account_check.issues),
            )
        )

    source_history_events_list: list[EventEnvelope] = []
    for event in event_rows:
        source_history_events_list.append(
            EventEnvelope.create(
                sequence=event.account_seq,
                kind=event.kind.value,
                subject_id=event.manifestation_id,
                payload=event.to_canonical_dict(),
                predecessor=(
                    source_history_events_list[-1].event_id
                    if source_history_events_list
                    else None
                ),
            )
        )
    source_history_events = tuple(source_history_events_list)
    source_history_account = SourceHistoryAccount(events=source_history_events)
    residuals.extend(
        _fi_residual(
            FiHistoricalSourceResidualCode.ACCOUNT_CHECK_FAILED,
            "source_history_account",
            "event-only source-history account has residuals",
            evidence_refs=tuple(item.residual_id for item in source_history_account.residuals),
        )
        for _ in (source_history_account.residuals,)
        if source_history_account.residuals
    )

    policy = SourceHistoryPolicy(
        policy_id=profile.policy_id,
        mode=SourcePolicyMode.PINNED,
        require_available_bytes=True,
        require_complete_delta=True,
        comparison_only=False,
    )
    pinned = PinnedSelection(
        manifestations=tuple(
            SourceMembership(record.source_record_id(), manifestation.manifestation_id())
            for record, manifestation in sorted(
                zip(records, manifestations, strict=True), key=lambda pair: pair[0].source_record_id()
            )
        ),
        revisions=tuple(
            RevisionMembership(coordinate.coordinate_id(), revision.revision_id())
            for coordinate in sorted(coordinates, key=lambda row: row.coordinate_id())
            for revision in revisions
            if revision.coordinate_id == coordinate.coordinate_id()
        ),
        correction_event_ids=(),
    )
    selection = select_sources(source_account, policy, pinned=pinned)
    historical_bundle: SourceHistoryBundle | None = None
    historical_check: SourceBundleCheckResult | None = None
    production_adapter: SourceHistoryProductionAdapter | None = None
    if selection.status is SourceSelectionStatus.SELECTED:
        historical_bundle = freeze_bundle(
            selection,
            corpus_version=profile.corpus_version,
            checkable_under_policy=policy,
            comparison_only=False,
        )
        historical_check = check_bundle(source_account, historical_bundle, policy)
        if historical_check.status is not SourceBundleCheckStatus.CHECKABLE:
            residuals.append(
                _fi_residual(
                    FiHistoricalSourceResidualCode.BUNDLE_CHECK_FAILED,
                    historical_bundle.bundle_id(),
                    "historical source bundle did not pass the substrate bundle checker",
                    evidence_refs=tuple(item.residual_id for item in historical_check.residuals),
                )
            )
        production_adapter = build_source_history_production_adapter(
            source_account,
            policy,
            selection=selection,
            historical_bundle=historical_bundle,
            changes=(),
        )
    else:
        residuals.extend(
            _fi_residual(
                FiHistoricalSourceResidualCode.BYTES_UNAVAILABLE,
                item.subject,
                item.detail,
                blocking=False,
                evidence_refs=item.source_evidence_refs,
            )
            for item in selection.residuals
            if item.code.value in {"source_policy_missing_bytes", "source_policy_unknown_availability"}
        )

    occurrence_crosswalk: FiSourceOccurrenceCrosswalk | None = None
    if occurrence is not None and occurrence.source_anchor is not None and anchor_ok:
        anchor = occurrence.source_anchor
        affecting_revision = next(
            revision
            for revision in revisions
            if revision.manifestation_id == affecting_manifestation.manifestation_id()
        )
        occurrence_crosswalk = FiSourceOccurrenceCrosswalk(
            occurrence_id=occurrence.occurrence_id,
            effect_id=occurrence.effect_id,
            source_artifact_id=anchor.source_artifact_id,
            manifestation_id=affecting_manifestation.manifestation_id(),
            source_unit_revision_id=affecting_revision.revision_id(),
            byte_offset=anchor.byte_offset,
            byte_len=anchor.byte_len,
            quote_hash=anchor.quote_hash,
            source_anchor=anchor,
        )

    residuals.extend(
        (
            _fi_residual(
                FiHistoricalSourceResidualCode.CURRENTNESS_NOT_COMPUTED,
                profile.rule_id,
                "no current source selection was supplied; historical currentness remains not_computed",
                blocking=False,
            ),
            _fi_residual(
                FiHistoricalSourceResidualCode.CORRECTION_NOT_COMPUTED,
                profile.rule_id,
                "no correction instrument or transition semantics were supplied; correction status remains not_computed",
                blocking=False,
            ),
        )
    )
    blocking = any(item.blocking for item in residuals)
    uncheckable = selection.status is SourceSelectionStatus.UNCHECKABLE
    status = (
        FiHistoricalSourceBundleStatus.BLOCKED
        if blocking
        else FiHistoricalSourceBundleStatus.UNCHECKABLE
        if uncheckable
        else FiHistoricalSourceBundleStatus.CHECKED_HISTORICAL
    )
    projected_observations = tuple(
        FiHistoricalSourceObservation(
            work_id=item.work_id,
            source_role=item.role_value,
            source_record_id=record.source_record_id(),
            manifestation_id=manifestation.manifestation_id(),
            raw_witness_hash=manifestation.raw_witness_hash,
            availability=manifestation.availability,
            locator=manifestation.locator.value,
            fetched_at=manifestation.fetched_at,
        )
        for item, (record, manifestation) in zip(
            (affecting, affected),
            (parts[0], parts[1]),
            strict=True,
        )
    )
    return FiHistoricalSourceBundle(
        status=status,
        affecting_work_id=profile.affecting_work_id,
        affected_work_id=profile.affected_work_id,
        affecting_role=affecting.role_value,
        affected_role=affected.role_value,
        observations=projected_observations,
        residuals=tuple(residuals),
        source_history_account=source_history_account,
        source_account=source_account,
        source_account_head=source_account_head,
        source_account_expected=expected_universe,
        account_check=account_check,
        policy=policy,
        selection=selection,
        historical_bundle=historical_bundle,
        historical_check=historical_check,
        production_adapter=production_adapter,
        occurrence_crosswalk=occurrence_crosswalk,
        declared_source_account_head=declared_source_account_head,
        rule_id=profile.rule_id,
    )


def build_fi_historical_source_bundle(
    observations: tuple[FiHistoricalSourceInput, ...] | list[FiHistoricalSourceInput],
    *,
    occurrence: FiHistoricalSourceOccurrence | None,
    declared_source_account_head: SourceAccountHead | None = None,
    corpus_version: str = FI_HISTORICAL_SOURCE_CORPUS_VERSION,
    policy_id: str = FI_HISTORICAL_SOURCE_POLICY_ID,
) -> FiHistoricalSourceBundle:
    """Build the legacy fixed ``2022/526 → 2021/978`` source witness.

    ``corpus_version`` and ``policy_id`` remain compatibility keyword
    arguments, but they cannot turn this wrapper into a caller-selected work
    pair.  The registered historical profile still fixes both source ids and
    its rule identity; changing either compatibility label is retained as an
    explicit source policy value without changing the profile's identity.
    """

    if type(corpus_version) is not str or not corpus_version.strip():
        raise FiHistoricalSourceBundleError("corpus_version must be non-empty text")
    if type(policy_id) is not str or not policy_id.strip():
        raise FiHistoricalSourceBundleError("policy_id must be non-empty text")
    profile = _FI_HISTORICAL_PROFILE
    if corpus_version != profile.corpus_version or policy_id != profile.policy_id:
        # Preserve the historical public knobs without permitting the wrapper
        # to become a generic profile constructor.  The old code allowed these
        # labels for test fixtures; a distinct profile is required for any new
        # source pair.
        profile = _FiHistoricalSourceProfile(
            affecting_work_id=profile.affecting_work_id,
            affected_work_id=profile.affected_work_id,
            rule_id=profile.rule_id,
            policy_id=policy_id,
            corpus_version=corpus_version,
            extraction_profile_id=profile.extraction_profile_id,
            affecting_role=profile.affecting_role,
            affected_role=profile.affected_role,
        )
    return _build_fi_historical_source_bundle_for_profile(
        observations,
        profile=profile,
        occurrence=occurrence,
        declared_source_account_head=declared_source_account_head,
    )


def _fi_shared_occurrence_crosswalk(
    bundle: FiHistoricalSourceBundle,
    occurrence: FiHistoricalSourceOccurrence,
    affecting: FiHistoricalSourceInput,
    residuals: list[FiHistoricalSourceResidual],
) -> FiSourceOccurrenceCrosswalk | None:
    """Project a second occurrence onto the first bundle's one account."""

    if not _fi_verify_occurrence_anchor(occurrence, affecting, residuals):
        return None
    anchor = occurrence.source_anchor
    account = bundle.source_account
    if anchor is None or account is None:
        return None
    affecting_observation = next(
        (
            item
            for item in bundle.observations
            if item.work_id == bundle.affecting_work_id
        ),
        None,
    )
    if affecting_observation is None:
        residuals.append(
            _fi_residual(
                FiHistoricalSourceResidualCode.WORK_ID_MISMATCH,
                bundle.bundle_id,
                "shared source-account projection has no affecting manifestation observation",
            )
        )
        return None
    affecting_revision = next(
        (
            revision
            for revision in account.revisions
            if revision.manifestation_id == affecting_observation.manifestation_id
        ),
        None,
    )
    if affecting_revision is None:
        residuals.append(
            _fi_residual(
                FiHistoricalSourceResidualCode.ACCOUNT_CHECK_FAILED,
                bundle.bundle_id,
                "shared source-account projection has no affecting revision",
            )
        )
        return None
    return FiSourceOccurrenceCrosswalk(
        occurrence_id=occurrence.occurrence_id,
        effect_id=occurrence.effect_id,
        source_artifact_id=anchor.source_artifact_id,
        manifestation_id=affecting_observation.manifestation_id,
        source_unit_revision_id=affecting_revision.revision_id(),
        byte_offset=anchor.byte_offset,
        byte_len=anchor.byte_len,
        quote_hash=anchor.quote_hash,
        source_anchor=anchor,
    )


def _fi_blocked_source_population(
    residuals: tuple[FiHistoricalSourceResidual, ...] | list[FiHistoricalSourceResidual],
    *,
    occurrences: tuple[FiHistoricalSourceOccurrence, ...] = (),
) -> FiHistoricalSourcePopulationQualification:
    return FiHistoricalSourcePopulationQualification(
        profile_rule_id=_FI_2026_87_PROFILE.rule_id,
        affecting_work_id=_FI_2026_87_PROFILE.affecting_work_id,
        affected_work_id=_FI_2026_87_PROFILE.affected_work_id,
        occurrences=occurrences,
        bundles=(),
        source_account=None,
        source_account_head=None,
        source_account_expected=None,
        account_check=None,
        residuals=tuple(residuals),
    )


def build_fi_2026_87_source_history_population(
    *,
    affecting_bytes: bytes | None,
    affected_bytes: bytes | None,
    operations: tuple[LegalOperation, ...] | list[LegalOperation],
    affecting_locator: str,
    affected_locator: str,
    affecting_fetched_at: str,
    affected_fetched_at: str,
    affecting_source_role: SourceRole | str | None = SourceRole.AMENDMENT,
    affected_source_role: SourceRole | str | None = SourceRole.ENACTED,
    affecting_availability: Availability | str | None = None,
    affected_availability: Availability | str | None = None,
    declared_source_account_head: SourceAccountHead | None = None,
    declared_source_account_expected: SourceAccountExpectedUniverse | None = None,
) -> FiHistoricalSourcePopulationQualification:
    """Qualify the complete fixed 2026/87 two-operation source population.

    The operation tuple is an unordered population: both exact operations are
    required, sorted by their intrinsic occurrence/effect ids, and projected
    onto one shared source account.  No tuple position, source-group label, or
    caller-selected profile can qualify a singleton.
    """

    if type(operations) not in (tuple, list) or any(
        type(item) is not LegalOperation for item in operations
    ):
        raise FiHistoricalSourceBundleError(
            "operations must be tuple/list of exact LegalOperation values"
        )
    if type(declared_source_account_head) not in (SourceAccountHead, type(None)):
        raise FiHistoricalSourceBundleError(
            "declared_source_account_head must be SourceAccountHead or None"
        )
    if type(declared_source_account_expected) not in (
        SourceAccountExpectedUniverse,
        type(None),
    ):
        raise FiHistoricalSourceBundleError(
            "declared_source_account_expected must be SourceAccountExpectedUniverse or None"
        )
    residuals: list[FiHistoricalSourceResidual] = []
    if len(operations) != 2:
        residuals.append(
            _fi_residual(
                FiHistoricalSourceResidualCode.INPUT_COUNT,
                _FI_2026_87_PROFILE.rule_id,
                "the fixed 2026/87 witness requires exactly two complete operations",
            )
        )
    affecting_role = _fi_role_value(affecting_source_role)
    affected_role = _fi_role_value(affected_source_role)
    if not affecting_role:
        residuals.append(
            _fi_residual(
                FiHistoricalSourceResidualCode.ROLE_MISSING,
                _FI_2026_87_PROFILE.affecting_work_id,
                "the fixed 2026/87 affecting source role is required",
            )
        )
    elif affecting_role != _FI_2026_87_PROFILE.affecting_role:
        residuals.append(
            _fi_residual(
                FiHistoricalSourceResidualCode.ROLE_MISMATCH,
                _FI_2026_87_PROFILE.affecting_work_id,
                "the fixed 2026/87 affecting source role must be amendment",
            )
        )
    if not affected_role:
        residuals.append(
            _fi_residual(
                FiHistoricalSourceResidualCode.ROLE_MISSING,
                _FI_2026_87_PROFILE.affected_work_id,
                "the fixed 2023/127 affected source role is required",
            )
        )
    elif affected_role != _FI_2026_87_PROFILE.affected_role:
        residuals.append(
            _fi_residual(
                FiHistoricalSourceResidualCode.ROLE_MISMATCH,
                _FI_2026_87_PROFILE.affected_work_id,
                "the fixed 2023/127 affected source role must be enacted",
            )
        )
    for work_id, locator in (
        (_FI_2026_87_PROFILE.affecting_work_id, affecting_locator),
        (_FI_2026_87_PROFILE.affected_work_id, affected_locator),
    ):
        if type(locator) is not str or not locator.strip() or work_id not in locator:
            residuals.append(
                _fi_residual(
                    FiHistoricalSourceResidualCode.SOURCE_METADATA_MISSING,
                    work_id,
                    "the fixed source profile requires a locator carrying its registered work id",
                )
            )

    projected: list[tuple[str, str, FiHistoricalSourceOccurrence]] = []
    seen_occurrences: set[str] = set()
    seen_effects: set[str] = set()
    for operation in operations:
        source = operation.source
        if source is None or source.statute_id != _FI_2026_87_PROFILE.affecting_work_id:
            residuals.append(
                _fi_residual(
                    FiHistoricalSourceResidualCode.WORK_ID_MISMATCH,
                    operation.op_id,
                    "every operation must be sourced by the registered 2026/87 affecting act",
                )
            )
            continue
        projection = project_operation_identity(operation)
        if projection.effect_id in (None, ""):
            residuals.append(
                _fi_residual(
                    FiHistoricalSourceResidualCode.EFFECT_ID_MISSING,
                    operation.op_id,
                    "operation identity projection did not produce an effect id",
                )
            )
            continue
        if projection.occurrence_id in (None, ""):
            residuals.append(
                _fi_residual(
                    FiHistoricalSourceResidualCode.OCCURRENCE_ID_MISSING,
                    operation.op_id,
                    "operation identity projection did not produce an occurrence id",
                )
            )
            continue
        if projection.residuals:
            residuals.append(
                _fi_residual(
                    FiHistoricalSourceResidualCode.INPUT_TYPE,
                    operation.op_id,
                    "operation identity projection carries residuals and cannot enter the source population",
                    evidence_refs=tuple(str(item.code) for item in projection.residuals),
                )
            )
            continue
        if projection.occurrence_id in seen_occurrences:
            residuals.append(
                _fi_residual(
                    FiHistoricalSourceResidualCode.DUPLICATE_OBSERVATION,
                    projection.occurrence_id,
                    "the fixed source population contains a duplicate occurrence id",
                )
            )
            continue
        if projection.effect_id in seen_effects:
            residuals.append(
                _fi_residual(
                    FiHistoricalSourceResidualCode.DUPLICATE_OBSERVATION,
                    projection.effect_id,
                    "the fixed source population contains a duplicate effect id",
                )
            )
            continue
        anchor = source.source_anchor
        if anchor is None:
            residuals.append(
                _fi_residual(
                    FiHistoricalSourceResidualCode.ANCHOR_MISSING,
                    projection.occurrence_id,
                    "each fixed population operation must carry the production byte anchor",
                )
            )
            continue
        if anchor.source_artifact_id != _FI_2026_87_PROFILE.affecting_work_id:
            residuals.append(
                _fi_residual(
                    FiHistoricalSourceResidualCode.ANCHOR_ARTIFACT_MISMATCH,
                    projection.occurrence_id,
                    "operation source anchor must belong to the registered 2026/87 artifact",
                    evidence_refs=(
                        anchor.source_artifact_id,
                        _FI_2026_87_PROFILE.affecting_work_id,
                    ),
                )
            )
            continue
        seen_occurrences.add(projection.occurrence_id)
        seen_effects.add(projection.effect_id)
        projected.append(
            (
                projection.occurrence_id,
                projection.effect_id,
                FiHistoricalSourceOccurrence(
                    occurrence_id=projection.occurrence_id,
                    effect_id=projection.effect_id,
                    source_anchor=anchor,
                ),
            )
        )

    if residuals or len(projected) != 2:
        return _fi_blocked_source_population(residuals)

    ordered = tuple(sorted(projected, key=lambda item: (item[0], item[1])))
    occurrences = tuple(item[2] for item in ordered)
    inputs = (
        FiHistoricalSourceInput(
            work_id=_FI_2026_87_PROFILE.affecting_work_id,
            source_role=affecting_role,
            raw_bytes=affecting_bytes,
            locator=affecting_locator,
            fetched_at=affecting_fetched_at,
            availability=affecting_availability,
        ),
        FiHistoricalSourceInput(
            work_id=_FI_2026_87_PROFILE.affected_work_id,
            source_role=affected_role,
            raw_bytes=affected_bytes,
            locator=affected_locator,
            fetched_at=affected_fetched_at,
            availability=affected_availability,
        ),
    )
    affecting = inputs[0]
    first_bundle = _build_fi_historical_source_bundle_for_profile(
        inputs,
        profile=_FI_2026_87_PROFILE,
        occurrence=occurrences[0],
        declared_source_account_head=declared_source_account_head,
        declared_source_account_expected=declared_source_account_expected,
    )
    second_residuals: list[FiHistoricalSourceResidual] = []
    second_crosswalk = _fi_shared_occurrence_crosswalk(
        first_bundle,
        occurrences[1],
        affecting,
        second_residuals,
    )
    residuals.extend(first_bundle.residuals)
    residuals.extend(second_residuals)
    second_bundle = replace(first_bundle, occurrence_crosswalk=second_crosswalk)
    return FiHistoricalSourcePopulationQualification(
        profile_rule_id=_FI_2026_87_PROFILE.rule_id,
        affecting_work_id=_FI_2026_87_PROFILE.affecting_work_id,
        affected_work_id=_FI_2026_87_PROFILE.affected_work_id,
        occurrences=occurrences,
        bundles=(first_bundle, second_bundle),
        source_account=first_bundle.source_account,
        source_account_head=first_bundle.source_account_head,
        source_account_expected=first_bundle.source_account_expected,
        account_check=first_bundle.account_check,
        residuals=tuple(residuals),
    )


def build_fi_historical_source_bundle_from_operation(
    *,
    affecting_bytes: bytes | None,
    affected_bytes: bytes | None,
    operation: LegalOperation,
    affecting_locator: str,
    affected_locator: str,
    affecting_fetched_at: str,
    affected_fetched_at: str,
    affecting_availability: Availability | str | None = None,
    affected_availability: Availability | str | None = None,
    declared_source_account_head: SourceAccountHead | None = None,
) -> FiHistoricalSourceBundle:
    """Bind one operation from the existing FI source-anchor production path.

    The operation has already been parsed/lowered by the frontend.  This
    helper only reads its typed ``OperationSource.source_anchor`` and existing
    operation-identity projection; it never rescans source prose or mints a
    fallback occurrence identity.
    """

    if type(operation) is not LegalOperation:
        raise FiHistoricalSourceBundleError("operation must be exactly LegalOperation")
    source = operation.source
    if source is None:
        raise FiHistoricalSourceBundleError(
            "production operation has no typed OperationSource"
        )
    projection = project_operation_identity(operation)
    if projection.occurrence_id is None:
        raise FiHistoricalSourceBundleError(
            "production operation did not produce a typed occurrence identity"
        )
    occurrence = FiHistoricalSourceOccurrence(
        occurrence_id=projection.occurrence_id,
        effect_id=projection.effect_id,
        source_anchor=source.source_anchor,
    )
    return build_fi_historical_source_bundle(
        (
            FiHistoricalSourceInput(
                work_id=FI_HISTORICAL_AFFECTING_WORK_ID,
                source_role=SourceRole.AMENDMENT,
                raw_bytes=affecting_bytes,
                locator=affecting_locator,
                fetched_at=affecting_fetched_at,
                availability=affecting_availability,
            ),
            FiHistoricalSourceInput(
                work_id=FI_HISTORICAL_AFFECTED_WORK_ID,
                source_role=SourceRole.ENACTED,
                raw_bytes=affected_bytes,
                locator=affected_locator,
                fetched_at=affected_fetched_at,
                availability=affected_availability,
            ),
        ),
        occurrence=occurrence,
        declared_source_account_head=declared_source_account_head,
    )


def verify_fi_historical_source_bundle(
    bundle: FiHistoricalSourceBundle,
) -> tuple[FiHistoricalSourceResidual, ...]:
    """Re-check the adapter result without trusting its status or head field."""

    if type(bundle) is not FiHistoricalSourceBundle:
        raise FiHistoricalSourceBundleError(
            "bundle must be exactly FiHistoricalSourceBundle"
        )
    residuals = list(bundle.residuals)
    if bundle.source_history_account is not None:
        history_residuals = bundle.source_history_account.residuals
        if history_residuals:
            residuals.append(
                _fi_residual(
                    FiHistoricalSourceResidualCode.ACCOUNT_CHECK_FAILED,
                    bundle.bundle_id,
                    "stored SourceHistoryAccount no longer passes its structural checker",
                    evidence_refs=tuple(item.residual_id for item in history_residuals),
                )
            )
    account = bundle.source_account
    if account is not None and bundle.source_account_head is not None:
        fresh_head = derive_source_account_head(account)
        if fresh_head != bundle.source_account_head:
            residuals.append(
                _fi_residual(
                    FiHistoricalSourceResidualCode.FORGED_HEAD,
                    bundle.bundle_id,
                    "stored SourceAccountHead no longer matches source-account primitives",
                    evidence_refs=(
                        bundle.source_account_head.source_account_root,
                        fresh_head.source_account_root,
                    ),
                )
            )
    if bundle.account_check is not None and not bundle.account_check.result_root_matches_body():
        residuals.append(
            _fi_residual(
                FiHistoricalSourceResidualCode.ACCOUNT_CHECK_FAILED,
                bundle.bundle_id,
                "stored source-account checker result root does not match its body",
            )
        )
    if (
        account is not None
        and bundle.historical_bundle is not None
        and bundle.policy is not None
    ):
        fresh_check = check_bundle(account, bundle.historical_bundle, bundle.policy)
        if fresh_check.status is not SourceBundleCheckStatus.CHECKABLE:
            residuals.append(
                _fi_residual(
                    FiHistoricalSourceResidualCode.BUNDLE_CHECK_FAILED,
                    bundle.bundle_id,
                    "stored historical bundle no longer passes the substrate checker",
                    evidence_refs=tuple(item.residual_id for item in fresh_check.residuals),
                )
            )
    return _fi_unique_residuals(residuals)


FiReplaySourceHistoryQualificationResult: TypeAlias = (
    FiReplaySourceHistoryQualification
)


__all__ = [
    "FI_2026_87_AFFECTED_WORK_ID",
    "FI_2026_87_AFFECTING_WORK_ID",
    "FI_2026_87_AFFECTED_SOURCE_LOCATOR",
    "FI_2026_87_AFFECTING_SOURCE_LOCATOR",
    "FI_2026_87_AFFECTED_RAW_WITNESS_HASH",
    "FI_2026_87_AFFECTING_RAW_WITNESS_HASH",
    "FI_2026_87_SOURCE_CORPUS_VERSION",
    "FI_2026_87_SOURCE_POLICY_ID",
    "FI_2026_87_SOURCE_RULE_ID",
    "FI_HISTORICAL_AFFECTED_WORK_ID",
    "FI_HISTORICAL_AFFECTING_WORK_ID",
    "FI_HISTORICAL_RAW_EXTRACTION_PROFILE",
    "FI_HISTORICAL_FETCHED_AT_NOT_RECORDED",
    "FI_HISTORICAL_SOURCE_CORPUS_VERSION",
    "FI_HISTORICAL_SOURCE_POLICY_ID",
    "FI_HISTORICAL_SOURCE_RULE_ID",
    "FI_REPLAY_SOURCE_HISTORY_RULE_ID",
    "FiHistoricalCorrectionStatus",
    "FiHistoricalCurrentnessStatus",
    "FiHistoricalSourceBundle",
    "FiHistoricalSourceBundleError",
    "FiHistoricalSourceBundleStatus",
    "FiHistoricalSourceInput",
    "FiHistoricalSourceObservation",
    "FiHistoricalSourceOccurrence",
    "FiHistoricalSourcePopulationQualification",
    "FiHistoricalSourceResidual",
    "FiHistoricalSourceResidualCode",
    "FiSourceOccurrenceCrosswalk",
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
    "build_fi_historical_source_bundle",
    "build_fi_historical_source_bundle_from_operation",
    "build_fi_2026_87_source_history_population",
    "qualify_fi_replay_source_history",
    "verify_fi_historical_source_bundle",
]
